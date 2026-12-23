"""Comprehensive tests for Docklight Scripting (Unlimited Edition)."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from docklight.channels import ChannelManager
from docklight.checksum import apply_checksum_to_bytes, compute_raw_checksum, validate_checksum_on_bytes
from docklight.logger import CommunicationLogger
from docklight.matcher import ReceiveMatcher, expand_comment_macros
from docklight.models import (
    ChecksumValidationMode,
    CommMode,
    ExpertOptions,
    ProgramOptions,
    ProjectConfig,
    ReceiveSequence,
    SendSequence,
)
from docklight.project_io import (
    find_paired_auto_script,
    load_program_options,
    load_project,
    save_program_options,
    save_project,
)
from docklight.scripting.dl_object import DLObject
from docklight.scripting.engine import ScriptEngine
from docklight.sequence_parser import (
    format_bytes,
    format_tokens,
    parse_sequence,
    tokens_to_bytes_with_params,
)


class TestChecksums(unittest.TestCase):
    def test_manual_vectors_123456789(self):
        data = b"123456789"
        self.assertEqual(compute_raw_checksum("MOD256", data)[0], 0xDD)
        self.assertEqual(compute_raw_checksum("CRC-DOW", data)[0], 0xA1)
        self.assertEqual(compute_raw_checksum("CRC-16", data)[0], 0xBB3D)
        self.assertEqual(compute_raw_checksum("CRC-MODBUS", data)[0], 0x4B37)  # LE = 37 4B
        self.assertEqual(compute_raw_checksum("CRC-CCITT", data)[0], 0x29B1)
        self.assertEqual(compute_raw_checksum("CRC:16,1021,FFFF,0000,No,No", data)[0], 0x29B1)
        self.assertEqual(compute_raw_checksum("CRC-32", data)[0], 0xCBF43926)

    def test_apply_modbus_rtu_and_ascii(self):
        # Manual page 83: 01 06 01 02 00 07 FF FF with CRC-MODBUS L -> 01 06 01 02 00 07 68 34
        rtu = bytes.fromhex("01 06 01 02 00 07 FF FF")
        res = apply_checksum_to_bytes(rtu, "CRC-MODBUS L # Modbus RTU")
        self.assertEqual(res.hex().upper(), "0106010200076834")

        # Manual page 83: (2, -5) LRC-ASCII A @ -4 on ":1103006b0003XX\r\n" -> ":1103006b00037E\r\n"
        asc = b":1103006b0003XX\r\n"
        res_asc = apply_checksum_to_bytes(asc, "(2, -5) LRC-ASCII A @ -4")
        self.assertEqual(res_asc, b":1103006b00037E\r\n")

        ok, _, _ = validate_checksum_on_bytes(res, "CRC-MODBUS L")
        self.assertTrue(ok)


class TestSequenceAndMatcher(unittest.TestCase):
    def test_unlimited_sequence_length_and_roundtrip(self):
        big = " ".join(["AA"] * 3000)  # > 1024 Docklight limit
        toks = parse_sequence(big, "H")
        self.assertEqual(len(toks), 3000)
        self.assertEqual(format_tokens(toks, "H"), big)

    def test_wildcards_and_macros(self):
        # Manual page 29-30: temperature=?##F\r
        toks = parse_sequence("temperature=<?><#><#>F<CR>", "A")
        rseq = ReceiveSequence(name="Temp", tokens=toks, action_comment="New Temp = %_L %_A(13, -3) °F")
        matcher = ReceiveMatcher()
        for payload in (b"temperature=82F\r", b"temperature=102F\r"):
            matched_any = False
            for b in payload:
                res = matcher.feed_byte(1, b, [rseq], "10:20:08.022")
                if res:
                    matched_any = True
                    txt, _ = expand_comment_macros(
                        rseq.action_comment, res[0].matched_bytes, 0, "Temp", 1, "RX", "10:20:08.022"
                    )
                    self.assertIn("82" if b"82" in payload else "102", txt)
            self.assertTrue(matched_any)

    def test_bitwise_and_send_params(self):
        # ^ | 0F | 05 matches byte with bits 0..3 == 0101 (e.g. 0xA5)
        toks = parse_sequence("^^ 0F 05", "H")
        rseq = ReceiveSequence(name="BitMatch", tokens=toks)
        matcher = ReceiveMatcher()
        self.assertEqual(matcher.feed_byte(1, 0xA4, [rseq], "t"), [])
        self.assertEqual(len(matcher.feed_byte(1, 0xA5, [rseq], "t")), 1)

        # Send params
        stoks = parse_sequence("exp=<?><?><?>", "A")
        out = tokens_to_bytes_with_params(stoks, [b"025"])
        self.assertEqual(out, b"exp=025")


class TestProjectAndLogging(unittest.TestCase):
    def test_save_load_project_options_and_logging(self):
        with tempfile.TemporaryDirectory() as tmp:
            ptp = os.path.join(tmp, "demo.ptp")
            auto_pts = os.path.join(tmp, "demo_auto.pts")
            Path(auto_pts).write_text("DL.AddComment \"Auto\"", encoding="utf-8")

            proj = ProjectConfig(comm_mode=CommMode.SEND_RECEIVE, channel1="UDP:LOCALHOST:10001")
            proj.send_sequences.append(SendSequence(name="Ping", tokens=parse_sequence("Ping<CR>", "A")))
            save_project(proj, ptp)
            loaded = load_project(ptp)
            self.assertEqual(loaded.channel1, "UDP:LOCALHOST:10001")
            self.assertEqual(loaded.send_sequences[0].name, "Ping")
            self.assertEqual(find_paired_auto_script(ptp), auto_pts)

            xml_path = os.path.join(tmp, "opts.xml")
            opts = ProgramOptions(font_size=12, plain_text_mode=True)
            save_program_options(opts, xml_path)
            loaded_opts = load_program_options(xml_path)
            self.assertEqual(loaded_opts.font_size, 12)
            self.assertTrue(loaded_opts.plain_text_mode)

            # Test TXT, HTML, RTF logging
            logger = CommunicationLogger()
            for fmt in (0, 1, 2):
                files = logger.start(os.path.join(tmp, f"log_{fmt}"), False, "AH", fmt, False, False, opts)
                logger.log_data(b"Hello", 2, "12:00:00.000 [TX] - ")
                logger.log_comment("OK")
                logger.stop()
                for fp in files:
                    self.assertTrue(os.path.exists(fp))
                    self.assertGreater(os.path.getsize(fp), 0)


class _DummyHost:
    def __init__(self):
        self.comments = []
    def add_comment(self, text, ts_after, pad): self.comments.append(text)
    def clear_comm_windows(self): pass
    def get_receive_counter(self, n): return 0
    def reset_receive_counter(self, n=None): pass
    def format_timestamp(self, dt, ms): return "00:00:00.000"
    def open_project_from_script(self, p): pass
    def quit_from_script(self): pass
    def send_sequence_from_script(self, n, p, r): pass
    def start_communication(self): pass
    def stop_communication(self): pass
    def start_logging(self, *a): pass
    def stop_logging(self): pass
    def is_communicating(self): return False
    def get_channel_settings(self, c): return "COM1"
    def get_channel_status(self, c): return 0
    def get_comm_window_data(self, r): return ""
    def get_script_dir(self): return "."
    def get_dialog_dir(self): return "."
    def get_port_list(self): return "COM1"
    def get_sequence_names(self, s): return ""
    def get_sequence_defs(self, s, p): return ""
    def get_handshake_signals(self): return 0
    def set_handshake_signals(self, r, d): pass
    def pop_receive_comments(self): return ""
    def show_input_box(self, p, t, d): return d
    def show_msg_box(self, p, b, t): return 1
    def show_file_open_dialog(self, *a): return ""
    def show_file_save_dialog(self, *a): return ""
    def load_program_options(self, p): pass
    def save_program_options(self, p): pass
    def set_channel_settings(self, *a): return True
    def set_contents_filter(self, v): pass
    def set_user_output(self, *a): pass
    def set_window_layout(self, l): pass
    def no_of_send_sequences(self): return 0
    def no_of_receive_sequences(self): return 0
    def open_side_channel(self, *a): return True
    def close_side_channel(self, c): pass
    def direct_send(self, c, d): return True


class TestScriptingAndNetwork(unittest.TestCase):
    def test_vbscript_transpiler_and_dl_methods(self):
        host = _DummyHost()
        eng = ScriptEngine(host)
        done = []
        eng.on_finished = lambda err: done.append(err)

        vbs = """
        Dim i, sumVal
        sumVal = 0
        For i = 1 To 5
            sumVal = sumVal + i
        Next
        DL.AddComment "SUM=" & sumVal
        DL.AddComment "CRC=" & DL.CalcChecksum("CRC-32", "123456789", "A")
        DL.AddComment "FLT=" & DL.ConvertSequenceData("toSingle", "3F 9E 06 4B")
        """
        eng.start(vbs, ".")
        for _ in range(100):
            if done:
                break
            time.sleep(0.02)
        self.assertEqual(done, [None])
        self.assertIn("SUM=15", host.comments)
        self.assertIn("CRC=CB F4 39 26", host.comments)
        self.assertIn("FLT=1.234567", host.comments)

    def test_udp_loopback_channel_manager(self):
        received = []
        mgr = ChannelManager(
            on_data=lambda ch, d: received.append((ch, d)),
            on_error=lambda ch, m: None,
            on_status=lambda ch, st: None,
        )
        proj = ProjectConfig(comm_mode=CommMode.SEND_RECEIVE, channel1="UDP:LOCALHOST:19876")
        self.assertTrue(mgr.start(proj, ExpertOptions()))
        mgr.send_on_channel(1, b"HelloUDP")
        for _ in range(50):
            if received:
                break
            time.sleep(0.01)
        mgr.stop()
        self.assertEqual(received, [(1, b"HelloUDP")])

    def test_main_window_instantiation(self):
        app = QApplication.instance() or QApplication([])
        from docklight.ui.main_window import DocklightMainWindow
        win = DocklightMainWindow()
        self.assertEqual(win.project.comm_mode, CommMode.SEND_RECEIVE)
        win.close()


if __name__ == "__main__":
    unittest.main()
