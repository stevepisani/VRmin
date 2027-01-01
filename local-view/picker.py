# SPDX-License-Identifier: GPL-3.0-only
"""Local-only window picker. No saved titles, remote enumeration or title-based capture."""
from dataclasses import dataclass
import json
import re
import subprocess
import sys
import shutil
import unicodedata

MAX_WINDOWS = 3


@dataclass(frozen=True)
class Target:
    window_id: int
    pid: int

    def arguments(self):
        return ["--window", str(self.window_id), str(self.pid)]


def clean(text):
    # Even browser titles can contain terminal controls, bidi overrides and line breaks.
    return " ".join("".join(c if unicodedata.category(c)[0] != "C" else " "
                            for c in str(text)).split())


def candidates(raw):
    result = []
    seen = set()
    rows = json.loads(raw)
    if not isinstance(rows, list):
        raise ValueError("Invalid window catalog")
    for row in rows:
        wid, pid = row["id"], row["pid"]
        if row.get("onScreen") is not True or wid in seen:
            continue
        if (type(wid) is not int or type(pid) is not int or
                not 0 < wid < 2**32 or not 0 < pid < 2**31):
            raise ValueError("Invalid window identity")
        seen.add(wid)
        app = clean(row["app"])[:36] or "Application"
        title = clean(row["title"])[:110] or "Untitled"
        size = f'{int(row["width"])}×{int(row["height"])}'
        result.append((Target(wid, pid), f"{app}  ·  {title}  [{size}]"))
    return result


def parse_selection(text, rows, limit):
    items = re.split(r"[\s,]+", text.strip())
    if not 1 <= len(items) <= min(limit, MAX_WINDOWS):
        raise ValueError(f"Pick 1 to {limit} different numbers.")
    choices = []
    for value in items:
        if not re.fullmatch(r"[1-9][0-9]{0,6}", value) or int(value) > len(rows):
            raise ValueError("Use the numbers from this list.")
        target = rows[int(value)-1][0]
        if target in choices:
            raise ValueError("Choose each window only once.")
        choices.append(target)
    return choices


def choose(binary, limit):
    """Return exact window identities in the order typed. Never select a default window."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit("Open Terminal on the host Mac to select windows interactively.")
    # Keep names and browser titles out of normal Terminal scrollback.
    print("\033[?1049h", end="", flush=True)
    try:
        while True:
            raw = subprocess.check_output([str(binary), "--list"], timeout=20)
            rows = candidates(raw)
            page, notice = 0, ""
            while True:
                width, height = shutil.get_terminal_size()
                size = max(1, height - 10)
                last = max(0, (len(rows) - 1) // size)
                page = min(page, last)
                print("\033[2J\033[H", end="")
                print(f"TWO DESKS   /   Select windows on this Mac   ·   {page+1}/{last+1}")
                print("Choose only approved windows. Changing tabs changes what the headset sees.")
                print("For client sessions, use the Screen Sharing window in Observe Mode.\n")
                if not rows:
                    print("No eligible windows. Bring one onto this Space and refresh.")
                start = page * size
                for i, (_, label) in enumerate(rows[start:start+size], start=start+1):
                    print(f"{i:3}   {label[:max(16, width-8)]}")
                print(f"\nChoose up to {limit} numbers in panel order, e.g. " + ("2 1" if limit > 1 else "1"))
                print("N / P next or previous page   ·   R refresh   ·   Q cancel")
                print(notice)
                answer = input("Selection > ").strip().lower()
                if answer == "q":
                    return []
                if answer == "r":
                    break
                if answer in ("n", "p"):
                    page = (page + (1 if answer == "n" else -1)) % (last+1)
                    notice = ""
                    continue
                try:
                    return parse_selection(answer, rows, limit)
                except ValueError as err:
                    notice = str(err)
    finally:
        print("\033[2J\033[H\033[?1049l", end="", flush=True)
