"""Complete Docklight DL object implementation (all Chapter 10 methods & properties, unlimited)."""

from __future__ import annotations

import ctypes
import fnmatch
import os
import struct
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..checksum import compute_raw_checksum
from ..logger import parse_log_file_for_playback
from ..models import ContentsFilter, ProgramOptions, ProjectConfig
from ..sequence_parser import format_bytes, format_tokens, parse_raw_bytes


class ScriptStoppedException(Exception):
    pass


class DLObject:
    """Global `DL` object exposed to Docklight scripts."""

    def __init__(self, host: Any) -> None:
        self._host = host  # DocklightController / MainWindow bridge
        self._stop_requested = False
        self._paused_in_break = False

        # OnSend context
        self._onsend_data: bytearray = bytearray()
        self._onsend_name: str = ""
        self._onsend_index: int = -1

        # OnReceive context
        self._onrecv_data: bytes = b""
        self._onrecv_name: str = ""
        self._onrecv_index: int = -1
        self._onrecv_channel: int = 1
        self._onrecv_dt: datetime = datetime.now()

    def _check_stop(self) -> None:
        while self._paused_in_break and not self._stop_requested:
            time.sleep(0.02)
        if self._stop_requested:
            raise ScriptStoppedException()

    # --- Basic Methods (10.2.1) ---

    def AddComment(
        self,
        comment: Optional[str] = None,
        timeStampAfterComment: bool = False,
        lineBreakAndPadding: bool = True,
    ) -> None:
        self._check_stop()
        if comment is None:
            self._host.add_comment("", timeStampAfterComment, True)
        else:
            self._host.add_comment(str(comment), bool(timeStampAfterComment), bool(lineBreakAndPadding))

    def ClearCommWindows(self) -> None:
        self._check_stop()
        self._host.clear_comm_windows()

    def GetReceiveCounter(self, nameOrIndex: Any) -> int:
        self._check_stop()
        return self._host.get_receive_counter(nameOrIndex)

    def GetDocklightTimeStamp(
        self,
        myDateTime: Any = 0,
        milliseconds: int = -1,
        trimmed: bool = False,
    ) -> str:
        self._check_stop()
        dt = myDateTime if isinstance(myDateTime, datetime) else datetime.now()
        ms = (dt.microsecond // 1000) if milliseconds == -1 else milliseconds
        ts = self._host.format_timestamp(dt, ms)
        return ts if trimmed else (ts + " ")

    def OpenProject(self, filePathName: str) -> None:
        self._check_stop()
        self._host.open_project_from_script(str(filePathName))

    def Pause(self, milliseconds: float) -> None:
        ms = max(0.0, float(milliseconds))
        end_t = time.perf_counter() + (ms / 1000.0)
        while time.perf_counter() < end_t:
            self._check_stop()
            rem = end_t - time.perf_counter()
            time.sleep(min(0.02, max(0.0, rem)))

    def Quit(self) -> None:
        self._stop_requested = True
        self._host.quit_from_script()
        raise ScriptStoppedException()

    def ResetReceiveCounter(self, nameOrIndex: Optional[Any] = None) -> None:
        self._check_stop()
        self._host.reset_receive_counter(nameOrIndex)

    def SendSequence(
        self,
        nameOrIndex: Any,
        parameters: Optional[str] = None,
        representation: str = "A",
    ) -> None:
        self._check_stop()
        self._host.send_sequence_from_script(nameOrIndex, parameters, representation or "A")

    def StartCommunication(self) -> None:
        self._check_stop()
        self._host.start_communication()

    def StopCommunication(self) -> None:
        self._check_stop()
        self._host.stop_communication()

    def StartLogging(
        self,
        baseFilePath: str,
        appendData: bool = True,
        representations: str = "AHDB",
        fmt: int = 0,
        highspeed: bool = False,
        noHeaders: bool = False,
    ) -> None:
        self._check_stop()
        # Handle legacy V2.2 boolean format arg
        if isinstance(fmt, bool):
            fmt_int = 1 if fmt else 0
        else:
            fmt_int = int(fmt)
        self._host.start_logging(
            str(baseFilePath),
            bool(appendData),
            str(representations or "AHDB"),
            fmt_int,
            bool(highspeed),
            bool(noHeaders),
        )

    def StopLogging(self) -> None:
        self._check_stop()
        self._host.stop_logging()

    def WaitForSequence(
        self,
        nameOrIndex: Any,
        maxCounter: int = 1,
        timeout: float = -1,
    ) -> int:
        self._check_stop()
        if not self._host.is_communicating():
            self._host.start_communication()

        start_t = time.perf_counter()
        timeout_sec = None if timeout is None or float(timeout) < 0 else float(timeout) / 1000.0
        while True:
            self._check_stop()
            cnt = self._host.get_receive_counter(nameOrIndex)
            if maxCounter != -1 and cnt >= int(maxCounter):
                return cnt
            if timeout_sec is not None and (time.perf_counter() - start_t) >= timeout_sec:
                return cnt
            time.sleep(0.005)

    # --- Advanced Methods (10.2.2) ---

    def CalcChecksum(
        self,
        checksumSpec: str,
        dataStr: str,
        representation: str = "H",
        startPos: int = 1,
        endPos: Optional[int] = None,
        bigEndian: bool = True,
    ) -> str:
        self._check_stop()
        raw = parse_raw_bytes(str(dataStr), representation or "H")
        n = len(raw)
        s = (int(startPos) - 1) if int(startPos) > 0 else max(0, n + int(startPos))
        if endPos is None:
            e = n
        elif int(endPos) > 0:
            e = min(n, int(endPos))
        else:
            e = max(s, n + 1 + int(endPos))
        val, width = compute_raw_checksum(str(checksumSpec), raw[s:e])
        out_bytes = val.to_bytes(width, "big" if bigEndian else "little")
        return format_bytes(out_bytes, "H")

    def ConvertSequenceData(
        self,
        conversionType: str,
        source: str,
        representation: str = "H",
        bigEndian: bool = True,
    ) -> str:
        self._check_stop()
        ct = str(conversionType).strip()
        rep = (representation or "H").upper()
        endian = ">" if bigEndian else "<"

        if ct == "toSingle":
            b = parse_raw_bytes(source, rep)[:4]
            val = struct.unpack(f"{endian}f", b)[0]
            return f"{val:.7g}"
        if ct == "fromSingle":
            fval = float(str(source).replace(",", "."))
            return format_bytes(struct.pack(f"{endian}f", fval), rep)
        if ct == "toDouble":
            b = parse_raw_bytes(source, rep)[:8]
            val = struct.unpack(f"{endian}d", b)[0]
            return f"{val:.15g}"
        if ct == "fromDouble":
            fval = float(str(source).replace(",", "."))
            return format_bytes(struct.pack(f"{endian}d", fval), rep)
        if ct == "fromText":
            raw = str(source).encode("latin-1", errors="replace")
            res = format_bytes(raw, rep)
            return res.replace(" ", "") if not bigEndian else res
        if ct == "toText":
            raw = parse_raw_bytes(source, rep)
            return "".join(chr(x) for x in raw if 32 <= x <= 126)
        if ct == "toInteger16":
            b = parse_raw_bytes(source, rep)[:2]
            return str(struct.unpack(f"{endian}h", b)[0])
        if ct == "fromInteger16":
            return format_bytes(struct.pack(f"{endian}h", int(source)), rep)
        if ct == "toUnsigned16":
            b = parse_raw_bytes(source, rep)[:2]
            return str(struct.unpack(f"{endian}H", b)[0])
        if ct == "fromUnsigned16":
            return format_bytes(struct.pack(f"{endian}H", int(source)), rep)
        if ct == "toInteger32":
            b = parse_raw_bytes(source, rep)[:4]
            return str(struct.unpack(f"{endian}i", b)[0])
        if ct == "fromInteger32":
            return format_bytes(struct.pack(f"{endian}i", int(source)), rep)
        if ct == "toUnsigned32":
            b = parse_raw_bytes(source, rep)[:4]
            return str(struct.unpack(f"{endian}I", b)[0])
        if ct == "fromUnsigned32":
            return format_bytes(struct.pack(f"{endian}I", int(source)), rep)
        if ct == "toBool":
            b = parse_raw_bytes(source, rep)
            return "True" if (b and b[0] != 0) else "False"
        raise ValueError(f"Unknown conversionType: {conversionType}")

    def GetChannelSettings(self, channelNo: int = 1) -> str:
        self._check_stop()
        return self._host.get_channel_settings(int(channelNo))

    def GetChannelStatus(self, channelNo: int = 1) -> int:
        self._check_stop()
        return self._host.get_channel_status(int(channelNo))

    def GetCommWindowData(self, representation: str = "A") -> str:
        self._check_stop()
        return self._host.get_comm_window_data(representation or "A")

    def GetEnvironment(self, name: str) -> str:
        self._check_stop()
        n = str(name).strip()
        u = n.upper()
        if u == "DOCKLIGHT_VERSION":
            return "Docklight Scripting V2.4 (Unlimited)"
        if u == "DOCKLIGHT_SCRIPTDIR":
            return self._host.get_script_dir()
        if u == "DOCKLIGHT_DIALOGDIR":
            return self._host.get_dialog_dir()
        if u == "DOCKLIGHT_PORTLIST":
            return self._host.get_port_list()
        if u == "DOCKLIGHT_SENDSEQ":
            return self._host.get_sequence_names(is_send=True)
        if u == "DOCKLIGHT_RECEIVESEQ":
            return self._host.get_sequence_names(is_send=False)
        if u.startswith("DOCKLIGHT_SENDSEQDEF"):
            pat = n.split(":", 1)[1] if ":" in n else "*"
            return self._host.get_sequence_defs(is_send=True, pattern=pat)
        if u.startswith("DOCKLIGHT_RECEIVESEQDEF"):
            pat = n.split(":", 1)[1] if ":" in n else "*"
            return self._host.get_sequence_defs(is_send=False, pattern=pat)
        return os.environ.get(n, "")

    GetEnvironmentVariable = GetEnvironment  # V2.0 compat alias

    def GetHandshakeSignals(self) -> int:
        self._check_stop()
        return self._host.get_handshake_signals()

    def GetKeyState(self, virtKey: int) -> int:
        self._check_stop()
        try:
            return ctypes.windll.user32.GetKeyState(int(virtKey))
        except Exception:
            return 0

    def GetReceiveComments(self) -> str:
        self._check_stop()
        return self._host.pop_receive_comments()

    def InputBox2(self, prompt: str, title: str = "Docklight", default: str = "") -> str:
        self._check_stop()
        return self._host.show_input_box(str(prompt), str(title), str(default))

    def MsgBox2(self, prompt: str, buttons: int = 0, title: str = "Docklight") -> int:
        self._check_stop()
        return self._host.show_msg_box(str(prompt), int(buttons), str(title))

    def LoadProgramOptions(self, filePathName: str) -> None:
        self._check_stop()
        self._host.load_program_options(str(filePathName))

    def SaveProgramOptions(self, filePathName: str) -> None:
        self._check_stop()
        self._host.save_program_options(str(filePathName))

    def PlaybackLogFile(
        self,
        filePathName: str,
        dataDirection: str = "",
        timeInterval: Optional[int] = None,
    ) -> None:
        self._check_stop()
        if not self._host.is_communicating():
            self._host.start_communication()
        events = parse_log_file_for_playback(str(filePathName), str(dataDirection or ""))
        for idx, (delta, raw) in enumerate(events):
            self._check_stop()
            if idx > 0:
                wait_s = (float(timeInterval) / 1000.0) if timeInterval is not None else delta
                if wait_s > 0:
                    self.Pause(wait_s * 1000.0)
            self._host.send_raw_bytes(raw)

    def SetChannelSettings(
        self,
        newSettings: str,
        channelNo: int = 1,
        dontTest: bool = False,
    ) -> bool:
        self._check_stop()
        return self._host.set_channel_settings(str(newSettings), int(channelNo), bool(dontTest))

    def SetContentsFilter(self, newContentsFilter: int) -> None:
        self._check_stop()
        self._host.set_contents_filter(int(newContentsFilter))

    def SetHandshakeSignals(self, rts: bool, dtr: bool) -> None:
        self._check_stop()
        self._host.set_handshake_signals(bool(rts), bool(dtr))

    def SetUserOutput(
        self,
        text: str,
        rtfFormat: bool = False,
        append: bool = True,
        readFromFile: bool = False,
    ) -> None:
        self._check_stop()
        content = str(text)
        if readFromFile and content:
            try:
                content = Path(content).read_text(encoding="utf-8", errors="replace")
            except Exception:
                content = ""
        self._host.set_user_output(content, bool(rtfFormat), bool(append))

    def SetWindowLayout(self, layout: str = "SD") -> None:
        self._check_stop()
        self._host.set_window_layout(str(layout or ""))

    def ShellRun(
        self,
        operation: str,
        file: str = "",
        parameters: str = "",
        directory: str = "",
        showCmd: int = 10,
    ) -> int:
        self._check_stop()
        op = str(operation).strip()
        if op.lower().startswith("wait"):
            timeout_ms = None
            rest = op[4:].strip()
            if rest.isdigit():
                timeout_ms = int(rest) / 1000.0
            try:
                cmd = [file] + (parameters.split() if parameters else [])
                proc = subprocess.Popen(cmd, cwd=directory or None)
                proc.wait(timeout=timeout_ms)
                return 0
            except subprocess.TimeoutExpired:
                proc.kill()
                return -2
            except Exception:
                return -1
        try:
            res = ctypes.windll.shell32.ShellExecuteW(
                None,
                op,
                str(file),
                str(parameters) if parameters else None,
                str(directory) if directory else None,
                int(showCmd),
            )
            return int(res)
        except Exception:
            return 2

    def UploadFile(self, filePathName: str, representation: str = "A") -> None:
        self._check_stop()
        if not self._host.is_communicating():
            self._host.start_communication()
        p = Path(filePathName)
        rep = (representation or "A").upper()
        if rep == "R":
            raw = p.read_bytes()
        elif rep == "A":
            raw = p.read_text(encoding="utf-8", errors="replace").encode("latin-1", errors="replace")
        else:
            raw = parse_raw_bytes(p.read_text(encoding="utf-8", errors="replace"), rep)
        # Send in 512-byte chunks
        for i in range(0, len(raw), 512):
            self._check_stop()
            self._host.send_raw_bytes(raw[i:i + 512])

    # --- Properties (10.2.3) ---

    @property
    def NoOfSendSequences(self) -> int:
        return self._host.no_of_send_sequences()

    @property
    def NoOfReceiveSequences(self) -> int:
        return self._host.no_of_receive_sequences()

    # --- OnSend / OnReceive Event Helpers (10.3) ---

    def OnSend_GetSize(self) -> int:
        return len(self._onsend_data)

    def OnSend_GetName(self) -> str:
        return self._onsend_name

    def OnSend_GetIndex(self) -> int:
        return self._onsend_index

    def OnSend_GetData(self, representation: str = "A", start: int = 1, length: int = -1) -> str:
        raw = bytes(self._onsend_data)
        sub = _slice_1based(raw, int(start), int(length))
        return format_bytes(sub, representation or "A")

    def OnSend_SetData(self, newData: str, representation: str = "A") -> None:
        self._onsend_data = bytearray(parse_raw_bytes(str(newData), representation or "A"))

    def OnSend_Poke(self, charNo: int, value: int) -> None:
        idx = _idx_1based(len(self._onsend_data), int(charNo))
        if 0 <= idx < len(self._onsend_data):
            self._onsend_data[idx] = int(value) & 0xFF

    def OnSend_Peek(self, charNo: int, representation: Optional[str] = None) -> Any:
        idx = _idx_1based(len(self._onsend_data), int(charNo))
        val = self._onsend_data[idx] if 0 <= idx < len(self._onsend_data) else 0
        if representation is None:
            return val
        return format_bytes([val], representation)

    def OnReceive_GetSize(self) -> int:
        return len(self._onrecv_data)

    def OnReceive_GetName(self) -> str:
        return self._onrecv_name

    def OnReceive_GetIndex(self) -> int:
        return self._onrecv_index

    def OnReceive_GetData(self, representation: str = "A", start: int = 1, length: int = -1) -> str:
        sub = _slice_1based(self._onrecv_data, int(start), int(length))
        return format_bytes(sub, representation or "A")

    def OnReceive_GetChannel(self) -> int:
        return self._onrecv_channel

    def OnReceive_Peek(self, charNo: int, representation: Optional[str] = None) -> Any:
        idx = _idx_1based(len(self._onrecv_data), int(charNo))
        val = self._onrecv_data[idx] if 0 <= idx < len(self._onrecv_data) else 0
        if representation is None:
            return val
        return format_bytes([val], representation)

    def OnReceive_GetDateTime(self) -> datetime:
        return self._onrecv_dt

    def OnReceive_GetMilliseconds(self) -> int:
        return self._onrecv_dt.microsecond // 1000

    # --- Side Channels (10.5 - Unlimited) ---

    def OpenSideChannel(
        self,
        newSettings: str,
        channelNo: int = 3,
        rxChannelTag: Optional[str] = None,
    ) -> bool:
        self._check_stop()
        tag = f"Channel{channelNo}" if rxChannelTag is None else str(rxChannelTag)
        return self._host.open_side_channel(str(newSettings), int(channelNo), tag)

    def CloseSideChannel(self, channelNo: int = 3) -> None:
        self._check_stop()
        self._host.close_side_channel(int(channelNo))

    def DirectSend(self, channelNo: int, customSequence: str, representation: str = "A") -> bool:
        self._check_stop()
        raw = parse_raw_bytes(str(customSequence), representation or "A")
        return self._host.direct_send(int(channelNo), raw)


def _idx_1based(total: int, pos: int) -> int:
    return (pos - 1) if pos > 0 else (total + pos)


def _slice_1based(data: bytes, start: int, length: int) -> bytes:
    n = len(data)
    s = _idx_1based(n, start)
    s = max(0, min(n, s))
    if length > 0:
        e = min(n, s + length)
    else:
        e = max(s, min(n, n + 1 + length))
    return data[s:e]
