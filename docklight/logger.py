"""Unlimited Communication Logging (.txt, .htm, .rtf) across A/H/D/B + PlaybackLogFile."""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, IO, List, Optional, Tuple

from .models import ProgramOptions
from .sequence_parser import format_bytes, parse_sequence

REP_SUFFIX = {
    "A": "_asc",
    "H": "_hex",
    "D": "_dec",
    "B": "_bin",
}

FORMAT_EXT = {
    0: ".txt",
    1: ".htm",
    2: ".rtf",
}


def _hex_to_rtf_rgb(hex_color: str) -> Tuple[int, int, int]:
    c = hex_color.lstrip("#")
    if len(c) != 6:
        return 0, 0, 0
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _escape_rtf(text: str) -> str:
    out = []
    for ch in text:
        if ch in ("\\", "{", "}"):
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\par\n")
        elif ch == "\r":
            continue
        elif ord(ch) > 127:
            out.append(f"\\u{ord(ch)}?")
        else:
            out.append(ch)
    return "".join(out)


class CommunicationLogger:
    """Simultaneous multi-representation, unlimited-size logger."""

    def __init__(self) -> None:
        self._files: Dict[str, IO[str]] = {}
        self._format: int = 0
        self._options: ProgramOptions = ProgramOptions()
        self._no_headers: bool = False
        self._high_speed: bool = False
        self.is_logging: bool = False

    @property
    def high_speed(self) -> bool:
        return self._high_speed

    def start(
        self,
        base_file_path: str,
        append_data: bool = True,
        representations: str = "AHDB",
        fmt: int = 0,
        high_speed: bool = False,
        no_headers: bool = False,
        options: Optional[ProgramOptions] = None,
    ) -> List[str]:
        self.stop()
        self._format = int(fmt)
        self._options = options or ProgramOptions()
        self._no_headers = no_headers
        self._high_speed = high_speed

        reps = [r for r in representations.upper() if r in REP_SUFFIX]
        if not reps:
            reps = ["A"]

        base = Path(base_file_path)
        ext = FORMAT_EXT.get(self._format, ".txt")
        # Strip extension if user passed one
        stem_path = base.with_suffix("") if base.suffix.lower() in (".txt", ".htm", ".html", ".rtf") else base
        stem_path.parent.mkdir(parents=True, exist_ok=True)

        opened_paths: List[str] = []
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        header_msg = f"Docklight Log File started {now_str}"

        for rep in reps:
            file_path = Path(f"{stem_path}{REP_SUFFIX[rep]}{ext}")
            existed = file_path.exists() and file_path.stat().st_size > 0
            mode = "a" if (append_data and self._format != 2) else "w"
            fh = open(file_path, mode, encoding="utf-8", buffering=65536)

            if self._format == 0:  # Plain text
                if not self._no_headers:
                    fh.write(f"\n{header_msg}\n" if (append_data and existed) else f"{header_msg}\n")
            elif self._format == 1:  # HTML
                if not (append_data and existed):
                    tpl = self._options.html_template.header_template
                    tpl = tpl.replace("%BACKCOLOR%", self._options.back_color)
                    tpl = tpl.replace("%HEADERMSG%", "" if self._no_headers else html.escape(header_msg))
                    fh.write(tpl)
                elif not self._no_headers:
                    fh.write(f"<div>{html.escape(header_msg)}</div>\n")
            elif self._format == 2:  # RTF
                r1, g1, b1 = _hex_to_rtf_rgb(self._options.ch1_color)
                r2, g2, b2 = _hex_to_rtf_rgb(self._options.ch2_color)
                rc, gc, bc = _hex_to_rtf_rgb(self._options.comment_color)
                fh.write(
                    "{\\rtf1\\ansi\\deff0"
                    f"{{\\fonttbl{{\\f0\\fnil\\fcharset0 {self._options.font_family};}}}}"
                    f"{{\\colortbl ;\\red{r1}\\green{g1}\\blue{b1};"
                    f"\\red{r2}\\green{g2}\\blue{b2};"
                    f"\\red{rc}\\green{gc}\\blue{bc};}}\n"
                    f"\\f0\\fs{self._options.font_size * 2}\n"
                )
                if not self._no_headers:
                    fh.write(f"\\cf3 {_escape_rtf(header_msg)}\\par\n")

            self._files[rep] = fh
            opened_paths.append(str(file_path))

        self.is_logging = True
        return opened_paths

    def log_data(self, raw_bytes: bytes, channel_no: int, prefix_text: str = "") -> None:
        if not self.is_logging:
            return
        color = self._options.ch1_color if channel_no == 1 else self._options.ch2_color
        rtf_cf = "\\cf1" if channel_no == 1 else "\\cf2"

        for rep, fh in self._files.items():
            formatted = format_bytes(raw_bytes, rep, self._options.control_char_mode)
            if rep in ("H", "D", "B") and formatted:
                formatted += " "
            full_text = f"{prefix_text}{formatted}"
            self._write_chunk(fh, full_text, color, rtf_cf)

    def log_comment(self, text: str) -> None:
        if not self.is_logging:
            return
        for _, fh in self._files.items():
            self._write_chunk(fh, text, self._options.comment_color, "\\cf3")

    def _write_chunk(self, fh: IO[str], text: str, html_color: str, rtf_cf: str) -> None:
        if self._format == 0:
            fh.write(text)
        elif self._format == 1:
            el = self._options.html_template.element_template
            el = el.replace("%TEXTCOLOR%", html_color)
            el = el.replace("%DATA%", html.escape(text))
            fh.write(el)
        elif self._format == 2:
            fh.write(f"{rtf_cf} {_escape_rtf(text)}")
        fh.flush()

    def stop(self) -> None:
        if not self.is_logging:
            return
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        footer_msg = f"Docklight Log File stopped {now_str}"
        for _, fh in self._files.items():
            try:
                if self._format == 0:
                    if not self._no_headers:
                        fh.write(f"\n{footer_msg}\n")
                elif self._format == 1:
                    tpl = self._options.html_template.footer_template
                    tpl = tpl.replace("%FOOTERMSG%", "" if self._no_headers else html.escape(footer_msg))
                    fh.write(tpl)
                elif self._format == 2:
                    if not self._no_headers:
                        fh.write(f"\n\\cf3 {_escape_rtf(footer_msg)}\\par\n")
                    fh.write("}")
                fh.close()
            except Exception:
                pass
        self._files.clear()
        self._high_speed = False
        self.is_logging = False


_LOG_LINE_RE = re.compile(
    r"^\s*(\d{1,4}[./-]\d{1,2}[./-]\d{1,4}\s+\d{1,2}:\d{2}:\d{2}(?:\.\d+)?)\s+\[([^\]]+)\]\s*-\s*(.+)$"
)


def parse_log_file_for_playback(
    file_path: str,
    data_direction: str = "",
) -> List[Tuple[float, bytes]]:
    """Parse a Docklight .txt or .htm log file (HEX, DEC, BIN) into (delta_seconds, bytes) events."""
    p = Path(file_path)
    text = p.read_text(encoding="utf-8", errors="replace")
    if p.suffix.lower() in (".htm", ".html"):
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)

    lower_name = p.name.lower()
    if "_dec" in lower_name:
        rep = "D"
    elif "_bin" in lower_name:
        rep = "B"
    else:
        rep = "H"

    events: List[Tuple[datetime, bytes]] = []
    target_dir = data_direction.strip().upper()

    for line in text.splitlines():
        m = _LOG_LINE_RE.match(line)
        if not m:
            continue
        ts_str, direction, payload = m.groups()
        direction = direction.strip().upper()
        if not target_dir:
            target_dir = direction
        if direction != target_dir:
            continue
        dt = _parse_flexible_timestamp(ts_str)
        try:
            toks = parse_sequence(payload.strip(), rep)
            raw = bytes(t.value for t in toks)
        except Exception:
            continue
        if raw:
            events.append((dt, raw))

    if not events:
        return []

    result: List[Tuple[float, bytes]] = []
    prev_dt = events[0][0]
    for dt, raw in events:
        delta = max(0.0, (dt - prev_dt).total_seconds())
        result.append((delta, raw))
        prev_dt = dt
    return result


def _parse_flexible_timestamp(ts_str: str) -> datetime:
    for fmt in (
        "%Y-%m-%d %H:%M:%S.%f",
        "%d.%m.%Y %H:%M:%S.%f",
        "%m/%d/%Y %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%d.%m.%Y %H:%M:%S",
        "%m/%d/%Y %H:%M:%S",
    ):
        try:
            return datetime.strptime(ts_str, fmt)
        except ValueError:
            continue
    return datetime.now()
