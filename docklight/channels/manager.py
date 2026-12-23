"""ChannelManager: creates, opens, routes, and closes primary channels (1, 2) and unlimited side channels (3..N)."""

from __future__ import annotations

import re
from typing import Callable, Dict, Optional

from ..models import CommMode, ExpertOptions, ProjectConfig, SerialSettings
from .base import BaseChannel, ChannelStatus
from .hid_channel import HidChannel
from .network_channel import TcpClientChannel, TcpServerChannel, UdpChannel
from .pipe_channel import NamedPipeChannel
from .serial_channel import SerialChannel, list_available_ports


def create_channel(
    channel_no: int,
    setting_str: str,
    serial_settings: SerialSettings,
    expert: ExpertOptions,
    on_data: Callable[[int, bytes], None],
    on_error: Callable[[int, str], None],
    on_status: Callable[[int, ChannelStatus], None],
) -> BaseChannel:
    s = setting_str.strip()
    upper = s.upper()

    if upper.startswith("USBHID:"):
        return HidChannel(channel_no, s, on_data=on_data, on_error=on_error, on_status=on_status)

    if upper.startswith("PIPE:"):
        return NamedPipeChannel(channel_no, s, s[5:], mode="rw", on_data=on_data, on_error=on_error, on_status=on_status)
    if upper.startswith("PIPEREAD:"):
        return NamedPipeChannel(channel_no, s, s[9:], mode="r", on_data=on_data, on_error=on_error, on_status=on_status)
    if upper.startswith("PIPEWRITE:"):
        return NamedPipeChannel(channel_no, s, s[10:], mode="w", on_data=on_data, on_error=on_error, on_status=on_status)

    if upper.startswith("SERVER:"):
        port = int(s.split(":", 1)[1])
        return TcpServerChannel(
            channel_no,
            port,
            unlimited_clients=expert.unlimited_tcp_clients,
            is_proxy=False,
            on_data=on_data,
            on_error=on_error,
            on_status=on_status,
        )

    if upper.startswith("PROXY:"):
        port = int(s.split(":", 1)[1])
        return TcpServerChannel(
            channel_no,
            port,
            unlimited_clients=expert.unlimited_tcp_clients,
            is_proxy=True,
            on_data=on_data,
            on_error=on_error,
            on_status=on_status,
        )

    if upper.startswith("UDP:"):
        parts = s.split(":")
        if len(parts) == 2:
            # UDP:LocalPort
            return UdpChannel(channel_no, s, None, None, int(parts[1]), on_data=on_data, on_error=on_error, on_status=on_status)
        if len(parts) == 3:
            # UDP:RemoteHost:Port
            p = int(parts[2])
            return UdpChannel(channel_no, s, parts[1], p, p, on_data=on_data, on_error=on_error, on_status=on_status)
        if len(parts) == 4:
            # UDP:RemoteHost:RemotePort:LocalPort
            return UdpChannel(channel_no, s, parts[1], int(parts[2]), int(parts[3]), on_data=on_data, on_error=on_error, on_status=on_status)
        raise ValueError(f"Invalid UDP channel setting: {s}")

    if ":" in s and not upper.startswith("COM"):
        host, port_str = s.rsplit(":", 1)
        return TcpClientChannel(channel_no, host, int(port_str), on_data=on_data, on_error=on_error, on_status=on_status)

    # Default: Serial COM port (or TAP/VTP alias)
    return SerialChannel(
        channel_no,
        s,
        serial_settings,
        disable_io_errors=expert.disable_io_error_detection,
        on_data=on_data,
        on_error=on_error,
        on_status=on_status,
    )


class ChannelManager:
    """Manages primary communication channels (1 & 2) and unlimited side channels (3..N)."""

    def __init__(
        self,
        on_data: Callable[[int, bytes], None],
        on_error: Callable[[int, str], None],
        on_status: Callable[[int, ChannelStatus], None],
    ) -> None:
        self._on_data_cb = on_data
        self._on_error_cb = on_error
        self._on_status_cb = on_status
        self.channels: Dict[int, BaseChannel] = {}
        self.is_running: bool = False
        self._project: Optional[ProjectConfig] = None
        self._expert: ExpertOptions = ExpertOptions()

    def start(self, project: ProjectConfig, expert: ExpertOptions) -> bool:
        self.stop()
        self._project = project
        self._expert = expert

        ch1 = create_channel(
            1,
            project.channel1,
            project.serial1,
            expert,
            self._handle_channel_data,
            self._on_error_cb,
            self._on_status_cb,
        )
        self.channels[1] = ch1
        ok1 = ch1.open()

        ok2 = True
        if project.comm_mode == CommMode.MONITORING:
            ch2 = create_channel(
                2,
                project.channel2,
                project.serial2,
                expert,
                self._handle_channel_data,
                self._on_error_cb,
                self._on_status_cb,
            )
            self.channels[2] = ch2
            ok2 = ch2.open()

        self.is_running = ok1 and ok2
        return self.is_running

    def stop(self) -> None:
        self.is_running = False
        for ch_no in sorted(list(self.channels.keys()), reverse=True):
            try:
                self.channels[ch_no].close()
            except Exception:
                pass
        self.channels.clear()

    def _handle_channel_data(self, channel_no: int, data: bytes) -> None:
        # Data forwarding in Monitoring Mode (unless disabled in ExpertOptions)
        if (
            self._project
            and self._project.comm_mode == CommMode.MONITORING
            and not self._expert.no_data_forwarding
            and channel_no in (1, 2)
        ):
            other = 2 if channel_no == 1 else 1
            if other in self.channels:
                self.channels[other].write(data)
        self._on_data_cb(channel_no, data)

    def send_on_channel(self, channel_no: int, data: bytes) -> bool:
        ch = self.channels.get(channel_no)
        if not ch:
            return False
        return ch.write(data)

    def send_break(self, channel_no: int = 1, duration_sec: float = 0.01) -> None:
        ch = self.channels.get(channel_no)
        if ch:
            ch.send_break(duration_sec)

    def set_handshake(self, rts: bool, dtr: bool, channel_no: int = 1) -> None:
        ch = self.channels.get(channel_no)
        if ch:
            ch.set_handshake(rts, dtr)

    def get_handshake(self, channel_no: int = 1) -> int:
        ch = self.channels.get(channel_no)
        return ch.get_handshake() if ch else 0

    def set_temporary_parity(self, parity: str, channel_no: int = 1) -> None:
        ch = self.channels.get(channel_no)
        if ch:
            ch.set_temporary_parity(parity)

    def get_status(self, channel_no: int = 1) -> int:
        ch = self.channels.get(channel_no)
        return int(ch.status) if ch else int(ChannelStatus.CLOSED)

    def open_side_channel(self, channel_no: int, setting_str: str) -> bool:
        if channel_no < 3:
            raise ValueError("Side channel number must be >= 3")
        if channel_no in self.channels:
            self.channels[channel_no].close()
        ch = create_channel(
            channel_no,
            setting_str,
            SerialSettings(),
            self._expert,
            self._on_data_cb,
            self._on_error_cb,
            self._on_status_cb,
        )
        self.channels[channel_no] = ch
        return ch.open()

    def close_side_channel(self, channel_no: int = 3) -> None:
        ch = self.channels.pop(channel_no, None)
        if ch:
            ch.close()

    @staticmethod
    def parse_and_apply_settings(
        new_settings: str,
        project: ProjectConfig,
        channel_no: int = 1,
    ) -> str:
        """Parse DL.SetChannelSettings string (including '>' next COM port) and update project."""
        s = new_settings.strip()
        if s == ">":
            ports = list_available_ports()
            if not ports:
                return project.channel1 if channel_no == 1 else project.channel2
            cur = project.channel1 if channel_no == 1 else project.channel2
            if cur in ports:
                idx = (ports.index(cur) + 1) % len(ports)
                chosen = ports[idx]
            else:
                chosen = ports[0]
            if channel_no == 1:
                project.channel1 = chosen
            else:
                project.channel2 = chosen
            return chosen

        ser = project.serial1 if channel_no == 1 else project.serial2
        # Check "COMx:9600,NONE,8,1" or "9600,NONE,8,1[,FLOW,ERR]"
        m_full = re.match(r"^(COM\d+):(.+)$", s, re.IGNORECASE)
        if m_full:
            port = m_full.group(1).upper()
            if channel_no == 1:
                project.channel1 = port
            else:
                project.channel2 = port
            _apply_serial_csv(m_full.group(2), ser)
            return port

        if "," in s and s.split(",", 1)[0].strip().isdigit():
            _apply_serial_csv(s, ser)
            return project.channel1 if channel_no == 1 else project.channel2

        if channel_no == 1:
            project.channel1 = s
        else:
            project.channel2 = s
        return s


def _apply_serial_csv(csv_str: str, ser: SerialSettings) -> None:
    parts = [p.strip() for p in csv_str.split(",")]
    if len(parts) >= 1 and parts[0]:
        ser.baud_rate = int(parts[0])
    if len(parts) >= 2 and parts[1]:
        ser.parity = parts[1].upper()
    if len(parts) >= 3 and parts[2]:
        ser.data_bits = int(parts[2])
    if len(parts) >= 4 and parts[3]:
        ser.stop_bits = parts[3]
    if len(parts) >= 5 and parts[4]:
        from ..models import FlowControl
        fc = parts[4].upper()
        if fc in ("OFF", "MANUAL", "RTSCTS", "XONXOFF", "RTSSEND"):
            ser.flow_control = FlowControl(fc)
    if len(parts) >= 6 and parts[5]:
        ser.parity_error_char = int(parts[5])
