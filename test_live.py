"""
Simulated live scan: drives scanner.tick() with a fake F8 key, cursor, game
window, clock and screen (pictures rebuilt from a recording). No real screen
capture, no game needed.

  py test_live.py
"""

import json
from pathlib import Path

import numpy as np
from PIL import Image

import hover_recorder as hr
import scanner
import tooltip_reader as tr

HERE = Path(__file__).resolve().parent
FOLDER = HERE / "recordings" / "20261229_042713"


def load(path):
    return np.asarray(Image.open(path).convert("RGB"))


def build_script():
    """[(seconds, cursor, frame or None, press_f8)] steps of 50 ms."""
    grid = load(FOLDER / "grid.png")
    log = json.loads((FOLDER / "log.json").read_text(encoding="utf-8"))["hovers"]
    steps = [(None, grid, True)]                       # F8 with the cursor off the slots
    steps += [((5, 5), grid, False)] * 10              # half a second off the slots: view
    for hover in log:
        if not hover["file"].endswith("_b.png"):
            continue
        frame = grid.copy()
        left, top, right, bottom = hover["crop"]
        frame[top:bottom, left:right] = load(FOLDER / hover["file"])
        steps += [(tuple(hover["cursor"]), frame, False)] * 14   # rest 0.7 s
    steps += [((5, 5), grid, False)] * 4
    steps.append(((5, 5), grid, True))                 # F8 to finish
    return steps


def main():
    steps = build_script()
    clock = {"now": 1000.0}
    position = {"i": 0}
    window = {"handle": 1, "title": "MapleStory", "class": "MapleStoryClass",
              "left": 0, "top": 0, "width": 1920, "height": 1080}
    beeps = []

    def current():
        return steps[min(position["i"], len(steps) - 1)]

    scanner.time.monotonic = lambda: clock["now"]
    hr.front_window = lambda user32: dict(window)
    hr.cursor_position = lambda user32: current()[0] or (5, 5)
    hr.key_pressed = lambda user32, state: current()[2]
    hr.grab = lambda screen, win, box=None: Image.fromarray(current()[1])
    hr.beep = lambda pitch, ms=45: beeps.append(pitch)

    live = scanner.new_live()
    model = tr.load_glyphs()
    events, finished = [], None
    for i in range(len(steps)):
        position["i"] = i
        clock["now"] += 0.05
        for event in scanner.tick(live, None, None, model):
            events.append(event)
            if event[0] == "finished":
                finished = event[1]
    kinds = {}
    for e in events:
        key = e[0] if e[0] != "hover" else f"hover {e[1]}"
        kinds[key] = kinds.get(key, 0) + 1
    print("events:", kinds)
    print("beeps:", {p: beeps.count(p) for p in sorted(set(beeps))})
    for e in events:
        if e[0] in ("started", "status", "error") or (e[0] == "hover" and e[1] != "read"):
            print("  ", e)
    if finished is None:
        print("NO 'finished' EVENT")
        return
    summary = scanner.finish(finished, {})
    slots = summary["tabs"].get("Deco", {}).get("slots", [])
    print(f"summary: {len(slots)} slots, named {sum(1 for s in slots if s['name'])}")


if __name__ == "__main__":
    main()
