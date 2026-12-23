from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class CommMode(str, Enum):
    SEND_RECEIVE = "Send/Receive"
    MONITORING = "Monitoring"


class FlowControl(str, Enum):
    OFF = "OFF"
    MANUAL = "MANUAL"
    RTS_CTS = "RTSCTS"
    XON_XOFF = "XONXOFF"
    RS485_TRANSCEIVER = "RTSSEND"


class ChecksumValidationMode(str, Enum):
    OK = "OK"
    WRONG = "WRONG"
    BOTH = "BOTH"


class ContentsFilter(int, Enum):
    SHOW_ALL = 0
    CHANNEL_1_ONLY = 1
    CHANNEL_2_ONLY = 2
    COMMENTS_ONLY = 3


class TokenKind(str, Enum):
    BYTE = "BYTE"              # Normal 8-bit byte (0..255)
    WILDCARD_ONE = "WC_ONE"    # '?' (F7) - matches/prompts exactly 1 byte
    WILDCARD_OPT = "WC_OPT"    # '#' (F8) - matches/prompts 0 or 1 byte
    FUNC_DELAY = "FN_DELAY"    # '&' (F9) - next token is delay * 10ms (0.01s..2.55s)
    FUNC_BREAK = "FN_BREAK"    # '%' (F10) - RS232 Break state
    FUNC_SIGNAL = "FN_SIGNAL"  # '!' (F11) - RTS/DTR/Parity (Send) or CTS/DSR/DCD/RI (Receive)
    FUNC_BITWISE = "FN_BITWISE"  # '^' (F12) - next 2 bytes are mask, value


@dataclass
class SequenceToken:
    kind: TokenKind
    value: int = 0  # 0..255 for BYTE; 0 otherwise

    def to_dict(self) -> dict:
        return {"kind": self.kind.value, "value": self.value}

    @classmethod
    def from_dict(cls, data: dict) -> SequenceToken:
        return cls(kind=TokenKind(data["kind"]), value=int(data.get("value", 0)))


@dataclass
class SendSequence:
    name: str
    tokens: List[SequenceToken] = field(default_factory=list)
    repeat_enabled: bool = False
    repeat_interval_sec: float = 1.0
    checksum_spec: str = ""
    documentation: str = ""

    def has_wildcards(self) -> bool:
        return any(t.kind in (TokenKind.WILDCARD_ONE, TokenKind.WILDCARD_OPT) for t in self.tokens)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "tokens": [t.to_dict() for t in self.tokens],
            "repeat_enabled": self.repeat_enabled,
            "repeat_interval_sec": self.repeat_interval_sec,
            "checksum_spec": self.checksum_spec,
            "documentation": self.documentation,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SendSequence:
        return cls(
            name=data.get("name", ""),
            tokens=[SequenceToken.from_dict(t) for t in data.get("tokens", [])],
            repeat_enabled=bool(data.get("repeat_enabled", False)),
            repeat_interval_sec=float(data.get("repeat_interval_sec", 1.0)),
            checksum_spec=data.get("checksum_spec", ""),
            documentation=data.get("documentation", ""),
        )


@dataclass
class ReceiveSequence:
    name: str
    tokens: List[SequenceToken] = field(default_factory=list)
    active: bool = True
    action_answer_index: Optional[int] = None   # Index or None
    action_answer_name: Optional[str] = None    # Name fallback for portability
    action_comment: str = ""
    action_trigger: bool = False
    action_stop: bool = False
    checksum_spec: str = ""
    checksum_mode: ChecksumValidationMode = ChecksumValidationMode.OK
    documentation: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "tokens": [t.to_dict() for t in self.tokens],
            "active": self.active,
            "action_answer_index": self.action_answer_index,
            "action_answer_name": self.action_answer_name,
            "action_comment": self.action_comment,
            "action_trigger": self.action_trigger,
            "action_stop": self.action_stop,
            "checksum_spec": self.checksum_spec,
            "checksum_mode": self.checksum_mode.value,
            "documentation": self.documentation,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ReceiveSequence:
        return cls(
            name=data.get("name", ""),
            tokens=[SequenceToken.from_dict(t) for t in data.get("tokens", [])],
            active=bool(data.get("active", True)),
            action_answer_index=data.get("action_answer_index"),
            action_answer_name=data.get("action_answer_name"),
            action_comment=data.get("action_comment", ""),
            action_trigger=bool(data.get("action_trigger", False)),
            action_stop=bool(data.get("action_stop", False)),
            checksum_spec=data.get("checksum_spec", ""),
            checksum_mode=ChecksumValidationMode(data.get("checksum_mode", "OK")),
            documentation=data.get("documentation", ""),
        )


@dataclass
class SerialSettings:
    baud_rate: int = 9600          # 0 means "None" (skip setting)
    data_bits: int = 8             # 5, 6, 7, 8
    stop_bits: str = "1"           # "1", "1.5", "2"
    parity: str = "NONE"           # NONE, ODD, EVEN, MARK, SPACE
    parity_error_char: int = 63    # -1 means "(ignore)", else 0..255
    flow_control: FlowControl = FlowControl.OFF

    def to_dict(self) -> dict:
        return {
            "baud_rate": self.baud_rate,
            "data_bits": self.data_bits,
            "stop_bits": self.stop_bits,
            "parity": self.parity,
            "parity_error_char": self.parity_error_char,
            "flow_control": self.flow_control.value,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SerialSettings:
        return cls(
            baud_rate=int(data.get("baud_rate", 9600)),
            data_bits=int(data.get("data_bits", 8)),
            stop_bits=str(data.get("stop_bits", "1")),
            parity=str(data.get("parity", "NONE")).upper(),
            parity_error_char=int(data.get("parity_error_char", 63)),
            flow_control=FlowControl(data.get("flow_control", "OFF")),
        )


@dataclass
class ProjectConfig:
    comm_mode: CommMode = CommMode.SEND_RECEIVE
    channel1: str = "COM1"
    channel2: str = "COM2"
    serial1: SerialSettings = field(default_factory=SerialSettings)
    serial2: SerialSettings = field(default_factory=SerialSettings)
    contents_filter: ContentsFilter = ContentsFilter.SHOW_ALL
    channel1_alias: str = ""  # Default: RX (Send/Receive) or Ch1
    channel2_alias: str = ""  # Default: TX (Send/Receive) or Ch2
    send_sequences: List[SendSequence] = field(default_factory=list)
    receive_sequences: List[ReceiveSequence] = field(default_factory=list)
    documentation: str = ""

    def to_dict(self) -> dict:
        return {
            "format": "DocklightUnlimitedProject",
            "version": "2.4",
            "comm_mode": self.comm_mode.value,
            "channel1": self.channel1,
            "channel2": self.channel2,
            "serial1": self.serial1.to_dict(),
            "serial2": self.serial2.to_dict(),
            "contents_filter": self.contents_filter.value,
            "channel1_alias": self.channel1_alias,
            "channel2_alias": self.channel2_alias,
            "send_sequences": [s.to_dict() for s in self.send_sequences],
            "receive_sequences": [r.to_dict() for r in self.receive_sequences],
            "documentation": self.documentation,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ProjectConfig:
        return cls(
            comm_mode=CommMode(data.get("comm_mode", "Send/Receive")),
            channel1=data.get("channel1", "COM1"),
            channel2=data.get("channel2", "COM2"),
            serial1=SerialSettings.from_dict(data.get("serial1", {})),
            serial2=SerialSettings.from_dict(data.get("serial2", {})),
            contents_filter=ContentsFilter(int(data.get("contents_filter", 0))),
            channel1_alias=data.get("channel1_alias", ""),
            channel2_alias=data.get("channel2_alias", ""),
            send_sequences=[SendSequence.from_dict(s) for s in data.get("send_sequences", [])],
            receive_sequences=[ReceiveSequence.from_dict(r) for r in data.get("receive_sequences", [])],
            documentation=data.get("documentation", ""),
        )


@dataclass
class HtmlTemplateOptions:
    header_template: str = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<title>Docklight Log</title>"
        "<style>body{background:%BACKCOLOR%;font-family:'Courier New',Courier,monospace;font-size:10pt;white-space:pre-wrap;}</style>"
        "</head><body><div>%HEADERMSG%</div>\n"
    )
    footer_template: str = "\n<div>%FOOTERMSG%</div></body></html>"
    element_template: str = "<span style='color:%TEXTCOLOR%'>%DATA%</span>"

    def to_dict(self) -> dict:
        return {
            "header_template": self.header_template,
            "footer_template": self.footer_template,
            "element_template": self.element_template,
        }

    @classmethod
    def from_dict(cls, data: dict) -> HtmlTemplateOptions:
        return cls(
            header_template=data.get("header_template", cls.header_template),
            footer_template=data.get("footer_template", cls.footer_template),
            element_template=data.get("element_template", cls.element_template),
        )


@dataclass
class ProgramOptions:
    # Display
    plain_text_mode: bool = False
    font_family: str = "Consolas"
    font_size: int = 10
    back_color: str = "#FFFFFF"
    ch1_color: str = "#C00000"   # RX (red)
    ch2_color: str = "#0000C0"   # TX (blue)
    comment_color: str = "#008000"  # Green
    ch1_italic: bool = False
    ch2_italic: bool = False
    ch1_bold: bool = False
    ch2_bold: bool = False
    control_char_mode: str = "names"  # "names" (<CR>), "suppress", "raw"
    # Display modes enabled
    show_ascii: bool = True
    show_hex: bool = True
    show_decimal: bool = True
    show_binary: bool = False
    active_tab: str = "A"  # "A", "H", "D", "B"
    # Date/Time stamps
    timestamp_on_direction_change: bool = True
    timestamp_clock_enabled: bool = False
    timestamp_clock_interval_sec: float = 5.0
    timestamp_pause_enabled: bool = False
    timestamp_pause_ms: int = 500
    timestamp_ms_precision: int = 3  # 3 = 1/1000s, 2 = 1/100s
    timestamp_include_date: bool = True
    # Control character shortcuts: code -> (shortcut_str, editor_char)
    control_shortcuts: dict[int, tuple[str, str]] = field(default_factory=lambda: {
        13: ("Ctrl+Return", "r"),
        10: ("Ctrl+Shift+Return", "n"),
    })
    # HTML log customization
    html_template: HtmlTemplateOptions = field(default_factory=HtmlTemplateOptions)

    def to_dict(self) -> dict:
        return {
            "plain_text_mode": self.plain_text_mode,
            "font_family": self.font_family,
            "font_size": self.font_size,
            "back_color": self.back_color,
            "ch1_color": self.ch1_color,
            "ch2_color": self.ch2_color,
            "comment_color": self.comment_color,
            "ch1_italic": self.ch1_italic,
            "ch2_italic": self.ch2_italic,
            "ch1_bold": self.ch1_bold,
            "ch2_bold": self.ch2_bold,
            "control_char_mode": self.control_char_mode,
            "show_ascii": self.show_ascii,
            "show_hex": self.show_hex,
            "show_decimal": self.show_decimal,
            "show_binary": self.show_binary,
            "active_tab": self.active_tab,
            "timestamp_on_direction_change": self.timestamp_on_direction_change,
            "timestamp_clock_enabled": self.timestamp_clock_enabled,
            "timestamp_clock_interval_sec": self.timestamp_clock_interval_sec,
            "timestamp_pause_enabled": self.timestamp_pause_enabled,
            "timestamp_pause_ms": self.timestamp_pause_ms,
            "timestamp_ms_precision": self.timestamp_ms_precision,
            "timestamp_include_date": self.timestamp_include_date,
            "control_shortcuts": {str(k): list(v) for k, v in self.control_shortcuts.items()},
            "html_template": self.html_template.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> ProgramOptions:
        opts = cls()
        for k in (
            "plain_text_mode", "font_family", "font_size", "back_color",
            "ch1_color", "ch2_color", "comment_color", "ch1_italic", "ch2_italic",
            "ch1_bold", "ch2_bold", "control_char_mode", "show_ascii", "show_hex",
            "show_decimal", "show_binary", "active_tab",
            "timestamp_on_direction_change", "timestamp_clock_enabled",
            "timestamp_clock_interval_sec", "timestamp_pause_enabled",
            "timestamp_pause_ms", "timestamp_ms_precision", "timestamp_include_date",
        ):
            if k in data:
                setattr(opts, k, data[k])
        if "control_shortcuts" in data:
            opts.control_shortcuts = {
                int(k): (v[0], v[1]) for k, v in data["control_shortcuts"].items()
            }
        if "html_template" in data:
            opts.html_template = HtmlTemplateOptions.from_dict(data["html_template"])
        return opts


@dataclass
class ExpertOptions:
    high_priority_process: bool = False
    no_data_forwarding: bool = False
    disable_io_error_detection: bool = False
    unlimited_tcp_clients: bool = True  # Unlocked feature: allow multiple TCP clients on SERVER port

    def to_dict(self) -> dict:
        return {
            "high_priority_process": self.high_priority_process,
            "no_data_forwarding": self.no_data_forwarding,
            "disable_io_error_detection": self.disable_io_error_detection,
            "unlimited_tcp_clients": self.unlimited_tcp_clients,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ExpertOptions:
        return cls(
            high_priority_process=bool(data.get("high_priority_process", False)),
            no_data_forwarding=bool(data.get("no_data_forwarding", False)),
            disable_io_error_detection=bool(data.get("disable_io_error_detection", False)),
            unlimited_tcp_clients=bool(data.get("unlimited_tcp_clients", True)),
        )
