# SPDX-License-Identifier: GPL-3.0-only
import io
import struct
import unittest
import xml.etree.ElementTree as ET
from build import check_blob, CLIENT, HERE, extract
from host import interfaces, allowed, authenticate, read_frame

class Fragments:
    def __init__(self, payload):
        self.data = io.BytesIO(payload)
    def recv(self, count):
        return self.data.read(min(count, 3))

class LocalTests(unittest.TestCase):
    def test_bind_policy(self):
        def line(name, ip, mask, status="active"):
            return f"{name}: flags=1\n  inet {ip} netmask {mask}\n  status: {status}\n"
        net = interfaces(line("en0","192.168.1.2","0xffffff00") +
                         line("en1","10.1.1.2","0xffffff00","inactive") +
                         line("utun1","192.168.2.1","0xffffff00") +
                         line("en2","8.8.8.8","0xffffff00") +
                         line("en3","172.16.1.1","0xff000000"))
        self.assertEqual(list(net), ["192.168.1.2"])
        a = net["192.168.1.2"]
        self.assertTrue(allowed("192.168.1.50", a))
        for bad in ["127.0.0.1", "192.168.1.0", "192.168.1.255", "192.168.1.2",
                    "192.168.2.1", "100.64.1.1", "1.1.1.1"]:
            self.assertFalse(allowed(bad, a), bad)

    def test_capability(self):
        token = bytes(range(32))
        self.assertTrue(authenticate(Fragments(token), token))
        for bad in (b"", token[:31], b"a"*32, token[::-1]):
            self.assertFalse(authenticate(Fragments(bad), token))
        self.assertFalse(authenticate(Fragments(b""), b""))

    def test_packets(self):
        p = struct.pack(">BBHH",7,1,1920,1080) + b"\0\0\0\1\x67"
        frame = struct.pack(">I",len(p)) + p
        self.assertEqual(read_frame(io.BytesIO(frame)), frame)
        for bad in (b"", frame[:-1], b"\xff"*4, b"\0\0\0\0", frame[:4]+b"\x08"+frame[5:],
                    frame[:5]+b"\x02"+frame[6:], frame[:-5]+b"dummy"):
            with self.assertRaises((EOFError,ValueError)):
                read_frame(io.BytesIO(bad))

    def test_allowlist(self):
        check_blob(CLIENT, "171714aedfff7b924f07d6c342b21818681c712e")
        code = extract() + (HERE/"Capture.swift").read_text()
        self.assertIn("config.showsCursor = true", code)
        self.assertIn("config.capturesAudio = false", code)
        for disallowed in ("MouseBridge","CGEvent","AXIsProcess","NSPasteboard","URLSession","print("):
            self.assertNotIn(disallowed, code)
        src = HERE/"android/src/main"
        root = ET.parse(src/"AndroidManifest.xml")
        key = "{http://schemas.android.com/apk/res/android}name"
        self.assertEqual({node.get(key) for node in root.findall("uses-permission")},
                         {"android.permission.INTERNET","android.permission.ACCESS_NETWORK_STATE"})
        android = CLIENT.read_text() + "".join(p.read_text() for p in src.rglob("*.java"))
        self.assertEqual(android.count("getOutputStream().write("), 1)
        for token in ("ClipboardManager", "WebView", "getByName(", "Link.I", "http://", "api.github.com"):
            self.assertNotIn(token, android)

if __name__ == "__main__":
    unittest.main(verbosity=2)
