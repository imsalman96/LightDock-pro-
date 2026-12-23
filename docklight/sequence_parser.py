"""Sequence parsing, formatting, and control character utilities (unlimited sequence length)."""

from __future__ import annotations

from typing import List, Tuple
from .models import SequenceToken, TokenKind

CONTROL_CHAR_NAMES = {
    0: "NUL", 1: "SOH", 2: "STX", 3: "ETX", 4: "EOT", 5: "ENQ", 6: "ACK", 7: "BEL",
    8: "BS", 9: "HT", 10: "LF", 11: "VT", 12: "FF", 13: "CR", 14: "SO", 15: "SI",
    16: "DLE", 17: "DC1", 18: "DC2", 19: "DC3", 20: "DC4", 21: "NAK", 22: "SYN", 23: "ETB",
    24: "CAN", 25: "EM", 26: "SUB", 27: "ESC", 28: "FS", 29: "GS", 30: "RS", 31: "US",
    127: "DEL",
}

NAME_TO_CONTROL_CHAR = {v: k for k, v in CONTROL_CHAR_NAMES.items()}

SPECIAL_TOKEN_SYMBOLS = {
    TokenKind.WILDCARD_ONE: ("?", "??", "???", "????????"),
    TokenKind.WILDCARD_OPT: ("#", "##", "###", "########"),
    TokenKind.FUNC_DELAY: ("&", "&&", "&&&", "&&&&&&&&"),
    TokenKind.FUNC_BREAK: ("%", "%%", "%%%", "%%%%%%%%"),
    TokenKind.FUNC_SIGNAL: ("!", "!!", "!!!", "!!!!!!!!"),
    TokenKind.FUNC_BITWISE: ("^", "^^", "^^^", "^^^^^^^^"),
}

SYMBOL_TO_TOKEN_KIND = {}
for _kind, _syms in SPECIAL_TOKEN_SYMBOLS.items():
    for _s in _syms:
        SYMBOL_TO_TOKEN_KIND[_s] = _kind


def format_byte_ascii(b: int, control_mode: str = "names") -> str:
    if b in CONTROL_CHAR_NAMES:
        if control_mode == "names":
            return f"<{CONTROL_CHAR_NAMES[b]}>"
        if control_mode == "suppress":
            if b in (10, 13):
                return "\n" if b == 10 else "\r"
            return ""
        return chr(b)
    if 32 <= b <= 126:
        return chr(b)
    if control_mode == "names":
        return f"<{b:02X}>"
    return chr(b)


def format_bytes(data: bytes | List[int], representation: str = "A", control_mode: str = "names") -> str:
    rep = (representation or "A").upper()
    if rep == "A":
        return "".join(format_byte_ascii(b, control_mode) for b in data)
    if rep == "H":
        return " ".join(f"{b:02X}" for b in data)
    if rep == "D":
        return " ".join(f"{b:03d}" for b in data)
    if rep == "B":
        return " ".join(f"{b:08b}" for b in data)
    raise ValueError(f"Unsupported representation: {representation}")


def format_tokens(tokens: List[SequenceToken], representation: str = "A") -> str:
    rep = (representation or "A").upper()
    idx_map = {"A": 0, "H": 1, "D": 2, "B": 3}
    if rep not in idx_map:
        raise ValueError(f"Unsupported representation: {representation}")
    col = idx_map[rep]
    parts: List[str] = []
    for tok in tokens:
        if tok.kind != TokenKind.BYTE:
            parts.append(SPECIAL_TOKEN_SYMBOLS[tok.kind][col])
        else:
            b = tok.value & 0xFF
            if rep == "A":
                if b in CONTROL_CHAR_NAMES:
                    parts.append(f"<{CONTROL_CHAR_NAMES[b]}>")
                elif 32 <= b <= 126:
                    parts.append(chr(b))
                else:
                    parts.append(f"\\x{b:02X}")
            elif rep == "H":
                parts.append(f"{b:02X}")
            elif rep == "D":
                parts.append(f"{b:03d}")
            elif rep == "B":
                parts.append(f"{b:08b}")
    if rep == "A":
        return "".join(parts)
    return " ".join(parts)


def parse_sequence(text: str, representation: str = "A") -> List[SequenceToken]:
    """Parse a Docklight sequence string in ASCII ('A'), HEX ('H'), Decimal ('D'), or Binary ('B')."""
    rep = (representation or "A").upper()
    if rep == "A":
        return _parse_ascii_tokens(text)

    tokens: List[SequenceToken] = []
    # Allow space, comma, pipe, or newline separated items
    cleaned = text.replace("|", " ").replace(",", " ")
    for part in cleaned.split():
        if part in SYMBOL_TO_TOKEN_KIND:
            tokens.append(SequenceToken(SYMBOL_TO_TOKEN_KIND[part]))
            continue
        if rep == "H":
            # Support contiguous hex like "010203" as well as "01 02 03"
            if len(part) > 2 and len(part) % 2 == 0 and all(c in "0123456789abcdefABCDEF" for c in part):
                for i in range(0, len(part), 2):
                    tokens.append(SequenceToken(TokenKind.BYTE, int(part[i:i+2], 16)))
            else:
                tokens.append(SequenceToken(TokenKind.BYTE, int(part, 16) & 0xFF))
        elif rep == "D":
            val = int(part, 10)
            if not (0 <= val <= 255):
                raise ValueError(f"Decimal byte out of range 0..255: {part}")
            tokens.append(SequenceToken(TokenKind.BYTE, val))
        elif rep == "B":
            if len(part) > 8 and len(part) % 8 == 0 and set(part) <= {"0", "1"}:
                for i in range(0, len(part), 8):
                    tokens.append(SequenceToken(TokenKind.BYTE, int(part[i:i+8], 2)))
            else:
                val = int(part, 2)
                if not (0 <= val <= 255):
                    raise ValueError(f"Binary byte out of range 0..255: {part}")
                tokens.append(SequenceToken(TokenKind.BYTE, val))
        else:
            raise ValueError(f"Unsupported representation: {representation}")
    return tokens


def _parse_ascii_tokens(text: str) -> List[SequenceToken]:
    """Parse ASCII sequence supporting <CR>, <LF>, <NUL>, \\xHH, and raw characters."""
    tokens: List[SequenceToken] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "<":
            end = text.find(">", i + 1)
            if end != -1:
                inner = text[i + 1:end].upper()
                if inner in NAME_TO_CONTROL_CHAR:
                    tokens.append(SequenceToken(TokenKind.BYTE, NAME_TO_CONTROL_CHAR[inner]))
                    i = end + 1
                    continue
                if inner == "?":
                    tokens.append(SequenceToken(TokenKind.WILDCARD_ONE))
                    i = end + 1
                    continue
                if inner == "#":
                    tokens.append(SequenceToken(TokenKind.WILDCARD_OPT))
                    i = end + 1
                    continue
                if len(inner) == 2 and all(c in "0123456789ABCDEF" for c in inner):
                    tokens.append(SequenceToken(TokenKind.BYTE, int(inner, 16)))
                    i = end + 1
                    continue
        if ch == "\\" and i + 3 < n and text[i + 1].lower() == "x":
            hex_part = text[i + 2:i + 4]
            if all(c in "0123456789abcdefABCDEF" for c in hex_part):
                tokens.append(SequenceToken(TokenKind.BYTE, int(hex_part, 16)))
                i += 4
                continue
        tokens.append(SequenceToken(TokenKind.BYTE, ord(ch) & 0xFF))
        i += 1
    return tokens


def parse_raw_bytes(text: str, representation: str = "A") -> bytes:
    """Parse plain data (without wildcards) into bytes."""
    rep = (representation or "A").upper()
    if rep == "A":
        return text.encode("latin-1", errors="replace")
    toks = parse_sequence(text, rep)
    return bytes(t.value for t in toks if t.kind == TokenKind.BYTE)


def tokens_to_bytes_with_params(
    tokens: List[SequenceToken],
    params: List[bytes] | None = None,
    fill_byte: int = 0,
) -> bytes:
    """Expand SendSequence tokens by substituting wildcard groups with provided parameter bytes."""
    params = params or []
    out = bytearray()
    param_idx = 0
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok.kind in (TokenKind.WILDCARD_ONE, TokenKind.WILDCARD_OPT):
            # Collect consecutive wildcard group
            group: List[TokenKind] = []
            while i < n and tokens[i].kind in (TokenKind.WILDCARD_ONE, TokenKind.WILDCARD_OPT):
                group.append(tokens[i].kind)
                i += 1
            pdata = params[param_idx] if param_idx < len(params) else b""
            param_idx += 1
            min_req = sum(1 for k in group if k == TokenKind.WILDCARD_ONE)
            max_len = len(group)
            # Fill at least min_req, up to max_len
            if len(pdata) < min_req:
                out.extend(pdata)
                out.extend([fill_byte] * (min_req - len(pdata)))
            elif len(pdata) > max_len:
                out.extend(pdata[:max_len])
            else:
                out.extend(pdata)
        else:
            if tok.kind == TokenKind.BYTE:
                out.append(tok.value & 0xFF)
            i += 1
    return bytes(out)


def extract_wildcard_groups(tokens: List[SequenceToken]) -> List[Tuple[int, int]]:
    """Return list of (min_chars, max_chars) for each consecutive wildcard group."""
    groups: List[Tuple[int, int]] = []
    i = 0
    n = len(tokens)
    while i < n:
        if tokens[i].kind in (TokenKind.WILDCARD_ONE, TokenKind.WILDCARD_OPT):
            min_c = 0
            max_c = 0
            while i < n and tokens[i].kind in (TokenKind.WILDCARD_ONE, TokenKind.WILDCARD_OPT):
                max_c += 1
                if tokens[i].kind == TokenKind.WILDCARD_ONE:
                    min_c += 1
                i += 1
            groups.append((min_c, max_c))
        else:
            i += 1
    return groups
