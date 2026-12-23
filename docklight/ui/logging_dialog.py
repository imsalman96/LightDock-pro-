"""Start Logging / Create Log File(s) and Customize HTML Output dialogs (100% unlocked)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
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

from ..models import HtmlTemplateOptions, ProgramOptions


class CustomizeHtmlDialog(QDialog):
    def __init__(self, tpl: HtmlTemplateOptions, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Customize HTML Output")
        self.resize(560, 440)
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("<b>HTML Header Template</b> (%BACKCOLOR%, %HEADERMSG%):"))
        self.hdr_edit = QTextEdit(tpl.header_template)
        self.hdr_edit.setMaximumHeight(110)
        layout.addWidget(self.hdr_edit)

        layout.addWidget(QLabel("<b>Data Element Template</b> (%TEXTCOLOR%, %DATA%):"))
        self.el_edit = QTextEdit(tpl.element_template)
        self.el_edit.setMaximumHeight(70)
        layout.addWidget(self.el_edit)

        layout.addWidget(QLabel("<b>HTML Footer Template</b> (%FOOTERMSG%):"))
        self.ftr_edit = QTextEdit(tpl.footer_template)
        self.ftr_edit.setMaximumHeight(80)
        layout.addWidget(self.ftr_edit)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def apply_to_template(self, tpl: HtmlTemplateOptions) -> None:
        tpl.header_template = self.hdr_edit.toPlainText()
        tpl.element_template = self.el_edit.toPlainText()
        tpl.footer_template = self.ftr_edit.toPlainText()


class StartLoggingDialog(QDialog):
    def __init__(self, options: ProgramOptions, default_dir: str = ".", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create Log File(s) — Unlimited Logging")
        self.resize(540, 420)
        self._options = options

        layout = QVBoxLayout(self)

        # Log File Format
        g_fmt = QGroupBox("Log File Format")
        vf = QVBoxLayout(g_fmt)
        self.rb_txt = QRadioButton("Plain text file (.txt) — fastest, unlimited size")
        self.rb_htm = QRadioButton("HTML file for web browsers (.htm) — styled colors & fonts")
        self.rb_rtf = QRadioButton("RTF Rich Text Format (.rtf) — Word / Wordpad")
        self.rb_txt.setChecked(True)

        htm_row = QHBoxLayout()
        htm_row.addWidget(self.rb_htm)
        btn_cust = QPushButton("Customize HTML output...")
        btn_cust.clicked.connect(self._customize_html)
        htm_row.addWidget(btn_cust)

        vf.addWidget(self.rb_txt)
        vf.addLayout(htm_row)
        vf.addWidget(self.rb_rtf)
        layout.addWidget(g_fmt)

        # Base File Name
        g_path = QGroupBox("Log File Directory and Base Name")
        hp = QHBoxLayout(g_path)
        self.path_edit = QLineEdit(str(Path(default_dir) / "Docklight_Log"))
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(self._browse)
        hp.addWidget(self.path_edit)
        hp.addWidget(btn_browse)
        layout.addWidget(g_path)

        # Overwrite / Append
        g_mode = QGroupBox("Overwrite / Append Mode")
        hm = QHBoxLayout(g_mode)
        self.rb_append = QRadioButton("Append new data")
        self.rb_overwrite = QRadioButton("Overwrite existing file(s)")
        self.rb_append.setChecked(True)
        hm.addWidget(self.rb_append)
        hm.addWidget(self.rb_overwrite)
        layout.addWidget(g_mode)

        # Representations
        g_rep = QGroupBox("Representation")
        hr = QHBoxLayout(g_rep)
        self.chk_a = QCheckBox("ASCII (_asc)")
        self.chk_h = QCheckBox("HEX (_hex)")
        self.chk_d = QCheckBox("Decimal (_dec)")
        self.chk_b = QCheckBox("Binary (_bin)")
        self.chk_a.setChecked(True)
        self.chk_h.setChecked(True)
        for c in (self.chk_a, self.chk_h, self.chk_d, self.chk_b):
            hr.addWidget(c)
        layout.addWidget(g_rep)

        self.chk_high_speed = QCheckBox("Disable communication window while logging (High Speed Logging)")
        layout.addWidget(self.chk_high_speed)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Choose Log Base File Name", self.path_edit.text())
        if path:
            self.path_edit.setText(path)

    def _customize_html(self) -> None:
        dlg = CustomizeHtmlDialog(self._options.html_template, self)
        if dlg.exec() == QDialog.Accepted:
            dlg.apply_to_template(self._options.html_template)

    def get_params(self) -> dict:
        fmt = 0 if self.rb_txt.isChecked() else (1 if self.rb_htm.isChecked() else 2)
        reps = ""
        if self.chk_a.isChecked():
            reps += "A"
        if self.chk_h.isChecked():
            reps += "H"
        if self.chk_d.isChecked():
            reps += "D"
        if self.chk_b.isChecked():
            reps += "B"
        return {
            "base_path": self.path_edit.text().strip(),
            "append": self.rb_append.isChecked(),
            "representations": reps or "A",
            "format": fmt,
            "high_speed": self.chk_high_speed.isChecked(),
        }
