"""Serial COM port channel (RS232 / RS422 / RS485) via pyserial."""

from __future__ import annotations

import threading
import time
from typing import List, Optional

import serial
import serial.tools.list_ports

from ..models import FlowControl, SerialSettings
from .base import BaseChannel, ChannelStatus

_PARITY_MAP = {
    "NONE": serial.PARITY_NONE,
    "ODD": serial.PARITY_ODD,
    "EVEN": serial.PARITY_EVEN,
    "MARK": serial.PARITY_MARK,
    "SPACE": serial.PARITY_SPACE,
}

_STOPBITS_MAP = {
    "1": serial.STOPBITS_ONE,
    "1.5": serial.STOPBITS_ONE_POINT_FIVE,
    "2": serial.STOPBITS_TWO,
}


def list_available_ports() -> List[str]:
    ports = [p.device for p in serial.tools.list_ports.comports()]
    return sorted(ports, key=lambda s: (len(s), s))


class SerialChannel(BaseChannel):
    def __init__(
        self,
        channel_no: int,
        port_name: str,
        settings: SerialSettings,
        disable_io_errors: bool = False,
        **kwargs,
    ) -> None:
        super().__init__(channel_no, port_name, **kwargs)
        self.port_name = port_name
        self.settings = settings
        self.disable_io_errors = disable_io_errors
        self._ser: Optional[serial.Serial] = None
        self._write_lock = threading.Lock()
        self._manual_rts = True
        self._manual_dtr = True

    def open(self) -> bool:
        self._stop_event.clear()
        try:
            baud = self.settings.baud_rate if self.settings.baud_rate > 0 else 9600
            self._ser = serial.Serial(
                port=self.port_name,
                baudrate=baud,
                bytesize=self.settings.data_bits,
                parity=_PARITY_MAP.get(self.settings.parity.upper(), serial.PARITY_NONE),
                stopbits=_STOPBITS_MAP.get(str(self.settings.stop_bits), serial.STOPBITS_ONE),
                timeout=0.02,
                rtscts=(self.settings.flow_control == FlowControl.RTS_CTS),
                xonxoff=(self.settings.flow_control == FlowControl.XON_XOFF),
            )
            if self.settings.flow_control == FlowControl.MANUAL:
                self._ser.rts = self._manual_rts
                self._ser.dtr = self._manual_dtr
            elif self.settings.flow_control == FlowControl.RS485_TRANSCEIVER:
                self._ser.rts = False
            elif self.settings.flow_control == FlowControl.OFF:
                self._ser.rts = True
                self._ser.dtr = True

            self._set_status(ChannelStatus.OPEN)
            self._thread = threading.Thread(target=self._read_loop, daemon=True)
            self._thread.start()
            return True
        except Exception as exc:
            self._set_status(ChannelStatus.ERROR)
            self._emit_error(f"Cannot open {self.port_name}: {exc}")
            return False

    def _read_loop(self) -> None:
        while not self._stop_event.is_set() and self._ser and self._ser.is_open:
            try:
                waiting = self._ser.in_waiting
                data = self._ser.read(waiting if waiting > 0 else 1)
                if data:
                    self._emit_data(data)
            except Exception as exc:
                if not self._stop_event.is_set() and not self.disable_io_errors:
                    self._emit_error(f"General I/O error on {self.port_name}: {exc}")
                    self._set_status(ChannelStatus.ERROR)
                break

    def write(self, data: bytes) -> bool:
        if not self._ser or not self._ser.is_open:
            return False
        with self._write_lock:
            try:
                if self.settings.flow_control == FlowControl.RS485_TRANSCEIVER:
                    self._ser.rts = True
                    self._ser.write(data)
                    self._ser.flush()
                    # Wait for last byte to shift out
                    baud = max(300, self.settings.baud_rate or 9600)
                    time.sleep(max(0.001, (len(data) * 11.0) / baud))
                    self._ser.rts = False
                else:
                    self._ser.write(data)
                return True
            except Exception as exc:
                if not self.disable_io_errors:
                    self._emit_error(f"Write error on {self.port_name}: {exc}")
                return False

    def send_break(self, duration_sec: float = 0.01) -> None:
        if self._ser and self._ser.is_open:
            try:
                self._ser.send_break(duration=max(0.002, duration_sec))
            except Exception:
                pass

    def set_handshake(self, rts: bool, dtr: bool) -> None:
        self._manual_rts = bool(rts)
        self._manual_dtr = bool(dtr)
        if self._ser and self._ser.is_open:
            try:
                self._ser.rts = self._manual_rts
                self._ser.dtr = self._manual_dtr
            except Exception:
                pass

    def get_handshake(self) -> int:
        if not self._ser or not self._ser.is_open:
            return 0
        val = 0
        try:
            if self._ser.cts:
                val |= 1
            if self._ser.dsr:
                val |= 2
            if self._ser.cd:
                val |= 4
            if self._ser.ri:
                val |= 8
        except Exception:
            pass
        return val

    def set_temporary_parity(self, parity: str) -> None:
        if self._ser and self._ser.is_open:
            try:
                self._ser.parity = _PARITY_MAP.get(parity.upper(), serial.PARITY_NONE)
            except Exception:
                pass

    def update_live_settings(self, settings: SerialSettings) -> None:
        self.settings = settings
        if self._ser and self._ser.is_open:
            if settings.baud_rate > 0:
                self._ser.baudrate = settings.baud_rate
            self._ser.bytesize = settings.data_bits
            self._ser.parity = _PARITY_MAP.get(settings.parity.upper(), serial.PARITY_NONE)
            self._ser.stopbits = _STOPBITS_MAP.get(str(settings.stop_bits), serial.STOPBITS_ONE)

    def close(self) -> None:
        self._stop_event.set()
        if self._ser:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
        super().close()
