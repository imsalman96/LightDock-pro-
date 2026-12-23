"""Windows Named Pipe client channel (PIPE:, PIPEREAD:, PIPEWRITE:)."""

from __future__ import annotations

import os
import threading
import time
from typing import IO, Optional

from .base import BaseChannel, ChannelStatus


class NamedPipeChannel(BaseChannel):
    def __init__(self, channel_no: int, setting_str: str, pipe_name: str, mode: str = "rw", **kwargs) -> None:
        super().__init__(channel_no, setting_str, **kwargs)
        self.pipe_name = pipe_name if pipe_name.startswith("\\\\") else f"\\\\.\\pipe\\{pipe_name}"
        self.mode = mode  # "rw", "r", "w"
        self._fh: Optional[IO[bytes]] = None
        self._lock = threading.Lock()

    def open(self) -> bool:
        self._stop_event.clear()
        try:
            if self.mode == "r":
                self._fh = open(self.pipe_name, "rb", buffering=0)
            elif self.mode == "w":
                self._fh = open(self.pipe_name, "wb", buffering=0)
            else:
                self._fh = open(self.pipe_name, "r+b", buffering=0)
            self._set_status(ChannelStatus.OPEN)
            if "r" in self.mode:
                self._thread = threading.Thread(target=self._read_loop, daemon=True)
                self._thread.start()
            return True
        except Exception as exc:
            self._set_status(ChannelStatus.ERROR)
            self._emit_error(f"Named Pipe error ({self.pipe_name}): {exc}")
            return False

    def _read_loop(self) -> None:
        while not self._stop_event.is_set() and self._fh:
            try:
                data = self._fh.read(4096)
                if not data:
                    time.sleep(0.01)
                    continue
                self._emit_data(data)
            except Exception:
                if not self._stop_event.is_set():
                    self._set_status(ChannelStatus.CLOSED)
                break

    def write(self, data: bytes) -> bool:
        if not self._fh or "w" not in self.mode:
            return False
        with self._lock:
            try:
                self._fh.write(data)
                self._fh.flush()
                return True
            except Exception as exc:
                self._emit_error(f"Named Pipe write error: {exc}")
                return False

    def close(self) -> None:
        self._stop_event.set()
        if self._fh:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None
        super().close()
