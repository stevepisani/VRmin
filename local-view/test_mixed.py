# SPDX-License-Identifier: GPL-3.0-only
"""Mixed USB / window selection, local keys and v2 pairing. Never touch a real device."""
import base64
import contextlib
import io
import json
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import host
from picker import Card, Target, candidates, card_candidates, choose, parse_selection

A, B = "a" * 64, "b" * 64
CARDS = [{"id": B, "name": "Cam Link 4K"}, {"id": A, "name": "Cam Link 4K"}]
WINDOWS = [dict(id=i, pid=99, width=1280, height=720, onScreen=True,
                title="Private", app="Chrome") for i in range(1, 5)]


class MixedTests(unittest.TestCase):
    def test_distinct_devices_with_duplicate_names_and_no_metadata_leak(self):
        cards = card_candidates(json.dumps(CARDS))
        self.assertEqual([c for c, name in cards], [Card(A), Card(B)])
        self.assertNotEqual(cards[0][1], cards[1][1])
        self.assertNotIn(A, repr(cards))
        rows = cards + candidates(json.dumps(WINDOWS))
        targets = parse_selection("3 2 4 5 1", rows, 5, mixed=True)
        commands = host.mixed_commands(targets, 30, "whwwh")
        self.assertEqual(commands[0], [str(host.BIN), "--window", "1", "99"])
        self.assertEqual(commands[1], [str(host.BIN), "--hdmi", B, "30"])
        self.assertEqual(commands[4], [str(host.BIN), "--hdmi", A, "30"])
        for bad in ["1 1", "3 4", "1 3 4 5 6", "1 2 3 4 5 6"]:
            with self.assertRaises(ValueError):
                parse_selection(bad, rows, 5, mixed=True)
        with self.assertRaises(ValueError):
            parse_selection("1 3", rows, 2, mixed=True, layout="wh")
        with self.assertRaises(ValueError):
            host.mixed_commands([Card(A)], 120, "h")
        with self.assertRaises(ValueError):
            host.mixed_commands([Card(A), Card(A)], 60, "hh")
        with self.assertRaises(ValueError):
            host.window_commands([Card(A)])

    def test_invalid_or_ambiguous_input(self):
        for bad in [[CARDS[0], CARDS[0]], [{"id": "Cam Link 4K"}],
                    [{"id": A + "\n"}], [{"id": 1}], [{"id": "A"*64}], [{}]]:
            with self.assertRaises(ValueError):
                card_candidates(json.dumps(bad))
        with self.assertRaises(ValueError):
            host.mixed_commands([Card(A)], 60, "w")

    def test_picker_requires_explicit_hdmi_and_camera_access(self):
        output = io.StringIO()
        with patch("sys.stdin.isatty", return_value=True), contextlib.redirect_stdout(output), \
             patch.object(output, "isatty", return_value=True), \
             patch("picker.subprocess.check_output", side_effect=[
                 b"[]", json.dumps(WINDOWS), json.dumps(CARDS), json.dumps(WINDOWS),
                 subprocess.CalledProcessError(1, ["capture", "--cards"])
             ]), patch("builtins.input", side_effect=["1", "r", "2 3"]):
            self.assertEqual(choose("capture", 5, mixed=True), [Card(B), Target(1, 99)])
            with self.assertRaisesRegex(SystemExit, "Camera"):
                choose("capture", 5, mixed=True)
        self.assertNotIn(B, output.getvalue())

    def test_usb_record_v2(self):
        tokens = [secrets.token_bytes(32) for _ in range(5)]
        record = host.pairing_record("10.2.3.4", b"cert", tokens, True, "hwhww")
        self.assertEqual(record.splitlines(), [b"2", b"10.2.3.4", b"5", b"hwhww",
                         base64.b64encode(b"cert"), *map(base64.b64encode, tokens)])
        for invalid in ["", "w", "hwwhw\n", "hwwww", "hhwhw", "hwhxw", None]:
            with self.assertRaises(ValueError):
                host.pairing_record("10.2.3.4", b"cert", tokens, True, invalid)
        with self.assertRaises(ValueError):
            host.pairing_record("10.2.3.4", b"cert", tokens[:1], False, "h")

    def test_hdmi_backpressure_only_after_authentication(self):
        tls = MagicMock()
        conn = tls.wrap_socket.return_value.__enter__.return_value
        with patch("host.PORT", 0), patch("host.addresses", return_value={"127.0.0.1": True}), \
             patch("host.allowed", return_value=True), patch("host.send_video") as send, \
             patch("host.authenticate", side_effect=[False, True]):
            worker = host.Channel("127.0.0.1", tls, b"x"*32, 0, ["capture", "--hdmi", A, "60"])
            with worker.listener:
                worker.handle(MagicMock(), "127.0.0.1")
                send.assert_not_called()
                conn.setsockopt.assert_not_called()
                worker.handle(MagicMock(), "127.0.0.1")
                conn.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_SNDBUF, 128*1024)
                conn.settimeout.assert_called_once_with(1.0)
                send.assert_called_once()

    def test_provision_resume_reselect_and_revoke(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            state = Path(tmp)
            for attr in ("STATE", "WINDOWS", "DESKTOP", "MIXED"):
                stack.enter_context(patch.object(host, attr, state if attr == "STATE" else state / attr))
            stack.enter_context(patch("host.verify_quest"))
            stack.enter_context(patch("host.select_address", return_value="10.2.3.4"))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(patch("builtins.input", side_effect=["r", "q"]))
            picker = stack.enter_context(patch("host.choose", side_effect=[
                [Card(A), Target(42, 11)], [Card(B), Target(20, 44)], [Target(42, 11), Card(A)]]))
            write = stack.enter_context(patch("host.write_viewer"))
            attach = stack.enter_context(patch("host.active_channels"))
            host.serve_windows(True, None, mixed=True, fps=30)
            write.assert_called_once()
            slot, record = write.call_args.args
            self.assertEqual(slot, "single")
            self.assertEqual(record.splitlines()[:4], [b"2", b"10.2.3.4", b"2", b"hw"])
            self.assertEqual(host.load_layout(2), "hw")
            self.assertEqual(picker.call_args.kwargs["layout"], "hw")
            self.assertEqual(attach.call_args.args[3][0], [str(host.BIN), "--hdmi", B, "30"])
            self.assertFalse(host.WINDOWS.exists() or host.DESKTOP.exists())
            self.assertNotIn(A.encode(), record)
            for saved in host.MIXED.iterdir():
                self.assertNotIn(A.encode(), saved.read_bytes())
            with self.assertRaises(ValueError):
                host.serve_windows(False, None, mixed=True)
            self.assertEqual(attach.call_count, 2)
            (host.MIXED / "layout").write_text("w?")
            with self.assertRaises(SystemExit):
                host.serve_windows(False, None, mixed=True)
            with patch("sys.argv", ["host.py","revoke"]), patch("host.os.umask"):
                host.main()
            self.assertFalse(list(host.MIXED.iterdir()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
