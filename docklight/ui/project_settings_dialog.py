"""Project Settings dialog (Communication, Flow Control, Communication Filter)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..channels.serial_channel import list_available_ports
from ..models import CommMode, ContentsFilter, FlowControl, ProjectConfig, SerialSettings


class ProjectSettingsDialog(QDialog):
    def __init__(self, project: ProjectConfig, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Project Settings")
        self.resize(540, 440)
        self._project = project

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        self._build_comm_tab()
        self._build_flow_tab()
        self._build_filter_tab()

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _build_comm_tab(self) -> None:
        tab = QWidget()
        v = QVBoxLayout(tab)

        g_mode = QGroupBox("Communication Mode")
        h_mode = QHBoxLayout(g_mode)
        self.rb_send_recv = QRadioButton("Send/Receive")
        self.rb_monitoring = QRadioButton("Monitoring (receive only)")
        if self._project.comm_mode == CommMode.MONITORING:
            self.rb_monitoring.setChecked(True)
        else:
            self.rb_send_recv.setChecked(True)
        self.rb_monitoring.toggled.connect(self._update_channel2_enabled)
        h_mode.addWidget(self.rb_send_recv)
        h_mode.addWidget(self.rb_monitoring)
        v.addWidget(g_mode)

        g_ch = QGroupBox("Communication Channels (COM, TCP/UDP, Named Pipe, USB HID)")
        f_ch = QFormLayout(g_ch)
        ports = list_available_ports()
        presets = ports + [
            "LOCALHOST:10001",
            "SERVER:10001",
            "PROXY:10001",
            "UDP:LOCALHOST:10001",
            "UDP:10001",
            "PIPE:myNamedPipe",
            "USBHID:04D9:A052:I",
            "TAP0",
            "VTP0",
        ]
        self.ch1_combo = QComboBox()
        self.ch1_combo.setEditable(True)
        self.ch1_combo.addItems(presets)
        self.ch1_combo.setCurrentText(self._project.channel1)

        self.ch2_combo = QComboBox()
        self.ch2_combo.setEditable(True)
        self.ch2_combo.addItems(presets + ["TAP1", "VTP1"])
        self.ch2_combo.setCurrentText(self._project.channel2)

        f_ch.addRow("Channel 1 (RX / Send-Receive):", self.ch1_combo)
        f_ch.addRow("Channel 2 (Monitoring):", self.ch2_combo)
        v.addWidget(g_ch)

        g_ser = QGroupBox("COM Port Settings")
        f_ser = QFormLayout(g_ser)
        self.baud_combo = QComboBox()
        self.baud_combo.setEditable(True)
        self.baud_combo.addItems([
            "None", "110", "300", "600", "1200", "2400", "4800", "9600",
            "14400", "19200", "38400", "57600", "115200", "230400",
            "460800", "921600", "1000000", "2000000", "3000000",
        ])
        self.baud_combo.setCurrentText("None" if self._project.serial1.baud_rate == 0 else str(self._project.serial1.baud_rate))

        self.data_bits_combo = QComboBox()
        self.data_bits_combo.addItems(["5", "6", "7", "8"])
        self.data_bits_combo.setCurrentText(str(self._project.serial1.data_bits))

        self.stop_bits_combo = QComboBox()
        self.stop_bits_combo.addItems(["1", "1.5", "2"])
        self.stop_bits_combo.setCurrentText(str(self._project.serial1.stop_bits))

        self.parity_combo = QComboBox()
        self.parity_combo.addItems(["NONE", "ODD", "EVEN", "MARK", "SPACE"])
        self.parity_combo.setCurrentText(self._project.serial1.parity.upper())

        self.parity_err_edit = QLineEdit(
            "(ignore)" if self._project.serial1.parity_error_char < 0 else str(self._project.serial1.parity_error_char)
        )

        f_ser.addRow("Baud Rate:", self.baud_combo)
        f_ser.addRow("Data Bits:", self.data_bits_combo)
        f_ser.addRow("Stop Bits:", self.stop_bits_combo)
        f_ser.addRow("Parity:", self.parity_combo)
        f_ser.addRow("Parity Error Char:", self.parity_err_edit)
        v.addWidget(g_ser)

        self._update_channel2_enabled()
        self.tabs.addTab(tab, "Communication")

    def _update_channel2_enabled(self) -> None:
        self.ch2_combo.setEnabled(self.rb_monitoring.isChecked())

    def _build_flow_tab(self) -> None:
        tab = QWidget()
        v = QVBoxLayout(tab)
        g = QGroupBox("Flow Control Support")
        lv = QVBoxLayout(g)
        self.fc_radios = {
            FlowControl.OFF: QRadioButton("Off (RTS and DTR enabled when opened)"),
            FlowControl.MANUAL: QRadioButton("Manual (Control RTS/DTR manually & monitor CTS/DSR/DCD/RI)"),
            FlowControl.RTS_CTS: QRadioButton("Hardware Handshaking (RTS/CTS)"),
            FlowControl.XON_XOFF: QRadioButton("Software Handshaking (XON/XOFF)"),
            FlowControl.RS485_TRANSCEIVER: QRadioButton("RS485 Transceiver Control (RTS toggle on transmit)"),
        }
        cur_fc = self._project.serial1.flow_control
        for fc, rb in self.fc_radios.items():
            rb.setChecked(fc == cur_fc)
            lv.addWidget(rb)
        v.addWidget(g)
        v.addStretch()
        self.tabs.addTab(tab, "Flow Control")

    def _build_filter_tab(self) -> None:
        tab = QWidget()
        v = QVBoxLayout(tab)

        g_filt = QGroupBox("Contents Filter")
        lf = QVBoxLayout(g_filt)
        self.filter_combo = QComboBox()
        self.filter_combo.addItems([
            "Show all original communication data (Channel 1 and Channel 2)",
            "Show Channel 1 or [TX] data only",
            "Show Channel 2 or [RX] data only",
            "Hide all original serial data, show additional comments only",
        ])
        self.filter_combo.setCurrentIndex(int(self._project.contents_filter))
        lf.addWidget(self.filter_combo)
        v.addWidget(g_filt)

        g_alias = QGroupBox("Channel Alias")
        fa = QFormLayout(g_alias)
        self.alias1_edit = QLineEdit(self._project.channel1_alias)
        self.alias1_edit.setPlaceholderText("e.g. RX or Device")
        self.alias2_edit = QLineEdit(self._project.channel2_alias)
        self.alias2_edit.setPlaceholderText("e.g. TX or Docklight")
        fa.addRow("Channel 1 Alias:", self.alias1_edit)
        fa.addRow("Channel 2 Alias:", self.alias2_edit)
        v.addWidget(g_alias)
        v.addStretch()

        self.tabs.addTab(tab, "Communication Filter")

    def apply_to_project(self, project: ProjectConfig) -> None:
        project.comm_mode = CommMode.MONITORING if self.rb_monitoring.isChecked() else CommMode.SEND_RECEIVE
        project.channel1 = self.ch1_combo.currentText().strip() or "COM1"
        project.channel2 = self.ch2_combo.currentText().strip() or "COM2"

        baud_txt = self.baud_combo.currentText().strip()
        baud = 0 if baud_txt.lower() == "none" else int(baud_txt)
        perr_txt = self.parity_err_edit.text().strip()
        perr = -1 if perr_txt.lower() == "(ignore)" else int(perr_txt)

        fc = FlowControl.OFF
        for k, rb in self.fc_radios.items():
            if rb.isChecked():
                fc = k
                break

        project.serial1 = SerialSettings(
            baud_rate=baud,
            data_bits=int(self.data_bits_combo.currentText()),
            stop_bits=self.stop_bits_combo.currentText(),
            parity=self.parity_combo.currentText().upper(),
            parity_error_char=perr,
            flow_control=fc,
        )
        project.serial2 = SerialSettings(
            baud_rate=baud,
            data_bits=int(self.data_bits_combo.currentText()),
            stop_bits=self.stop_bits_combo.currentText(),
            parity=self.parity_combo.currentText().upper(),
            parity_error_char=perr,
            flow_control=fc,
        )
        project.contents_filter = ContentsFilter(self.filter_combo.currentIndex())
        project.channel1_alias = self.alias1_edit.text().strip()
        project.channel2_alias = self.alias2_edit.text().strip()
