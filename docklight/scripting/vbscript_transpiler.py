"""VBScript-to-Python transpiler & runtime for Docklight Scripting (.pts)."""

from __future__ import annotations

import math
import os
import random
import re
from datetime import datetime, date, time as dtime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple


# --- VBScript Runtime Helpers ---

class VbsArray:
    """1D or multi-D VBScript array with 0..N inclusive bounds."""
    def __init__(self, *dims: int) -> None:
        self.dims = dims
        if len(dims) == 1:
            self._data: Any = [None] * (dims[0] + 1)
        else:
            self._data = self._alloc(dims)

    def _alloc(self, dims: Tuple[int, ...]) -> list:
        if len(dims) == 1:
            return [None] * (dims[0] + 1)
        return [self._alloc(dims[1:]) for _ in range(dims[0] + 1)]

    def __call__(self, *idxs: int) -> Any:
        cur = self._data
        for idx in idxs:
            cur = cur[int(idx)]
        return cur

    def set(self, idxs: Tuple[int, ...], val: Any) -> None:
        cur = self._data
        for idx in idxs[:-1]:
            cur = cur[int(idx)]
        cur[int(idxs[-1])] = val


def vbs_concat(a: Any, b: Any) -> str:
    sa = "" if a is None else str(a)
    sb = "" if b is None else str(b)
    return sa + sb


def vbs_add(a: Any, b: Any) -> Any:
    if isinstance(a, str) or isinstance(b, str):
        # In VBScript, if both are numeric strings or one is number, '+' can add,
        # but if one is non-numeric string it concatenates
        try:
            fa = float(a) if isinstance(a, str) else a
            fb = float(b) if isinstance(b, str) else b
            if isinstance(a, (int, bool)) and isinstance(b, (int, bool)):
                return int(a) + int(b)
            return fa + fb
        except Exception:
            return vbs_concat(a, b)
    return (0 if a is None else a) + (0 if b is None else b)


def vbs_mid(s: Any, start: int, length: Optional[int] = None) -> str:
    st = "" if s is None else str(s)
    idx = max(0, int(start) - 1)
    if length is None:
        return st[idx:]
    return st[idx:idx + max(0, int(length))]


def vbs_left(s: Any, length: int) -> str:
    return ("" if s is None else str(s))[:max(0, int(length))]


def vbs_right(s: Any, length: int) -> str:
    st = "" if s is None else str(s)
    ln = max(0, int(length))
    return "" if ln == 0 else st[-ln:]


def vbs_instr(*args) -> int:
    if len(args) == 2:
        s1, s2 = str(args[0]), str(args[1])
        start = 1
    else:
        start, s1, s2 = int(args[0]), str(args[1]), str(args[2])
    pos = s1.find(s2, max(0, start - 1))
    return 0 if pos == -1 else pos + 1


def vbs_split(expr: Any, delim: str = " ") -> List[str]:
    return ("" if expr is None else str(expr)).split(delim)


def vbs_ubound(arr: Any, dim: int = 1) -> int:
    if isinstance(arr, VbsArray):
        return arr.dims[dim - 1]
    if isinstance(arr, (list, tuple)):
        return len(arr) - 1
    return 0


def vbs_lbound(arr: Any, dim: int = 1) -> int:
    return 0


def vbs_timer() -> float:
    now = datetime.now()
    return now.hour * 3600 + now.minute * 60 + now.second + now.microsecond / 1_000_000.0


def vbs_is_numeric(v: Any) -> bool:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return True
    try:
        float(str(v).strip())
        return True
    except Exception:
        return False


def vbs_cint(v: Any) -> int:
    if isinstance(v, str) and v.strip().lower().startswith("&h"):
        return int(v.strip()[2:], 16)
    return int(round(float(v)))


def vbs_format_number(expr: Any, num_digits: int = -1, *args) -> str:
    val = float(expr)
    d = 2 if num_digits < 0 else int(num_digits)
    return f"{val:.{d}f}"


def vbs_format_datetime(dt_val: Any, named_fmt: int = 0) -> str:
    if not isinstance(dt_val, datetime):
        dt_val = datetime.now()
    if named_fmt == 1:
        return dt_val.strftime("%A, %B %d, %Y")
    if named_fmt == 2:
        return dt_val.strftime("%Y-%m-%d")
    if named_fmt == 3:
        return dt_val.strftime("%H:%M:%S")
    if named_fmt == 4:
        return dt_val.strftime("%H:%M")
    return dt_val.strftime("%Y-%m-%d %H:%M:%S")


def build_vbs_builtins(dl_obj: Any, debug_obj: Any, file_objects: Dict[str, Any]) -> Dict[str, Any]:
    env: Dict[str, Any] = {
        "DL": dl_obj,
        "Debug": debug_obj,
        "vbCrLf": "\r\n",
        "vbCr": "\r",
        "vbLf": "\n",
        "vbTab": "\t",
        "vbOKOnly": 0,
        "vbOKCancel": 1,
        "vbAbortRetryIgnore": 2,
        "vbYesNoCancel": 3,
        "vbYesNo": 4,
        "vbRetryCancel": 5,
        "vbCritical": 16,
        "vbQuestion": 32,
        "vbExclamation": 48,
        "vbInformation": 64,
        "vbOK": 1,
        "vbCancel": 2,
        "vbAbort": 3,
        "vbRetry": 4,
        "vbIgnore": 5,
        "vbYes": 6,
        "vbNo": 7,
        "vbGeneralDate": 0,
        "vbLongDate": 1,
        "vbShortDate": 2,
        "vbLongTime": 3,
        "vbShortTime": 4,
        "Empty": None,
        "Null": None,
        "Nothing": None,
        "Chr": lambda n: chr(int(n) & 0xFF),
        "Asc": lambda s: ord(str(s)[0]) if s else 0,
        "Hex": lambda n: format(int(n), "X"),
        "Oct": lambda n: format(int(n), "o"),
        "CInt": vbs_cint,
        "CLng": vbs_cint,
        "CDbl": float,
        "CSng": float,
        "CStr": lambda v: "" if v is None else str(v),
        "CBool": bool,
        "Len": lambda s: len("" if s is None else str(s)),
        "Mid": vbs_mid,
        "Left": vbs_left,
        "Right": vbs_right,
        "InStr": vbs_instr,
        "Replace": lambda s, a, b: str(s).replace(str(a), str(b)),
        "Split": vbs_split,
        "Join": lambda arr, d=" ": str(d).join(str(x) for x in arr),
        "Trim": lambda s: str(s).strip(),
        "LTrim": lambda s: str(s).lstrip(),
        "RTrim": lambda s: str(s).rstrip(),
        "UCase": lambda s: str(s).upper(),
        "LCase": lambda s: str(s).lower(),
        "IsNumeric": vbs_is_numeric,
        "IsArray": lambda v: isinstance(v, (VbsArray, list, tuple)),
        "LBound": vbs_lbound,
        "UBound": vbs_ubound,
        "Int": lambda x: int(math.floor(float(x))),
        "Fix": lambda x: int(float(x)),
        "Abs": abs,
        "Round": round,
        "Sqr": math.sqrt,
        "Sin": math.sin,
        "Cos": math.cos,
        "Tan": math.tan,
        "Rnd": lambda *_: random.random(),
        "Randomize": lambda *_: random.seed(),
        "Timer": vbs_timer,
        "Now": datetime.now,
        "Date": date.today,
        "Time": lambda: datetime.now().time(),
        "Year": lambda d: d.year if hasattr(d, "year") else datetime.now().year,
        "Month": lambda d: d.month if hasattr(d, "month") else datetime.now().month,
        "Day": lambda d: d.day if hasattr(d, "day") else datetime.now().day,
        "Hour": lambda d: d.hour if hasattr(d, "hour") else datetime.now().hour,
        "Minute": lambda d: d.minute if hasattr(d, "minute") else datetime.now().minute,
        "Second": lambda d: d.second if hasattr(d, "second") else datetime.now().second,
        "Weekday": lambda d: ((d.weekday() + 1) % 7) + 1 if hasattr(d, "weekday") else 1,
        "FormatNumber": vbs_format_number,
        "FormatDateTime": vbs_format_datetime,
        "InputBox": lambda p, t="Docklight", d="": dl_obj.InputBox2(p, t, d),
        "MsgBox": lambda p, b=0, t="Docklight": dl_obj.MsgBox2(p, b, t),
        "ScriptEngine": lambda: "VBScript (Docklight Unlimited)",
        "ScriptEngineMajorVersion": lambda: 5,
        "ScriptEngineMinorVersion": lambda: 8,
        "ScriptEngineBuildVersion": lambda: 2400,
        "VbsArray": VbsArray,
        "_vbs_concat": vbs_concat,
        "_vbs_add": vbs_add,
        "_check_stop": dl_obj._check_stop,
    }
    env.update(file_objects)
    return env


# --- Preprocessor (#include) ---

_INCLUDE_RE = re.compile(r'^\s*#include\s+"?([^"\r\n]+)"?\s*$', re.IGNORECASE)


def preprocess_includes(code: str, base_dir: str, visited: Optional[Set[Path]] = None) -> str:
    if visited is None:
        visited = set()
    out_lines: List[str] = []
    for line in code.splitlines():
        m = _INCLUDE_RE.match(line)
        if m:
            inc_name = m.group(1).strip()
            p = Path(inc_name)
            if not p.is_absolute():
                p = Path(base_dir) / inc_name
            if not p.exists() and not p.suffix:
                p = p.with_suffix(".pts")
            if not p.exists():
                raise FileNotFoundError(f"#include file not found: {inc_name}")
            rp = p.resolve()
            if rp not in visited:
                visited.add(rp)
                inc_code = p.read_text(encoding="utf-8", errors="replace")
                out_lines.append(preprocess_includes(inc_code, str(p.parent), visited))
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


# --- Transpiler ---

def _split_comment_and_code(line: str) -> str:
    in_str = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            if in_str and i + 1 < len(line) and line[i + 1] == '"':
                i += 2
                continue
            in_str = not in_str
        elif ch == "'" and not in_str:
            return line[:i]
        i += 1
    return line


def _protect_strings(expr: str) -> Tuple[str, List[str]]:
    strings: List[str] = []
    out = []
    i = 0
    n = len(expr)
    while i < n:
        if expr[i] == '"':
            j = i + 1
            buf = []
            while j < n:
                if expr[j] == '"':
                    if j + 1 < n and expr[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    break
                buf.append(expr[j])
                j += 1
            idx = len(strings)
            strings.append(repr("".join(buf)))
            out.append(f"__STR{idx}__")
            i = j + 1
        else:
            out.append(expr[i])
            i += 1
    return "".join(out), strings


def _restore_strings(expr: str, strings: List[str]) -> str:
    for idx, s in enumerate(strings):
        expr = expr.replace(f"__STR{idx}__", s)
    return expr


def _transpile_expr(expr: str, known_funcs: Set[str], zero_arg_funcs: Set[str]) -> str:
    masked, strings = _protect_strings(expr.strip())

    # Hex literals &Hxx -> 0xXX
    masked = re.sub(r"&[Hh]([0-9A-Fa-f]+)", r"0x\1", masked)
    # Date literals #...# -> Now()
    masked = re.sub(r"#[^#]+#", "Now()", masked)

    # Replace VBScript keywords/operators (case-insensitive)
    masked = re.sub(r"\bTrue\b", "True", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bFalse\b", "False", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bNot\b", " not ", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bAnd\b", " and ", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bOr\b", " or ", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bXor\b", " ^ ", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bMod\b", " % ", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\bIs\b", " is ", masked, flags=re.IGNORECASE)
    masked = masked.replace("<>", "!=")
    masked = masked.replace("\\", "//")
    masked = masked.replace("^", "**")

    # Replace standalone '=' with '==' (not <=, >=, !=, ==)
    masked = re.sub(r"(?<![<>!=])=(?!=)", "==", masked)

    # Handle string concatenation '&'
    if "&" in masked:
        parts = masked.split("&")
        cur = parts[0].strip()
        for p in parts[1:]:
            cur = f"_vbs_concat({cur}, {p.strip()})"
        masked = cur

    # Zero-arg VBScript calls without parentheses (e.g. Now, Timer, Date, Time, DL.GetReceiveCounter)
    for fn in ("Now", "Timer", "Date", "Time", "ScriptEngine", "ScriptEngineMajorVersion",
               "ScriptEngineMinorVersion", "ScriptEngineBuildVersion", "Rnd"):
        masked = re.sub(rf"\b{fn}\b(?!\s*\()", f"{fn}()", masked, flags=re.IGNORECASE)

    # Zero-arg DL methods called without ()
    for dl_fn in ("GetChannelSettings", "GetHandshakeSignals", "GetDocklightTimeStamp",
                  "GetReceiveComments", "OnSend_GetSize", "OnSend_GetName", "OnSend_GetIndex",
                  "OnSend_GetData", "OnReceive_GetSize", "OnReceive_GetName", "OnReceive_GetIndex",
                  "OnReceive_GetData", "OnReceive_GetChannel", "OnReceive_GetDateTime",
                  "OnReceive_GetMilliseconds"):
        masked = re.sub(rf"DL\.{dl_fn}\b(?!\s*\()", f"DL.{dl_fn}()", masked, flags=re.IGNORECASE)

    # User-defined zero-arg functions called without ()
    for uf in zero_arg_funcs:
        masked = re.sub(rf"\b{re.escape(uf)}\b(?!\s*\()", f"{uf}()", masked)

    # Empty omitted args in calls like Foo(a, , b) -> Foo(a, None, b)
    while re.search(r",\s*,", masked):
        masked = re.sub(r",\s*,", ", None,", masked)
    masked = re.sub(r"\(\s*,", "(None,", masked)

    return _restore_strings(masked, strings)


def transpile_vbscript(code: str) -> str:
    """Transpile VBScript code into executable Python source."""
    # Join line continuations '_'
    raw_lines = code.splitlines()
    joined_lines: List[str] = []
    buf = ""
    for raw in raw_lines:
        clean = _split_comment_and_code(raw).rstrip()
        if clean.endswith(" _") or clean == "_":
            buf += clean[:-1] + " "
        else:
            joined_lines.append((buf + clean).strip())
            buf = ""
    if buf:
        joined_lines.append(buf.strip())

    # First pass: collect Sub/Function names
    known_funcs: Set[str] = set()
    zero_arg_funcs: Set[str] = set()
    for ln in joined_lines:
        m = re.match(r"^(?:Sub|Function)\s+([A-Za-z_]\w*)(?:\s*\(([^)]*)\))?", ln, re.IGNORECASE)
        if m:
            fname = m.group(1)
            args = (m.group(2) or "").strip()
            known_funcs.add(fname)
            if not args:
                zero_arg_funcs.add(fname)

    py_lines: List[str] = []
    indent = 0
    block_stack: List[Tuple[str, Optional[str]]] = []  # (kind, extra)
    current_func_name: Optional[str] = None
    select_counter = 0

    def emit(s: str) -> None:
        py_lines.append(("    " * indent) + s)

    for ln in joined_lines:
        if not ln:
            continue

        # Handle colon-separated statements if not inside quotes
        stmts = _split_colons(ln)
        for stmt in stmts:
            stmt = stmt.strip()
            if not stmt:
                continue

            u = stmt.upper()

            if u.startswith("OPTION EXPLICIT"):
                continue

            # Const
            m_const = re.match(r"^Const\s+([A-Za-z_]\w*)\s*=\s*(.+)$", stmt, re.IGNORECASE)
            if m_const:
                emit(f"{m_const.group(1)} = {_transpile_expr(m_const.group(2), known_funcs, zero_arg_funcs)}")
                continue

            # Dim
            m_dim = re.match(r"^(?:Dim|ReDim)\s+(.+)$", stmt, re.IGNORECASE)
            if m_dim:
                decls = _split_top_commas(m_dim.group(1))
                for d in decls:
                    d = d.strip()
                    m_arr = re.match(r"^([A-Za-z_]\w*)\s*\(([^)]+)\)$", d)
                    if m_arr:
                        dims_expr = _transpile_expr(m_arr.group(2), known_funcs, zero_arg_funcs)
                        emit(f"{m_arr.group(1)} = VbsArray({dims_expr})")
                    else:
                        emit(f"{d} = None")
                continue

            # Sub / Function
            m_proc = re.match(r"^(Sub|Function)\s+([A-Za-z_]\w*)(?:\s*\(([^)]*)\))?\s*$", stmt, re.IGNORECASE)
            if m_proc:
                kind = m_proc.group(1).lower()
                pname = m_proc.group(2)
                pargs = (m_proc.group(3) or "").strip()
                clean_args = ", ".join(
                    re.sub(r"^(?:ByVal|ByRef)\s+", "", a.strip(), flags=re.IGNORECASE)
                    for a in pargs.split(",") if a.strip()
                )
                emit(f"def {pname}({clean_args}):")
                indent += 1
                if kind == "function":
                    emit(f"__ret_{pname} = None")
                    current_func_name = pname
                    block_stack.append(("function", pname))
                else:
                    current_func_name = None
                    block_stack.append(("sub", pname))
                continue

            if u == "END SUB":
                indent = max(0, indent - 1)
                if block_stack:
                    block_stack.pop()
                current_func_name = None
                continue

            if u == "END FUNCTION":
                if current_func_name:
                    emit(f"return __ret_{current_func_name}")
                indent = max(0, indent - 1)
                if block_stack:
                    block_stack.pop()
                current_func_name = None
                continue

            if u == "EXIT SUB":
                emit("return")
                continue
            if u == "EXIT FUNCTION":
                emit(f"return __ret_{current_func_name}" if current_func_name else "return")
                continue
            if u in ("EXIT FOR", "EXIT DO"):
                emit("break")
                continue

            # If ... Then [single-line]
            m_if = re.match(r"^If\s+(.+?)\s+Then(?:\s+(.*))?$", stmt, re.IGNORECASE)
            if m_if:
                cond = _transpile_expr(m_if.group(1), known_funcs, zero_arg_funcs)
                rest = (m_if.group(2) or "").strip()
                if not rest:
                    emit(f"if {cond}:")
                    indent += 1
                    block_stack.append(("if", None))
                else:
                    # Single-line If ... Then ... [Else ...]
                    emit(f"if {cond}:")
                    indent += 1
                    _emit_simple_stmt(rest, emit, known_funcs, zero_arg_funcs, current_func_name)
                    indent -= 1
                continue

            m_elseif = re.match(r"^ElseIf\s+(.+?)\s+Then\s*$", stmt, re.IGNORECASE)
            if m_elseif:
                indent = max(0, indent - 1)
                cond = _transpile_expr(m_elseif.group(1), known_funcs, zero_arg_funcs)
                emit(f"elif {cond}:")
                indent += 1
                continue

            if u == "ELSE":
                indent = max(0, indent - 1)
                emit("else:")
                indent += 1
                continue

            if u == "END IF":
                indent = max(0, indent - 1)
                if block_stack:
                    block_stack.pop()
                continue

            # Select Case
            m_sel = re.match(r"^Select\s+Case\s+(.+)$", stmt, re.IGNORECASE)
            if m_sel:
                select_counter += 1
                var_name = f"__sel_{select_counter}"
                emit(f"{var_name} = {_transpile_expr(m_sel.group(1), known_funcs, zero_arg_funcs)}")
                block_stack.append(("select_first", var_name))
                continue

            m_case_else = re.match(r"^Case\s+Else\s*$", stmt, re.IGNORECASE)
            if m_case_else:
                if block_stack and block_stack[-1][0] == "select_arm":
                    indent = max(0, indent - 1)
                emit("else:")
                indent += 1
                if block_stack:
                    block_stack[-1] = ("select_arm", block_stack[-1][1])
                continue

            m_case = re.match(r"^Case\s+(.+)$", stmt, re.IGNORECASE)
            if m_case and block_stack and block_stack[-1][0].startswith("select"):
                var_name = block_stack[-1][1]
                is_first = block_stack[-1][0] == "select_first"
                if not is_first:
                    indent = max(0, indent - 1)
                vals = [_transpile_expr(v, known_funcs, zero_arg_funcs) for v in _split_top_commas(m_case.group(1))]
                cond = " or ".join(f"({var_name} == {v})" for v in vals)
                emit(f"{'if' if is_first else 'elif'} {cond}:")
                indent += 1
                block_stack[-1] = ("select_arm", var_name)
                continue

            if u == "END SELECT":
                if block_stack and block_stack[-1][0] == "select_arm":
                    indent = max(0, indent - 1)
                if block_stack:
                    block_stack.pop()
                continue

            # For ... Next
            m_for = re.match(
                r"^For\s+([A-Za-z_]\w*)\s*=\s*(.+?)\s+To\s+(.+?)(?:\s+Step\s+(.+))?$",
                stmt,
                re.IGNORECASE,
            )
            if m_for:
                v = m_for.group(1)
                s_expr = _transpile_expr(m_for.group(2), known_funcs, zero_arg_funcs)
                e_expr = _transpile_expr(m_for.group(3), known_funcs, zero_arg_funcs)
                step_expr = _transpile_expr(m_for.group(4), known_funcs, zero_arg_funcs) if m_for.group(4) else "1"
                emit(f"for {v} in range(int({s_expr}), int({e_expr}) + (1 if int({step_expr}) >= 0 else -1), int({step_expr})):")
                indent += 1
                emit("_check_stop()")
                block_stack.append(("for", None))
                continue

            if u == "NEXT" or u.startswith("NEXT "):
                indent = max(0, indent - 1)
                if block_stack:
                    block_stack.pop()
                continue

            # While ... Wend
            m_while = re.match(r"^While\s+(.+)$", stmt, re.IGNORECASE)
            if m_while:
                cond = _transpile_expr(m_while.group(1), known_funcs, zero_arg_funcs)
                emit(f"while {cond}:")
                indent += 1
                emit("_check_stop()")
                block_stack.append(("while", None))
                continue

            if u == "WEND":
                indent = max(0, indent - 1)
                if block_stack:
                    block_stack.pop()
                continue

            # Do [While|Until cond] ... Loop [While|Until cond]
            m_do = re.match(r"^Do(?:\s+(While|Until)\s+(.+))?$", stmt, re.IGNORECASE)
            if m_do:
                kw = m_do.group(1)
                cond_raw = m_do.group(2)
                if kw and cond_raw:
                    cond = _transpile_expr(cond_raw, known_funcs, zero_arg_funcs)
                    if kw.lower() == "until":
                        cond = f"not ({cond})"
                    emit(f"while {cond}:")
                else:
                    emit("while True:")
                indent += 1
                emit("_check_stop()")
                block_stack.append(("do", None))
                continue

            m_loop = re.match(r"^Loop(?:\s+(While|Until)\s+(.+))?$", stmt, re.IGNORECASE)
            if m_loop:
                kw = m_loop.group(1)
                cond_raw = m_loop.group(2)
                if kw and cond_raw:
                    cond = _transpile_expr(cond_raw, known_funcs, zero_arg_funcs)
                    if kw.lower() == "while":
                        emit(f"if not ({cond}): break")
                    else:
                        emit(f"if ({cond}): break")
                indent = max(0, indent - 1)
                if block_stack:
                    block_stack.pop()
                continue

            _emit_simple_stmt(stmt, emit, known_funcs, zero_arg_funcs, current_func_name)

    return "\n".join(_hoist_top_level_defs(py_lines))


def _hoist_top_level_defs(py_lines: List[str]) -> List[str]:
    """Hoist top-level `def ...` blocks before module-level code (matching VBScript Sub/Function hoisting)."""
    defs: List[str] = []
    main: List[str] = []
    i = 0
    n = len(py_lines)
    while i < n:
        ln = py_lines[i]
        if ln.startswith("def "):
            defs.append(ln)
            i += 1
            while i < n and (py_lines[i].startswith("    ") or py_lines[i] == ""):
                defs.append(py_lines[i])
                i += 1
        else:
            main.append(ln)
            i += 1
    return defs + main


def _emit_simple_stmt(
    stmt: str,
    emit: Callable[[str], None],
    known_funcs: Set[str],
    zero_arg_funcs: Set[str],
    current_func_name: Optional[str],
) -> None:
    # Assignment: lhs = rhs (lhs is identifier, arr(idx), or obj.prop)
    m_assign = re.match(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*|\([^)]*\))?)\s*=\s*(.+)$", stmt)
    if m_assign:
        lhs = m_assign.group(1).strip()
        rhs = _transpile_expr(m_assign.group(2), known_funcs, zero_arg_funcs)
        if current_func_name and lhs.lower() == current_func_name.lower():
            emit(f"__ret_{current_func_name} = {rhs}")
            return
        m_arr = re.match(r"^([A-Za-z_]\w*)\(([^)]+)\)$", lhs)
        if m_arr and lhs.split("(")[0] not in known_funcs:
            idxs = _transpile_expr(m_arr.group(2), known_funcs, zero_arg_funcs)
            emit(f"{m_arr.group(1)}.set(({idxs},), {rhs})")
            return
        emit(f"{lhs} = {rhs}")
        return

    # Call statement: "Call Foo(a, b)" or "Foo a, b" or "DL.AddComment ..."
    s = re.sub(r"^Call\s+", "", stmt, flags=re.IGNORECASE).strip()
    m_call = re.match(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)(?:\s+(.*)|\((.*)\))?$", s)
    if m_call:
        target = m_call.group(1)
        args_str = m_call.group(2) if m_call.group(2) is not None else (m_call.group(3) or "")
        args_str = args_str.strip()
        if args_str:
            args = [_transpile_expr(a, known_funcs, zero_arg_funcs) for a in _split_top_commas(args_str)]
            emit(f"{target}({', '.join(args)})")
        else:
            emit(f"{target}()")
        return

    emit(_transpile_expr(stmt, known_funcs, zero_arg_funcs))


def _split_top_commas(text: str) -> List[str]:
    parts: List[str] = []
    cur: List[str] = []
    depth = 0
    in_str = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == '"':
            if in_str and i + 1 < len(text) and text[i + 1] == '"':
                cur.append('""')
                i += 2
                continue
            in_str = not in_str
        elif not in_str:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif ch == "," and depth == 0:
                parts.append("".join(cur))
                cur = []
                i += 1
                continue
        cur.append(ch)
        i += 1
    if cur:
        parts.append("".join(cur))
    return parts


def _split_colons(line: str) -> List[str]:
    parts: List[str] = []
    cur: List[str] = []
    in_str = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            if in_str and i + 1 < len(line) and line[i + 1] == '"':
                cur.append('""')
                i += 2
                continue
            in_str = not in_str
        elif ch == ":" and not in_str:
            parts.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    if cur:
        parts.append("".join(cur))
    return parts
