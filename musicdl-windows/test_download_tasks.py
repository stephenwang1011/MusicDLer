from copy import deepcopy
import io
import multiprocessing as mp
from pathlib import Path
import queue
import tempfile
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

from app import MusicDLApp
from download_tasks import DownloadLimitError, DownloadTasks, MAX_DOWNLOADS


def songs(start, count=1, source="NeteaseMusicClient"):
    return [{"source": source, "identifier": str(index), "song_name": f"歌曲 {index}", "singers": "歌手", "album": "专辑", "needs_resolution": True, "raw_data": {"search": {"id": index}}} for index in range(start, start + count)]


class FakeQueue(queue.Queue):
    def close(self):
        pass

    def cancel_join_thread(self):
        pass


class FakeProcess:
    def __init__(self, target, args, daemon):
        self.request, self.events = args
        self.pid = None
        self.alive = False
        self.closed = False

    def start(self):
        self.pid, self.alive = 1, True

    def is_alive(self):
        return self.alive

    def terminate(self):
        self.alive = False

    kill = terminate

    def join(self, timeout=None):
        pass

    def close(self):
        self.closed = True


def context():
    return SimpleNamespace(Queue=FakeQueue, Process=FakeProcess)


class DownloadPoolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.pool = DownloadTasks(self.folder / "jobs")
        self.context = patch("download_tasks.mp.get_context", return_value=context())
        self.context.start()

    def tearDown(self):
        self.pool.stop_all()
        self.context.stop()
        self.temp.cleanup()

    def submit(self, start, count=1):
        return self.pool.submit([{"index": i, "song": row} for i, row in enumerate(songs(start, count))], self.folder, "lossless")

    def test_ten_workers_start_and_eleventh_is_rejected_without_partial_submission(self):
        self.submit(1, MAX_DOWNLOADS)
        self.assertEqual(len(self.pool.jobs), 10)
        self.assertTrue(all(job.process.is_alive() for job in self.pool.jobs.values()))
        with self.assertRaisesRegex(DownloadLimitError, "还能添加 0 首"):
            self.submit(11)
        self.assertEqual(len(self.pool.jobs), 10)

    def test_oversize_batch_is_rejected_before_any_stage_directory_is_created(self):
        self.submit(1, 8)
        before = set(self.pool.directory.iterdir())
        with self.assertRaises(DownloadLimitError):
            self.submit(20, 3)
        self.assertEqual(len(self.pool.jobs), 8)
        self.assertEqual(set(self.pool.directory.iterdir()), before)

    def test_duplicate_filter_and_snapshot_preserve_original_song_source_quality_and_directory(self):
        row = songs(1)[0]
        original = deepcopy(row)
        item = {"index": 4, "song": row}
        task = self.pool.submit([item, item], self.folder, "standard")[0]
        row["song_name"] = "另一个名字"
        row["raw_data"]["search"]["id"] = 999
        self.assertEqual(task.song, original)
        self.assertEqual(task.process.request["quality"], "standard")
        self.assertEqual(task.process.request["output_dir"], str(self.folder))
        self.assertEqual(self.pool.submit([{"index": 0, "song": original}], self.folder / "other", "lossless"), [])

    def test_completion_and_crash_release_slots_and_report_crash_once(self):
        tasks = self.submit(1, 10)
        tasks[0].events.put({"type": "item_done", "ok": True, "path": "saved.wav"})
        tasks[0].events.put({"type": "download_done", "succeeded": 1, "failed": 0})
        tasks[0].process.alive = False
        tasks[1].process.alive = False
        emitted = list(self.pool.poll())
        self.assertEqual(len(self.pool.jobs), 8)
        self.assertEqual(sum(event["type"] == "error" for _, event in emitted), 1)
        self.assertFalse(tasks[0].directory.exists())
        self.submit(30, 2)
        self.assertEqual(len(self.pool.jobs), 10)

    def test_start_failure_rolls_back_new_workers_and_preserves_existing_workers(self):
        old = self.submit(1)[0]
        counter = 0

        class FailsOnSecond(FakeProcess):
            def start(process):
                nonlocal counter
                counter += 1
                if counter == 2:
                    raise OSError("process limit")
                super().start()

        with patch("download_tasks.mp.get_context", return_value=SimpleNamespace(Queue=FakeQueue, Process=FailsOnSecond)):
            with self.assertRaisesRegex(OSError, "process limit"):
                self.submit(2, 3)
        self.assertEqual(list(self.pool.jobs.values()), [old])
        self.assertTrue(old.process.is_alive())
        self.assertEqual(list(self.pool.directory.iterdir()), [old.directory])

    def test_stop_terminates_every_worker_and_removes_only_its_stage(self):
        tasks = self.submit(1, 10)
        saved = self.folder / "already-saved.wav"
        saved.write_bytes(b"keep")
        self.pool.stop_all()
        self.assertFalse(self.pool.jobs)
        self.assertTrue(all(not task.process.is_alive() and task.process.closed for task in tasks))
        self.assertEqual(saved.read_bytes(), b"keep")
        self.assertEqual(list(self.pool.directory.iterdir()), [])


class ConcurrentUITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.data_patch = patch("app.data_folder", return_value=self.folder)
        self.data_patch.start()
        self.context_patch = patch("download_tasks.mp.get_context", return_value=context())
        self.context_patch.start()
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = MusicDLApp(self.root)
        self.app.output.set(str(self.folder / "out"))

    def tearDown(self):
        self.app.stop()
        self.root.destroy()
        self.context_patch.stop()
        self.data_patch.stop()
        self.temp.cleanup()

    def catalog(self, start, count=1):
        self.app._reset_results()
        self.app._event({"type": "search_done", "songs": songs(start, count), "page": 1, "total": count})
        self.app.select_all()

    def pump(self):
        self.root.after_cancel(self.app._poll_after)
        self.app._poll()

    def test_search_and_second_download_remain_available_while_first_download_runs(self):
        self.catalog(1)
        self.app.download()
        first = next(iter(self.app.downloads.jobs.values()))
        self.assertIsNone(self.app.process)
        self.assertEqual(str(self.app.search_button["state"]), "normal")
        self.assertEqual(str(self.app.source_combo["state"]), "readonly")
        self.assertEqual(str(self.app.quality_combo["state"]), "readonly")
        self.app.keyword.set("另一个歌手")
        self.app.search()
        search = self.app.process
        self.assertTrue(first.process.is_alive())
        self.app.events.put({"type": "search_done", "songs": songs(20), "page": 1, "total": 1})
        search.alive = False
        self.pump()
        self.app.select_all()
        self.app.download()
        self.assertEqual(len(self.app.downloads.jobs), 2)
        self.assertEqual(first.song["identifier"], "1")
        self.assertIn("2/10", self.app.download_activity.get())

    def test_old_download_events_never_modify_new_search_rows_or_failure_marks(self):
        self.catalog(1)
        self.app.download()
        task = next(iter(self.app.downloads.jobs.values()))
        self.catalog(20)
        before = deepcopy(self.app.rows)
        task.events.put({"type": "item_resolved", "index": 0, "song": {**task.song, "file_size": "10 MB"}})
        task.events.put({"type": "item_done", "index": 0, "ok": False, "message": "old recording failed"})
        task.process.alive = False
        self.pump()
        self.assertEqual(self.app.rows, before)
        self.assertFalse(self.app.failed)
        self.assertFalse(self.app.download_paths)
        self.assertIn("歌曲 1", self.app.log_text.get("1.0", "end"))
        self.assertIn("失败 1 首", self.app.status.get())

    def test_new_source_and_quality_only_affect_new_downloads(self):
        self.catalog(1)
        self.app.download()
        first = next(iter(self.app.downloads.jobs.values()))
        self.app.source.set("QQ 音乐")
        self.app.source_changed()
        self.app._event({"type": "search_done", "songs": songs(2, source="QQMusicClient")})
        self.app.select_all()
        self.app.quality.set(next(label for label, level in self.app.quality_options.items() if level == "standard"))
        self.app.output.set(str(self.folder / "other"))
        self.app.download()
        second = list(self.app.downloads.jobs.values())[1]
        self.assertEqual((first.process.request["quality"], second.process.request["quality"]), ("lossless", "standard"))
        self.assertNotEqual(first.process.request["output_dir"], second.process.request["output_dir"])
        self.assertEqual(first.song["source"], "NeteaseMusicClient")

    def test_eleventh_download_shows_warning_and_does_not_submit_it(self):
        self.catalog(1, 10)
        self.app.download()
        self.catalog(30)
        with patch("tkinter.messagebox.showwarning") as warning:
            self.app.download()
        warning.assert_called_once()
        self.assertIn("最多同时下载 10 首", warning.call_args.args[1])
        self.assertEqual(len(self.app.downloads.jobs), 10)
        task = next(iter(self.app.downloads.jobs.values()))
        task.events.put({"type": "item_done", "index": 0, "ok": True, "path": str(self.folder / "saved.wav")})
        task.process.alive = False
        self.pump()
        self.app.download()
        self.assertEqual(len(self.app.downloads.jobs), 10)

    def test_search_failure_does_not_stop_downloads_and_download_completion_does_not_stop_search(self):
        self.catalog(1)
        self.app.download()
        task = next(iter(self.app.downloads.jobs.values()))
        self.app.keyword.set("another")
        self.app.search()
        self.app.events.put({"type": "error", "message": "search unavailable"})
        self.app.process.alive = False
        self.pump()
        self.assertTrue(task.process.is_alive())
        self.assertIsNone(self.app.process)
        self.app.search()
        search = self.app.process
        task.events.put({"type": "item_done", "index": 0, "ok": True, "path": str(self.folder / "saved.wav")})
        task.process.alive = False
        self.pump()
        self.assertTrue(search.is_alive())
        self.assertEqual(str(self.app.stop_button["state"]), "normal")
        self.assertEqual(str(self.app.progress["mode"]), "indeterminate")
        self.assertEqual(self.app.status_kind, "busy")

    def test_stop_all_keeps_gui_usable_for_another_search(self):
        self.catalog(1, 10)
        self.app.download()
        self.app.keyword.set("another")
        self.app.search()
        tasks = list(self.app.downloads.jobs.values())
        self.app.stop()
        self.assertTrue(all(not task.process.is_alive() for task in tasks))
        self.assertIsNone(self.app.process)
        self.assertFalse(self.app.downloads.jobs)
        self.assertEqual(str(self.app.search_button["state"]), "normal")
        self.assertEqual(str(self.app.stop_button["state"]), "disabled")
        self.assertEqual(self.app.status.get(), "任务已停止")


def wait_download(request, events):
    directory = Path(request["stage_dir"])
    (directory / "started").touch()
    while not (directory.parent / "release").exists():
        time.sleep(0.02)
    events.put({"type": "item_done", "index": 0, "ok": True, "path": "fixture.wav"})
    events.put({"type": "download_done", "succeeded": 1, "failed": 0})


class RealWorkerTests(unittest.TestCase):
    def test_ten_spawned_workers_are_running_together_and_reap_cleanly(self):
        with tempfile.TemporaryDirectory() as temp:
            pool = DownloadTasks(Path(temp) / "jobs")
            try:
                with patch("download_tasks.run_job", wait_download):
                    tasks = pool.submit([{"index": i, "song": row} for i, row in enumerate(songs(1, 10))], Path(temp), "lossless")
                deadline = time.monotonic() + 30
                while not all((task.directory / "started").exists() for task in tasks) and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(all((task.directory / "started").exists() and task.process.is_alive() for task in tasks))
                (pool.directory / "release").touch()
                emitted = []
                while pool.jobs and time.monotonic() < deadline:
                    emitted.extend(pool.poll())
                    time.sleep(0.02)
                self.assertFalse(pool.jobs)
                self.assertEqual(sum(event["type"] == "item_done" for _, event in emitted), 10)
                self.assertFalse(any(event["type"] == "error" for _, event in emitted))
            finally:
                pool.stop_all()

    def test_real_downloads_with_same_filename_preserve_audio_and_separate_lyrics(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            pool = DownloadTasks(folder / "jobs")
            content = io.BytesIO()
            with wave.open(content, "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(8000)
                audio.writeframes(b"\x00\x00" * 8000)
            rows = [{"source": source, "identifier": str(i), "song_name": "同名歌曲", "singers": "歌手", "album": "专辑", "ext": "wav", "download_url": "https://example.invalid/local.wav", "download_url_status": {"ok": True}, "downloaded_contents": content.getvalue(), "lyric": f"[00:00.00]歌词 {i}", "raw_data": {"metadata": {"date": "2000"}}} for i, source in enumerate(("NeteaseMusicClient", "QQMusicClient", "KuwoMusicClient"))]
            try:
                pool.submit([{"index": i, "song": row} for i, row in enumerate(rows)], folder / "out", None)
                deadline = time.monotonic() + 40
                emitted = []
                while pool.jobs and time.monotonic() < deadline:
                    emitted.extend(pool.poll())
                    time.sleep(0.02)
                self.assertFalse(pool.jobs)
                done = [event for _, event in emitted if event["type"] == "item_done"]
                self.assertEqual(len(done), 3)
                self.assertTrue(all(event["ok"] for event in done), str(done))
                self.assertEqual({path.name for path in (folder / "out").glob("*.wav")}, {"同名歌曲-歌手.wav", "同名歌曲-歌手 (2).wav", "同名歌曲-歌手 (3).wav"})
                self.assertEqual({path.read_text(encoding="utf-8") for path in (folder / "out").glob("*.lrc")}, {f"[00:00.00]歌词 {i}" for i in range(3)})
                from mutagen import File
                self.assertTrue(all(str(File(path).tags["TIT2"]) == "同名歌曲" for path in (folder / "out").glob("*.wav")))
            finally:
                pool.stop_all()


if __name__ == "__main__":
    mp.freeze_support()
    unittest.main()
