# SPDX-License-Identifier: GPL-3.0-only
"""Selection, provisioning, isolation and lifecycle tests. No real screens or headset."""
import base64
import contextlib
import io
import json
from pathlib import Path
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import textwrap
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

import host
from picker import Card, candidates, parse_selection, Target, choose

SAMPLE = [
    dict(id=12, pid=8, app="Google Chrome", title="Tab A", width=800, height=600, onScreen=True),
    dict(id=15, pid=8, app="Google Chrome", title="Tab A", width=900, height=750, onScreen=True),
    dict(id=42, pid=17, app="Screen Sharing", title="Test\033[2J\nSession", width=800, height=600, onScreen=True),
    dict(id=16, pid=8, app="Google Chrome", title="Hidden", width=800, height=600, onScreen=False),
]


class SelectionTests(unittest.TestCase):
    def test_horizon_panels_are_independent_internal_activities(self):
        src = Path("android/src/main")
        android = "{http://schemas.android.com/apk/res/android}"
        app = ET.parse(src / "AndroidManifest.xml").find("application")
        self.assertEqual(app.get(android+"resizeableActivity"), "true")
        activities = {a.get(android+"name"): a for a in app.findall("activity")}
        java = src / "java/org/questvrbridge/client"
        for slot, name in [(2, "Second"), (3, "Third"), (4, "Fourth"), (5, "Fifth")]:
            panel = activities["." + name]
            self.assertEqual(panel.get(android+"exported"), "false")
            self.assertIsNone(panel.get(android+"documentLaunchMode"))
            self.assertIn(f"return {slot};", (java / (name+".java")).read_text())
        viewer = (java / "Desks.java").read_text()
        launch = viewer.split("Intent open =", 1)[1].split(";", 1)[0]
        for flag in ["LAUNCH_ADJACENT", "NEW_TASK", "MULTIPLE_TASK"]:
            self.assertIn("Intent.FLAG_ACTIVITY_" + flag, launch)

    def test_selection_uses_window_and_process_ids_only(self):
        rows = candidates(json.dumps(SAMPLE))
        self.assertEqual(len(rows), 3)
        self.assertNotIn("\033", rows[2][1])
        self.assertNotIn("\n", rows[2][1])
        ordered = parse_selection("3, 2 1", rows, 3)
        self.assertEqual(ordered, [Target(42,17), Target(15,8), Target(12,8)])
        self.assertEqual(host.window_commands(ordered)[0], [str(host.BIN), "--window", "42", "17"])
        for invalid in ["", "3 1 2 4", "1 1", "1 0", "-1", "Chrome", "1; exit", "4"]:
            with self.assertRaises(ValueError):
                parse_selection(invalid, rows, 3)
        with self.assertRaises(ValueError):
            parse_selection("1 2", rows, 1)
        with self.assertRaises(ValueError):
            host.window_commands([])
        with self.assertRaises(ValueError):
            candidates(json.dumps([dict(SAMPLE[0], pid=0)]))

    def test_cancel_and_refresh(self):
        output = io.StringIO()
        with patch("sys.stdin.isatty",return_value=True), contextlib.redirect_stdout(output), \
             patch.object(output, "isatty", return_value=True), \
             patch("picker.subprocess.check_output", return_value=json.dumps(SAMPLE).encode()) as events, \
             patch("builtins.input", side_effect=["r","3","q"]):
            self.assertEqual(choose("/capture", 3), [Target(42,17)])
            self.assertEqual(choose("/capture", 3), [])
            self.assertEqual(events.call_count, 3)

    def test_usb_payload_never_contains_window_metadata(self):
        ip, cert = "192.168.1.52", b"test"
        tokens = [secrets.token_bytes(32) for _ in range(3)]
        data = host.pairing_record(ip, cert, tokens, True)
        self.assertEqual(data.splitlines(), [b"1", ip.encode(), b"3", base64.b64encode(cert)] +
                         [base64.b64encode(t) for t in tokens])
        with self.assertRaises(ValueError):
            host.pairing_record(ip, cert, tokens[:1]*2, True)
        legacy = host.pairing_record(ip, cert, tokens[:1], False)
        self.assertEqual(len(legacy.splitlines()), 3)
        with patch("host.sp.run") as run:
            host.write_viewer("single", data)
            self.assertIn("force-stop", run.call_args_list[0].args[0])
            self.assertEqual(run.call_args.kwargs["input"], data)
            self.assertIn("files/single", run.call_args.args[0][-1])
            self.assertNotIn(base64.b64encode(tokens[0]).decode(), str(run.call_args.args))
            host.write_viewer("2", legacy)
            self.assertIn("rm -f files/single", run.call_args.args[0][-1])

    def test_single_mode_has_no_implicit_desktop(self):
        source = Path("Capture.swift").read_text()
        self.assertIn("SCContentFilter(desktopIndependentWindow:", source)
        self.assertIn("config.showsCursor = true", source)
        self.assertIn("config.includeChildWindows = false", source)
        self.assertIn("config.capturesAudio = false", source)
        self.assertIn("applicationId '" + host.APP + "'", Path("android/build.gradle").read_text())
        with patch("host.choose",return_value=[]), patch("host.pair") as provision, \
             patch("host.active_channels") as stream:
            host.serve_windows(True, None)
            provision.assert_not_called()
            stream.assert_not_called()


class LiveTests(unittest.TestCase):
    """Exercise the real TLS listener and subprocess pipes with synthetic H.264 packets."""
    def test_three_streams_reject_cross_slot_and_survive_one_close(self):
        self.check_streams(host.window_commands([Target(i,100+i) for i in range(1,4)]))

    def test_two_cards_three_windows_are_independent(self):
        items = [Card("1"*64), Target(2,102), Card("3"*64), Target(4,104), Target(5,105)]
        self.check_streams(host.mixed_commands(items, 60, "hwhww"))

    def check_streams(self, sources):
        with tempfile.TemporaryDirectory() as d, contextlib.ExitStack() as stack:
            folder = Path(d)
            cert, key = folder / "cert.pem", folder / "key.pem"
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                            "-sha256","-subj","/CN=localhost","-keyout",str(key),"-out",str(cert)],
                           check=True, stderr=subprocess.PIPE)
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.minimum_version = ssl.TLSVersion.TLSv1_3
            server.load_cert_chain(cert, key)
            client = ssl.create_default_context(cafile=str(cert))
            client.minimum_version = ssl.TLSVersion.TLSv1_3
            script = folder / "sender.py"
            script.write_text(textwrap.dedent("""
                import os, sys, struct, time
                if sys.argv[1] == "--hdmi":
                    slot = int(sys.argv[2][0])
                    assert sys.argv[2] == str(slot)*64 and sys.argv[3] == "60"
                    size = (1920, 1080)
                else:
                    assert sys.argv[1] == "--window"
                    slot = int(sys.argv[2])
                    assert int(sys.argv[3]) == 100 + slot
                    size = (1280, 720)
                assert os.environ["TWODESKS_SLOT"] == str(slot)
                for i in range(1 if slot == 1 else 500):
                    payload = struct.pack(">BBHH",7,1,*size) + bytes([0,0,0,1,101,slot])
                    sys.stdout.buffer.write(struct.pack(">I",len(payload)) + payload)
                    sys.stdout.buffer.flush()
                    time.sleep(0.02)
            """))
            tokens = [secrets.token_bytes(32) for _ in sources]
            commands = [[sys.executable, str(script), *c[1:]] for c in sources]
            # Only the test fixture allows loopback and ephemeral ports.
            stack.enter_context(patch("host.addresses", return_value={"127.0.0.1": True}))
            stack.enter_context(patch("host.allowed", side_effect=lambda addr,_: addr == "127.0.0.1"))
            init = host.Channel.__init__
            def dynamic(channel, ip, tls, token, index, command):
                with patch("host.PORT", -index):
                    init(channel, ip, tls, token, index, command)
            stack.enter_context(patch.object(host.Channel, "__init__", dynamic))
            workers = stack.enter_context(host.active_channels("127.0.0.1", server, tokens, commands))

            def connect(index, token):
                addr = workers[index].listener.getsockname()
                raw = socket.create_connection(addr,timeout=5)
                sock = stack.enter_context(client.wrap_socket(raw, server_hostname="localhost"))
                sock.sendall(token)
                return sock

            self.assertEqual(connect(1, tokens[0]).recv(1), b"")
            peers = [connect(i,t) for i,t in enumerate(tokens)]
            streams = [stack.enter_context(p.makefile("rb")) for p in peers]
            for i, pipe in enumerate(streams):
                frame = host.read_frame(pipe)
                self.assertEqual(frame[-1], i+1)
                size = (1920,1080) if sources[i][1] == "--hdmi" else (1280,720)
                self.assertEqual(frame[6:10], struct.pack(">HH", *size))
            workers[0].join(3)
            self.assertFalse(workers[0].is_alive())
            self.assertEqual(streams[0].read(1), b"")
            for i in range(1,len(workers)):
                self.assertEqual(host.read_frame(streams[i])[-1], i+1)
                self.assertTrue(workers[i].is_alive())
            # No reverse channel. Sending application bytes ends only this session.
            peers[1].sendall(b"ignored")
            # Closing without accepting reverse data may produce EOF or a TCP reset.
            with contextlib.suppress(ConnectionResetError, BrokenPipeError, ssl.SSLEOFError):
                self.assertLess(len(streams[1].read(4096)), 4096)
            self.assertTrue(workers[1].is_alive())
            self.assertEqual(host.read_frame(streams[2])[-1], 3)
        self.assertFalse(any(w.is_alive() for w in workers))


if __name__ == "__main__":
    unittest.main(verbosity=2)
