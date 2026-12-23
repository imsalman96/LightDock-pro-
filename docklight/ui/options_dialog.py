"""Options and Expert Options dialogs."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..models import ExpertOptions, ProgramOptions


class OptionsDialog(QDialog):
    def __init__(self, options: ProgramOptions, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Options")
        self.resize(520, 440)
        self._opts = options
        self._colors = {
            "back": options.back_color,
            "ch1": options.ch1_color,
            "ch2": options.ch2_color,
            "comment": options.comment_color,
        }

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        # Display Tab
        t_disp = QWidget()
        vd = QVBoxLayout(t_disp)
        self.chk_plain = QCheckBox("Plain Text Output (faster display, no colors & fonts)")
        self.chk_plain.setChecked(options.plain_text_mode)
        vd.addWidget(self.chk_plain)

        f_disp = QFormLayout()
        self.spin_font_size = QSpinBox()
        self.spin_font_size.setRange(7, 28)
        self.spin_font_size.setValue(options.font_size)
        f_disp.addRow("Font Size:", self.spin_font_size)

        for key, label in (
            ("back", "Background Color"),
            ("ch1", "Channel 1 / RX Color"),
            ("ch2", "Channel 2 / TX Color"),
            ("comment", "Comment Color"),
        ):
            btn = QPushButton(self._colors[key])
            btn.setStyleSheet(f"background-color: {self._colors[key]};")
            btn.clicked.connect(lambda _=False, k=key, b=btn: self._pick_color(k, b))
            f_disp.addRow(label + ":", btn)

        self.ctrl_combo = QComboBox()
        self.ctrl_combo.addItems([
            "Show Control Characters as <CR>, <LF>, ...",
            "Suppress Control Characters (except CR/LF)",
            "Raw ASCII characters",
        ])
        ctrl_map = {"names": 0, "suppress": 1, "raw": 2}
        self.ctrl_combo.setCurrentIndex(ctrl_map.get(options.control_char_mode, 0))
        f_disp.addRow("Control Characters:", self.ctrl_combo)
        vd.addLayout(f_disp)
        tabs.addTab(t_disp, "Display")

        # Display Modes Tab
        t_modes = QWidget()
        vm = QVBoxLayout(t_modes)
        g_modes = QGroupBox("Communication Window Modes")
        lm = QVBoxLayout(g_modes)
        self.chk_ascii = QCheckBox("ASCII")
        self.chk_hex = QCheckBox("HEX")
        self.chk_dec = QCheckBox("Decimal")
        self.chk_bin = QCheckBox("Binary")
        self.chk_ascii.setChecked(options.show_ascii)
        self.chk_hex.setChecked(options.show_hex)
        self.chk_dec.setChecked(options.show_decimal)
        self.chk_bin.setChecked(options.show_binary)
        for c in (self.chk_ascii, self.chk_hex, self.chk_dec, self.chk_bin):
            lm.addWidget(c)
        vm.addWidget(g_modes)
        vm.addStretch()
        tabs.addTab(t_modes, "Display Modes")

        # Date/Time Stamps Tab
        t_ts = QWidget()
        vt = QVBoxLayout(t_ts)
        self.chk_ts_dir = QCheckBox("Insert date/time stamp when data direction changes")
        self.chk_ts_dir.setChecked(options.timestamp_on_direction_change)
        vt.addWidget(self.chk_ts_dir)

        row_clk = QHBoxLayout()
        self.chk_ts_clk = QCheckBox("Clock - additional date/time stamp every")
        self.chk_ts_clk.setChecked(options.timestamp_clock_enabled)
        self.spin_clk = QDoubleSpinBox()
        self.spin_clk.setRange(0.1, 3600.0)
        self.spin_clk.setValue(options.timestamp_clock_interval_sec)
        self.spin_clk.setSuffix(" sec")
        row_clk.addWidget(self.chk_ts_clk)
        row_clk.addWidget(self.spin_clk)
        vt.addLayout(row_clk)

        row_pause = QHBoxLayout()
        self.chk_ts_pause = QCheckBox("Pause detection - additional time stamp after")
        self.chk_ts_pause.setChecked(options.timestamp_pause_enabled)
        self.spin_pause = QSpinBox()
        self.spin_pause.setRange(10, 60000)
        self.spin_pause.setValue(options.timestamp_pause_ms)
        self.spin_pause.setSuffix(" ms")
        row_pause.addWidget(self.chk_ts_pause)
        row_pause.addWidget(self.spin_pause)
        vt.addLayout(row_pause)

        self.chk_date = QCheckBox("Include Date in time stamp")
        self.chk_date.setChecked(options.timestamp_include_date)
        vt.addWidget(self.chk_date)

        self.chk_ms3 = QCheckBox("1/1000 seconds precision (uncheck for 1/100s)")
        self.chk_ms3.setChecked(options.timestamp_ms_precision == 3)
        vt.addWidget(self.chk_ms3)
        vt.addStretch()
        tabs.addTab(t_ts, "Date/Time Stamps")

        # Control Characters Shortcuts Tab (Manual 9.11)
        t_cc = QWidget()
        vcc = QVBoxLayout(t_cc)
        vcc.addWidget(QLabel("Predefined Control Character Shortcuts (Edit Sequence & Keyboard Console):"))
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem, QHeaderView
        self.cc_table = QTableWidget(0, 3)
        self.cc_table.setHorizontalHeaderLabels(["ASCII Code", "Shortcut", "Editor Label"])
        self.cc_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for code, (sc, ed) in sorted(options.control_shortcuts.items()):
            r = self.cc_table.rowCount()
            self.cc_table.insertRow(r)
            self.cc_table.setItem(r, 0, QTableWidgetItem(str(code)))
            self.cc_table.setItem(r, 1, QTableWidgetItem(sc))
            self.cc_table.setItem(r, 2, QTableWidgetItem(ed))
        vcc.addWidget(self.cc_table)
        tabs.addTab(t_cc, "Control Char Shortcuts")

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _pick_color(self, key: str, btn: QPushButton) -> None:
        c = QColorDialog.getColor(parent=self)
        if c.isValid():
            self._colors[key] = c.name()
            btn.setText(c.name())
            btn.setStyleSheet(f"background-color: {c.name()};")

    def apply_to_options(self, options: ProgramOptions) -> None:
        options.plain_text_mode = self.chk_plain.isChecked()
        options.font_size = self.spin_font_size.value()
        options.back_color = self._colors["back"]
        options.ch1_color = self._colors["ch1"]
        options.ch2_color = self._colors["ch2"]
        options.comment_color = self._colors["comment"]
        options.control_char_mode = ["names", "suppress", "raw"][self.ctrl_combo.currentIndex()]
        options.show_ascii = self.chk_ascii.isChecked()
        options.show_hex = self.chk_hex.isChecked()
        options.show_decimal = self.chk_dec.isChecked()
        options.show_binary = self.chk_bin.isChecked()
        options.timestamp_on_direction_change = self.chk_ts_dir.isChecked()
        options.timestamp_clock_enabled = self.chk_ts_clk.isChecked()
        options.timestamp_clock_interval_sec = self.spin_clk.value()
        options.timestamp_pause_enabled = self.chk_ts_pause.isChecked()
        options.timestamp_pause_ms = self.spin_pause.value()
        options.timestamp_include_date = self.chk_date.isChecked()
        options.timestamp_ms_precision = 3 if self.chk_ms3.isChecked() else 2


class ExpertOptionsDialog(QDialog):
    def __init__(self, expert: ExpertOptions, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Expert Options")
        self.resize(440, 240)
        layout = QVBoxLayout(self)

        self.chk_high_prio = QCheckBox("External / High Priority Process Mode")
        self.chk_high_prio.setChecked(expert.high_priority_process)

        self.chk_no_fwd = QCheckBox("No Data Forwarding (Passive Monitoring Mode)")
        self.chk_no_fwd.setChecked(expert.no_data_forwarding)

        self.chk_no_io_err = QCheckBox("Disable I/O error detection on Windows COM devices")
        self.chk_no_io_err.setChecked(expert.disable_io_error_detection)

        self.chk_multi_tcp = QCheckBox("Unlimited Multi-Client TCP Server (Unlocked Feature)")
        self.chk_multi_tcp.setChecked(expert.unlimited_tcp_clients)

        for w in (self.chk_high_prio, self.chk_no_fwd, self.chk_no_io_err, self.chk_multi_tcp):
            layout.addWidget(w)

        layout.addStretch()
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def apply_to_expert(self, expert: ExpertOptions) -> None:
        expert.high_priority_process = self.chk_high_prio.isChecked()
        expert.no_data_forwarding = self.chk_no_fwd.isChecked()
        expert.disable_io_error_detection = self.chk_no_io_err.isChecked()
        expert.unlimited_tcp_clients = self.chk_multi_tcp.isChecked()
