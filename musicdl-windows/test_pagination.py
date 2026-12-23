import json
from pathlib import Path
import tempfile
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from requests import Response

from app import CollectedEvents, MusicDLApp
from backend import MAX_SEARCH_PAGES, SOURCES, run_job
from source_adapters import catalog
from test_sources import RAW, payload


def songs(start, count=10):
    return [{"source": "NeteaseMusicClient", "identifier": str(index), "song_name": f"歌曲 {index}", "singers": "歌手", "album": "专辑"} for index in range(start, start + count)]


class PaginationBackend(unittest.TestCase):
    def test_netease_reads_the_fifth_page_and_stops_there(self):
        response = Response()
        response.status_code = 200
        response._content = json.dumps({"code": 200, "result": {"songCount": 123, "songs": [{"id": index, "name": str(index)} for index in range(41, 51)]}}).encode()
        events = CollectedEvents()
        with patch("requests.post", return_value=response) as request:
            run_job({"kind": "search", "keyword": "歌手", "source": "NeteaseMusicClient", "count": 10, "page": MAX_SEARCH_PAGES, "cache_dir": "unused"}, events)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.kwargs["data"]["offset"], 40)
        self.assertEqual(request.call_args.kwargs["data"]["limit"], 10)
        event = events.items[-1]
        self.assertEqual(event["page"], MAX_SEARCH_PAGES)
        self.assertEqual(event["total"], 123)
        self.assertFalse(event["has_more"])
        self.assertEqual(len(event["songs"]), 10)

    def test_sixth_page_is_rejected_before_any_network_request(self):
        events = CollectedEvents()
        with patch("requests.post", side_effect=AssertionError("page six must not request the server")):
            run_job({"kind": "search", "keyword": "歌手", "source": "NeteaseMusicClient", "count": 10, "page": MAX_SEARCH_PAGES + 1, "cache_dir": "unused"}, events)
        self.assertEqual(events.items[-1]["type"], "error")
        self.assertIn("最多展示前 5 页", events.items[-1]["message"])

    def test_other_sources_fetch_only_page_two_and_detect_the_end(self):
        for source, raw in RAW.items():
            with self.subTest(source=source):
                response = Mock()
                response.__enter__ = Mock(return_value=response)
                response.__exit__ = Mock(return_value=False)
                response.json.return_value = payload(source, [raw])
                urls = ["https://example.invalid/one", "https://example.invalid/two"]
                engine = SimpleNamespace(source=source, _constructsearchurls=Mock(return_value=urls), default_search_headers={}, default_search_cookies={})
                with patch("source_adapters._qq_identity"), patch("requests.request", return_value=response) as request:
                    result = catalog(engine, "歌手", 10, page=2)
                self.assertEqual(request.call_count, 1)
                self.assertEqual(request.call_args.args[1], urls[1])
                self.assertEqual(engine.search_size_per_page, 10)
                self.assertEqual(engine.search_size_per_source, 20)
                self.assertEqual(len(result["songs"]), 1)
                self.assertFalse(result["has_more"])


class PaginationUI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name)
        (self.data / "settings.json").write_text(json.dumps({"count": 20, "quality_id": "standard"}))
        self.root = tk.Tk()
        self.root.withdraw()
        self.folder = patch("app.data_folder", return_value=self.data)
        self.folder.start()
        self.app = MusicDLApp(self.root)
        self.app._start = Mock()

    def tearDown(self):
        self.root.destroy()
        self.folder.stop()
        self.temp.cleanup()

    def first_page(self):
        self.app.keyword.set("谢霆锋")
        self.app.search()
        self.app._event({"type": "search_done", "songs": songs(1), "page": 1, "total": 23, "has_more": True})

    def test_new_search_is_ten_songs_and_every_source_defaults_to_lossless(self):
        self.assertFalse(hasattr(self.app, "count_spin"))
        self.assertEqual(self.app.quality_options[self.app.quality.get()], "lossless")
        for source in SOURCES:
            self.app.source.set(source)
            self.app.source_changed()
            self.assertEqual(self.app.quality_options[self.app.quality.get()], "lossless")
        self.app.keyword.set("谢霆锋")
        self.app.search()
        request = self.app._start.call_args.args[0]
        self.assertEqual((request["count"], request["page"]), (10, 1))

    def test_selection_and_manual_quality_survive_cached_page_navigation(self):
        self.first_page()
        self.app.set_checked(0, True)
        standard = next(label for label, level in self.app.quality_options.items() if level == "standard")
        self.app.quality.set(standard)
        self.app.change_page(1)
        self.assertEqual(self.app._start.call_args.args[0]["page"], 2)
        self.app._event({"type": "search_done", "songs": songs(11), "page": 2, "total": 23, "has_more": True})
        self.app.select_all()
        self.assertEqual(len(self.app.checked), 11)
        self.assertEqual(len(self.app.table.get_children()), 10)
        self.app.set_checked(19, False)
        calls = self.app._start.call_count
        self.app.change_page(-1)
        self.assertEqual(self.app._start.call_count, calls)
        self.assertEqual(self.app.table.set("0", "checked"), "☑")
        self.assertEqual(self.app.quality.get(), standard)
        self.app.download()
        request = self.app._start.call_args.args[0]
        self.assertEqual(request["kind"], "download")
        self.assertEqual([item["index"] for item in request["songs"]], [0] + list(range(10, 19)))
        self.app.clear_selection()
        self.assertFalse(self.app.checked)

    def test_off_page_download_events_do_not_access_missing_table_rows(self):
        self.first_page()
        self.app._event({"type": "search_done", "songs": songs(11), "page": 2, "total": 23, "has_more": True})
        self.app.set_checked(0, True)
        self.app._event({"type": "item_done", "index": 0, "ok": False, "message": "test"})
        self.app.change_page(-1)
        self.assertIn("failed", self.app.table.item("0", "tags"))
        self.assertEqual(self.app.table.set("0", "checked"), "☑")

    def test_empty_next_page_keeps_previous_results_and_selection(self):
        self.first_page()
        self.app.set_checked(0, True)
        self.app._event({"type": "search_done", "songs": [], "page": 2, "has_more": False})
        self.assertEqual(self.app.current_page, 1)
        self.assertEqual(len(self.app.table.get_children()), 10)
        self.assertEqual(self.app.checked, {0})
        self.assertEqual(str(self.app.next_button["state"]), "disabled")

    def test_last_page_and_source_change_reset_navigation(self):
        self.first_page()
        self.app._event({"type": "search_done", "songs": songs(21, 3), "page": 3, "total": 23, "has_more": False})
        self.assertEqual(self.app.page_label["text"], "第 3 / 3 页")
        self.assertEqual(self.app.page_range.get(), "21-23 首")
        self.assertEqual(str(self.app.next_button["state"]), "disabled")
        self.app.source_changed()
        self.assertFalse(self.app.pages)
        self.assertFalse(self.app.checked)
        self.assertEqual(str(self.app.previous_button["state"]), "disabled")

    def test_large_upstream_total_is_capped_at_fifty_and_page_five_has_no_next_request(self):
        self.first_page()
        self.app._event({"type": "search_done", "songs": songs(41), "page": 5, "total": 301, "has_more": True})
        self.assertTrue(self.app.result_limited)
        self.assertEqual(self.app.result_total, 50)
        self.assertEqual(self.app.selection.get(), "最多展示 50 首歌曲 / 已选 0 首")
        self.assertEqual(self.app.page_label["text"], "第 5 / 5 页")
        self.assertEqual(str(self.app.next_button["state"]), "disabled")
        calls = self.app._start.call_count
        self.app.change_page(1)
        self.assertEqual(self.app._start.call_count, calls)

    def test_default_window_shows_all_ten_rows_with_graphic_checkboxes(self):
        self.first_page()
        # A headless Windows runner has no resizable desktop. Lay out the client
        # area directly so the window manager cannot clamp it to that desktop.
        self.root.overrideredirect(True)
        self.root.maxsize(2400, 1640)
        self.root.deiconify()
        self.root.geometry("1200x820+0+0")
        self.root.update()
        last = self.app.table.bbox("9")
        self.assertTrue(last, f"The tenth song must be visible without scrolling; window={self.root.geometry()}, table={self.app.table.winfo_height()}, scale={self.app.ui_scale}")
        self.assertLessEqual(last[1] + last[3], self.app.table.winfo_height())
        self.assertEqual(tuple(self.app.table["displaycolumns"]), ("play", "name", "singer", "album"))
        self.app.set_checked(0, True)
        self.assertEqual(str(self.app.table.item("0", "image")[0]), str(self.app.check_icons[True]))


if __name__ == "__main__":
    unittest.main()
