"""Receive Sequence pattern matching engine and comment macro expander."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

from .checksum import parse_checksum_spec, validate_checksum_on_bytes
from .models import ChecksumValidationMode, ReceiveSequence, SequenceToken, TokenKind
from .sequence_parser import format_bytes


@dataclass
class MatchResult:
    sequence_index: int
    sequence: ReceiveSequence
    matched_bytes: bytes
    display_bytes: bytes  # May have checksum area replaced with '1'/'0' in BOTH mode
    channel_no: int       # 1 or 2
    timestamp_str: str


def _match_tokens_from_end(tokens: List[SequenceToken], buf: bytes) -> Optional[bytes]:
    """Check if the suffix of `buf` matches `tokens`. Returns matched slice or None.
    Supports BYTE, WILDCARD_ONE (?), WILDCARD_OPT (#), FUNC_BITWISE (^ mask val).
    """
    # Strip trailing '#' wildcards (manual 5.6: trailing '#' have no effect)
    trimmed = list(tokens)
    while trimmed and trimmed[-1].kind == TokenKind.WILDCARD_OPT:
        trimmed.pop()
    if not trimmed:
        return None

    # Build a flat list of matchable elements: ('BYTE', b) | ('ONE',) | ('OPT',) | ('BITWISE', mask, val)
    elems = []
    i = 0
    n = len(trimmed)
    while i < n:
        t = trimmed[i]
        if t.kind == TokenKind.BYTE:
            elems.append(("BYTE", t.value & 0xFF))
            i += 1
        elif t.kind == TokenKind.WILDCARD_ONE:
            elems.append(("ONE",))
            i += 1
        elif t.kind == TokenKind.WILDCARD_OPT:
            elems.append(("OPT",))
            i += 1
        elif t.kind == TokenKind.FUNC_BITWISE:
            if i + 2 < n and trimmed[i + 1].kind == TokenKind.BYTE and trimmed[i + 2].kind == TokenKind.BYTE:
                elems.append(("BITWISE", trimmed[i + 1].value & 0xFF, trimmed[i + 2].value & 0xFF))
                i += 3
            else:
                i += 1
        elif t.kind in (TokenKind.FUNC_DELAY, TokenKind.FUNC_SIGNAL):
            # Skip function char + its parameter byte in stream matching
            i += 2
        else:
            # FUNC_BREAK etc.
            i += 1

    if not elems:
        return None

    # Dynamic programming / recursive suffix matcher from the end of buf
    # Since we only test when a new byte arrives at the end of buf, we match backwards from len(buf)-1
    memo = {}

    def match_back(e_idx: int, b_idx: int) -> Optional[int]:
        """Match elems[0..e_idx] ending at buf[b_idx]. Returns start index in buf or None."""
        key = (e_idx, b_idx)
        if key in memo:
            return memo[key]
        if e_idx < 0:
            return b_idx + 1
        el = elems[e_idx]
        kind = el[0]
        res: Optional[int] = None
        if kind == "OPT":
            # Try consuming 1 byte first (greedy for '#' inside pattern), or 0 bytes
            if b_idx >= 0:
                res = match_back(e_idx - 1, b_idx - 1)
            if res is None:
                res = match_back(e_idx - 1, b_idx)
        elif b_idx < 0:
            res = None
        elif kind == "ONE":
            res = match_back(e_idx - 1, b_idx - 1)
        elif kind == "BYTE":
            if buf[b_idx] == el[1]:
                res = match_back(e_idx - 1, b_idx - 1)
        elif kind == "BITWISE":
            mask, val = el[1], el[2]
            if ((buf[b_idx] ^ val) & mask) == 0:
                res = match_back(e_idx - 1, b_idx - 1)
        memo[key] = res
        return res

    start_idx = match_back(len(elems) - 1, len(buf) - 1)
    if start_idx is None:
        return None
    return buf[start_idx:]


_MACRO_EXT_RE = re.compile(r"%_([AHDB])\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)")


def expand_comment_macros(
    template: str,
    matched_bytes: bytes,
    seq_index: int,
    seq_name: str,
    channel_no: int,
    channel_alias: str,
    timestamp_str: str,
) -> Tuple[str, bool]:
    """Expand Docklight Receive Sequence comment macros. Returns (expanded_text, beep_triggered)."""
    beep = "%_S" in template
    text = template
    text = text.replace("%_S", "")
    text = text.replace("%_L", "\n")
    text = text.replace("%_T", timestamp_str)
    text = text.replace("%_C", str(channel_no))
    text = text.replace("%_X", channel_alias)
    text = text.replace("%_I", str(seq_index))
    text = text.replace("%_N", seq_name)

    def _ext_repl(m: re.Match) -> str:
        rep = m.group(1)
        start_pos = int(m.group(2))
        length = int(m.group(3))
        total = len(matched_bytes)
        s = (start_pos - 1) if start_pos > 0 else max(0, total + start_pos)
        if length > 0:
            e = min(total, s + length)
        else:
            e = max(s, min(total, total + 1 + length))
        return format_bytes(matched_bytes[s:e], rep)

    text = _MACRO_EXT_RE.sub(_ext_repl, text)
    text = text.replace("%_A", format_bytes(matched_bytes, "A"))
    text = text.replace("%_H", format_bytes(matched_bytes, "H"))
    text = text.replace("%_D", format_bytes(matched_bytes, "D"))
    text = text.replace("%_B", format_bytes(matched_bytes, "B"))
    return text, beep


class ReceiveMatcher:
    """Stateful stream matcher per channel for Receive Sequences."""

    def __init__(self) -> None:
        self._buffers: dict[int, bytearray] = {1: bytearray(), 2: bytearray()}
        self._counters: dict[int, int] = {}

    def reset(self, seq_index: Optional[int] = None) -> None:
        if seq_index is None:
            self._counters.clear()
            self._buffers[1].clear()
            self._buffers[2].clear()
        else:
            self._counters[seq_index] = 0

    def get_counter(self, seq_index: int) -> int:
        return self._counters.get(seq_index, 0)

    def check_handshake_change(
        self,
        channel_no: int,
        hs_mask: int,
        sequences: List[ReceiveSequence],
        timestamp_str: str,
    ) -> List[MatchResult]:
        """Detect Receive Sequences starting with FUNC_SIGNAL ('!')."""
        results: List[MatchResult] = []
        for idx, seq in enumerate(sequences):
            if not seq.active or not seq.tokens:
                continue
            if seq.tokens[0].kind != TokenKind.FUNC_SIGNAL:
                continue
            matched = False
            if len(seq.tokens) >= 4 and seq.tokens[1].kind == TokenKind.FUNC_BITWISE:
                mask = seq.tokens[2].value & 0xFF
                val = seq.tokens[3].value & 0xFF
                matched = ((hs_mask ^ val) & mask) == 0
            elif len(seq.tokens) >= 2:
                t1 = seq.tokens[1]
                if t1.kind in (TokenKind.WILDCARD_ONE, TokenKind.WILDCARD_OPT):
                    matched = True
                elif t1.kind == TokenKind.BYTE:
                    matched = (hs_mask & 0x0F) == (t1.value & 0x0F)
            if matched:
                self._counters[idx] = self._counters.get(idx, 0) + 1
                results.append(
                    MatchResult(
                        sequence_index=idx,
                        sequence=seq,
                        matched_bytes=bytes([hs_mask & 0xFF]),
                        display_bytes=bytes([hs_mask & 0xFF]),
                        channel_no=channel_no,
                        timestamp_str=timestamp_str,
                    )
                )
        return results

    def check_pause_only(
        self,
        channel_no: int,
        elapsed_ms: float,
        sequences: List[ReceiveSequence],
        timestamp_str: str,
    ) -> List[MatchResult]:
        """Detect pause-only Receive Sequences ('&' + delay byte)."""
        results: List[MatchResult] = []
        for idx, seq in enumerate(sequences):
            if not seq.active or len(seq.tokens) != 2:
                continue
            if seq.tokens[0].kind == TokenKind.FUNC_DELAY and seq.tokens[1].kind == TokenKind.BYTE:
                req_ms = seq.tokens[1].value * 10.0
                if elapsed_ms >= req_ms:
                    self._counters[idx] = self._counters.get(idx, 0) + 1
                    results.append(
                        MatchResult(
                            sequence_index=idx,
                            sequence=seq,
                            matched_bytes=b"",
                            display_bytes=b"",
                            channel_no=channel_no,
                            timestamp_str=timestamp_str,
                        )
                    )
        return results

    def feed_byte(
        self,
        channel_no: int,
        byte_val: int,
        sequences: List[ReceiveSequence],
        timestamp_str: str,
    ) -> List[MatchResult]:
        buf = self._buffers.setdefault(channel_no, bytearray())
        buf.append(byte_val & 0xFF)
        # Keep buffer bounded reasonably to 64 KB for performance
        if len(buf) > 65536:
            del buf[:len(buf) - 32768]

        results: List[MatchResult] = []
        raw_buf = bytes(buf)

        for idx, seq in enumerate(sequences):
            if not seq.active:
                continue
            matched = _match_tokens_from_end(seq.tokens, raw_buf)
            if matched is None:
                continue

            display_bytes = matched
            if seq.checksum_spec and parse_checksum_spec(seq.checksum_spec) is not None:
                is_ok, t_idx, out_len = validate_checksum_on_bytes(matched, seq.checksum_spec)
                if seq.checksum_mode == ChecksumValidationMode.OK and not is_ok:
                    continue
                if seq.checksum_mode == ChecksumValidationMode.WRONG and is_ok:
                    continue
                if seq.checksum_mode == ChecksumValidationMode.BOTH and out_len > 0:
                    disp = bytearray(matched)
                    fill = ord("1") if is_ok else ord("0")
                    for k in range(out_len):
                        if t_idx + k < len(disp):
                            disp[t_idx + k] = fill
                    display_bytes = bytes(disp)

            self._counters[idx] = self._counters.get(idx, 0) + 1
            results.append(
                MatchResult(
                    sequence_index=idx,
                    sequence=seq,
                    matched_bytes=matched,
                    display_bytes=display_bytes,
                    channel_no=channel_no,
                    timestamp_str=timestamp_str,
                )
            )
        return results
