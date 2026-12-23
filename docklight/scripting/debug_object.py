"""Docklight Debug object for script debugging."""

from __future__ import annotations

import inspect
from datetime import datetime
from typing import Callable


class DebugObject:
    def __init__(
        self,
        print_cb: Callable[[str], None],
        break_cb: Callable[[], None],
    ) -> None:
        self.Mode: int = 0
        self._print_cb = print_cb
        self._break_cb = break_cb

    def PrintMsg(self, debug_msg: object) -> None:
        if self.Mode != 1:
            return
        now = datetime.now().strftime("%d.%m.%Y %H:%M:%S.") + f"{datetime.now().microsecond // 1000:03d}"
        self._print_cb(f"{now} Debug: {debug_msg}\n")

    def Break(self) -> None:
        if self.Mode != 1:
            return
        self._break_cb()

    def Assert(self, condition: object) -> None:
        if self.Mode != 1:
            return
        if not bool(condition):
            now = datetime.now().strftime("%d.%m.%Y %H:%M:%S.") + f"{datetime.now().microsecond // 1000:03d}"
            self._print_cb(f"{now} Debug: Assert is False\n")
            self._break_cb()
