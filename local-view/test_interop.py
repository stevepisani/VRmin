# SPDX-License-Identifier: GPL-3.0-only
"""Pass the real mixed-mode USB record through the Android pairing parser."""
import subprocess

from build import OUT
from host import pairing_record


if __name__ == "__main__":
    # Synthetic credentials only. No ADB, device, network or saved pairing.
    tokens = [bytes([slot]) * 32 for slot in range(1, 6)]
    record = pairing_record("192.168.1.28", bytes([1, 2, 3]), tokens, True, "whwhw")
    subprocess.run(["java", "-cp", str(OUT / "test"), "org.questvrbridge.client.ConfigTest",
                    "--host-record"], input=record, check=True, timeout=15)
