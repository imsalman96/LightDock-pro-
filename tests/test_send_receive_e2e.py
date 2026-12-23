"""Deep end-to-end verification of Send/Receive, Auto-Answer, Checksums, TCP/UDP, Repeat, Snapshot, Keyboard Console, and Logging."""

from __future__ import annotations

import os
import tempfile
import time
import unittest

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from docklight.channels import ChannelManager
from docklight.models import (
    ChecksumValidationMode,
    CommMode,
    ExpertOptions,
    ProjectConfig,
    ReceiveSequence,
    SendSequence,
)
from docklight.sequence_parser import parse_sequence
from docklight.ui.main_window import DocklightMainWindow


class TestSendReceiveEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.win = DocklightMainWindow()

    def tearDown(self) -> None:
        self.win.close()

    def _pump(self, seconds: float = 0.15) -> None:
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def test_udp_ping_pong_auto_answer_and_all_tabs(self) -> None:
        """Click Send button on Ping -> UDP loopback -> Receive 'Ping' triggers auto-answer 'Pong' & comment."""
        self.win.project = ProjectConfig(
            comm_mode=CommMode.SEND_RECEIVE,
            channel1="UDP:LOCALHOST:19801",
            send_sequences=[
                SendSequence(name="Ping", tokens=parse_sequence("Ping", "A")),
                SendSequence(name="Pong", tokens=parse_sequence("Pong", "A")),
            ],
            receive_sequences=[
                ReceiveSequence(
                    name="GotPing",
                    tokens=parse_sequence("Ping", "A"),
                    action_answer_index=1,
                    action_comment="PING_OK",
                    action_stop=True,  # Stop after Pong so it doesn't loop forever
                ),
            ],
        )
        self.win.options.show_binary = True
        self.win._refresh_sequence_tables()
        self.win.act_start_comm.trigger()
        self.assertTrue(self.win.channel_mgr.is_running)

        # Click the actual '--->' Send QPushButton in row 0
        send_btn = self.win.send_table.cellWidget(0, 0)
        self.assertIsNotNone(send_btn)
        send_btn.click()

        self._pump(0.25)

        asc = self.win.comm_views["A"].toPlainText()
        hx = self.win.comm_views["H"].toPlainText()
        dec = self.win.comm_views["D"].toPlainText()
        bn = self.win.comm_views["B"].toPlainText()

        self.assertIn("Ping", asc)
        self.assertIn("Pong", asc)
        self.assertIn("PING_OK", asc)
        self.assertIn("50 69 6E 67", hx)      # "Ping" in HEX
        self.assertIn("080 105 110 103", dec) # "Ping" in Decimal
        self.assertIn("01010000", bn)         # 'P' in Binary
        self.assertEqual(self.win.matcher.get_counter(0), 1)
        self.assertFalse(self.win.channel_mgr.is_running)  # action_stop stopped it

    def test_tcp_server_client_send_receive(self) -> None:
        """Real TCP Server <-> TCP Client communication between two ChannelManagers."""
        srv_rx = []
        cli_rx = []
        srv_mgr = ChannelManager(lambda c, d: srv_rx.append(d), lambda c, m: None, lambda c, s: None)
        cli_mgr = ChannelManager(lambda c, d: cli_rx.append(d), lambda c, m: None, lambda c, s: None)

        try:
            srv_proj = ProjectConfig(comm_mode=CommMode.SEND_RECEIVE, channel1="SERVER:19802")
            cli_proj = ProjectConfig(comm_mode=CommMode.SEND_RECEIVE, channel1="LOCALHOST:19802")
            self.assertTrue(srv_mgr.start(srv_proj, ExpertOptions()))
            self.assertTrue(cli_mgr.start(cli_proj, ExpertOptions()))

            # Wait for TCP handshake
            for _ in range(50):
                if cli_mgr.get_status(1) == 1 and srv_mgr.get_status(1) == 1:
                    break
                time.sleep(0.02)

            self.assertEqual(cli_mgr.get_status(1), 1)
            self.assertEqual(srv_mgr.get_status(1), 1)

            self.assertTrue(cli_mgr.send_on_channel(1, b"CMD_HELLO"))
            for _ in range(50):
                if srv_rx:
                    break
                time.sleep(0.02)
            self.assertEqual(b"".join(srv_rx), b"CMD_HELLO")

            self.assertTrue(srv_mgr.send_on_channel(1, b"ACK_HELLO"))
            for _ in range(50):
                if cli_rx:
                    break
                time.sleep(0.02)
            self.assertEqual(b"".join(cli_rx), b"ACK_HELLO")
        finally:
            cli_mgr.stop()
            srv_mgr.stop()

    def test_modbus_crc_send_and_receive_validation(self) -> None:
        """Send Sequence with wildcard + CRC-MODBUS L -> Receive Sequence validates CRC OK."""
        self.win.project = ProjectConfig(
            comm_mode=CommMode.SEND_RECEIVE,
            channel1="UDP:LOCALHOST:19803",
            send_sequences=[
                SendSequence(
                    name="ReadReg",
                    tokens=parse_sequence("?? 04 00 03 00 01 FF FF", "H"),
                    checksum_spec="CRC-MODBUS L",
                ),
            ],
            receive_sequences=[
                ReceiveSequence(
                    name="ValidModbus",
                    tokens=parse_sequence("?? 04 00 03 00 01 ?? ??", "H"),
                    checksum_spec="CRC-MODBUS L",
                    checksum_mode=ChecksumValidationMode.OK,
                    action_comment="CRC_VALID",
                ),
            ],
        )
        self.win._refresh_sequence_tables()
        self.win.act_start_comm.trigger()
        self.win.send_sequence_by_index(0, [b"\x01"])
        self._pump(0.2)
        self.win.act_stop_comm.trigger()

        hx = self.win.comm_views["H"].toPlainText()
        self.assertIn("01 04 00 03 00 01 C1 CA", hx)  # Exact Modbus CRC from manual p.55!
        self.assertIn("CRC_VALID", self.win.comm_views["A"].toPlainText())
        self.assertEqual(self.win.matcher.get_counter(0), 1)

    def test_repeat_timer_and_logging_and_keyboard_console(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_base = os.path.join(tmp, "e2e_log")
            self.win.project = ProjectConfig(
                comm_mode=CommMode.SEND_RECEIVE,
                channel1="UDP:LOCALHOST:19804",
                send_sequences=[
                    SendSequence(
                        name="Beat",
                        tokens=parse_sequence("HB", "A"),
                        repeat_enabled=True,
                        repeat_interval_sec=0.05,
                    ),
                ],
                receive_sequences=[
                    ReceiveSequence(name="GotHB", tokens=parse_sequence("HB", "A")),
                ],
            )
            self.win._refresh_sequence_tables()
            self.win.logger.start(log_base, False, "AH", 0, False, False, self.win.options)
            self.win.act_start_comm.trigger()
            self._pump(0.22)

            # Also test Keyboard Console typing 'Z'
            self.win.act_kbd_on.trigger()
            ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Z, Qt.NoModifier, "Z")
            self.win.eventFilter(self.win.comm_views["A"], ev)
            self._pump(0.1)

            self.win.act_stop_comm.trigger()
            self.win.stop_logging()

            self.assertGreaterEqual(self.win.matcher.get_counter(0), 2)
            asc_log = open(log_base + "_asc.txt", encoding="utf-8").read()
            self.assertIn("HB", asc_log)
            self.assertIn("Z", asc_log)

    def test_script_onsend_and_onreceive_hooks(self) -> None:
        self.win.project = ProjectConfig(
            comm_mode=CommMode.SEND_RECEIVE,
            channel1="UDP:LOCALHOST:19805",
            send_sequences=[SendSequence(name="Msg", tokens=parse_sequence("ABC", "A"))],
            receive_sequences=[ReceiveSequence(name="Any", tokens=parse_sequence("XYZ", "A"))],
        )
        self.win._refresh_sequence_tables()
        self.win.script_edit.setPlainText(
            """
            DL.StartCommunication
            DL.SendSequence "Msg"
            DL.WaitForSequence "Any", 1, 2000
            DL.AddComment "HOOK_DONE"
            DL.StopCommunication
            Sub DL_OnSend()
                DL.OnSend_SetData "XYZ", "A"
            End Sub
            Sub DL_OnReceive()
                DL.AddComment "ONRECV=" & DL.OnReceive_GetData("A")
            End Sub
            """
        )
        self.win.act_run_script.trigger()
        for _ in range(80):
            self.app.processEvents()
            if "HOOK_DONE" in self.win.comm_views["A"].toPlainText():
                break
            time.sleep(0.02)
        self._pump(0.1)
        self.win.act_stop_script.trigger()

        out = self.win.comm_views["A"].toPlainText()
        self.assertIn("HOOK_DONE", out)
        self.assertIn("ONRECV=XYZ", out)


if __name__ == "__main__":
    unittest.main()
