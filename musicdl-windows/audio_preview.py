"""Small Windows audio preview wrapper using the system MCI player."""

import ctypes
from pathlib import Path


class PreviewPlayer:
    alias = "musicdl_preview"

    def __init__(self):
        self._path = None
        self._winmm = getattr(getattr(ctypes, "windll", None), "winmm", None)

    def _send(self, command):
        if self._winmm is None:
            raise RuntimeError("当前系统没有可用的音频播放器")
        error = ctypes.create_unicode_buffer(256)
        result = self._winmm.mciSendStringW(command, error, len(error), None)
        if result:
            self._winmm.mciGetErrorStringW(result, error, len(error))
            raise RuntimeError(error.value or "系统播放器无法打开音频")

    def play(self, path):
        path = Path(path).resolve()
        self.stop()
        escaped = str(path).replace('"', '""')
        media_type = "waveaudio" if path.suffix.lower() == ".wav" else "mpegvideo"
        try:
            self._send(f'open "{escaped}" type {media_type} alias {self.alias}')
            self._send(f'play {self.alias}')
            self._path = path
        except Exception:
            self.stop()
            raise

    def stop(self):
        if self._winmm is not None:
            for command in (f"stop {self.alias}", f"close {self.alias}"):
                try:
                    self._send(command)
                except Exception:
                    pass
        self._path = None

