import multiprocessing as mp
import queue
import tempfile
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app import MusicDLApp
from quality_options import quality_label


class SearchAnimation(unittest.TestCase):
    def test_play_column_keeps_download_details_in_logs(self):
        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as temp, patch("app.data_folder", return_value=Path(temp)):
                app = MusicDLApp(root)
                song = {"source": "QQMusicClient", "song_name": "歌曲", "singers": "歌手", "album": "专辑", "needs_resolution": True}
                app._event({"type": "search_done", "songs": [song]})
                columns = tuple(app.table.cget("columns"))
                self.assertEqual(columns, ("checked", "play", "name", "singer", "album"))
                self.assertEqual(len(app.table.item("0")["values"]), len(columns))
                app.sync_quality()
                self.assertEqual(str(app.quality_combo.cget("state")), "readonly")
                app._event({"type": "item_start", "index": 0, "position": 1, "total": 1, "phase": "tags"})
                self.assertIn("写标签", app.status.get())
                app._event({"type": "quality_fallback", "index": 0, "from": "lossless", "to": "exhigh", "reason": "测试档位不可用"})
                self.assertIn("自动尝试", app.log_text.get("1.0", "end"))
                resolved = {**song, "needs_resolution": False, "resolved_quality": "lossless", "ext": "flac", "file_size": "20 MB"}
                app._event({"type": "item_resolved", "index": 0, "song": resolved})
                self.assertEqual(app.rows[0], resolved)
                app._event({"type": "item_done", "index": 0, "ok": False, "message": "test failure"})
                self.assertTrue(app.rows[0]["needs_resolution"])
                app._event({"type": "item_done", "index": 0, "ok": True, "quality": "lossless", "path": str(Path(temp) / "歌曲-歌手.flac")})
                log = app.log_text.get("1.0", "end")
                self.assertIn(quality_label("lossless", "QQMusicClient"), log)
                self.assertIn("FLAC，20 MB", log)
                self.assertEqual(tuple(app.table.item("0")["values"]), ("☐", "▶", "歌曲", "歌手", "专辑"))
        finally:
            root.destroy()

    def test_search_resets_download_scale_and_uses_a_stable_cycle(self):
        context = mp.get_context("spawn")
        events = context.Queue()
        worker = Mock()
        worker.is_alive.return_value = True
        fake_context = SimpleNamespace(Queue=lambda: events, Process=Mock(return_value=worker))
        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as temp, patch("app.data_folder", return_value=Path(temp)):
                app = MusicDLApp(root)
                app._save_settings = Mock()
                app.progress.configure(mode="determinate", maximum=1, value=1)
                with patch("app.mp.get_context", return_value=fake_context):
                    app._start({"kind": "search"})
                self.assertEqual(str(app.progress.cget("mode")), "indeterminate")
                self.assertEqual(float(app.progress.cget("maximum")), 200)
                deadline = time.monotonic() + 0.25
                while time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.016)
                value = float(app.progress.cget("value"))
                self.assertGreater(value, 0)
                self.assertLess(value, 100)
                app._cleanup()
                self.assertEqual(float(app.progress.cget("value")), 0)
        finally:
            events.close()
            root.destroy()


class DownloadPhaseProgress(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data_patch = patch("app.data_folder", return_value=Path(self.temp.name))
        self.data_patch.start()
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = MusicDLApp(self.root)
        self.app._event({"type": "search_done", "songs": [{"source": "NeteaseMusicClient", "song_name": "歌曲", "singers": "歌手"}]})
        self.app.job_kind = "download"

    def tearDown(self):
        self.app._cleanup()
        self.root.destroy()
        self.data_patch.stop()
        self.temp.cleanup()

    def start_phase(self, phase="resolve", quality="lossless"):
        self.app._event({"type": "item_start", "index": 0, "position": 1, "total": 2, "phase": phase, "quality": quality})

    def test_resolve_download_and_tag_phases_animate_and_update_elapsed_time(self):
        for phase, title in (("resolve", "解析中"), ("download", "下载中"), ("tags", "写标签")):
            with self.subTest(phase=phase):
                self.start_phase(phase)
                self.assertEqual(str(self.app.progress["mode"]), "indeterminate")
                self.assertEqual(float(self.app.progress["maximum"]), 200)
                self.assertIn(title + " 1/2", self.app.status.get())
                value = float(self.app.progress["value"])
                deadline = time.monotonic() + 0.08
                while time.monotonic() < deadline:
                    self.root.update()
                    time.sleep(0.016)
                self.assertGreater(float(self.app.progress["value"]), value)
                with patch("app.time.monotonic", return_value=self.app.active_phase["started"] + 12):
                    self.app._refresh_phase()
                self.assertIn("已用 12 秒", self.app.status.get())

    def test_poll_updates_elapsed_and_quality_fallback_changes_the_attempted_tier(self):
        self.start_phase()
        self.app.job_finished = False
        self.app.events = SimpleNamespace(get_nowait=Mock(side_effect=queue.Empty), close=Mock())
        self.app.process = Mock()
        self.app.process.is_alive.return_value = True
        self.root.after_cancel(self.app._poll_after)
        with patch("app.time.monotonic", return_value=self.app.active_phase["started"] + 8):
            self.app._poll()
        self.assertIn("已用 8 秒", self.app.status.get())
        self.app._event({"type": "quality_fallback", "index": 0, "from": "lossless", "to": "exhigh", "reason": "测试音质不可用"})
        self.start_phase(quality="exhigh")
        self.assertIn(quality_label("exhigh", "NeteaseMusicClient"), self.app.status.get())
        self.assertNotIn(quality_label("lossless", "NeteaseMusicClient"), self.app.status.get())
        self.assertIn("已用 0 秒", self.app.status.get())

    def test_item_completion_restores_batch_scale_and_terminal_events_stop_animation(self):
        self.start_phase()
        self.app._event({"type": "item_done", "index": 0, "ok": True, "path": str(Path(self.temp.name) / "歌曲-歌手.flac")})
        self.assertIsNone(self.app.active_phase)
        self.assertEqual(str(self.app.progress["mode"]), "determinate")
        self.assertEqual(float(self.app.progress["maximum"]), 2)
        self.assertEqual(float(self.app.progress["value"]), 1)
        self.start_phase("tags")
        self.app._event({"type": "error", "message": "test error"})
        status = self.app.status.get()
        self.app._refresh_phase()
        self.assertEqual(status, "任务失败")
        self.assertIsNone(self.app.active_phase)
        self.assertEqual(str(self.app.progress["mode"]), "determinate")
        self.start_phase()
        self.app._event({"type": "download_done", "succeeded": 1, "failed": 0})
        self.assertIsNone(self.app.active_phase)
        self.assertIn("下载结束", self.app.status.get())

    def test_stop_cancels_animation_and_keeps_completed_count(self):
        self.start_phase()
        self.app.download_completed = 1
        self.app.process = Mock()
        self.app.process.is_alive.return_value = False
        self.app.stop()
        self.app._refresh_phase()
        self.assertEqual(self.app.status.get(), "任务已停止")
        self.assertIsNone(self.app.active_phase)
        self.assertEqual(str(self.app.progress["mode"]), "determinate")
        self.assertEqual(float(self.app.progress["value"]), 1)
        value = float(self.app.progress["value"])
        self.root.update()
        time.sleep(0.05)
        self.root.update()
        self.assertEqual(float(self.app.progress["value"]), value)

    def test_download_summary_icon_uses_failure_count_and_resets_after_success(self):
        for succeeded, failed in ((1, 0), (2, 1), (0, 1), (10, 0)):
            with self.subTest(succeeded=succeeded, failed=failed):
                self.start_phase()
                self.app._event({"type": "download_done", "succeeded": succeeded, "failed": failed})
                self.app._cleanup()
                self.app._refresh_phase()
                name, color = ("circle-alert", "error") if failed else ("circle-check", "success")
                self.assertEqual(str(self.app.status_label["image"][0]), str(self.app.icons.get(name, color, 15)))
                self.assertIn(f"失败 {failed} 首", self.app.status.get())

    def test_error_and_running_icons_remain_correct_when_song_title_mentions_failure(self):
        self.app._event({"type": "error", "message": "test error"})
        self.assertEqual(str(self.app.status_label["image"][0]), str(self.app.icons.get("circle-alert", "error", 15)))
        self.app.rows[0]["song_name"] = "失败与意外"
        self.start_phase()
        self.assertEqual(str(self.app.status_label["image"][0]), str(self.app.icons.get("search", "muted", 15)))


if __name__ == "__main__":
    unittest.main()
