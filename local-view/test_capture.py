# SPDX-License-Identifier: GPL-3.0-only
"""Offline checks for the source kit, real encoder framing and device isolation."""
from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import plistlib
import subprocess
import sys
import unittest

from host import BIN, read_frame
from probe import probe

class CapturePolicy(unittest.TestCase):
    def test_opt_in_video_only(self):
        props = plistlib.loads(Path("CaptureInfo.plist").read_bytes())
        self.assertIn("Cam Link", props["NSCameraUsageDescription"])
        self.assertNotIn("NSMicrophoneUsageDescription", props)
        cam = Path("CamLink.swift").read_text()
        self.assertIn("device.isConnected", cam)
        self.assertIn("kAudioDeviceTransportTypeUSB", cam)
        self.assertIn("!device.isContinuityCamera", cam)
        self.assertIn("cards().first(where: { $0.id == id })", cam)
        self.assertIn("alwaysDiscardsLateVideoFrames = true", cam)
        self.assertLess(cam.index("device.lockForConfiguration()"), cam.index("session.startRunning()"))
        self.assertLess(cam.index("session.startRunning()"), cam.index("device.unlockForConfiguration()"))
        self.assertIn("video.setSampleBufferDelegate", cam)
        capture = cam + Path("HDMIEncoder.swift").read_text()
        for token in ["AVCaptureDevice.default", "AVCaptureAudio", "AVCaptureMovie", "AVAssetWriter",
                      "URLSession", "CGEvent", "NSPasteboard", "import Network", "print("]:
            self.assertNotIn(token, capture)
        self.assertIn("Mauricio León", Path("Plugview-LICENSE.txt").read_text())

    def test_offline_probe(self):
        # These feeders never open cameras. Verify concurrency, dimensions and early loss.
        fake = """import os, struct, sys, time
assert os.environ['TWODESKS_SLOT'] == sys.argv[1]
packet = struct.pack('>IBBHHIB', 11, 7, 1, int(sys.argv[2]), 1080, 1, 0x65)
while True:
    sys.stdout.buffer.write(packet)
    sys.stdout.buffer.flush()
    time.sleep(.005)
"""
        commands = [[sys.executable, "-c", fake, str(i), "1920"] for i in (1, 2)]
        self.assertTrue(probe(commands, 30, duration=0.35, warmup=3))
        commands[1][-1] = "1280"
        with self.assertRaises(RuntimeError):
            probe(commands, 30, duration=0.35, warmup=3)

    @unittest.skipUnless(sys.platform == "darwin", "VideoToolbox requires macOS")
    def test_simultaneous_video_encoders(self):
        def run(_):
            result = subprocess.run([str(BIN), "--codec-test"], capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            data = io.BytesIO(result.stdout)
            frames = [read_frame(data)[4:] for _ in range(3)]
            self.assertFalse(data.read(1))
            self.assertEqual(frames[0][1], 1)
            for frame in frames:
                self.assertEqual(frame[2:6], b"\x07\x80\x04\x38")
            units = {n[0] & 31 for n in frames[0][6:].split(b"\0\0\0\1") if n}
            self.assertTrue({7,8,5} <= units, units)  # SPS, PPS and IDR
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(run, range(2)))

if __name__ == "__main__":
    unittest.main(verbosity=2)
