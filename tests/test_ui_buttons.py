"""End-to-end Qt UI tests verifying Save buttons, Toolbar actions, and all Dialogs."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog

from docklight.models import CommMode, FlowControl, ProjectConfig
from docklight.sequence_parser import parse_sequence
from docklight.ui.find_dialog import FindSequenceDialog
from docklight.ui.logging_dialog import CustomizeHtmlDialog, StartLoggingDialog
from docklight.ui.main_window import DocklightMainWindow
from docklight.ui.options_dialog import ExpertOptionsDialog, OptionsDialog
from docklight.ui.param_dialog import SendParamDialog
from docklight.ui.project_settings_dialog import ProjectSettingsDialog
from docklight.ui.sequence_dialog import EditReceiveSequenceDialog, EditSendSequenceDialog


class TestAllUiButtonsAndDialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.win = DocklightMainWindow()

    def tearDown(self) -> None:
        self.win.close()

    def test_save_project_and_save_script_buttons(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj_file = os.path.join(tmp, "my_test.ptp")
            scr_file = os.path.join(tmp, "my_script.pts")
            comm_file = os.path.join(tmp, "comm_out.txt")

            self.win.load_sample_pingpong()
            self.win.script_edit.setPlainText("DL.AddComment \"SavedScript\"")

            # 1. Click Save Project when project_path is None -> Save As dialog -> writes file
            with patch("docklight.ui.main_window.QFileDialog.getSaveFileName", return_value=(proj_file, "")):
                self.win.act_save_proj.trigger()
            self.assertTrue(os.path.exists(proj_file))
            self.assertIn("my_test.ptp", self.win.windowTitle())

            # 2. Modify & click Save Project again (direct overwrite without dialog)
            self.win.project.documentation = "Updated docs"
            self.win.act_save_proj.trigger()
            self.assertIn("Updated docs", open(proj_file, encoding="utf-8").read())

            # 3. Click Save Script -> writes .pts file
            with patch("docklight.ui.main_window.QFileDialog.getSaveFileName", return_value=(scr_file, "")):
                self.win.act_save_script.trigger()
            self.assertTrue(os.path.exists(scr_file))
            self.assertIn("SavedScript", open(scr_file, encoding="utf-8").read())

            # 4. Save Communication Window As
            self.win._append_comment_ui("HelloExport", False, True)
            with patch("docklight.ui.main_window.QFileDialog.getSaveFileName", return_value=(comm_file, "")):
                self.win.act_export_comm.trigger()
            self.assertTrue(os.path.exists(comm_file))
            self.assertIn("HelloExport", open(comm_file, encoding="utf-8").read())

    def test_toolbar_and_sequence_actions(self) -> None:
        # Load sample -> swap -> move -> copy/paste -> clear -> toggle panels -> kbd console -> start/stop UDP
        with patch("docklight.ui.main_window.QMessageBox.information"):
            self.win.load_sample_pingpong()
        self.assertEqual(len(self.win.project.send_sequences), 2)

        # Move Down / Up
        self.win._move_seq("send", 0, 1)
        self.assertEqual(self.win.project.send_sequences[0].name, "Pong")
        self.win._move_seq("send", 1, -1)
        self.assertEqual(self.win.project.send_sequences[0].name, "Ping")

        # Copy & Paste
        self.win._copy_seq("send", 0)
        self.win._paste_seq("send")
        self.assertEqual(len(self.win.project.send_sequences), 3)
        self.win._delete_send(2)
        self.assertEqual(len(self.win.project.send_sequences), 2)

        # Swap Send and Receive lists
        self.win.act_swap_lists.trigger()
        self.assertEqual(self.win.project.send_sequences[0].name, "Ping received")
        self.win.act_swap_lists.trigger()

        # Start & Stop Communication on UDP loopback
        self.win.project.channel1 = "UDP:LOCALHOST:19988"
        self.win.act_start_comm.trigger()
        self.assertTrue(self.win.channel_mgr.is_running)
        self.win.send_sequence_by_index(0)
        self.app.processEvents()
        time.sleep(0.05)
        self.app.processEvents()
        self.assertIn("Ping", self.win.comm_views["A"].toPlainText())
        self.win.act_stop_comm.trigger()
        self.assertFalse(self.win.channel_mgr.is_running)

        # Copy & Clear Comm Window
        self.win.act_copy_comm.trigger()
        self.assertIn("Ping", QApplication.clipboard().text())
        self.win.act_clear_comm.trigger()
        self.assertEqual(self.win.comm_views["A"].toPlainText(), "")

        # Keyboard console & Snapshot & Minimize toggles
        self.win.act_kbd_on.trigger()
        self.assertTrue(self.win._keyboard_console)
        self.win.act_kbd_off.trigger()
        self.assertFalse(self.win._keyboard_console)

        self.win.act_min_doc.trigger()
        self.win.act_min_doc.trigger()
        self.win.act_min_seq.trigger()
        self.win.act_min_seq.trigger()

        # Script Run / Break / Stop
        self.win.script_edit.setPlainText("DL.AddComment \"RunBtnOK\"")
        self.win.act_run_script.trigger()
        for _ in range(50):
            self.app.processEvents()
            if "RunBtnOK" in self.win.comm_views["A"].toPlainText():
                break
            time.sleep(0.02)
        self.assertIn("RunBtnOK", self.win.comm_views["A"].toPlainText())
        self.win.act_stop_script.trigger()

    def test_all_dialogs_instantiate_and_apply(self) -> None:
        # EditSendSequenceDialog
        d_send = EditSendSequenceDialog(0)
        d_send.name_edit.setText("AT")
        d_send.seq_edit.setText("AT<CR>")
        d_send.chk_repeat.setChecked(True)
        d_send.chk_combo.setCurrentText("MOD256")
        s = d_send.to_sequence()
        self.assertEqual(s.name, "AT")
        self.assertTrue(s.repeat_enabled)
        self.assertEqual(s.checksum_spec, "MOD256")

        # EditReceiveSequenceDialog
        d_recv = EditReceiveSequenceDialog(0, ["AT"])
        d_recv.name_edit.setText("OK")
        d_recv.seq_edit.setText("OK<CR>")
        d_recv.comment_edit.setText("Got OK")
        r = d_recv.to_sequence()
        self.assertEqual(r.name, "OK")
        self.assertEqual(r.action_comment, "Got OK")

        # ProjectSettingsDialog
        proj = ProjectConfig()
        d_proj = ProjectSettingsDialog(proj)
        d_proj.rb_monitoring.setChecked(True)
        d_proj.baud_combo.setCurrentText("115200")
        d_proj.fc_radios[FlowControl.MANUAL].setChecked(True)
        d_proj.apply_to_project(proj)
        self.assertEqual(proj.comm_mode, CommMode.MONITORING)
        self.assertEqual(proj.serial1.baud_rate, 115200)
        self.assertEqual(proj.serial1.flow_control, FlowControl.MANUAL)

        # OptionsDialog & ExpertOptionsDialog
        d_opt = OptionsDialog(self.win.options)
        d_opt.chk_plain.setChecked(True)
        d_opt.apply_to_options(self.win.options)
        self.assertTrue(self.win.options.plain_text_mode)

        d_exp = ExpertOptionsDialog(self.win.expert)
        d_exp.chk_no_fwd.setChecked(True)
        d_exp.apply_to_expert(self.win.expert)
        self.assertTrue(self.win.expert.no_data_forwarding)

        # StartLoggingDialog & CustomizeHtmlDialog
        d_log = StartLoggingDialog(self.win.options)
        params = d_log.get_params()
        self.assertIn("A", params["representations"])
        d_html = CustomizeHtmlDialog(self.win.options.html_template)
        d_html.apply_to_template(self.win.options.html_template)

        # FindSequenceDialog & SendParamDialog
        d_find = FindSequenceDialog([s], [r])
        d_find.search_edit.setText("AT")
        self.assertEqual(d_find.search_text(), "AT")

        d_param = SendParamDialog("Test", [(2, 3)])
        d_param._edits[0].setText("99")
        self.assertEqual(d_param.get_param_bytes(), [b"99"])


if __name__ == "__main__":
    unittest.main()
