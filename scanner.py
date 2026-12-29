"""
Scan session for the MapleStory inventory manager.

A scan: F8 starts it, the cursor rests on items (each hover is read twice and
tied to the slot under the cursor), scrolling is followed by linking views,
F8 ends it and returns a summary to approve. Nothing is saved here.

The session is a plain dict and every step is a function of screen pictures,
so the whole flow can be replayed from recordings (see test_scan.py). The live
part (`tick`) only adds capturing the game window and reading the F8 key.

Screen pixels only: it never touches the game process or sends it input, and it
captures only during a scan and only while the game window is in front.
"""

import time

import numpy as np

import inventory_grid as ig
import item_names
import tooltip_reader as tr

# ---------- Settings ----------
VIEW_EVERY_SECONDS = 0.3     # how often to refresh the view while the cursor is off the slots
TOOLTIP_WAIT_SECONDS = 0.75  # how long to wait for a tooltip after the cursor rests
MAX_SCAN_SECONDS = 15 * 60


# ---------- Session ----------
def new_session():
    return {
        "tabs": {},          # tab -> {"segments": [{absolute_row: (5 keys)}]}
        "current": None,     # {"tab", "segment", "offset", "view", "origin"}
        "hovers": {},        # (tab, segment, absolute_row, column) -> {"key", "name", "band"}
        "pictures": {},      # key -> 32x32x3 slot picture
        "log": [],
    }


def note(session, text):
    session["log"].append(text)
    return text


def tooltip_near(rgb, cursor):
    return tr.find_title(rgb, cursor) is not None


def take_view(session, rgb, cursor):
    """Refresh the view of the slots, if the picture is clean (cursor off the
    slots, no tooltip). Returns a short message when something changed, else None."""
    origin = ig.find_grid(rgb)
    if origin is None:
        return None
    if not ig.cursor_off_slots(origin, cursor) or tooltip_near(rgb, cursor):
        return None
    tab = ig.active_tab(rgb, origin)
    if tab is None:
        return None
    view = ig.read_view(rgb, origin)
    current = session["current"]
    if (current and current["tab"] == tab and current["origin"] == origin
            and current["view"]["keys"] == view["keys"]):
        current["view"] = view                 # same slots; keep the freshest pixels
        return None
    session["pictures"].update(view["pictures"])
    segments = session["tabs"].setdefault(tab, {"segments": []})["segments"]
    place = None
    if current and current["tab"] == tab:      # most likely: scrolled within the same stretch
        offset = ig.link_view(segments[current["segment"]], view["keys"])
        if offset is not None:
            place = (current["segment"], offset)
    if place is None:
        found = [(i, ig.link_view(rows, view["keys"])) for i, rows in enumerate(segments)]
        found = [(i, offset) for i, offset in found if offset is not None]
        if len(found) == 1:
            place = found[0]
    if place is None:
        segments.append({})
        place = (len(segments) - 1, 0)
    segment, offset = place
    for i, row in enumerate(view["keys"]):
        segments[segment][offset + i] = row
    session["current"] = {"tab": tab, "segment": segment, "offset": offset,
                          "view": view, "origin": origin}
    return note(session, f"view: {tab} tab, rows {offset + 1}-{offset + ig.ROWS}"
                         + (f" (part {segment + 1})" if segment else ""))


def take_hover(session, rgb_a, cursor_a, rgb_b, cursor_b, model, names=None):
    """Read one hover (two pictures) and tie it to its slot.
    Returns (status, text): status is "read", "unread" or "rejected".
    names: the item-name list (item_names.load_names) for the tie-break, or None."""
    current = session["current"]
    if current is None:
        return "rejected", "no view of the slots yet: move the cursor off the slots once"
    origin = current["origin"]
    if ig.find_grid(rgb_a) != origin:
        return "rejected", "inventory window moved: move the cursor off the slots once"
    if ig.active_tab(rgb_a, origin) != current["tab"]:
        return "rejected", "tab changed: move the cursor off the slots once"
    slot = ig.slot_at(origin, cursor_a)
    if slot is None or ig.slot_at(origin, cursor_b) != slot:
        return "rejected", "not on a slot"
    if ig.view_still_current(rgb_a, origin, current["view"], cursor_a) is not True:
        return "rejected", "view out of date (scrolled?): move the cursor off the slots once"
    row, column = slot
    key = current["view"]["keys"][row][column]
    if key is None:
        return "rejected", "empty slot"
    title_a, title_b = tr.find_title(rgb_a, cursor_a, model), tr.find_title(rgb_b, cursor_b, model)
    if title_a is None or title_b is None:
        return "rejected", "no tooltip"
    if not tr.same_title(title_a, title_b) or title_a["untradable"] != title_b["untradable"]:
        return "rejected", "tooltip changed between the two pictures"
    lines, untradable = title_a["lines"], title_a["untradable"]
    name, how = item_names.read_with_list(lines, model, names, current["tab"])
    place = (current["tab"], current["segment"], current["offset"] + row, column)
    before = session["hovers"].get(place)
    if before and before["name"] and name and before["name"] != name:
        note(session, f"slot read differently: {before['name']!r} then {name!r}")
    if before and before["name"] and name is None:
        session["last"] = {"name": before["name"], "key": key, "tab": current["tab"],
                           "untradable": before.get("untradable") or untradable}
        return "read", note(session, f"hover {place[2] + 1}:{column + 1}: already read "
                                     f"as {before['name']}")
    session["hovers"][place] = {"key": key, "name": name, "lines": lines,
                                "untradable": untradable}
    session["last"] = {"name": name, "key": key, "tab": current["tab"],
                       "untradable": untradable or ig.slot_badge(
                           current["view"]["pictures"][key]) == "A"}
    flag = " [Untradable]" if untradable else ""
    if name is None:
        return "unread", note(session, f"hover {place[2] + 1}:{column + 1}: "
                                       f"name not readable yet{flag}")
    extra = " (matched to the item list)" if how == "list" else ""
    return "read", note(session, f"hover {place[2] + 1}:{column + 1}: {name}{flag}{extra}")


def finish(session, known_icons, model=None, names=None):
    """Summary of the scan. known_icons: {key: set of names} from earlier scans.

    Each occupied slot gets a name from (in order): its own hover; another slot
    with exactly the same picture that was hovered this scan; an earlier scan's
    picture -> name link, if that picture only ever had one name. Otherwise it
    is "unknown". Unreadable hovers are grouped by picture for typing; with the
    item-name list, each gets the listed names that fit its picture
    ("suggestions", fewest unlearned letters first)."""
    hovered_names = {}
    for hover in session["hovers"].values():
        if hover["name"]:
            hovered_names.setdefault(hover["key"], set()).add(hover["name"])
    unread, unread_tab = {}, {}
    tabs = {}
    for tab, info in session["tabs"].items():
        slots = []
        for segment, rows in enumerate(info["segments"]):
            for row in sorted(rows):
                for column, key in enumerate(rows[row]):
                    if key is None:
                        continue
                    hover = session["hovers"].get((tab, segment, row, column))
                    if hover and hover["name"]:
                        name, how = hover["name"], "hovered"
                    elif len(hovered_names.get(key, ())) == 1:
                        name, how = next(iter(hovered_names[key])), "same picture"
                    elif len(known_icons.get(key, ())) == 1:
                        name, how = next(iter(known_icons[key])), "known picture"
                    elif hover:
                        name, how = None, "unreadable"
                        unread.setdefault(key, hover["lines"])
                        unread_tab.setdefault(key, tab)
                    else:
                        name, how = None, "unknown"
                    picture = session["pictures"].get(key)
                    badge = None if picture is None else ig.slot_badge(picture)
                    untradable = bool(hover and hover.get("untradable")) or badge == "A"
                    slots.append({"tab": tab, "segment": segment, "row": row,
                                  "column": column, "key": key, "name": name, "how": how,
                                  "badge": badge, "untradable": untradable})
        tabs[tab] = {"slots": slots, "parts": len(info["segments"])}
    suggestions = {}
    if model is not None and names is not None:
        for key, band in unread.items():
            suggestions[key] = item_names.fitting_names(band, model, names, unread_tab[key])
    return {"tabs": tabs, "unread": unread, "unread_tab": unread_tab,
            "suggestions": suggestions, "pictures": session["pictures"],
            "log": list(session["log"])}


def apply_typed_names(summary, typed):
    """Use names Jason typed for unreadable pictures ({key: name}) on every slot
    with that picture that has no name yet."""
    for info in summary["tabs"].values():
        for slot in info["slots"]:
            if slot["name"] is None and typed.get(slot["key"]):
                slot["name"], slot["how"] = typed[slot["key"]], "typed"
    return summary


# ---------- Saving missed hovers (to improve the reader later) ----------
MISSES_DIR = tr.RECORDINGS / "misses"
MISS_REASONS = ("tooltip changed between the two pictures", "no tooltip")
MAX_MISSES_PER_SCAN = 40
MISS_CROP = (-30, -10, 520, 260)      # around the cursor: left, top, right, bottom


def save_miss(live, rgb_a, cursor_a, rgb_b, cursor_b, reason):
    """Save both pictures of an unreadable or refused hover (cropped around the
    cursor) plus the reason, so the reader can be improved from real pixels."""
    if live.get("misses", 0) >= MAX_MISSES_PER_SCAN:
        return
    live["misses"] = live.get("misses", 0) + 1
    import json
    from datetime import datetime
    from PIL import Image
    MISSES_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    entry = {"reason": reason, "files": []}
    for tag, rgb, cursor in (("a", rgb_a, cursor_a), ("b", rgb_b, cursor_b)):
        left, top = max(cursor[0] + MISS_CROP[0], 0), max(cursor[1] + MISS_CROP[1], 0)
        right = min(cursor[0] + MISS_CROP[2], rgb.shape[1])
        bottom = min(cursor[1] + MISS_CROP[3], rgb.shape[0])
        name = f"{stamp}_{tag}.png"
        Image.fromarray(np.ascontiguousarray(rgb[top:bottom, left:right])).save(MISSES_DIR / name)
        entry["files"].append({"file": name, "cursor": [cursor[0] - left, cursor[1] - top]})
    with (MISSES_DIR / "log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


# ---------- Live scanning (Windows) ----------
def new_live(key_number=8):
    import hover_recorder as hr
    return {"scanning": False, "key": hr.new_key_state(hr.VK_F1 + key_number - 1),
            "window": None, "session": None, "hover": hr.new_hover_state(),
            "first": None, "last_view": 0.0, "started": 0.0}


def tick(live, user32, screen, model, names=None):
    """One poll (call about 20 times a second). Returns a list of events:
    ("started", text, game window), ("status", text), ("hover", status, text, info),
    ("finished", session) and ("error", text). info (read/unread hovers): name, key,
    picture, tab, untradable. Beeps as it goes (unless live["beeps"] is False)."""
    import hover_recorder as hr
    events, now = [], time.monotonic()
    if hr.key_pressed(user32, live["key"]):
        if live["scanning"]:
            return events + stop(live)
        window = hr.front_window(user32)
        if not window or not hr.is_game_window(window["title"], window["class"]):
            return [("error", "F8 seen, but the game isn't in front.")]
        rgb = np.asarray(hr.grab(screen, window))
        if rgb.max() - rgb.min() < 8:
            return [("error", "The game picture came out blank.")]
        if ig.find_grid(rgb) is None:
            chirp(live, 400, 150)
            return [("error", "No inventory window found. Open the inventory, then press F8.")]
        live.update(scanning=True, window=window, session=new_session(), misses=0,
                    hover=hr.new_hover_state(), first=None, last_view=0.0, started=now)
        chirp(live, 900)
        events.append(("started", "Scan started. Move the cursor off the slots, then hover items.",
                       window))
    if not live["scanning"]:
        return events
    if now - live["started"] > MAX_SCAN_SECONDS:
        return events + stop(live)
    current = hr.front_window(user32)
    if not current or current["handle"] != live["window"]["handle"]:
        live["hover"], live["first"] = hr.new_hover_state(), None
        return events                     # paused: something else is in front
    live["window"] = window = current
    x, y = hr.cursor_position(user32)
    cursor = x - window["left"], y - window["top"]
    if not (0 <= cursor[0] < window["width"] and 0 <= cursor[1] < window["height"]):
        live["hover"], live["first"] = hr.new_hover_state(), None
        return events
    session = live["session"]
    origin = session["current"]["origin"] if session["current"] else None
    off_slots = origin is None or ig.cursor_off_slots(origin, cursor)
    if off_slots and now - live["last_view"] >= VIEW_EVERY_SECONDS:
        live["last_view"] = now
        message = take_view(session, np.asarray(hr.grab(screen, window)), cursor)
        if message:
            events.append(("status", message))
    if off_slots:
        live["hover"], live["first"] = hr.new_hover_state(), None
        return events
    shot = hr.shots_due(live["hover"], cursor, now)
    if shot == 0:
        return events
    rgb = np.asarray(hr.grab(screen, window))
    if shot == 1:
        if not tooltip_near(rgb, cursor):
            waited = now - live["hover"]["since"]
            live["hover"]["shots"] = 2 if waited > hr.REST_SECONDS + TOOLTIP_WAIT_SECONDS else 0
            return events
        live["first"] = (rgb, cursor)
        live["hover"]["since"] = now - hr.REST_SECONDS
        return events
    if live["first"] is None:
        return events
    rgb_a, cursor_a = live["first"]
    live["first"] = None
    status, text = take_hover(session, rgb_a, cursor_a, rgb, cursor, model, names)
    if status == "unread" or (status == "rejected" and text in MISS_REASONS):
        try:
            save_miss(live, rgb_a, cursor_a, rgb, cursor, text)
        except OSError:
            pass                                  # diagnostics must never stop a scan
    if status == "read":
        chirp(live, 1300)
    elif status == "unread":
        chirp(live, 1000, 90)
    elif text != "not on a slot":
        chirp(live, 450, 120)
    info = {}
    if status in ("read", "unread") and session.get("last"):
        info = dict(session["last"])
        info["picture"] = session["pictures"].get(info["key"])
    events.append(("hover", status, text, info))
    return events


def chirp(live, frequency, milliseconds=None):
    """Beep, unless beeps are turned off (live["beeps"] = False)."""
    if not live.get("beeps", True):
        return
    import hover_recorder as hr
    if milliseconds is None:
        hr.beep(frequency)
    else:
        hr.beep(frequency, milliseconds)


def stop(live):
    live["scanning"] = False
    chirp(live, 600)
    session, live["session"] = live["session"], None
    return [("finished", session)]
