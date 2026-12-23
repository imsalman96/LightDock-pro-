"""USB / Bluetooth HID channel via hidapi (supports VID:PID, UsagePage:UsageID, devicePath, :P, :I)."""

from __future__ import annotations

import threading
from typing import Optional

from .base import BaseChannel, ChannelStatus


class HidChannel(BaseChannel):
    def __init__(self, channel_no: int, setting_str: str, **kwargs) -> None:
        super().__init__(channel_no, setting_str, **kwargs)
        self._dev = None
        self._lock = threading.Lock()
        self._mode_p = False
        self._mode_i = False
        self._output_id = 0
        self._payload_size = 0
        self._vid: Optional[int] = None
        self._pid: Optional[int] = None
        self._usage_page: Optional[int] = None
        self._usage_id: Optional[int] = None
        self._device_path: Optional[bytes] = None
        self._parse_setting(setting_str)

    def _parse_setting(self, s: str) -> None:
        raw = s[7:] if s.upper().startswith("USBHID:") else s
        # Check optional ,outputID,outputPayloadSize
        if "," in raw:
            main_part, *extra = raw.split(",")
            if len(extra) >= 1 and extra[0].strip():
                self._output_id = int(extra[0].strip(), 10)
            if len(extra) >= 2 and extra[1].strip():
                self._payload_size = int(extra[1].strip(), 10)
        else:
            main_part = raw

        if main_part.startswith("\\\\?\\"):
            if main_part.upper().endswith(":P"):
                self._mode_p = True
                main_part = main_part[:-2]
            elif main_part.upper().endswith(":I"):
                self._mode_i = True
                main_part = main_part[:-2]
            self._device_path = main_part.encode("utf-8")
            return

        parts = main_part.split(":")
        if parts and parts[-1].upper() in ("P", "I"):
            flag = parts.pop().upper()
            self._mode_p = flag == "P"
            self._mode_i = flag == "I"
        if len(parts) >= 2:
            self._vid = int(parts[0], 16)
            self._pid = int(parts[1], 16)
        if len(parts) >= 4:
            self._usage_page = int(parts[2], 16)
            self._usage_id = int(parts[3], 16)

    def open(self) -> bool:
        self._stop_event.clear()
        try:
            import hid  # type: ignore

            dev = hid.device()
            if self._device_path:
                dev.open_path(self._device_path)
            elif self._usage_page is not None and self._usage_id is not None:
                matched_path = None
                for d in hid.enumerate(self._vid or 0, self._pid or 0):
                    if d.get("usage_page") == self._usage_page and d.get("usage") == self._usage_id:
                        matched_path = d["path"]
                        break
                if not matched_path:
                    raise RuntimeError("No matching HID device path for UsagePage/UsageID")
                dev.open_path(matched_path)
            elif self._vid is not None and self._pid is not None:
                dev.open(self._vid, self._pid)
            else:
                raise ValueError(f"Invalid USBHID specification: {self.setting_str}")

            dev.set_nonblocking(1)
            self._dev = dev
            self._set_status(ChannelStatus.OPEN)
            self._thread = threading.Thread(target=self._read_loop, daemon=True)
            self._thread.start()
            return True
        except Exception as exc:
            self._set_status(ChannelStatus.ERROR)
            self._emit_error(f"USB HID error ({self.setting_str}): {exc}")
            return False

    def _read_loop(self) -> None:
        while not self._stop_event.is_set() and self._dev:
            try:
                data = self._dev.read(256, timeout_ms=20)
                if data:
                    raw = bytes(data)
                    if self._mode_p and len(raw) > 1:
                        raw = raw[1:].rstrip(b"\x00")
                    if raw:
                        self._emit_data(raw)
            except Exception:
                if not self._stop_event.is_set():
                    self._set_status(ChannelStatus.ERROR)
                break

    def write(self, data: bytes) -> bool:
        if not self._dev:
            return False
        with self._lock:
            try:
                if self._mode_i and len(data) >= 2:
                    selector = data[0]
                    if selector == 254:
                        self._dev.send_feature_report(list(data[1:]))
                        return True
                    if selector == 253:
                        rep_id = data[1]
                        res = self._dev.get_feature_report(rep_id, self._payload_size or 64)
                        if res:
                            self._emit_data(bytes(res))
                        return True
                    if selector == 252:
                        self._dev.write(list(data[1:]))
                        return True

                payload = bytearray([self._output_id]) + bytearray(data)
                if self._payload_size > 0 and len(payload) < self._payload_size + 1:
                    payload.extend(b"\x00" * (self._payload_size + 1 - len(payload)))
                self._dev.write(list(payload))
                return True
            except Exception as exc:
                self._emit_error(f"HID write error: {exc}")
                return False

    def close(self) -> None:
        self._stop_event.set()
        if self._dev:
            try:
                self._dev.close()
            except Exception:
                pass
            self._dev = None
        super().close()
