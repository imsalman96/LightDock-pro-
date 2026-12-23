"""Abstract base class for all Docklight communication channels."""

from __future__ import annotations

import threading
from enum import IntEnum
from typing import Callable, Optional


class ChannelStatus(IntEnum):
    CLOSED = 0
    OPEN = 1
    WAITING = 2
    ERROR = 3


class BaseChannel:
    """Base interface for Serial, TCP, UDP, Named Pipe, and USB HID channels."""

    def __init__(
        self,
        channel_no: int,
        setting_str: str,
        on_data: Optional[Callable[[int, bytes], None]] = None,
        on_error: Optional[Callable[[int, str], None]] = None,
        on_status: Optional[Callable[[int, ChannelStatus], None]] = None,
    ) -> None:
        self.channel_no = channel_no
        self.setting_str = setting_str
        self.on_data = on_data
        self.on_error = on_error
        self.on_status = on_status
        self.status: ChannelStatus = ChannelStatus.CLOSED
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def _set_status(self, st: ChannelStatus) -> None:
        self.status = st
        if self.on_status:
            try:
                self.on_status(self.channel_no, st)
            except Exception:
                pass

    def _emit_data(self, data: bytes) -> None:
        if data and self.on_data:
            try:
                self.on_data(self.channel_no, data)
            except Exception:
                pass

    def _emit_error(self, msg: str) -> None:
        if self.on_error:
            try:
                self.on_error(self.channel_no, msg)
            except Exception:
                pass

    def open(self) -> bool:
        raise NotImplementedError

    def close(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        self._thread = None
        self._set_status(ChannelStatus.CLOSED)

    def write(self, data: bytes) -> bool:
        raise NotImplementedError

    def send_break(self, duration_sec: float = 0.01) -> None:
        pass

    def set_handshake(self, rts: bool, dtr: bool) -> None:
        pass

    def get_handshake(self) -> int:
        return 0

    def set_temporary_parity(self, parity: str) -> None:
        pass
