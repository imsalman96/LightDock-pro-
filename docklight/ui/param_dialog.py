"""Send Sequence Parameter dialog (for '?' and '#' wildcards in Send Sequences)."""

from __future__ import annotations

from typing import List, Tuple

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QRadioButton,
    QVBoxLayout,
)

from ..sequence_parser import parse_raw_bytes


class SendParamDialog(QDialog):
    def __init__(self, seq_name: str, groups: List[Tuple[int, int]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Send Sequence Parameter — {seq_name}")
        self.resize(420, 160 + 40 * len(groups))
        self._groups = groups
        self._rep = "A"
        self._edits: List[QLineEdit] = []

        layout = QVBoxLayout(self)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Input Mode:"))
        self.rb_a = QRadioButton("ASCII")
        self.rb_h = QRadioButton("HEX")
        self.rb_d = QRadioButton("Decimal")
        self.rb_b = QRadioButton("Binary")
        self.rb_a.setChecked(True)
        for rb, r in ((self.rb_a, "A"), (self.rb_h, "H"), (self.rb_d, "D"), (self.rb_b, "B")):
            rb.toggled.connect(lambda checked, rep=r: self._set_rep(rep) if checked else None)
            mode_row.addWidget(rb)
        layout.addLayout(mode_row)

        form = QFormLayout()
        for idx, (min_c, max_c) in enumerate(groups, start=1):
            ed = QLineEdit()
            ed.setPlaceholderText(f"Min {min_c} / Max {max_c} chars")
            form.addRow(f"Parameter #{idx} (min {min_c}, max {max_c}):", ed)
            self._edits.append(ed)
        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._validate_and_accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _set_rep(self, rep: str) -> None:
        self._rep = rep

    def _validate_and_accept(self) -> None:
        try:
            vals = self.get_param_bytes()
            for idx, ((min_c, max_c), b) in enumerate(zip(self._groups, vals), start=1):
                if len(b) < min_c:
                    QMessageBox.warning(
                        self,
                        "Parameter Too Short",
                        f"Parameter #{idx} requires at least {min_c} character(s).",
                    )
                    return
            self.accept()
        except Exception as exc:
            QMessageBox.warning(self, "Invalid Input", str(exc))

    def get_param_bytes(self) -> List[bytes]:
        return [parse_raw_bytes(ed.text(), self._rep) for ed in self._edits]
