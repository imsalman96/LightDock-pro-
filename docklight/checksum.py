"""Docklight-compatible Checksum and CRC calculation engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Tuple

PREDEFINED_CRCS = {
    "CRC-7": (7, 0x09, 0x00, 0x00, False, False),
    "CRC-8": (8, 0x07, 0x00, 0x00, False, False),
    "CRC-DOW": (8, 0x31, 0x00, 0x00, True, True),
    "CRC-CCITT": (16, 0x1021, 0xFFFF, 0x0000, False, False),
    "CRC-XMODEM": (16, 0x1021, 0x0000, 0x0000, False, False),
    "CRC-16": (16, 0x8005, 0x0000, 0x0000, True, True),
    "CRC-MODBUS": (16, 0x8005, 0xFFFF, 0x0000, True, True),
    "CRC-32": (32, 0x04C11DB7, 0xFFFFFFFF, 0xFFFFFFFF, True, True),
}

PREDEFINED_CHECKSUM_NAMES = [
    "# (off, no checksum)",
    "MOD256",
    "XOR",
    "-MOD256",
    "LRC",
    "LRC-ASCII",
    "MOD65536",
    "CRC-7",
    "CRC-8",
    "CRC-DOW",
    "CRC-CCITT",
    "CRC-XMODEM",
    "CRC-16",
    "CRC-MODBUS L",
    "CRC-MODBUS",
    "CRC-32",
]


def _reflect_bits(val: int, width: int) -> int:
    res = 0
    for i in range(width):
        if (val >> i) & 1:
            res |= 1 << (width - 1 - i)
    return res


def compute_crc(
    data: bytes,
    width: int,
    poly: int,
    init: int,
    final_xor: int,
    reflect_in: bool,
    reflect_out: bool,
) -> Tuple[int, int]:
    """Compute generic CRC (width 1..32). Returns (crc_value, byte_width)."""
    if not (1 <= width <= 32):
        raise ValueError(f"CRC width must be 1..32, got {width}")
    mask = (1 << width) - 1
    top_bit = 1 << (width - 1)
    crc = init & mask

    for byte in data:
        b = _reflect_bits(byte, 8) if reflect_in else byte
        if width >= 8:
            crc ^= b << (width - 8)
            for _ in range(8):
                if crc & top_bit:
                    crc = ((crc << 1) ^ poly) & mask
                else:
                    crc = (crc << 1) & mask
        else:
            # width < 8 (e.g. CRC-7)
            for i in range(7, -1, -1):
                bit = (b >> i) & 1
                c_top = 1 if (crc & top_bit) else 0
                crc = (crc << 1) & mask
                if c_top ^ bit:
                    crc ^= poly & mask

    if reflect_out:
        crc = _reflect_bits(crc, width)
    crc = (crc ^ final_xor) & mask
    byte_width = (width + 7) // 8
    return crc, byte_width


def compute_raw_checksum(checksum_spec: str, data: bytes) -> Tuple[int, int]:
    """Compute checksum value and byte width for a given checksumSpec string."""
    spec = checksum_spec.strip()
    upper = spec.upper()

    if upper == "MOD256":
        return sum(data) & 0xFF, 1
    if upper == "XOR":
        val = 0
        for b in data:
            val ^= b
        return val & 0xFF, 1
    if upper in ("-MOD256", "LRC"):
        return (-sum(data)) & 0xFF, 1
    if upper == "LRC-ASCII":
        ascii_str = data.decode("latin-1", errors="ignore").strip()
        raw_bytes = bytes.fromhex(ascii_str) if len(ascii_str) >= 2 else b""
        return (-sum(raw_bytes)) & 0xFF, 1
    if upper == "MOD65536":
        return sum(data) & 0xFFFF, 2
    if upper in PREDEFINED_CRCS:
        w, p, i, fx, ri, ro = PREDEFINED_CRCS[upper]
        return compute_crc(data, w, p, i, fx, ri, ro)
    if upper.startswith("CRC:"):
        parts = [p.strip() for p in spec[4:].split(",")]
        if len(parts) != 6:
            raise ValueError(f"Invalid generic CRC spec: {spec}")
        width = int(parts[0], 10)
        poly = int(parts[1], 16)
        init = int(parts[2], 16)
        final_xor = int(parts[3], 16)
        ref_in = parts[4].lower() in ("yes", "true", "1")
        ref_out = parts[5].lower() in ("yes", "true", "1")
        return compute_crc(data, width, poly, init, final_xor, ref_in, ref_out)

    raise ValueError(f"Unknown checksum specification: {checksum_spec}")


def int_to_checksum_bytes(value: int, byte_width: int, big_endian: bool = True, ascii_hex: bool = False) -> bytes:
    raw = value.to_bytes(byte_width, "big" if big_endian else "little")
    if ascii_hex:
        return raw.hex().upper().encode("ascii")
    return raw


@dataclass
class ParsedChecksumSpec:
    spec: str
    start_pos: Optional[int] = None   # 1-based or negative
    length: Optional[int] = None      # positive or negative
    ascii_hex: bool = False
    little_endian: bool = False
    target_pos: Optional[int] = None  # 1-based or negative


_SPEC_RE = re.compile(
    r"^\s*"
    r"(?:\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)\s*)?"  # optional (startPos, len)
    r"([^\s@#]+)"                                # checksumSpec
    r"(?:\s+([ALal]))?"                          # optional A or L
    r"(?:\s+@\s*(-?\d+))?"                       # optional @ targetPos
    r"\s*$"
)


def parse_checksum_spec(full_spec: str) -> Optional[ParsedChecksumSpec]:
    """Parse Docklight checksum spec string, stripping # comments. Returns None if off/empty."""
    no_comment = full_spec.split("#", 1)[0].strip()
    if not no_comment:
        return None
    m = _SPEC_RE.match(no_comment)
    if not m:
        raise ValueError(f"Invalid checksum specification syntax: {full_spec}")
    sp, ln, spec, mod_al, tp = m.groups()
    return ParsedChecksumSpec(
        spec=spec,
        start_pos=int(sp) if sp is not None else None,
        length=int(ln) if ln is not None else None,
        ascii_hex=(mod_al.upper() == "A") if mod_al else False,
        little_endian=(mod_al.upper() == "L") if mod_al else False,
        target_pos=int(tp) if tp is not None else None,
    )


def _resolve_slice(total_len: int, start_pos: Optional[int], length: Optional[int], default_end: int) -> Tuple[int, int]:
    """Resolve 1-based / negative Docklight (startPos, len) into Python (start_idx, end_idx)."""
    if start_pos is None:
        s = 0
    elif start_pos > 0:
        s = start_pos - 1
    else:
        s = max(0, total_len + start_pos)

    if length is None:
        e = max(s, default_end)
    elif length > 0:
        e = min(total_len, s + length)
    else:
        # Negative length: -1 means until end, -2 until second last, etc.
        e = total_len + 1 + length
        e = max(s, min(total_len, e))
    return s, e


def _resolve_target(total_len: int, target_pos: Optional[int], out_len: int, ascii_hex: bool) -> int:
    if target_pos is None:
        if ascii_hex:
            # Docklight default for ASCII: 1 char before end if space for CR, else end - out_len
            return max(0, total_len - out_len - 1) if total_len > out_len else 0
        return max(0, total_len - out_len)
    if target_pos > 0:
        return max(0, target_pos - 1)
    return max(0, total_len + target_pos)


def apply_checksum_to_bytes(data: bytes, full_spec: str) -> bytes:
    """Calculate checksum according to full_spec and overwrite placeholder bytes in data."""
    parsed = parse_checksum_spec(full_spec)
    if parsed is None:
        return data

    buf = bytearray(data)
    total_len = len(buf)
    # Determine byte width first by running on dummy or empty
    _, byte_width = compute_raw_checksum(parsed.spec, b"\x00")
    out_len = byte_width * 2 if parsed.ascii_hex else byte_width
    t_idx = _resolve_target(total_len, parsed.target_pos, out_len, parsed.ascii_hex)

    s_idx, e_idx = _resolve_slice(total_len, parsed.start_pos, parsed.length, t_idx)
    val, _ = compute_raw_checksum(parsed.spec, bytes(buf[s_idx:e_idx]))
    chk_bytes = int_to_checksum_bytes(
        val,
        byte_width,
        big_endian=not parsed.little_endian,
        ascii_hex=parsed.ascii_hex,
    )
    for i, b in enumerate(chk_bytes):
        if t_idx + i < len(buf):
            buf[t_idx + i] = b
    return bytes(buf)


def validate_checksum_on_bytes(data: bytes, full_spec: str) -> Tuple[bool, int, int]:
    """Validate checksum in received data. Returns (is_valid, target_idx, out_len)."""
    parsed = parse_checksum_spec(full_spec)
    if parsed is None:
        return True, 0, 0

    total_len = len(data)
    _, byte_width = compute_raw_checksum(parsed.spec, b"\x00")
    out_len = byte_width * 2 if parsed.ascii_hex else byte_width
    t_idx = _resolve_target(total_len, parsed.target_pos, out_len, parsed.ascii_hex)
    s_idx, e_idx = _resolve_slice(total_len, parsed.start_pos, parsed.length, t_idx)

    val, _ = compute_raw_checksum(parsed.spec, data[s_idx:e_idx])
    expected = int_to_checksum_bytes(
        val,
        byte_width,
        big_endian=not parsed.little_endian,
        ascii_hex=parsed.ascii_hex,
    )
    actual = data[t_idx:t_idx + out_len]
    return actual == expected, t_idx, out_len
