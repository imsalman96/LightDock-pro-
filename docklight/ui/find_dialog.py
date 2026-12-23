"""Find Sequence in Communication Window dialog."""

from __future__ import annotations

from typing import List

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
)

from ..models import ReceiveSequence, SendSequence
from ..sequence_parser import format_tokens


class FindSequenceDialog(QDialog):
    def __init__(
        self,
        send_seqs: List[SendSequence],
        recv_seqs: List[ReceiveSequence],
        current_rep: str = "A",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find Sequence in Communication Window")
        self.resize(460, 200)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Search for sequence (in current tab):"))

        self.preset_combo = QComboBox()
        self.preset_combo.addItem("(Custom search text)", "")
        for s in send_seqs:
            self.preset_combo.addItem(f"[Send] {s.name}", format_tokens(s.tokens, current_rep))
        for r in recv_seqs:
            self.preset_combo.addItem(f"[Recv] {r.name}", format_tokens(r.tokens, current_rep))
        self.preset_combo.currentIndexChanged.connect(self._on_preset)
        layout.addWidget(self.preset_combo)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Enter text or bytes to find...")
        layout.addWidget(self.search_edit)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _on_preset(self) -> None:
        data = self.preset_combo.currentData()
        if data:
            self.search_edit.setText(data)

    def search_text(self) -> str:
        return self.search_edit.text()
