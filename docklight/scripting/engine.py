"""ScriptEngine: executes VBScript (.pts) or Python (.py) scripts with DL_OnSend/DL_OnReceive event hooks."""

from __future__ import annotations

import queue
import threading
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from .debug_object import DebugObject
from .dl_object import DLObject, ScriptStoppedException
from .file_io import FileInputObject, FileOutputObject
from .vbscript_transpiler import build_vbs_builtins, preprocess_includes, transpile_vbscript


class ScriptEngine:
    def __init__(self, host: Any) -> None:
        self._host = host
        self.dl = DLObject(host)
        self.debug = DebugObject(
            print_cb=lambda msg: host.add_comment(msg, False, False),
            break_cb=self.pause_break,
        )
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._paused = False
        self._env: Dict[str, Any] = {}
        self._on_send_fn: Optional[Callable[[], None]] = None
        self._on_recv_fn: Optional[Callable[[], None]] = None
        self._event_queue: queue.Queue = queue.Queue()
        self.on_finished: Optional[Callable[[Optional[str]], None]] = None

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    def start(self, code: str, script_dir: str = ".", is_python: bool = False) -> None:
        if self._running:
            if self._paused:
                self.resume()
            return

        self.dl._stop_requested = False
        self.dl._paused_in_break = False
        self._paused = False
        self._running = True

        while not self._event_queue.empty():
            try:
                self._event_queue.get_nowait()
            except queue.Empty:
                break

        # Unlimited FileInput / FileOutput objects (FileInput, FileInput2..FileInput16, etc.)
        file_objs: Dict[str, Any] = {
            "FileInput": FileInputObject(self._host.show_file_open_dialog),
            "FileOutput": FileOutputObject(self._host.show_file_save_dialog),
        }
        for i in range(2, 17):
            file_objs[f"FileInput{i}"] = FileInputObject(self._host.show_file_open_dialog)
            file_objs[f"FileOutput{i}"] = FileOutputObject(self._host.show_file_save_dialog)

        self._env = build_vbs_builtins(self.dl, self.debug, file_objs)
        self._on_send_fn = None
        self._on_recv_fn = None

        # Hook _check_stop to also drain OnSend / OnReceive events!
        orig_check = self.dl._check_stop

        def check_and_dispatch() -> None:
            orig_check()
            self._drain_events()

        self.dl._check_stop = check_and_dispatch  # type: ignore
        self._env["_check_stop"] = check_and_dispatch

        def runner() -> None:
            err_msg: Optional[str] = None
            try:
                expanded = preprocess_includes(code, script_dir)
                if is_python or expanded.lstrip().startswith("#python"):
                    py_src = expanded
                else:
                    py_src = transpile_vbscript(expanded)

                compiled = compile(py_src, "<docklight_script>", "exec")
                exec(compiled, self._env)
                self._on_send_fn = self._env.get("DL_OnSend")
                self._on_recv_fn = self._env.get("DL_OnReceive")
            except ScriptStoppedException:
                pass
            except Exception as exc:
                err_msg = f"Script Error: {exc}"
            finally:
                for fo in file_objs.values():
                    try:
                        if hasattr(fo, "CloseFile"):
                            fo.CloseFile()
                    except Exception:
                        pass
                self._running = False
                self._paused = False
                self._on_send_fn = None
                self._on_recv_fn = None
                if self.on_finished:
                    self.on_finished(err_msg)

        self._thread = threading.Thread(target=runner, daemon=True)
        self._thread.start()

    def _drain_events(self) -> None:
        while not self._event_queue.empty():
            try:
                kind, payload = self._event_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "RECV" and callable(self._env.get("DL_OnReceive")):
                data, name, idx, ch_no, dt = payload
                self.dl._onrecv_data = data
                self.dl._onrecv_name = name
                self.dl._onrecv_index = idx
                self.dl._onrecv_channel = ch_no
                self.dl._onrecv_dt = dt
                self._env["DL_OnReceive"]()

    def invoke_on_send_sync(self, data: bytes, name: str, index: int) -> bytes:
        """Called synchronously before transmitting a Send Sequence when script is running."""
        if not self._running or not callable(self._env.get("DL_OnSend")):
            return data
        self.dl._onsend_data = bytearray(data)
        self.dl._onsend_name = name
        self.dl._onsend_index = index
        try:
            self._env["DL_OnSend"]()
        except ScriptStoppedException:
            return b""
        except Exception as exc:
            self._host.add_comment(f"DL_OnSend Error: {exc}", False, True)
        return bytes(self.dl._onsend_data)

    def enqueue_on_receive(self, data: bytes, name: str, index: int, channel_no: int, dt: datetime) -> None:
        if self._running:
            self._event_queue.put(("RECV", (data, name, index, channel_no, dt)))

    def pause_break(self) -> None:
        if self._running:
            self._paused = True
            self.dl._paused_in_break = True

    def resume(self) -> None:
        self._paused = False
        self.dl._paused_in_break = False

    def stop(self) -> None:
        self.dl._stop_requested = True
        self.dl._paused_in_break = False
        self._paused = False
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        self._running = False
