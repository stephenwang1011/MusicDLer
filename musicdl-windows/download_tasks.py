"""Bounded, independently cancellable download workers for the desktop app."""

from copy import deepcopy
from dataclasses import dataclass
import multiprocessing as mp
from pathlib import Path
import queue
import shutil
import tempfile
import time
import uuid

from backend import run_job

MAX_DOWNLOADS = 10


def song_key(song):
    source = song.get("source", "")
    identifier = song.get("identifier")
    if identifier:
        return source, str(identifier)
    return source, song.get("song_name", ""), song.get("singers", ""), song.get("album", "")


class DownloadLimitError(ValueError):
    pass


@dataclass
class DownloadTask:
    id: str
    key: tuple
    song: dict
    process: object
    events: object
    directory: Path
    started: float
    phase: str = "准备中"
    phase_started: float = 0
    quality: str = ""
    finished: bool = False
    result: object = None
    counted: bool = False


class DownloadTasks:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.jobs = {}

    def pending(self, items):
        seen = {task.key for task in self.jobs.values()}
        pending = []
        for item in items:
            key = song_key(item["song"])
            if key not in seen:
                seen.add(key)
                pending.append(item)
        return pending

    def check_capacity(self, count):
        remaining = MAX_DOWNLOADS - len(self.jobs)
        if count > remaining:
            raise DownloadLimitError(f"最多同时下载 {MAX_DOWNLOADS} 首歌曲。当前有 {len(self.jobs)} 首任务，还能添加 {remaining} 首；本次选择了 {count} 首。请减少勾选后重试。")

    def submit(self, items, output, quality):
        items = self.pending(items)
        self.check_capacity(len(items))
        self.directory.mkdir(parents=True, exist_ok=True)
        context = mp.get_context("spawn")
        added = []
        try:
            for item in items:
                song = deepcopy(item["song"])
                directory = Path(tempfile.mkdtemp(prefix="download-", dir=self.directory))
                task = DownloadTask(uuid.uuid4().hex, song_key(song), song, None, None, directory, time.monotonic())
                added.append(task)
                task.events = context.Queue()
                request = {"kind": "download", "songs": [{"index": 0, "song": song}], "output_dir": str(output), "stage_dir": str(directory), "quality": quality, "output_lock": str(self.directory / "publish.lock")}
                task.process = context.Process(target=run_job, args=(request, task.events), daemon=True)
                task.process.start()
                self.jobs[task.id] = task
        except Exception:
            for task in added:
                self._dispose(task, terminate=True)
            raise
        return added

    def _drain(self, task):
        while True:
            try:
                event = task.events.get_nowait()
            except queue.Empty:
                return
            if event["type"] in {"download_done", "error"}:
                task.finished = True
            if event["type"] == "item_done":
                task.result = event
            elif event["type"] == "error":
                task.result = {"ok": False, "message": event["message"]}
            yield task, event

    def poll(self):
        for task in list(self.jobs.values()):
            yield from self._drain(task)
            if not task.process.is_alive():
                task.process.join()
                yield from self._drain(task)
                if task.result is None:
                    yield task, {"type": "error", "message": "下载任务意外结束，未收到保存结果"}
                self._dispose(task)
                yield task, {"type": "task_exited"}

    def _dispose(self, task, terminate=False):
        if task.process is not None:
            if task.process.pid is not None:
                if terminate and task.process.is_alive():
                    task.process.terminate()
                task.process.join(0.5)
                if task.process.is_alive():
                    task.process.kill()
                    task.process.join()
            task.process.close()
        if task.events is not None:
            task.events.close()
            task.events.cancel_join_thread()
        self.jobs.pop(task.id, None)
        shutil.rmtree(task.directory, ignore_errors=True)

    def stop_all(self):
        for task in self.jobs.values():
            if task.process.is_alive():
                task.process.terminate()
        for task in list(self.jobs.values()):
            self._dispose(task, terminate=True)
