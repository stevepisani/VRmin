#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build from a pinned VRmin v0.65 checkout. No stock host, Link or OpenXR entry point."""
from pathlib import Path
import os
import shutil
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "build"
APK = HERE / "android/build/outputs/apk/debug/TwoDesks-debug.apk"
CLIENT = ROOT / "quest-app/app/src/main/java/org/questvrbridge/client/StreamDecoder.java"
RENDER = ROOT / "mac/renderer/main.swift"
APP = "org.questvrbridge.twodesks.studio"


def check_blob(path, expected):
    import hashlib
    data = path.read_bytes()
    actual = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    if actual != expected:
        raise RuntimeError(f"Expected the upstream v0.65 file at {path}")


def extract():
    check_blob(RENDER, "b146f8f48afaaa8d17554135b838f4bd29b6d12e")
    src = RENDER.read_text().splitlines()
    # Fail closed if the upstream blocks move. Only these two audited regions belong here.
    annex = "\n".join(src[2386:2434])
    encoder = "\n".join(src[4607:4683])
    if (not annex.strip().startswith("static func toAnnexB(")
            or not annex.rstrip().endswith("}") or "return (out, isKey)" not in annex
            or not encoder.startswith("final class DeskEncoder {") or not encoder.endswith("\n}")
            or encoder.count("print(") != 1):
        raise RuntimeError("Unexpected renderer layout. Check out VRmin v0.65.")
    # Binary stdout must contain only frames. Force a keyframe each second of changing content.
    encoder = encoder.replace("print(", "message(").replace("NSNumber(value: 120)", "NSNumber(value: 30)")
    header = "import Foundation\nimport VideoToolbox\nimport CoreMedia\nimport CoreVideo\nlet DESK_FPS = 30\n"
    return header + "enum Encoder {\n" + annex + "\n}\n" + encoder + "\n"


def build_mac():
    OUT.mkdir(exist_ok=True)
    codec = OUT / "Codec.swift"
    codec.write_text(extract())
    sp.run(["xcrun", "swiftc", "-parse-as-library", "-swift-version", "5", "-O",
            "-target", "arm64-apple-macos14.2", str(codec), str(HERE / "Capture.swift"),
            str(HERE / "CamLink.swift"), str(HERE / "HDMIEncoder.swift"),
            "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT", "-Xlinker", "__info_plist",
            "-Xlinker", str(HERE / "CaptureInfo.plist"), "-o", str(OUT / "capture")], check=True)


def build_quest():
    check_blob(CLIENT, "171714aedfff7b924f07d6c342b21818681c712e")
    if not shutil.which("gradle"):
        sys.exit("Install Gradle 8.9 and JDK 17, then put gradle on PATH.")
    sp.run(["gradle", "-p", str(HERE / "android"), "--no-daemon", "clean", "assembleDebug"], check=True)
    if not APK.is_file():
        # Different Gradle versions derive the APK name from the root project or directory.
        files = list(APK.parent.glob("*-debug.apk"))
        if len(files) != 1:
            sys.exit("Check the APK output directory before installing.")
        return files[0]
    return APK


def verify_quest():
    if "Quest 2" not in sp.check_output(["adb", "-d", "shell", "getprop", "ro.product.model"], text=True):
        sys.exit("Attach one authorized Quest 2 by USB.")


if __name__ == "__main__":
    os.chdir(HERE)
    action = sys.argv[1:] or ["mac"]
    if action == ["mac"]:
        build_mac()
    elif action == ["quest"]:
        print(build_quest())
    elif action == ["install"]:
        verify_quest()
        apk = build_quest()
        sp.run(["adb", "-d", "install", "-r", str(apk)], check=True)
    else:
        sys.exit("Use python3 build.py mac | quest | install")
