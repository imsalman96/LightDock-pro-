"""Docklight Scripting (Unlimited Edition) Main Window — full 5-section UI + thread-safe host."""

from __future__ import annotations

import copy
import html
import json
import os
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QTextCharFormat, QTextCursor
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..channels import ChannelManager, ChannelStatus, list_available_ports
from ..checksum import apply_checksum_to_bytes
from ..logger import CommunicationLogger
from ..matcher import ReceiveMatcher, expand_comment_macros
from ..models import (
    CommMode,
    ContentsFilter,
    ExpertOptions,
    FlowControl,
    ProgramOptions,
    ProjectConfig,
    ReceiveSequence,
    SendSequence,
    TokenKind,
)
from ..project_io import (
    find_paired_auto_script,
    find_paired_project_for_script,
    import_sequences_from_project,
    load_program_options,
    load_project,
    load_script,
    save_program_options,
    save_project,
    save_script,
)
from ..scripting import ScriptEngine
from ..sequence_parser import (
    extract_wildcard_groups,
    format_bytes,
    format_tokens,
    parse_raw_bytes,
    tokens_to_bytes_with_params,
)
from .find_dialog import FindSequenceDialog
from .logging_dialog import StartLoggingDialog
from .options_dialog import ExpertOptionsDialog, OptionsDialog
from .param_dialog import SendParamDialog
from .project_settings_dialog import ProjectSettingsDialog
from .sequence_dialog import EditReceiveSequenceDialog, EditSendSequenceDialog


class _UiBridge(QObject):
    """Signals for marshaling background channel/script events onto the Qt GUI thread."""
    data_received = Signal(int, bytes)
    channel_error = Signal(int, str)
    channel_status = Signal(int, int)
    comment_added = Signal(str, bool, bool)
    clear_comm = Signal()
    script_finished = Signal(object)
    user_output_req = Signal(str, bool, bool)
    window_layout_req = Signal(str)
    ui_call_req = Signal(object, object, object)  # (fn, result_holder, done_event)


class DocklightMainWindow(QMainWindow):
    def __init__(self, close_on_script_end: bool = False) -> None:
        super().__init__()
        self.setWindowTitle("Docklight Scripting V2.4 — Unlimited Edition (No Restrictions)")
        self.resize(1280, 820)

        self._close_on_script_end = close_on_script_end
        self.project = ProjectConfig()
        self.options = ProgramOptions()
        self.expert = ExpertOptions()
        self.project_path: Optional[str] = None
        self.script_path: Optional[str] = None
        self._last_dialog_dir: str = str(Path.cwd())

        self.logger = CommunicationLogger()
        self.matcher = ReceiveMatcher()
        self._receive_comments_buf: List[str] = []
        self._last_dir_channel: Optional[int] = None
        self._last_data_time: float = time.perf_counter()
        self._last_clock_ts_time: float = time.perf_counter()
        self._pending_ts_after_comment: bool = False

        # Snapshot mode
        self._snapshot_active: bool = False
        self._snapshot_triggered: bool = False
        self._snapshot_pre_buf: Deque[Tuple[str, bytes, int]] = deque(maxlen=200)
        self._snapshot_post_count: int = 0

        # Keyboard console
        self._keyboard_console: bool = False

        # Manual RTS/DTR state
        self._rts_state: bool = True
        self._dtr_state: bool = True

        # Repeat timers for Send Sequences
        self._repeat_timers: Dict[int, QTimer] = {}

        # Side channel tags
        self._side_tags: Dict[int, str] = {}

        # Clipboard for sequence cut/copy/paste
        self._seq_clipboard: Optional[Tuple[str, dict]] = None

        # Bridge
        self._bridge = _UiBridge()
        self._bridge.data_received.connect(self._on_data_ui)
        self._bridge.channel_error.connect(self._on_error_ui)
        self._bridge.channel_status.connect(self._on_status_ui)
        self._bridge.comment_added.connect(self._append_comment_ui)
        self._bridge.clear_comm.connect(self._clear_comm_windows_ui)
        self._bridge.script_finished.connect(self._on_script_finished_ui)
        self._bridge.user_output_req.connect(self._set_user_output_ui)
        self._bridge.window_layout_req.connect(self._set_window_layout_ui)
        self._bridge.ui_call_req.connect(self._handle_ui_call)

        self.channel_mgr = ChannelManager(
            on_data=lambda ch, d: self._bridge.data_received.emit(ch, d),
            on_error=lambda ch, m: self._bridge.channel_error.emit(ch, m),
            on_status=lambda ch, st: self._bridge.channel_status.emit(ch, int(st)),
        )
        self.script_engine = ScriptEngine(self)
        self.script_engine.on_finished = lambda err: self._bridge.script_finished.emit(err)

        self._build_menus_and_toolbar()
        self._build_central_ui()
        self._build_statusbar()
        self._refresh_sequence_tables()
        self._update_status_bar()

        # Poll handshake LEDs when communicating
        self._last_hs_mask: int = 0
        self._hs_timer = QTimer(self)
        self._hs_timer.timeout.connect(self._poll_handshake_leds)
        self._hs_timer.start(150)

        # Clock timestamp timer
        self._clk_timer = QTimer(self)
        self._clk_timer.timeout.connect(self._check_clock_timestamp)
        self._clk_timer.start(250)

    # =========================================================================
    # UI Construction
    # =========================================================================

    def _build_menus_and_toolbar(self) -> None:
        mb = self.menuBar()

        # File Menu
        m_file = mb.addMenu("&File")
        self.act_new_proj = self._make_act("&New Project", "Ctrl+N", self.new_project)
        self.act_open_proj = self._make_act("&Open Project...", "Ctrl+O", self.open_project_dialog)
        self.act_import_seq = self._make_act("&Import Sequence List...", "", self.import_sequence_list)
        self.act_save_proj = self._make_act("&Save Project", "Ctrl+S", self.save_project_action)
        self.act_save_proj_as = self._make_act("Save Project &As...", "", self.save_project_as)
        self.act_export_comm = self._make_act("Save &Communication As...", "", self.export_comm_window)
        self.act_print_proj = self._make_act("Print Pro&ject...", "", self.print_project)
        self.act_print_comm = self._make_act("&Print Communication...", "Ctrl+P", self.print_communication)
        self.act_exit = self._make_act("E&xit", "", self.close)
        for a in (
            self.act_new_proj, self.act_open_proj, self.act_import_seq, None,
            self.act_save_proj, self.act_save_proj_as, self.act_export_comm, None,
            self.act_print_proj, self.act_print_comm, None, self.act_exit
        ):
            m_file.addSeparator() if a is None else m_file.addAction(a)

        # Edit Menu
        m_edit = mb.addMenu("&Edit")
        self.act_swap_lists = self._make_act("S&wap Send and Receive Sequence Lists", "", self.swap_sequence_lists)
        self.act_find = self._make_act("&Find Sequence in Communication Window...", "Ctrl+F", self.find_sequence_dialog)
        self.act_clear_comm = self._make_act("&Clear Communication Window", "Ctrl+W", self.clear_comm_windows)
        self.act_copy_comm = self._make_act("&Copy Communication Data", "", self.copy_comm_window)
        for a in (self.act_swap_lists, None, self.act_find, self.act_clear_comm, self.act_copy_comm):
            m_edit.addSeparator() if a is None else m_edit.addAction(a)

        # Run Menu
        m_run = mb.addMenu("&Run")
        self.act_start_comm = self._make_act("&Start Communication", "F5", self.start_communication)
        self.act_stop_comm = self._make_act("S&top Communication", "F6", self.stop_communication)
        m_run.addAction(self.act_start_comm)
        m_run.addAction(self.act_stop_comm)

        # Tools Menu
        m_tools = mb.addMenu("&Tools")
        self.act_start_log = self._make_act("Start Communication &Logging...", "F2", self.start_logging_dialog)
        self.act_stop_log = self._make_act("Stop Communication Lo&gging", "F3", self.stop_logging)
        self.act_start_snap = self._make_act("Start &Snapshot Mode", "", self.start_snapshot_mode)
        self.act_stop_snap = self._make_act("Stop Sn&apshot Mode", "", self.stop_snapshot_mode)
        self.act_kbd_on = self._make_act("&Keyboard Console On", "Ctrl+F5", lambda: self.set_keyboard_console(True))
        self.act_kbd_off = self._make_act("Keyboard Console &Off", "Ctrl+F6", lambda: self.set_keyboard_console(False))
        self.act_min_doc = self._make_act("Minimize/Restore &Documentation & Script", "F12", self.toggle_doc_area)
        self.act_min_seq = self._make_act("Minimize/Restore &Sequence Lists", "Shift+F12", self.toggle_seq_area)
        self.act_proj_settings = self._make_act("&Project Settings...", "", self.open_project_settings)
        self.act_options = self._make_act("&Options...", "", self.open_options)
        self.act_expert = self._make_act("&Expert Options...", "", self.open_expert_options)
        for a in (
            self.act_start_log, self.act_stop_log, None,
            self.act_start_snap, self.act_stop_snap, None,
            self.act_kbd_on, self.act_kbd_off, None,
            self.act_min_doc, self.act_min_seq, None,
            self.act_proj_settings, self.act_options, self.act_expert
        ):
            m_tools.addSeparator() if a is None else m_tools.addAction(a)

        # Scripting Menu
        m_scr = mb.addMenu("&Scripting")
        self.act_run_script = self._make_act("&Run / Continue Script", "Shift+F5", self.run_or_continue_script)
        self.act_stop_script = self._make_act("&Stop Script", "Shift+F6", self.stop_script)
        self.act_break_script = self._make_act("&Break Script", "Shift+F7", self.break_script)
        self.act_new_script = self._make_act("&New Script", "", self.new_script)
        self.act_open_script = self._make_act("&Open Script...", "", self.open_script_dialog)
        self.act_save_script = self._make_act("&Save Script", "Ctrl+T", self.save_script_action)
        self.act_save_script_as = self._make_act("Save Script &As...", "", self.save_script_as)
        for a in (
            self.act_run_script, self.act_break_script, self.act_stop_script, None,
            self.act_new_script, self.act_open_script, self.act_save_script, self.act_save_script_as
        ):
            m_scr.addSeparator() if a is None else m_scr.addAction(a)

        # Help Menu
        m_help = mb.addMenu("&Help")
        m_help.addAction(self._make_act("&Load Built-in Sample (UDP PingPong)...", "", self.load_sample_pingpong))
        m_help.addAction(self._make_act("&About Docklight Unlimited...", "", self.show_about))

        # Ctrl+Tab to toggle between ASCII, HEX, Decimal, Binary tabs (Manual 12.2)
        act_cycle_tab = QAction(self)
        act_cycle_tab.setShortcut(QKeySequence("Ctrl+Tab"))
        act_cycle_tab.triggered.connect(lambda: self.comm_tabs.setCurrentIndex((self.comm_tabs.currentIndex() + 1) % self.comm_tabs.count()))
        self.addAction(act_cycle_tab)

        # Toolbar
        tb = QToolBar("Main Toolbar")
        tb.setMovable(False)
        self.addToolBar(tb)
        for a in (
            self.act_new_proj, self.act_open_proj, self.act_save_proj, None,
            self.act_start_comm, self.act_stop_comm, None,
            self.act_start_log, self.act_stop_log, None,
            self.act_start_snap, self.act_kbd_on, None,
            self.act_clear_comm, self.act_find, None,
            self.act_proj_settings, self.act_options, None,
            self.act_run_script, self.act_break_script, self.act_stop_script
        ):
            tb.addSeparator() if a is None else tb.addAction(a)

    def _make_act(self, text: str, shortcut: str, slot) -> QAction:
        act = QAction(text, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        act.triggered.connect(slot)
        return act

    def _build_central_ui(self) -> None:
        self.main_splitter = QSplitter(Qt.Horizontal)
        self.setCentralWidget(self.main_splitter)

        # Left Panel: Send Sequences + Receive Sequences
        self.seq_panel = QWidget()
        seq_layout = QVBoxLayout(self.seq_panel)
        seq_layout.setContentsMargins(4, 4, 4, 4)
        self.seq_splitter = QSplitter(Qt.Vertical)
        seq_layout.addWidget(self.seq_splitter)

        # Send Sequences Box
        send_box = QWidget()
        vs = QVBoxLayout(send_box)
        vs.setContentsMargins(0, 0, 0, 0)
        sh = QHBoxLayout()
        sh.addWidget(QLabel("<b>Send Sequences</b>"))
        self.btn_send_lock = QPushButton("🔒 Reorder")
        self.btn_send_lock.setCheckable(True)
        self.btn_send_lock.setToolTip("Unlock to reorder Send Sequences via drag & drop")
        self.btn_send_lock.toggled.connect(self._toggle_send_reorder)
        btn_add_send = QPushButton("+ New")
        btn_add_send.clicked.connect(lambda: self._edit_send_sequence(-1))
        sh.addStretch()
        sh.addWidget(self.btn_send_lock)
        sh.addWidget(btn_add_send)
        vs.addLayout(sh)

        self.send_table = QTableWidget(0, 4)
        self.send_table.setHorizontalHeaderLabels(["Send", "Name", "Sequence", "Repeat"])
        self.send_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.send_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Interactive)
        self.send_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.send_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.send_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.send_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.send_table.doubleClicked.connect(self._on_send_double_click)
        self.send_table.itemSelectionChanged.connect(self._on_send_selected)
        self.send_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.send_table.customContextMenuRequested.connect(self._send_context_menu)
        self.send_table.installEventFilter(self)
        vs.addWidget(self.send_table)
        self.seq_splitter.addWidget(send_box)

        # Receive Sequences Box
        recv_box = QWidget()
        vr = QVBoxLayout(recv_box)
        vr.setContentsMargins(0, 0, 0, 0)
        rh = QHBoxLayout()
        rh.addWidget(QLabel("<b>Receive Sequences</b>"))
        self.btn_recv_lock = QPushButton("🔒 Reorder")
        self.btn_recv_lock.setCheckable(True)
        self.btn_recv_lock.toggled.connect(self._toggle_recv_reorder)
        btn_add_recv = QPushButton("+ New")
        btn_add_recv.clicked.connect(lambda: self._edit_recv_sequence(-1))
        rh.addStretch()
        rh.addWidget(self.btn_recv_lock)
        rh.addWidget(btn_add_recv)
        vr.addLayout(rh)

        self.recv_table = QTableWidget(0, 4)
        self.recv_table.setHorizontalHeaderLabels(["Active", "Name", "Sequence", "Action"])
        self.recv_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.recv_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Interactive)
        self.recv_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.recv_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.recv_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.recv_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.recv_table.doubleClicked.connect(self._on_recv_double_click)
        self.recv_table.itemSelectionChanged.connect(self._on_recv_selected)
        self.recv_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.recv_table.customContextMenuRequested.connect(self._recv_context_menu)
        vr.addWidget(self.recv_table)
        self.seq_splitter.addWidget(recv_box)

        self.main_splitter.addWidget(self.seq_panel)

        # Right Panel: Communication Window + Documentation/Script
        self.right_splitter = QSplitter(Qt.Vertical)

        # Communication Window Tabs
        self.comm_tabs = QTabWidget()
        self.comm_views: Dict[str, QTextEdit] = {}
        for rep, label in (("A", "ASCII"), ("H", "HEX"), ("D", "Decimal"), ("B", "Binary")):
            te = QTextEdit()
            te.setReadOnly(True)
            te.setFont(QFont(self.options.font_family, self.options.font_size))
            te.installEventFilter(self)
            self.comm_views[rep] = te
            self.comm_tabs.addTab(te, label)
        self.right_splitter.addWidget(self.comm_tabs)

        # Bottom Area: Documentation & Script & User Output
        self.doc_script_tabs = QTabWidget()

        # Documentation Tab
        doc_w = QWidget()
        vd = QVBoxLayout(doc_w)
        vd.setContentsMargins(4, 4, 4, 4)
        dh = QHBoxLayout()
        self.doc_label = QLabel("<b>Project Documentation</b>")
        self.btn_doc_lock = QPushButton("🔒 Locked")
        self.btn_doc_lock.setCheckable(True)
        self.btn_doc_lock.toggled.connect(self._toggle_doc_lock)
        dh.addWidget(self.doc_label)
        dh.addStretch()
        dh.addWidget(self.btn_doc_lock)
        vd.addLayout(dh)
        self.doc_edit = QTextEdit()
        self.doc_edit.setReadOnly(True)
        self.doc_edit.textChanged.connect(self._on_doc_text_changed)
        vd.addWidget(self.doc_edit)
        self._doc_target: Tuple[str, int] = ("project", -1)
        self._doc_loading = False
        self.doc_script_tabs.addTab(doc_w, "Documentation")

        # Script Tab
        scr_w = QWidget()
        vs_scr = QVBoxLayout(scr_w)
        vs_scr.setContentsMargins(4, 4, 4, 4)
        sh_scr = QHBoxLayout()
        sh_scr.addWidget(QLabel("<b>Script Editor (VBScript / #python)</b>"))
        self.lbl_script_status = QLabel("Idle")
        btn_open_s = QPushButton("Open")
        btn_open_s.clicked.connect(self.open_script_dialog)
        btn_save_s = QPushButton("Save")
        btn_save_s.clicked.connect(self.save_script_action)
        btn_run_s = QPushButton("▶ Run")
        btn_run_s.clicked.connect(self.run_or_continue_script)
        btn_brk_s = QPushButton("⏸ Break")
        btn_brk_s.clicked.connect(self.break_script)
        btn_stp_s = QPushButton("⏹ Stop")
        btn_stp_s.clicked.connect(self.stop_script)
        sh_scr.addStretch()
        sh_scr.addWidget(self.lbl_script_status)
        sh_scr.addWidget(btn_open_s)
        sh_scr.addWidget(btn_save_s)
        sh_scr.addWidget(btn_run_s)
        sh_scr.addWidget(btn_brk_s)
        sh_scr.addWidget(btn_stp_s)
        vs_scr.addLayout(sh_scr)

        self.script_edit = QPlainTextEdit()
        self.script_edit.setFont(QFont("Consolas", 10))
        self.script_edit.setPlaceholderText(
            "' Write Docklight VBScript here (or start with #python for native Python)...\n"
            "DL.ClearCommWindows\n"
            "DL.AddComment \"Hello from Docklight Unlimited!\""
        )
        vs_scr.addWidget(self.script_edit)
        self.doc_script_tabs.addTab(scr_w, "Script")

        # User Output Tab (hidden until DL.SetUserOutput is called)
        self.user_output_edit = QTextEdit()
        self.user_output_edit.setReadOnly(True)
        self._user_output_tab_idx: Optional[int] = None

        self.right_splitter.addWidget(self.doc_script_tabs)
        self.right_splitter.setSizes([500, 240])

        self.main_splitter.addWidget(self.right_splitter)
        self.main_splitter.setSizes([420, 860])

    def _build_statusbar(self) -> None:
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.lbl_comm_status = QLabel("Stopped")
        self.lbl_ch_info = QLabel("COM1: 9600,8,N,1")
        self.lbl_kbd = QLabel("")
        sb.addWidget(self.lbl_comm_status, 1)
        sb.addWidget(self.lbl_ch_info, 1)
        sb.addWidget(self.lbl_kbd)

        # Handshake LEDs
        self.btn_rts = QPushButton("RTS")
        self.btn_dtr = QPushButton("DTR")
        self.btn_rts.setFixedWidth(42)
        self.btn_dtr.setFixedWidth(42)
        self.btn_rts.clicked.connect(self._toggle_rts)
        self.btn_dtr.clicked.connect(self._toggle_dtr)
        sb.addPermanentWidget(self.btn_rts)
        sb.addPermanentWidget(self.btn_dtr)

        self.led_cts = QLabel("CTS")
        self.led_dsr = QLabel("DSR")
        self.led_dcd = QLabel("DCD")
        self.led_ri = QLabel("RI")
        for lbl in (self.led_cts, self.led_dsr, self.led_dcd, self.led_ri):
            lbl.setStyleSheet("padding: 2px 5px; border: 1px solid #888; background: #ddd;")
            sb.addPermanentWidget(lbl)

    # =========================================================================
    # Event Filter (Space to send, Keyboard Console, Ctrl+Tab)
    # =========================================================================

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.KeyPress:
            key = event.key()
            mods = event.modifiers()
            if obj is self.send_table and key == Qt.Key_Space:
                row = self.send_table.currentRow()
                if 0 <= row < len(self.project.send_sequences):
                    self.send_sequence_by_index(row)
                return True
            if obj is self.send_table and key == Qt.Key_E and (mods & Qt.ControlModifier):
                row = self.send_table.currentRow()
                self._edit_send_sequence(row if 0 <= row < len(self.project.send_sequences) else -1)
                return True
            if obj is self.send_table and key == Qt.Key_Delete:
                self._delete_selected_send()
                return True
            if self._keyboard_console and obj in self.comm_views.values():
                if (mods & Qt.ControlModifier) and key == Qt.Key_V:
                    txt = QApplication.clipboard().text()
                    if txt:
                        self._send_console_bytes(txt.encode("latin-1", errors="replace"))
                    return True
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    self._send_console_bytes(b"\r\n")
                    return True
                if key == Qt.Key_Escape:
                    self._send_console_bytes(b"\x1b")
                    return True
                txt = event.text()
                if txt:
                    self._send_console_bytes(txt.encode("latin-1", errors="replace"))
                    return True
        return super().eventFilter(obj, event)

    def _send_console_bytes(self, data: bytes) -> None:
        if not self.channel_mgr.is_running:
            self.start_communication()
        if self.project.comm_mode == CommMode.SEND_RECEIVE:
            self.send_raw_bytes(data)

    # =========================================================================
    # Sequence Tables & Documentation Area
    # =========================================================================

    def _refresh_sequence_tables(self) -> None:
        # Send Table
        n_s = len(self.project.send_sequences)
        self.send_table.setRowCount(n_s + 1)
        for i, s in enumerate(self.project.send_sequences):
            btn = QPushButton("--->")
            btn.setFixedWidth(48)
            btn.clicked.connect(lambda _=False, idx=i: self.send_sequence_by_index(idx))
            self.send_table.setCellWidget(i, 0, btn)
            self.send_table.setItem(i, 1, QTableWidgetItem(s.name))
            self.send_table.setItem(i, 2, QTableWidgetItem(format_tokens(s.tokens, "A")))
            rep_txt = f"{s.repeat_interval_sec:.2f}s" if s.repeat_enabled else ""
            self.send_table.setItem(i, 3, QTableWidgetItem(rep_txt))
        # Blank row at end
        self.send_table.setCellWidget(n_s, 0, None)
        self.send_table.setItem(n_s, 1, QTableWidgetItem("<Double-click to add>"))
        self.send_table.setItem(n_s, 2, QTableWidgetItem(""))
        self.send_table.setItem(n_s, 3, QTableWidgetItem(""))

        # Receive Table
        n_r = len(self.project.receive_sequences)
        self.recv_table.setRowCount(n_r + 1)
        for i, r in enumerate(self.project.receive_sequences):
            chk = QCheckBox()
            chk.setChecked(r.active)
            chk.toggled.connect(lambda checked, idx=i: self._set_recv_active(idx, checked))
            w = QWidget()
            hl = QHBoxLayout(w)
            hl.setContentsMargins(6, 0, 6, 0)
            hl.addWidget(chk)
            self.recv_table.setCellWidget(i, 0, w)
            self.recv_table.setItem(i, 1, QTableWidgetItem(r.name))
            self.recv_table.setItem(i, 2, QTableWidgetItem(format_tokens(r.tokens, "A")))
            act_parts = []
            if r.action_answer_index is not None:
                act_parts.append(f"Ans[{r.action_answer_index}]")
            if r.action_comment:
                act_parts.append("Comment")
            if r.action_trigger:
                act_parts.append("Trigger")
            if r.action_stop:
                act_parts.append("Stop")
            self.recv_table.setItem(i, 3, QTableWidgetItem(", ".join(act_parts)))
        self.recv_table.setCellWidget(n_r, 0, None)
        self.recv_table.setItem(n_r, 1, QTableWidgetItem("<Double-click to add>"))
        self.recv_table.setItem(n_r, 2, QTableWidgetItem(""))
        self.recv_table.setItem(n_r, 3, QTableWidgetItem(""))

    def _set_recv_active(self, idx: int, active: bool) -> None:
        if 0 <= idx < len(self.project.receive_sequences):
            self.project.receive_sequences[idx].active = active

    def _on_send_double_click(self, index) -> None:
        row = index.row()
        self._edit_send_sequence(row if row < len(self.project.send_sequences) else -1)

    def _on_recv_double_click(self, index) -> None:
        row = index.row()
        self._edit_recv_sequence(row if row < len(self.project.receive_sequences) else -1)

    def _edit_send_sequence(self, idx: int) -> None:
        is_new = idx < 0 or idx >= len(self.project.send_sequences)
        existing = self.project.send_sequences[idx] if not is_new else None
        target_idx = len(self.project.send_sequences) if is_new else idx
        dlg = EditSendSequenceDialog(target_idx, existing, self)
        if dlg.exec() == QDialog.Accepted:
            seq = dlg.to_sequence()
            if is_new:
                self.project.send_sequences.append(seq)
            else:
                self.project.send_sequences[idx] = seq
            self._refresh_sequence_tables()

    def _edit_recv_sequence(self, idx: int) -> None:
        is_new = idx < 0 or idx >= len(self.project.receive_sequences)
        existing = self.project.receive_sequences[idx] if not is_new else None
        target_idx = len(self.project.receive_sequences) if is_new else idx
        send_names = [s.name for s in self.project.send_sequences]
        dlg = EditReceiveSequenceDialog(target_idx, send_names, existing, self)
        if dlg.exec() == QDialog.Accepted:
            seq = dlg.to_sequence()
            if is_new:
                self.project.receive_sequences.append(seq)
            else:
                self.project.receive_sequences[idx] = seq
            self._refresh_sequence_tables()

    def _toggle_send_reorder(self, unlocked: bool) -> None:
        self.btn_send_lock.setText("🔓 Unlocked" if unlocked else "🔒 Reorder")
        self.send_table.setDragDropMode(QTableWidget.InternalMove if unlocked else QTableWidget.NoDragDrop)

    def _toggle_recv_reorder(self, unlocked: bool) -> None:
        self.btn_recv_lock.setText("🔓 Unlocked" if unlocked else "🔒 Reorder")
        self.recv_table.setDragDropMode(QTableWidget.InternalMove if unlocked else QTableWidget.NoDragDrop)

    def _send_context_menu(self, pos) -> None:
        row = self.send_table.rowAt(pos.y())
        menu = QMenu(self)
        if 0 <= row < len(self.project.send_sequences):
            menu.addAction("Send Sequence", lambda: self.send_sequence_by_index(row))
            menu.addAction("Edit...", lambda: self._edit_send_sequence(row))
            if row > 0:
                menu.addAction("Move Up", lambda: self._move_seq("send", row, -1))
            if row < len(self.project.send_sequences) - 1:
                menu.addAction("Move Down", lambda: self._move_seq("send", row, 1))
            menu.addAction("Copy", lambda: self._copy_seq("send", row))
            menu.addAction("Delete", lambda: self._delete_send(row))
        if self._seq_clipboard:
            menu.addAction("Paste", lambda: self._paste_seq("send"))
        menu.addAction("New Send Sequence...", lambda: self._edit_send_sequence(-1))
        menu.exec(self.send_table.viewport().mapToGlobal(pos))

    def _recv_context_menu(self, pos) -> None:
        row = self.recv_table.rowAt(pos.y())
        menu = QMenu(self)
        if 0 <= row < len(self.project.receive_sequences):
            menu.addAction("Edit...", lambda: self._edit_recv_sequence(row))
            if row > 0:
                menu.addAction("Move Up", lambda: self._move_seq("recv", row, -1))
            if row < len(self.project.receive_sequences) - 1:
                menu.addAction("Move Down", lambda: self._move_seq("recv", row, 1))
            menu.addAction("Copy", lambda: self._copy_seq("recv", row))
            menu.addAction("Delete", lambda: self._delete_recv(row))
        if self._seq_clipboard:
            menu.addAction("Paste", lambda: self._paste_seq("recv"))
        menu.addAction("New Receive Sequence...", lambda: self._edit_recv_sequence(-1))
        menu.exec(self.recv_table.viewport().mapToGlobal(pos))

    def _move_seq(self, kind: str, row: int, delta: int) -> None:
        lst = self.project.send_sequences if kind == "send" else self.project.receive_sequences
        new_row = row + delta
        if 0 <= row < len(lst) and 0 <= new_row < len(lst):
            lst[row], lst[new_row] = lst[new_row], lst[row]
            self._refresh_sequence_tables()

    def _copy_seq(self, kind: str, row: int) -> None:
        if kind == "send":
            self._seq_clipboard = ("send", self.project.send_sequences[row].to_dict())
        else:
            self._seq_clipboard = ("recv", self.project.receive_sequences[row].to_dict())

    def _paste_seq(self, target_kind: str) -> None:
        if not self._seq_clipboard:
            return
        _, data = self._seq_clipboard
        if target_kind == "send":
            self.project.send_sequences.append(SendSequence.from_dict(copy.deepcopy(data)))
        else:
            self.project.receive_sequences.append(ReceiveSequence.from_dict(copy.deepcopy(data)))
        self._refresh_sequence_tables()

    def _delete_send(self, row: int) -> None:
        if 0 <= row < len(self.project.send_sequences):
            self.project.send_sequences.pop(row)
            self._refresh_sequence_tables()

    def _delete_selected_send(self) -> None:
        self._delete_send(self.send_table.currentRow())

    def _delete_recv(self, row: int) -> None:
        if 0 <= row < len(self.project.receive_sequences):
            self.project.receive_sequences.pop(row)
            self._refresh_sequence_tables()

    def _on_send_selected(self) -> None:
        row = self.send_table.currentRow()
        if 0 <= row < len(self.project.send_sequences):
            self._load_doc("send", row)
        else:
            self._load_doc("project", -1)

    def _on_recv_selected(self) -> None:
        row = self.recv_table.currentRow()
        if 0 <= row < len(self.project.receive_sequences):
            self._load_doc("recv", row)
        else:
            self._load_doc("project", -1)

    def _load_doc(self, kind: str, idx: int) -> None:
        self._doc_loading = True
        self._doc_target = (kind, idx)
        if kind == "send" and 0 <= idx < len(self.project.send_sequences):
            self.doc_label.setText(f"<b>Send Sequence Documentation: {self.project.send_sequences[idx].name}</b>")
            self.doc_edit.setPlainText(self.project.send_sequences[idx].documentation)
        elif kind == "recv" and 0 <= idx < len(self.project.receive_sequences):
            self.doc_label.setText(f"<b>Receive Sequence Documentation: {self.project.receive_sequences[idx].name}</b>")
            self.doc_edit.setPlainText(self.project.receive_sequences[idx].documentation)
        else:
            self.doc_label.setText("<b>Project Documentation</b>")
            self.doc_edit.setPlainText(self.project.documentation)
        self._doc_loading = False

    def _on_doc_text_changed(self) -> None:
        if self._doc_loading:
            return
        kind, idx = self._doc_target
        txt = self.doc_edit.toPlainText()
        if kind == "send" and 0 <= idx < len(self.project.send_sequences):
            self.project.send_sequences[idx].documentation = txt
        elif kind == "recv" and 0 <= idx < len(self.project.receive_sequences):
            self.project.receive_sequences[idx].documentation = txt
        else:
            self.project.documentation = txt

    def _toggle_doc_lock(self, unlocked: bool) -> None:
        self.btn_doc_lock.setText("🔓 Unlocked" if unlocked else "🔒 Locked")
        self.doc_edit.setReadOnly(not unlocked)

    # =========================================================================
    # Communication & Sending
    # =========================================================================

    def start_communication(self) -> None:
        if self.channel_mgr.is_running:
            return
        self.matcher.reset()
        self._last_dir_channel = None
        ok = self.channel_mgr.start(self.project, self.expert)
        if ok:
            self._start_repeat_timers()
            # Manual 5.7: if paired _auto.pts is open and not running, start it
            if self.project_path and find_paired_auto_script(self.project_path) and not self.script_engine.is_running:
                if self.script_edit.toPlainText().strip():
                    self.run_or_continue_script()
        self._update_status_bar()

    def stop_communication(self) -> None:
        self._stop_repeat_timers()
        self._snapshot_active = False
        self.channel_mgr.stop()
        self._update_status_bar()

    def _start_repeat_timers(self) -> None:
        self._stop_repeat_timers()
        for idx, seq in enumerate(self.project.send_sequences):
            if seq.repeat_enabled and not seq.has_wildcards():
                t = QTimer(self)
                t.setInterval(max(10, int(seq.repeat_interval_sec * 1000)))
                t.timeout.connect(lambda i=idx: self.send_sequence_by_index(i))
                t.start()
                self._repeat_timers[idx] = t

    def _stop_repeat_timers(self) -> None:
        for t in self._repeat_timers.values():
            t.stop()
        self._repeat_timers.clear()

    def send_sequence_by_index(self, idx: int, params: Optional[List[bytes]] = None) -> None:
        if not (0 <= idx < len(self.project.send_sequences)):
            return
        if self.project.comm_mode == CommMode.MONITORING:
            return
        if not self.channel_mgr.is_running:
            self.start_communication()

        seq = self.project.send_sequences[idx]
        if seq.has_wildcards() and params is None:
            groups = extract_wildcard_groups(seq.tokens)
            dlg = SendParamDialog(seq.name, groups, self)
            if dlg.exec() != QDialog.Accepted:
                return
            params = dlg.get_param_bytes()

        # Check if sequence contains special function chars (&, %, !)
        has_func = any(
            t.kind in (TokenKind.FUNC_DELAY, TokenKind.FUNC_BREAK, TokenKind.FUNC_SIGNAL)
            for t in seq.tokens
        )
        if not has_func:
            raw = tokens_to_bytes_with_params(seq.tokens, params or [], fill_byte=0)
            if seq.checksum_spec:
                raw = apply_checksum_to_bytes(raw, seq.checksum_spec)
            if self.script_engine.is_running:
                raw = self.script_engine.invoke_on_send_sync(raw, seq.name, idx)
                if not raw:
                    return
            self.send_raw_bytes(raw)
        else:
            # Execute in background thread so inter-character delays don't freeze UI
            threading.Thread(
                target=self._send_with_functions,
                args=(seq, idx, params or []),
                daemon=True,
            ).start()

    def _send_with_functions(self, seq: SendSequence, idx: int, params: List[bytes]) -> None:
        toks = seq.tokens
        i = 0
        n = len(toks)
        orig_parity = self.project.serial1.parity
        parity_changed = False

        while i < n:
            t = toks[i]
            if t.kind == TokenKind.FUNC_BREAK:
                self.channel_mgr.send_break(1, 0.01)
                i += 1
            elif t.kind == TokenKind.FUNC_DELAY:
                delay_ms = (toks[i + 1].value * 10) if i + 1 < n else 10
                time.sleep(delay_ms / 1000.0)
                i += 2
            elif t.kind == TokenKind.FUNC_SIGNAL:
                val = toks[i + 1].value if i + 1 < n else 0
                if val <= 3:
                    self.channel_mgr.set_handshake(bool(val & 1), bool(val & 2), 1)
                else:
                    pmap = {16: "NONE", 32: "ODD", 48: "EVEN", 64: "MARK", 80: "SPACE"}
                    if val in pmap:
                        self.channel_mgr.set_temporary_parity(pmap[val], 1)
                        parity_changed = True
                i += 2
            elif t.kind == TokenKind.BYTE:
                b = bytes([t.value & 0xFF])
                self.channel_mgr.send_on_channel(1, b)
                self._bridge.data_received.emit(2, b)
                i += 1
            else:
                i += 1

        if parity_changed:
            self.channel_mgr.set_temporary_parity(orig_parity, 1)

    def send_raw_bytes(self, raw: bytes) -> None:
        if not raw:
            return
        if self.channel_mgr.send_on_channel(1, raw):
            # In Send/Receive mode, TX is Channel 2
            self._on_data_ui(2, raw)

    # =========================================================================
    # Data Reception, Display, Snapshot, and Receive Matching
    # =========================================================================

    def _on_data_ui(self, channel_no: int, data: bytes) -> None:
        now = time.perf_counter()
        dt = datetime.now()
        ts_str = self.format_timestamp(dt, dt.microsecond // 1000)

        # Prefix timestamp rules
        need_ts = False
        if self._pending_ts_after_comment:
            need_ts = True
            self._pending_ts_after_comment = False
        elif self.options.timestamp_on_direction_change and self._last_dir_channel != channel_no:
            need_ts = True
        elif self.options.timestamp_pause_enabled and (now - self._last_data_time) * 1000.0 >= self.options.timestamp_pause_ms:
            need_ts = True

        self._last_dir_channel = channel_no
        self._last_data_time = now

        alias = self._get_channel_alias(channel_no)
        prefix = f"\n{ts_str} [{alias}] - " if need_ts else ""

        # Side channel tagging (Ch >= 3)
        if channel_no >= 3:
            tag = self._side_tags.get(channel_no, f"Channel{channel_no}")
            if tag == "norx":
                return
            if tag:
                self._append_comment_ui(f"<{tag}>", False, False)
                self._display_and_log_data(data, 1, prefix)
                self._append_comment_ui(f"</{tag}> [{tag}]", False, True)
                return

        # Contents Filter check
        cf = self.project.contents_filter
        show_data = (
            cf == ContentsFilter.SHOW_ALL
            or (cf == ContentsFilter.CHANNEL_1_ONLY and channel_no == 2)  # [TX] in Send/Receive
            or (cf == ContentsFilter.CHANNEL_2_ONLY and channel_no == 1)  # [RX] in Send/Receive
        )
        if self.project.comm_mode == CommMode.MONITORING:
            show_data = (
                cf == ContentsFilter.SHOW_ALL
                or (cf == ContentsFilter.CHANNEL_1_ONLY and channel_no == 1)
                or (cf == ContentsFilter.CHANNEL_2_ONLY and channel_no == 2)
            )

        if self._snapshot_active:
            if not self._snapshot_triggered:
                self._snapshot_pre_buf.append((prefix, data, channel_no))
            else:
                self._display_and_log_data(data, channel_no, prefix)
                self._snapshot_post_count += len(data)
                if self._snapshot_post_count >= 512:
                    self._snapshot_active = False
                    self.stop_communication()
        elif show_data:
            self._display_and_log_data(data, channel_no, prefix)

        # Match Receive Sequences (only on RX / Monitoring channels)
        if channel_no == 1 or self.project.comm_mode == CommMode.MONITORING:
            for b in data:
                matches = self.matcher.feed_byte(channel_no, b, self.project.receive_sequences, ts_str)
                for m in matches:
                    self._handle_receive_match(m, dt)

    def _display_and_log_data(self, data: bytes, channel_no: int, prefix: str) -> None:
        self.logger.log_data(data, channel_no, prefix)
        if self.logger.is_logging and self.logger.high_speed:
            return

        color = self.options.ch1_color if channel_no == 1 else self.options.ch2_color
        for rep, view in self.comm_views.items():
            if not self._is_rep_enabled(rep):
                continue
            formatted = format_bytes(data, rep, self.options.control_char_mode)
            if rep in ("H", "D", "B") and formatted:
                formatted += " "
            self._append_to_view(view, prefix + formatted, color)

    def _append_to_view(self, view: QTextEdit, text: str, color_hex: str) -> None:
        if not text:
            return
        cursor = view.textCursor()
        cursor.movePosition(QTextCursor.End)
        if not self.options.plain_text_mode:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color_hex))
            cursor.setCharFormat(fmt)
        cursor.insertText(text)
        view.setTextCursor(cursor)
        view.ensureCursorVisible()

    def _append_comment_ui(self, text: str, ts_after: bool, line_break_pad: bool) -> None:
        out = f" {text} \n" if line_break_pad else text
        self.logger.log_comment(out)
        if not (self.logger.is_logging and self.logger.high_speed):
            for rep, view in self.comm_views.items():
                if self._is_rep_enabled(rep):
                    self._append_to_view(view, out, self.options.comment_color)
        if ts_after:
            self._pending_ts_after_comment = True

    def _handle_receive_match(self, m, dt: datetime) -> None:
        seq = m.sequence
        alias = self._get_channel_alias(m.channel_no)

        if seq.action_trigger and self._snapshot_active and not self._snapshot_triggered:
            self._snapshot_triggered = True
            self._snapshot_post_count = 0
            for p_pref, p_data, p_ch in self._snapshot_pre_buf:
                self._display_and_log_data(p_data, p_ch, p_pref)
            self._snapshot_pre_buf.clear()

        if seq.action_comment:
            c_txt, beep = expand_comment_macros(
                seq.action_comment,
                m.display_bytes,
                m.sequence_index,
                seq.name,
                m.channel_no,
                alias,
                m.timestamp_str,
            )
            if beep:
                QApplication.beep()
            self._receive_comments_buf.append(c_txt)
            self._append_comment_ui(c_txt, False, True)

        if seq.action_answer_index is not None:
            ans_idx = seq.action_answer_index
            if 0 <= ans_idx < len(self.project.send_sequences):
                if not self.project.send_sequences[ans_idx].has_wildcards():
                    self.send_sequence_by_index(ans_idx)

        if self.script_engine.is_running:
            self.script_engine.enqueue_on_receive(m.display_bytes, seq.name, m.sequence_index, m.channel_no, dt)

        if seq.action_stop:
            self.stop_communication()

    def _get_channel_alias(self, ch: int) -> str:
        if self.project.comm_mode == CommMode.SEND_RECEIVE:
            if ch == 1:
                return self.project.channel1_alias or "RX"
            if ch == 2:
                return self.project.channel2_alias or "TX"
        else:
            if ch == 1:
                return self.project.channel1_alias or self.project.channel1
            if ch == 2:
                return self.project.channel2_alias or self.project.channel2
        return f"Channel{ch}"

    def _is_rep_enabled(self, rep: str) -> bool:
        return {
            "A": self.options.show_ascii,
            "H": self.options.show_hex,
            "D": self.options.show_decimal,
            "B": self.options.show_binary,
        }.get(rep, True)

    def _on_error_ui(self, ch: int, msg: str) -> None:
        self._append_comment_ui(f"DOCKLIGHT reports: {msg}", False, True)
        self._update_status_bar()

    def _on_status_ui(self, ch: int, st: int) -> None:
        self._update_status_bar()

    def _check_clock_timestamp(self) -> None:
        if not self.channel_mgr.is_running or not self.options.timestamp_clock_enabled:
            return
        now = time.perf_counter()
        if (now - self._last_clock_ts_time) >= self.options.timestamp_clock_interval_sec:
            self._last_clock_ts_time = now
            dt = datetime.now()
            self._append_comment_ui(self.format_timestamp(dt, dt.microsecond // 1000), False, True)

    # =========================================================================
    # Handshake & Status Bar
    # =========================================================================

    def _toggle_rts(self) -> None:
        self._rts_state = not self._rts_state
        self.channel_mgr.set_handshake(self._rts_state, self._dtr_state, 1)
        self._update_status_bar()

    def _toggle_dtr(self) -> None:
        self._dtr_state = not self._dtr_state
        self.channel_mgr.set_handshake(self._rts_state, self._dtr_state, 1)
        self._update_status_bar()

    def _poll_handshake_leds(self) -> None:
        if not self.channel_mgr.is_running:
            return
        hs = self.channel_mgr.get_handshake(1)
        self._set_led(self.led_cts, bool(hs & 1))
        self._set_led(self.led_dsr, bool(hs & 2))
        self._set_led(self.led_dcd, bool(hs & 4))
        self._set_led(self.led_ri, bool(hs & 8))
        if hs != self._last_hs_mask:
            self._last_hs_mask = hs
            dt = datetime.now()
            ts_str = self.format_timestamp(dt, dt.microsecond // 1000)
            for m in self.matcher.check_handshake_change(1, hs, self.project.receive_sequences, ts_str):
                self._handle_receive_match(m, dt)

    def _set_led(self, lbl: QLabel, high: bool) -> None:
        lbl.setStyleSheet(
            "padding: 2px 5px; border: 1px solid #444; background: #4CAF50; color: white;"
            if high else
            "padding: 2px 5px; border: 1px solid #888; background: #ddd; color: #333;"
        )

    def _update_status_bar(self) -> None:
        st = self.channel_mgr.get_status(1)
        st_txt = {0: "Stopped", 1: "Running / Connected", 2: "Waiting for connection...", 3: "Channel Error"}.get(st, "Stopped")
        self.lbl_comm_status.setText(st_txt)
        baud = "None" if self.project.serial1.baud_rate == 0 else str(self.project.serial1.baud_rate)
        self.lbl_ch_info.setText(
            f"{self.project.comm_mode.value} | {self.project.channel1} ({baud},{self.project.serial1.data_bits},{self.project.serial1.parity[0]},{self.project.serial1.stop_bits})"
        )
        self.lbl_kbd.setText(" [KBD CONSOLE ON] " if self._keyboard_console else "")
        manual = self.project.serial1.flow_control == FlowControl.MANUAL
        self.btn_rts.setEnabled(manual)
        self.btn_dtr.setEnabled(manual)
        self.btn_rts.setStyleSheet("background: #4CAF50; color: white;" if (manual and self._rts_state) else "")
        self.btn_dtr.setStyleSheet("background: #4CAF50; color: white;" if (manual and self._dtr_state) else "")

    # =========================================================================
    # Menu & Toolbar Actions
    # =========================================================================

    def new_project(self) -> None:
        self.stop_communication()
        self.project = ProjectConfig()
        self.project_path = None
        self._refresh_sequence_tables()
        self._load_doc("project", -1)
        self._update_window_title()
        self._update_status_bar()

    def open_project_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open Docklight Project", self._last_dialog_dir, "Docklight Projects (*.ptp *.dtp *.json);;All Files (*.*)")
        if path:
            self._last_dialog_dir = str(Path(path).parent)
            self.load_project_file(path)

    def load_project_file(self, path: str) -> None:
        self.stop_communication()
        self.project = load_project(path)
        self.project_path = path
        self.matcher.reset()
        self._refresh_sequence_tables()
        self._load_doc("project", -1)
        self._update_window_title()
        self._update_status_bar()
        auto_scr = find_paired_auto_script(path)
        if auto_scr:
            self.load_script_file(auto_scr, check_pair=False)

    def import_sequence_list(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Sequence List", self._last_dialog_dir, "Docklight Projects (*.ptp *.dtp *.json)")
        if path:
            ns, nr = import_sequences_from_project(self.project, path)
            self._refresh_sequence_tables()
            QMessageBox.information(self, "Import Complete", f"Imported {ns} Send and {nr} Receive sequences.")

    def save_project_action(self) -> None:
        if not self.project_path:
            self.save_project_as()
        else:
            try:
                self.project_path = save_project(self.project, self.project_path)
                self._update_window_title()
                self.statusBar().showMessage(f"Project saved: {self.project_path}", 4000)
            except Exception as exc:
                QMessageBox.critical(self, "Save Project Failed", str(exc))

    def save_project_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save Docklight Project", self._last_dialog_dir, "Docklight Projects (*.ptp)")
        if path:
            try:
                self._last_dialog_dir = str(Path(path).parent)
                self.project_path = save_project(self.project, path)
                self._update_window_title()
                self.statusBar().showMessage(f"Project saved: {self.project_path}", 4000)
            except Exception as exc:
                QMessageBox.critical(self, "Save Project Failed", str(exc))

    def export_comm_window(self) -> None:
        view = self.comm_tabs.currentWidget()
        if not isinstance(view, QTextEdit):
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Communication Window", self._last_dialog_dir, "Text Files (*.txt);;HTML Files (*.htm)")
        if path:
            try:
                if path.lower().endswith((".htm", ".html")):
                    Path(path).write_text(view.toHtml(), encoding="utf-8")
                else:
                    Path(path).write_text(view.toPlainText(), encoding="utf-8")
                self.statusBar().showMessage(f"Communication saved: {path}", 4000)
            except Exception as exc:
                QMessageBox.critical(self, "Save Failed", str(exc))

    def _update_window_title(self) -> None:
        name = Path(self.project_path).name if self.project_path else "Untitled"
        self.setWindowTitle(f"Docklight Scripting V2.4 — Unlimited Edition [{name}]")

    def print_project(self) -> None:
        printer = QPrinter()
        dlg = QPrintDialog(printer, self)
        if dlg.exec() == QDialog.Accepted:
            doc = QTextEdit()
            lines = ["Send Sequences:"] + [
                f"  [{i}] {s.name}: {format_tokens(s.tokens, 'A')}" for i, s in enumerate(self.project.send_sequences)
            ] + ["\nReceive Sequences:"] + [
                f"  [{i}] {r.name}: {format_tokens(r.tokens, 'A')}" for i, r in enumerate(self.project.receive_sequences)
            ]
            doc.setPlainText("\n".join(lines))
            doc.print_(printer)

    def print_communication(self) -> None:
        printer = QPrinter()
        dlg = QPrintDialog(printer, self)
        if dlg.exec() == QDialog.Accepted:
            cur = self.comm_tabs.currentWidget()
            if isinstance(cur, QTextEdit):
                cur.print_(printer)

    def swap_sequence_lists(self) -> None:
        new_send = [SendSequence(name=r.name, tokens=r.tokens, checksum_spec=r.checksum_spec, documentation=r.documentation) for r in self.project.receive_sequences]
        new_recv = [ReceiveSequence(name=s.name, tokens=s.tokens, checksum_spec=s.checksum_spec, documentation=s.documentation) for s in self.project.send_sequences]
        self.project.send_sequences = new_send
        self.project.receive_sequences = new_recv
        self._refresh_sequence_tables()

    def find_sequence_dialog(self) -> None:
        reps = ["A", "H", "D", "B"]
        cur_rep = reps[self.comm_tabs.currentIndex()] if 0 <= self.comm_tabs.currentIndex() < 4 else "A"
        dlg = FindSequenceDialog(self.project.send_sequences, self.project.receive_sequences, cur_rep, self)
        if dlg.exec() == QDialog.Accepted:
            txt = dlg.search_text()
            view = self.comm_tabs.currentWidget()
            if txt and isinstance(view, QTextEdit):
                if not view.find(txt):
                    view.moveCursor(QTextCursor.Start)
                    if not view.find(txt):
                        QMessageBox.information(self, "Find Sequence", f"'{txt}' not found.")

    def clear_comm_windows(self) -> None:
        self._clear_comm_windows_ui()

    def _clear_comm_windows_ui(self) -> None:
        for v in self.comm_views.values():
            v.clear()

    def copy_comm_window(self) -> None:
        view = self.comm_tabs.currentWidget()
        if isinstance(view, QTextEdit):
            txt = view.textCursor().selectedText() or view.toPlainText()
            QApplication.clipboard().setText(txt)

    def start_logging_dialog(self) -> None:
        dlg = StartLoggingDialog(self.options, self._last_dialog_dir, self)
        if dlg.exec() == QDialog.Accepted:
            p = dlg.get_params()
            self.logger.start(
                p["base_path"], p["append"], p["representations"], p["format"], p["high_speed"], False, self.options
            )

    def stop_logging(self) -> None:
        self.logger.stop()

    def start_snapshot_mode(self) -> None:
        self._snapshot_active = True
        self._snapshot_triggered = False
        self._snapshot_pre_buf.clear()
        self._snapshot_post_count = 0
        self.start_communication()

    def stop_snapshot_mode(self) -> None:
        self._snapshot_active = False
        self._snapshot_triggered = False

    def set_keyboard_console(self, enabled: bool) -> None:
        self._keyboard_console = enabled
        self._update_status_bar()

    def toggle_doc_area(self) -> None:
        self.doc_script_tabs.setVisible(not self.doc_script_tabs.isVisible())

    def toggle_seq_area(self) -> None:
        self.seq_panel.setVisible(not self.seq_panel.isVisible())

    def open_project_settings(self) -> None:
        dlg = ProjectSettingsDialog(self.project, self)
        if dlg.exec() == QDialog.Accepted:
            was_running = self.channel_mgr.is_running
            if was_running:
                self.stop_communication()
            dlg.apply_to_project(self.project)
            self._update_status_bar()
            if was_running:
                self.start_communication()

    def open_options(self) -> None:
        dlg = OptionsDialog(self.options, self)
        if dlg.exec() == QDialog.Accepted:
            dlg.apply_to_options(self.options)
            for v in self.comm_views.values():
                v.setFont(QFont(self.options.font_family, self.options.font_size))

    def open_expert_options(self) -> None:
        dlg = ExpertOptionsDialog(self.expert, self)
        if dlg.exec() == QDialog.Accepted:
            dlg.apply_to_expert(self.expert)

    # =========================================================================
    # Scripting Actions
    # =========================================================================

    def run_or_continue_script(self) -> None:
        if self.script_engine.is_running and self.script_engine.is_paused:
            self.script_engine.resume()
            self.lbl_script_status.setText("Running")
            return
        code = self.script_edit.toPlainText()
        s_dir = str(Path(self.script_path).parent) if self.script_path else self._last_dialog_dir
        is_py = bool(self.script_path and self.script_path.lower().endswith(".py"))
        self.lbl_script_status.setText("Running")
        self.script_engine.start(code, s_dir, is_python=is_py)

    def break_script(self) -> None:
        self.script_engine.pause_break()
        self.lbl_script_status.setText("Paused (Break)")

    def stop_script(self) -> None:
        self.script_engine.stop()
        self.lbl_script_status.setText("Stopped")

    def new_script(self) -> None:
        self.stop_script()
        self.script_edit.clear()
        self.script_path = None

    def open_script_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open Docklight Script", self._last_dialog_dir, "Docklight Scripts (*.pts *.vbs *.py);;All Files (*.*)")
        if path:
            self._last_dialog_dir = str(Path(path).parent)
            self.load_script_file(path)

    def load_script_file(self, path: str, check_pair: bool = True) -> None:
        self.stop_script()
        self.script_edit.setPlainText(load_script(path))
        self.script_path = path
        self.doc_script_tabs.setCurrentIndex(1)
        if check_pair:
            proj = find_paired_project_for_script(path)
            if proj:
                self.load_project_file(proj)

    def save_script_action(self) -> None:
        if not self.script_path:
            self.save_script_as()
        else:
            try:
                self.script_path = save_script(self.script_edit.toPlainText(), self.script_path)
                self.statusBar().showMessage(f"Script saved: {self.script_path}", 4000)
            except Exception as exc:
                QMessageBox.critical(self, "Save Script Failed", str(exc))

    def save_script_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save Docklight Script", self._last_dialog_dir, "Docklight Scripts (*.pts *.py)")
        if path:
            try:
                self._last_dialog_dir = str(Path(path).parent)
                self.script_path = save_script(self.script_edit.toPlainText(), path)
                self.statusBar().showMessage(f"Script saved: {self.script_path}", 4000)
            except Exception as exc:
                QMessageBox.critical(self, "Save Script Failed", str(exc))

    def _on_script_finished_ui(self, err_msg: Optional[str]) -> None:
        self.lbl_script_status.setText("Idle")
        if err_msg:
            self._append_comment_ui(err_msg, False, True)
        elif self._close_on_script_end:
            self.close()
            app = QApplication.instance()
            if app:
                app.quit()

    def load_sample_pingpong(self) -> None:
        self.stop_communication()
        self.project = ProjectConfig(
            comm_mode=CommMode.SEND_RECEIVE,
            channel1="UDP:LOCALHOST:10001",
            send_sequences=[
                SendSequence(name="Ping", tokens=parse_raw_bytes("----o Ping", "A")),  # type: ignore
                SendSequence(name="Pong", tokens=parse_raw_bytes("o---- Pong", "A")),  # type: ignore
            ],
        )
        from ..sequence_parser import parse_sequence
        self.project.send_sequences = [
            SendSequence(name="Ping", tokens=parse_sequence("----o Ping", "A")),
            SendSequence(name="Pong", tokens=parse_sequence("o---- Pong", "A")),
        ]
        self.project.receive_sequences = [
            ReceiveSequence(name="Ping received", tokens=parse_sequence("----o Ping", "A"), action_answer_index=1, action_comment='"Ping" received'),
            ReceiveSequence(name="Pong received", tokens=parse_sequence("o---- Pong", "A"), action_answer_index=0, action_comment='"Pong" received'),
        ]
        self._refresh_sequence_tables()
        self._update_status_bar()
        QMessageBox.information(self, "Sample Loaded", "Loaded UDP Loopback PingPong sample!\nPress F5 or click Ping to start.")

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "About Docklight Scripting (Unlimited Edition)",
            "<h3>Docklight Scripting V2.4 — Unlimited Edition</h3>"
            "<p>100% Unlocked, No Subscription, No Restrictions:</p>"
            "<ul>"
            "<li>Unlimited Project Saving & Loading (.ptp)</li>"
            "<li>Unlimited Plain Text (.txt), HTML (.htm), RTF (.rtf) Logging</li>"
            "<li>Unlimited Copy / Paste / Print / Sequence Length</li>"
            "<li>Serial COM, RS485, TCP Client/Server/Proxy, UDP, Named Pipes, USB HID</li>"
            "<li>Full VBScript + Native Python Scripting Engine (DL.*, Debug.*, FileInput/FileOutput, Unlimited Side Channels)</li>"
            "</ul>",
        )

    # =========================================================================
    # ScriptEngine Host Interface (Thread-Safe)
    # =========================================================================

    def _run_on_ui(self, fn):
        if threading.current_thread() is threading.main_thread():
            return fn()
        holder = [None]
        ev = threading.Event()
        self._bridge.ui_call_req.emit(fn, holder, ev)
        ev.wait()
        return holder[0]

    def _handle_ui_call(self, fn, holder, ev) -> None:
        try:
            holder[0] = fn()
        finally:
            ev.set()

    def add_comment(self, text: str, ts_after: bool, line_break_pad: bool) -> None:
        self._bridge.comment_added.emit(text, ts_after, line_break_pad)

    def clear_comm_windows(self) -> None:
        self._bridge.clear_comm.emit()

    def get_receive_counter(self, name_or_idx: Any) -> int:
        idx = self._resolve_recv_index(name_or_idx)
        return self.matcher.get_counter(idx) if idx >= 0 else 0

    def reset_receive_counter(self, name_or_idx: Optional[Any] = None) -> None:
        if name_or_idx is None:
            self.matcher.reset(None)
        else:
            idx = self._resolve_recv_index(name_or_idx)
            if idx >= 0:
                self.matcher.reset(idx)

    def format_timestamp(self, dt: datetime, ms: int) -> str:
        date_fmt = "%d.%m.%Y " if self.options.timestamp_include_date else ""
        base = dt.strftime(f"{date_fmt}%H:%M:%S")
        if ms == -2:
            return base
        if self.options.timestamp_ms_precision == 2:
            return f"{base}.{ms // 10:02d}"
        return f"{base}.{ms:03d}"

    def open_project_from_script(self, path: str) -> None:
        self._run_on_ui(lambda: self.load_project_file(path) if path else self.open_project_dialog())

    def quit_from_script(self) -> None:
        self._run_on_ui(self.stop_communication)
        self._run_on_ui(self.stop_logging)

    def send_sequence_from_script(self, name_or_idx: Any, parameters: Optional[str], rep: str) -> None:
        if isinstance(name_or_idx, str) and name_or_idx == "":
            raw = parse_raw_bytes(parameters or "", rep)
            if self.script_engine.is_running:
                raw = self.script_engine.invoke_on_send_sync(raw, "", -1)
            self._run_on_ui(lambda: self.send_raw_bytes(raw))
            return

        idx = self._resolve_send_index(name_or_idx)
        if idx < 0:
            return
        param_bytes: List[bytes] = []
        if parameters is not None:
            sep = " " if rep.upper() == "A" else ","
            param_bytes = [parse_raw_bytes(p, rep) for p in parameters.split(sep)]
        self._run_on_ui(lambda: self.send_sequence_by_index(idx, param_bytes))

    def start_logging(self, base_path: str, append: bool, reps: str, fmt: int, high_speed: bool, no_headers: bool) -> None:
        self._run_on_ui(lambda: self.logger.start(base_path, append, reps, fmt, high_speed, no_headers, self.options))

    def is_communicating(self) -> bool:
        return self.channel_mgr.is_running

    def get_channel_settings(self, ch: int) -> str:
        s_str = self.project.channel1 if ch == 1 else self.project.channel2
        if s_str.upper().startswith("COM"):
            ser = self.project.serial1 if ch == 1 else self.project.serial2
            return f"{s_str}:{ser.baud_rate},{ser.parity},{ser.data_bits},{ser.stop_bits},{ser.flow_control.value},{ser.parity_error_char}"
        return s_str

    def get_channel_status(self, ch: int) -> int:
        return self.channel_mgr.get_status(ch)

    def get_comm_window_data(self, rep: str) -> str:
        r = rep.upper() if rep.upper() in self.comm_views else "A"
        return self._run_on_ui(lambda: self.comm_views[r].toPlainText())

    def get_script_dir(self) -> str:
        return str(Path(self.script_path).parent) if self.script_path else str(Path.cwd())

    def get_dialog_dir(self) -> str:
        return self._last_dialog_dir

    def get_port_list(self) -> str:
        return ", ".join(list_available_ports())

    def get_sequence_names(self, is_send: bool) -> str:
        lst = self.project.send_sequences if is_send else self.project.receive_sequences
        return "\n".join(s.name for s in lst)

    def get_sequence_defs(self, is_send: bool, pattern: str) -> str:
        import fnmatch
        lst = self.project.send_sequences if is_send else self.project.receive_sequences
        out = []
        for s in lst:
            if fnmatch.fnmatch(s.name, pattern):
                out.append(s.name)
                out.append(format_tokens(s.tokens, "H"))
        return "\n".join(out)

    def get_handshake_signals(self) -> int:
        return self.channel_mgr.get_handshake(1)

    def set_handshake_signals(self, rts: bool, dtr: bool) -> None:
        self._rts_state = rts
        self._dtr_state = dtr
        self.channel_mgr.set_handshake(rts, dtr, 1)

    def pop_receive_comments(self) -> str:
        res = "\n".join(self._receive_comments_buf)
        self._receive_comments_buf.clear()
        return res

    def show_input_box(self, prompt: str, title: str, default: str) -> str:
        def _ask():
            txt, ok = QInputDialog.getText(self, title, prompt, text=default)
            return txt if ok else ""
        return self._run_on_ui(_ask)

    def show_msg_box(self, prompt: str, buttons: int, title: str) -> int:
        def _msg():
            mb = QMessageBox(self)
            mb.setWindowTitle(title)
            mb.setText(prompt)
            b_type = buttons & 0x0F
            if b_type == 1:
                mb.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
            elif b_type == 3:
                mb.setStandardButtons(QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
            elif b_type == 4:
                mb.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            else:
                mb.setStandardButtons(QMessageBox.Ok)
            res = mb.exec()
            return {
                QMessageBox.Ok: 1, QMessageBox.Cancel: 2, QMessageBox.Abort: 3,
                QMessageBox.Retry: 4, QMessageBox.Ignore: 5, QMessageBox.Yes: 6, QMessageBox.No: 7,
            }.get(res, 1)
        return self._run_on_ui(_msg)

    def show_file_open_dialog(self, caption: str, default_path: str, file_filter: str) -> str:
        return self._run_on_ui(lambda: QFileDialog.getOpenFileName(self, caption, default_path)[0])

    def show_file_save_dialog(self, caption: str, default_path: str, file_filter: str) -> str:
        return self._run_on_ui(lambda: QFileDialog.getSaveFileName(self, caption, default_path)[0])

    def load_program_options(self, path: str) -> None:
        self.options = load_program_options(path)

    def save_program_options(self, path: str) -> None:
        save_program_options(self.options, path)

    def set_channel_settings(self, new_settings: str, ch: int, dont_test: bool) -> bool:
        try:
            ChannelManager.parse_and_apply_settings(new_settings, self.project, ch)
            self._run_on_ui(self._update_status_bar)
            if dont_test:
                return True
            if self.channel_mgr.is_running:
                return True
            ok = self._run_on_ui(lambda: self.channel_mgr.start(self.project, self.expert))
            self._run_on_ui(self.channel_mgr.stop)
            return bool(ok)
        except Exception:
            return False

    def set_contents_filter(self, val: int) -> None:
        self.project.contents_filter = ContentsFilter(val)

    def set_user_output(self, text: str, rtf_format: bool, append: bool) -> None:
        self._bridge.user_output_req.emit(text, rtf_format, append)

    def _set_user_output_ui(self, text: str, rtf_format: bool, append: bool) -> None:
        if not text:
            if self._user_output_tab_idx is not None:
                self.doc_script_tabs.removeTab(self._user_output_tab_idx)
                self._user_output_tab_idx = None
            return
        if self._user_output_tab_idx is None:
            self._user_output_tab_idx = self.doc_script_tabs.addTab(self.user_output_edit, "User Output")
        self.doc_script_tabs.setCurrentIndex(self._user_output_tab_idx)
        if not append:
            self.user_output_edit.clear()
        self.user_output_edit.append(text)

    def set_window_layout(self, layout: str) -> None:
        self._bridge.window_layout_req.emit(layout)

    def _set_window_layout_ui(self, layout: str) -> None:
        u = layout.upper()
        self.seq_panel.setVisible("S" in u)
        self.doc_script_tabs.setVisible("D" in u)

    def no_of_send_sequences(self) -> int:
        return len(self.project.send_sequences)

    def no_of_receive_sequences(self) -> int:
        return len(self.project.receive_sequences)

    def open_side_channel(self, new_settings: str, ch: int, tag: str) -> bool:
        self._side_tags[ch] = tag
        return self.channel_mgr.open_side_channel(ch, new_settings)

    def close_side_channel(self, ch: int) -> None:
        self._side_tags.pop(ch, None)
        self.channel_mgr.close_side_channel(ch)

    def direct_send(self, ch: int, raw: bytes) -> bool:
        return self.channel_mgr.send_on_channel(ch, raw)

    def _resolve_send_index(self, name_or_idx: Any) -> int:
        if isinstance(name_or_idx, int):
            return name_or_idx if 0 <= name_or_idx < len(self.project.send_sequences) else -1
        for i, s in enumerate(self.project.send_sequences):
            if s.name == str(name_or_idx):
                return i
        return -1

    def _resolve_recv_index(self, name_or_idx: Any) -> int:
        if isinstance(name_or_idx, int):
            return name_or_idx if 0 <= name_or_idx < len(self.project.receive_sequences) else -1
        for i, r in enumerate(self.project.receive_sequences):
            if r.name == str(name_or_idx):
                return i
        return -1

    def closeEvent(self, event) -> None:
        self.script_engine.stop()
        self.stop_communication()
        self.logger.stop()
        super().closeEvent(event)
