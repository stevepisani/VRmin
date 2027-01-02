# SPDX-License-Identifier: GPL-3.0-only
"""Local-only source picker. No saved titles or device IDs, no remote enumeration."""
from dataclasses import dataclass, field
import json
import re
import subprocess
import sys
import shutil
import unicodedata

MAX_WINDOWS = 3
MAX_CARDS = 2
MAX_PANELS = MAX_CARDS + MAX_WINDOWS


@dataclass(frozen=True)
class Target:
    window_id: int
    pid: int

    def arguments(self):
        return ["--window", str(self.window_id), str(self.pid)]


@dataclass(frozen=True)
class Card:
    # An opaque hash from the Swift helper. Never a device name, default, or USB index.
    identity: str = field(repr=False)

    def __post_init__(self):
        if not isinstance(self.identity, str) or not re.fullmatch("[0-9a-f]{64}", self.identity):
            raise ValueError("Invalid HDMI identity")

    def arguments(self, fps):
        if fps not in (30, 60):
            raise ValueError("Use 30 or 60 fps")
        return ["--hdmi", self.identity, str(fps)]


def validate_layout(layout, count):
    if (not isinstance(layout, str) or len(layout) != count or not re.fullmatch("[wh]+", layout)
            or not 1 <= layout.count("h") <= MAX_CARDS or layout.count("w") > MAX_WINDOWS):
        raise ValueError("Choose one or two HDMI inputs and up to three windows.")


def mixed_layout(targets):
    if len(set(targets)) != len(targets):
        raise ValueError("Choose each source only once.")
    layout = "".join({Card: "h", Target: "w"}.get(type(item), "?") for item in targets)
    validate_layout(layout, len(targets))
    return layout


def panel_order(layout):
    return " → ".join("HDMI" if kind == "h" else "Window" for kind in layout)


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


def card_candidates(raw):
    rows = json.loads(raw)
    if not isinstance(rows, list):
        raise ValueError("Invalid HDMI catalog")
    cards = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid HDMI catalog")
        card = Card(row.get("id"))
        if card in cards:
            raise ValueError("Ambiguous HDMI devices")
        name = clean(row.get("name", ""))[:36] or "Cam Link"
        cards[card] = f"HDMI [{card.identity[:8]}]  ·  {name}"
    return sorted(cards.items(), key=lambda pair: pair[0].identity)


def parse_selection(text, rows, limit, *, mixed=False, layout=None):
    items = re.split(r"[\s,]+", text.strip())
    if not 1 <= len(items) <= min(limit, MAX_PANELS if mixed else MAX_WINDOWS):
        raise ValueError(f"Pick 1 to {limit} different numbers.")
    choices = []
    for value in items:
        if not re.fullmatch(r"[1-9][0-9]{0,6}", value) or int(value) > len(rows):
            raise ValueError("Use the numbers from this list.")
        target = rows[int(value)-1][0]
        if target in choices:
            raise ValueError("Choose each source only once.")
        choices.append(target)
    if mixed:
        kinds = mixed_layout(choices)
        if layout is not None and kinds != layout:
            raise ValueError("Match the paired panel order or run mixed --pair again.")
    elif not all(isinstance(item, Target) for item in choices):
        raise ValueError("Choose only Mac windows.")
    return choices


def choose(binary, limit, *, mixed=False, layout=None):
    """Return exact source identities in the order typed. Never select a default."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit("Open Terminal on the host Mac to select windows interactively.")
    # Keep names and browser titles out of normal Terminal scrollback.
    print("\033[?1049h", end="", flush=True)
    try:
        while True:
            cards = []
            if mixed:
                try:
                    cards = card_candidates(subprocess.check_output([str(binary), "--cards"], timeout=120))
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    raise SystemExit("Cannot list Cam Links. Allow Camera access for the launching app and retry.")
                except ValueError:
                    raise SystemExit("Invalid or ambiguous Cam Link list. Check the USB connections and retry.")
            raw = subprocess.check_output([str(binary), "--list"], timeout=20)
            rows = cards + candidates(raw)
            page, notice = 0, ""
            while True:
                width, height = shutil.get_terminal_size()
                size = max(1, height - 10)
                last = max(0, (len(rows) - 1) // size)
                page = min(page, last)
                print("\033[2J\033[H", end="")
                title = "Cam Links and windows" if mixed else "Select windows on this Mac"
                print(f"TWO DESKS   /   {title}   ·   {page+1}/{last+1}")
                if mixed:
                    print("Each HDMI input shares a full display. Choose only approved sources.")
                    if not cards:
                        print("No Cam Links detected. Connect a card and press R to refresh.\n")
                    elif layout:
                        print("Paired order  " + panel_order(layout) + "\n")
                    else:
                        print("Choose 1–2 Cam Links and up to 3 individual windows.\n")
                else:
                    print("Choose only approved windows. Changing tabs changes what the headset sees.")
                    print("For client sessions, use the Screen Sharing window in Observe Mode.\n")
                if not rows:
                    print("No eligible windows. Bring one onto this Space and refresh.")
                start = page * size
                for i, (_, label) in enumerate(rows[start:start+size], start=start+1):
                    print(f"{i:3}   {label[:max(16, width-8)]}")
                print(f"\nEnter {'exactly' if layout else 'up to'} {limit} numbers in panel order.")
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
                    return parse_selection(answer, rows, limit, mixed=mixed, layout=layout)
                except ValueError as err:
                    notice = str(err)
    finally:
        print("\033[2J\033[H\033[?1049l", end="", flush=True)
