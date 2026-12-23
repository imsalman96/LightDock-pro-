"""FileInput and FileOutput objects for Docklight scripts (unlimited instances)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, IO, Optional


class FileInputObject:
    def __init__(self, dialog_cb: Optional[Callable[[str, str, str], str]] = None) -> None:
        self._fh: Optional[IO] = None
        self._raw: bool = False
        self._eof: bool = False
        self._next_byte: Optional[int] = None
        self._next_line: Optional[str] = None
        self._dialog_cb = dialog_cb

    def OpenFile(self, file_path: str, raw_data: bool = False) -> None:
        self.CloseFile()
        self._raw = bool(raw_data)
        self._eof = False
        self._next_byte = None
        self._next_line = None
        mode = "rb" if self._raw else "r"
        if self._raw:
            self._fh = open(file_path, mode)
        else:
            self._fh = open(file_path, mode, encoding="utf-8", errors="replace")
        self._advance()

    def _advance(self) -> None:
        if not self._fh:
            self._eof = True
            return
        if self._raw:
            b = self._fh.read(1)
            if not b:
                self._eof = True
                self._next_byte = None
            else:
                self._next_byte = b[0]
        else:
            line = self._fh.readline()
            if line == "":
                self._eof = True
                self._next_line = None
            else:
                self._next_line = line.rstrip("\r\n")

    def CloseFile(self) -> None:
        if self._fh:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None
        self._eof = True
        self._next_byte = None
        self._next_line = None

    def GetLine(self) -> str:
        if not self._fh or self._raw or self._eof:
            return ""
        val = self._next_line or ""
        self._advance()
        return val

    def GetByte(self) -> int:
        if not self._fh or not self._raw or self._eof:
            return 0
        val = self._next_byte if self._next_byte is not None else 0
        self._advance()
        return val

    @property
    def IsOpen(self) -> bool:
        return self._fh is not None

    @property
    def EndOfFile(self) -> bool:
        return self._eof

    def Dialog(self, caption: str = "Open File", default_path: str = "", file_filter: str = "All Files (*.*)|*.*") -> str:
        if self._dialog_cb:
            return self._dialog_cb(caption, default_path, file_filter)
        return ""

    def FileExists(self, file_path: str) -> bool:
        return Path(file_path).exists()


class FileOutputObject:
    def __init__(self, dialog_cb: Optional[Callable[[str, str, str], str]] = None) -> None:
        self._fh: Optional[IO] = None
        self._raw: bool = False
        self._dialog_cb = dialog_cb

    def CreateFile(self, file_path: str, raw_data: bool = False, append_data: bool = False) -> None:
        self.CloseFile()
        self._raw = bool(raw_data)
        p = Path(file_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if self._raw:
            mode = "ab" if append_data else "wb"
            self._fh = open(p, mode)
        else:
            mode = "a" if append_data else "w"
            self._fh = open(p, mode, encoding="utf-8")

    def CloseFile(self) -> None:
        if self._fh:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None

    def WriteLine(self, data: str, append_line_break: bool = True) -> None:
        if not self._fh or self._raw:
            return
        self._fh.write(str(data) + ("\n" if append_line_break else ""))
        self._fh.flush()

    def WriteByte(self, data: int) -> None:
        if not self._fh or not self._raw:
            return
        self._fh.write(bytes([int(data) & 0xFF]))
        self._fh.flush()

    @property
    def IsOpen(self) -> bool:
        return self._fh is not None

    def Dialog(self, caption: str = "Save File", default_path: str = "", file_filter: str = "All Files (*.*)|*.*") -> str:
        if self._dialog_cb:
            return self._dialog_cb(caption, default_path, file_filter)
        return ""

    def FileExists(self, file_path: str) -> bool:
        return Path(file_path).exists()
