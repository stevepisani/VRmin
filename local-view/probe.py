#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Measure one or two selected Cam Links locally. No headset, sockets or saved video."""
import argparse
import os
import subprocess as sp
import sys
import threading
import time

from build import OUT, build_mac
from host import read_frame
from picker import card_candidates, parse_selection


def probe(commands, fps, *, duration=10, warmup=8):
    """Drain all encoder pipes concurrently over the same measured interval."""
    jobs, threads = [], []
    counts = [0] * len(commands)
    ready = [threading.Event() for _ in commands]
    failed = threading.Event()

    def drain(slot, pipe):
        try:
            while True:
                packet = read_frame(pipe)
                if packet[6:10] != b"\x07\x80\x04\x38" or (not ready[slot].is_set() and packet[5] != 1):
                    raise ValueError("Expected 1080p H.264 starting with a keyframe")
                counts[slot] += 1
                ready[slot].set()
        except (EOFError, ValueError, OSError):
            failed.set()

    try:
        for slot, command in enumerate(commands):
            job = sp.Popen(command, stdin=sp.DEVNULL, stdout=sp.PIPE, bufsize=0,
                           env={**os.environ, "TWODESKS_SLOT": str(slot+1)})
            jobs.append(job)
            thread = threading.Thread(target=drain, args=(slot, job.stdout), daemon=True)
            threads.append(thread)
            thread.start()
        deadline = time.monotonic() + warmup
        while not all(e.is_set() for e in ready):
            if failed.wait(0.05) or time.monotonic() > deadline:
                raise RuntimeError("An input did not deliver 1080p video. Check the USB buses and source settings.")
        baseline = counts.copy()
        start = time.monotonic()
        if failed.wait(duration):
            raise RuntimeError("A capture stopped during the test. Check signal or permissions.")
        elapsed = time.monotonic() - start
        rates = [(n-b)/elapsed for n,b in zip(counts, baseline)]
        for slot, rate in enumerate(rates, 1):
            print(f"HDMI {slot}  {rate:.1f} encoded fps  (target {fps})")
        return all(rate >= 0.9 * fps for rate in rates)
    finally:
        for job in jobs:
            if job.poll() is None:
                job.terminate()
        for job in jobs:
            try:
                job.wait(timeout=2)
            except sp.TimeoutExpired:
                job.kill()
                job.wait()
        for thread in threads:
            thread.join(timeout=1)
        for job in jobs:
            job.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fps", type=int, choices=(30, 60), default=60)
    args = parser.parse_args()
    binary = OUT / "capture"
    if not binary.exists():
        build_mac()
    cards = card_candidates(sp.check_output([str(binary), "--cards"], timeout=120))
    if not cards:
        sys.exit("No Cam Link 4K detected. Check the USB connection and Camera permission.")
    for i, (_, name) in enumerate(cards, 1):
        print(f"{i}   {name}")
    print("Local 10-second test. Video is encoded in memory and discarded.")
    targets = parse_selection(input("Enter one or two card numbers > "), cards, 2, mixed=True)
    commands = [[str(binary), *target.arguments(args.fps)] for target in targets]
    if not probe(commands, args.fps):
        sys.exit("Below 90% of requested rate. Check 1080p SDR and independent USB buses. Try --fps 30.")
    print("Capture throughput passed. Verify the picture, cursor and end-to-end latency on the Quest.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("Stopped.")
    except (RuntimeError, ValueError) as exc:
        sys.exit(str(exc))
    except (OSError, sp.SubprocessError):
        sys.exit("Capture helper failed. Check the build, USB connection and Camera permission.")
