"""Edit Send Sequence and Edit Receive Sequence dialogs."""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QTextEdit,
    QVBoxLayout,
)

from ..checksum import PREDEFINED_CHECKSUM_NAMES
from ..models import (
    ChecksumValidationMode,
    ReceiveSequence,
    SendSequence,
    SequenceToken,
    TokenKind,
)
from ..sequence_parser import format_tokens, parse_sequence


class _BaseSequenceDialog(QDialog):
    def __init__(self, index: int, title: str, is_receive: bool, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(620, 520)
        self._is_receive = is_receive
        self._current_rep = "A"
        self._tokens: List[SequenceToken] = []

        self.main_layout = QVBoxLayout(self)

        top_row = QHBoxLayout()
        top_row.addWidget(QLabel(f"<b>Index: {index}</b>"))
        top_row.addStretch()
        self.main_layout.addLayout(top_row)

        # 1 - Name
        g_name = QGroupBox("1 - Name")
        l_name = QHBoxLayout(g_name)
        self.name_edit = QLineEdit()
        l_name.addWidget(self.name_edit)
        self.main_layout.addWidget(g_name)

        # 2 - Sequence
        g_seq = QGroupBox("2 - Sequence (Unlimited Length)")
        v_seq = QVBoxLayout(g_seq)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Edit Mode:"))
        self.rb_ascii = QRadioButton("ASCII")
        self.rb_hex = QRadioButton("HEX")
        self.rb_dec = QRadioButton("Decimal")
        self.rb_bin = QRadioButton("Binary")
        self.rb_ascii.setChecked(True)
        for rb, rep in ((self.rb_ascii, "A"), (self.rb_hex, "H"), (self.rb_dec, "D"), (self.rb_bin, "B")):
            rb.toggled.connect(lambda checked, r=rep: self._on_mode_changed(r) if checked else None)
            mode_row.addWidget(rb)
        mode_row.addStretch()
        v_seq.addLayout(mode_row)

        self.seq_edit = QLineEdit()
        self.seq_edit.setPlaceholderText("Enter sequence... e.g. AT<CR><LF> or 01 04 00 03 00 01")
        v_seq.addWidget(self.seq_edit)

        # Function & Wildcard buttons
        fn_row = QHBoxLayout()
        btn_wc1 = QPushButton("? (F7)")
        btn_wc1.setToolTip("Wildcard '?' (matches/prompts 1 character)")
        btn_wc1.clicked.connect(lambda: self._insert_special("?"))

        btn_wc0 = QPushButton("# (F8)")
        btn_wc0.setToolTip("Wildcard '#' (matches/prompts 0 or 1 character)")
        btn_wc0.clicked.connect(lambda: self._insert_special("#"))

        btn_dly = QPushButton("& Delay (F9)")
        btn_dly.clicked.connect(lambda: self._insert_special("&"))

        btn_brk = QPushButton("% Break (F10)")
        btn_brk.clicked.connect(lambda: self._insert_special("%"))

        btn_sig = QPushButton("! Signal (F11)")
        btn_sig.clicked.connect(lambda: self._insert_special("!"))

        fn_row.addWidget(btn_wc1)
        fn_row.addWidget(btn_wc0)
        fn_row.addWidget(btn_dly)
        fn_row.addWidget(btn_brk)
        fn_row.addWidget(btn_sig)

        if is_receive:
            btn_bit = QPushButton("^ Bitwise (F12)")
            btn_bit.clicked.connect(lambda: self._insert_special("^"))
            fn_row.addWidget(btn_bit)

        btn_cr = QPushButton("<CR>")
        btn_cr.clicked.connect(lambda: self._insert_ctrl("CR", "0D", "013", "00001101"))
        btn_lf = QPushButton("<LF>")
        btn_lf.clicked.connect(lambda: self._insert_ctrl("LF", "0A", "010", "00001010"))
        fn_row.addWidget(btn_cr)
        fn_row.addWidget(btn_lf)
        fn_row.addStretch()
        v_seq.addLayout(fn_row)

        self.main_layout.addWidget(g_seq)

        # Hotkeys F7..F12
        QShortcut(QKeySequence("F7"), self, lambda: self._insert_special("?"))
        QShortcut(QKeySequence("F8"), self, lambda: self._insert_special("#"))
        QShortcut(QKeySequence("F9"), self, lambda: self._insert_special("&"))
        QShortcut(QKeySequence("F10"), self, lambda: self._insert_special("%"))
        QShortcut(QKeySequence("F11"), self, lambda: self._insert_special("!"))
        if is_receive:
            QShortcut(QKeySequence("F12"), self, lambda: self._insert_special("^"))

    def _insert_special(self, sym: str) -> None:
        rep = self._current_rep
        if rep == "A":
            ins = f"<{sym}>" if sym in ("?", "#") else sym
        elif rep == "H":
            ins = f" {sym*2} "
        elif rep == "D":
            ins = f" {sym*3} "
        else:
            ins = f" {sym*8} "
        self.seq_edit.insert(ins)

    def _insert_ctrl(self, asc: str, hx: str, dec: str, bn: str) -> None:
        rep = self._current_rep
        if rep == "A":
            self.seq_edit.insert(f"<{asc}>")
        elif rep == "H":
            self.seq_edit.insert(f" {hx} ")
        elif rep == "D":
            self.seq_edit.insert(f" {dec} ")
        else:
            self.seq_edit.insert(f" {bn} ")

    def _on_mode_changed(self, new_rep: str) -> None:
        try:
            toks = parse_sequence(self.seq_edit.text(), self._current_rep)
            self._tokens = toks
            self._current_rep = new_rep
            self.seq_edit.setText(format_tokens(toks, new_rep))
        except Exception:
            self._current_rep = new_rep

    def get_tokens(self) -> List[SequenceToken]:
        return parse_sequence(self.seq_edit.text(), self._current_rep)


class EditSendSequenceDialog(_BaseSequenceDialog):
    def __init__(self, index: int, seq: Optional[SendSequence] = None, parent=None) -> None:
        super().__init__(index, "Edit Send Sequence", is_receive=False, parent=parent)

        # 3 - Additional Settings
        g_add = QGroupBox("3 - Additional Settings")
        f_add = QFormLayout(g_add)

        rep_row = QHBoxLayout()
        self.chk_repeat = QCheckBox("Send periodically every")
        self.spin_interval = QDoubleSpinBox()
        self.spin_interval.setRange(0.01, 9999.0)
        self.spin_interval.setDecimals(2)
        self.spin_interval.setValue(1.0)
        self.spin_interval.setSuffix(" sec")
        rep_row.addWidget(self.chk_repeat)
        rep_row.addWidget(self.spin_interval)
        rep_row.addStretch()
        f_add.addRow("Repeat:", rep_row)

        self.chk_combo = QComboBox()
        self.chk_combo.setEditable(True)
        self.chk_combo.addItems(PREDEFINED_CHECKSUM_NAMES)
        f_add.addRow("Checksum:", self.chk_combo)
        self.main_layout.addWidget(g_add)

        # Documentation
        g_doc = QGroupBox("Sequence Documentation")
        l_doc = QVBoxLayout(g_doc)
        self.doc_edit = QTextEdit()
        self.doc_edit.setMaximumHeight(80)
        l_doc.addWidget(self.doc_edit)
        self.main_layout.addWidget(g_doc)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        self.main_layout.addWidget(btns)

        if seq:
            self.name_edit.setText(seq.name)
            self.seq_edit.setText(format_tokens(seq.tokens, "A"))
            self.chk_repeat.setChecked(seq.repeat_enabled)
            self.spin_interval.setValue(seq.repeat_interval_sec)
            self.chk_combo.setCurrentText(seq.checksum_spec or "# (off, no checksum)")
            self.doc_edit.setPlainText(seq.documentation)

    def to_sequence(self) -> SendSequence:
        chk = self.chk_combo.currentText().strip()
        if chk.startswith("#"):
            chk = ""
        return SendSequence(
            name=self.name_edit.text().strip() or "Unnamed",
            tokens=self.get_tokens(),
            repeat_enabled=self.chk_repeat.isChecked(),
            repeat_interval_sec=self.spin_interval.value(),
            checksum_spec=chk,
            documentation=self.doc_edit.toPlainText(),
        )


class EditReceiveSequenceDialog(_BaseSequenceDialog):
    def __init__(
        self,
        index: int,
        send_names: List[str],
        seq: Optional[ReceiveSequence] = None,
        parent=None,
    ) -> None:
        super().__init__(index, "Edit Receive Sequence", is_receive=True, parent=parent)

        g_act = QGroupBox("3 - Action")
        f_act = QFormLayout(g_act)

        self.answer_combo = QComboBox()
        self.answer_combo.addItem("(none)", None)
        for idx, nm in enumerate(send_names):
            self.answer_combo.addItem(f"[{idx}] {nm}", idx)
        f_act.addRow("Answer:", self.answer_combo)

        self.comment_edit = QLineEdit()
        self.comment_edit.setPlaceholderText("Optional comment (supports %_T, %_A, %_H, %_N, %_L, %_S...)")
        f_act.addRow("Comment:", self.comment_edit)

        flags_row = QHBoxLayout()
        self.chk_trigger = QCheckBox("Trigger (Snapshot)")
        self.chk_stop = QCheckBox("Stop Communication")
        self.chk_active = QCheckBox("Active")
        self.chk_active.setChecked(True)
        flags_row.addWidget(self.chk_trigger)
        flags_row.addWidget(self.chk_stop)
        flags_row.addWidget(self.chk_active)
        flags_row.addStretch()
        f_act.addRow("Options:", flags_row)

        chk_row = QHBoxLayout()
        self.chk_combo = QComboBox()
        self.chk_combo.setEditable(True)
        self.chk_combo.addItems(PREDEFINED_CHECKSUM_NAMES)
        self.chk_mode = QComboBox()
        self.chk_mode.addItems(["Detect Checksum OK", "Checksum Wrong", "Both OK/Wrong"])
        chk_row.addWidget(self.chk_combo, 2)
        chk_row.addWidget(self.chk_mode, 1)
        f_act.addRow("Checksum:", chk_row)

        self.main_layout.addWidget(g_act)

        g_doc = QGroupBox("Sequence Documentation")
        l_doc = QVBoxLayout(g_doc)
        self.doc_edit = QTextEdit()
        self.doc_edit.setMaximumHeight(70)
        l_doc.addWidget(self.doc_edit)
        self.main_layout.addWidget(g_doc)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        self.main_layout.addWidget(btns)

        if seq:
            self.name_edit.setText(seq.name)
            self.seq_edit.setText(format_tokens(seq.tokens, "A"))
            if seq.action_answer_index is not None:
                pos = self.answer_combo.findData(seq.action_answer_index)
                if pos >= 0:
                    self.answer_combo.setCurrentIndex(pos)
            self.comment_edit.setText(seq.action_comment)
            self.chk_trigger.setChecked(seq.action_trigger)
            self.chk_stop.setChecked(seq.action_stop)
            self.chk_active.setChecked(seq.active)
            self.chk_combo.setCurrentText(seq.checksum_spec or "# (off, no checksum)")
            mode_idx = {
                ChecksumValidationMode.OK: 0,
                ChecksumValidationMode.WRONG: 1,
                ChecksumValidationMode.BOTH: 2,
            }.get(seq.checksum_mode, 0)
            self.chk_mode.setCurrentIndex(mode_idx)
            self.doc_edit.setPlainText(seq.documentation)

    def to_sequence(self) -> ReceiveSequence:
        chk = self.chk_combo.currentText().strip()
        if chk.startswith("#"):
            chk = ""
        ans_idx = self.answer_combo.currentData()
        ans_name = None
        if ans_idx is not None:
            txt = self.answer_combo.currentText()
            ans_name = txt.split("] ", 1)[1] if "] " in txt else txt
        mode_map = [
            ChecksumValidationMode.OK,
            ChecksumValidationMode.WRONG,
            ChecksumValidationMode.BOTH,
        ]
        return ReceiveSequence(
            name=self.name_edit.text().strip() or "Unnamed",
            tokens=self.get_tokens(),
            active=self.chk_active.isChecked(),
            action_answer_index=ans_idx,
            action_answer_name=ans_name,
            action_comment=self.comment_edit.text(),
            action_trigger=self.chk_trigger.isChecked(),
            action_stop=self.chk_stop.isChecked(),
            checksum_spec=chk,
            checksum_mode=mode_map[self.chk_mode.currentIndex()],
            documentation=self.doc_edit.toPlainText(),
        )
