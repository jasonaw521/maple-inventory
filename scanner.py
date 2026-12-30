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
# Save only items the cursor rested on (Jason, Dec 31): the grid reader still follows the
# rows (for the dots and the "whole tab" check), but a slot nobody hovered is not saved.
# Set False to go back to counting every slot seen once the slot linking is trusted.
SAVE_HOVERED_ONLY = True


# ---------- Session ----------
def new_session(hovered_only=False):
    return {
        "hovered_only": hovered_only,  # save only hovered slots (see SAVE_HOVERED_ONLY)
        "tabs": {},          # tab -> {"segments": [{absolute_row: (5 keys)}]}
        "current": None,     # {"tab", "segment", "offset", "view", "origin"}
        "hovers": {},        # (tab, segment, absolute_row, column) -> {"key", "name", "band"}
        "pictures": {},      # key -> 32x32x3 slot picture
        "log": [],
        "kept": {},          # tab -> {key: {"names", "untradable", "lines"}} from layouts
                             # dropped because items were moved during the scan
        "moved_tabs": set(), # tabs whose items were moved during the scan
        "moved_note": None,  # set when a move was just noticed (tick turns it into an event)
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
    view["thumb"] = ig.scroll_thumb(rgb, origin, cursor)
    current = session["current"]
    if (current and current["tab"] == tab and current["origin"] == origin
            and current["view"]["keys"] == view["keys"]):
        current["view"] = view                 # same slots; keep the freshest pixels
        return None
    session["pictures"].update(view["pictures"])
    info = session["tabs"].setdefault(tab, {"segments": [], "thumbs": []})
    segments = info["segments"]
    place = place_view(session, tab, view, current)
    moved = False
    # Items moved = the view changed while the scrollbar thumb stayed put. A page
    # scroll moves the thumb (and may show duplicates of items already seen), so it
    # is never taken for a move; if the thumb can't be read, nothing counts as moved.
    thumb_still = (current is not None and view["thumb"] is not None
                   and current["view"].get("thumb") is not None
                   and abs(view["thumb"] - current["view"]["thumb"]) <= 1)
    if (place is None and current and current["tab"] == tab and current["origin"] == origin
            and thumb_still and looks_rearranged(segments, view["keys"])):
        restart_tab(session, tab)               # same items, new order: sorted / moved
        segments = session["tabs"][tab]["segments"]
        place, moved = (0, 0), True
    if place is None:
        segments.append({})
        place = (len(segments) - 1, 0)
    segment, offset = place
    for i, row in enumerate(view["keys"]):
        segments[segment][offset + i] = row
    if view["thumb"] is not None:
        session["tabs"][tab].setdefault("thumbs", []).append((view["thumb"], segment, offset))
    session["current"] = {"tab": tab, "segment": segment, "offset": offset,
                          "view": view, "origin": origin}
    if moved:
        session["moved_note"] = MOVED_TEXT
        return note(session, f"{tab} tab: {MOVED_TEXT}")
    return note(session, f"view: {tab} tab, rows {offset + 1}-{offset + ig.ROWS}"
                         + (f" (part {segment + 1})" if segment else ""))


# ---------- Placing a view among the rows seen ----------
# The scrollbar thumb is 25 px long and travels THUMB_TRAVEL px from the top of the
# list (offset 0) to the bottom (offset = rows - 6), so its top moves THUMB_TRAVEL /
# (rows - 6) px per row (25 px in a 12-row tab). The number of rows isn't shown, so
# the rate is learned from views that link by their pictures.
THUMB_TRAVEL = 151


def thumb_rate(info):
    """Thumb pixels per row, from views of one part at different offsets, or None."""
    rates = []
    by_segment = {}
    for thumb, segment, offset in info.get("thumbs", []):
        by_segment.setdefault(segment, {})[offset] = thumb
    for seen in by_segment.values():
        offsets = sorted(seen)
        if len(offsets) >= 2:
            low, high = offsets[0], offsets[-1]
            rates.append((seen[high] - seen[low]) / (high - low))
    rates = [r for r in rates if r > 0]
    if not rates:
        return None
    best = max(rates)               # widest spread is the most precise; snap to a row count
    rows = max(1, round(THUMB_TRAVEL / best))
    return THUMB_TRAVEL / rows


def predicted_offset(info, segment, thumb):
    """Where the thumb says the view sits in this part, or None."""
    if thumb is None:
        return None
    seen = [(t, o) for t, s, o in info.get("thumbs", []) if s == segment]
    for t, o in reversed(seen):
        if abs(t - thumb) <= 1:
            return o                # this exact scroll position was seen before
    rate = thumb_rate(info)
    if rate is None or not seen:
        return None
    t, o = seen[-1]
    return o + round((thumb - t) / rate)


def choose_offset(fits, predicted):
    """Best fit; the thumb's prediction breaks ties. None if still unclear."""
    if not fits:
        return None
    if predicted is not None and any(o == predicted for _, o in fits):
        return predicted
    if len(fits) > 1 and fits[1][0] == fits[0][0]:
        return None
    return fits[0][1]


def merge_segment(session, tab, keep, other, shift):
    """Fold part `other` into part `keep` (row r becomes r + shift) and renumber
    the parts after it, in rows, hovers, thumbs and the current view."""
    info = session["tabs"][tab]
    segments = info["segments"]
    for r, row in segments[other].items():
        segments[keep][r + shift] = row
    del segments[other]

    def renumber(segment, row):
        if segment == other:
            return keep - (keep > other), row + shift
        return segment - (segment > other), row

    hovers = {}
    for (t, segment, row, column), hover in session["hovers"].items():
        if t == tab:
            segment, row = renumber(segment, row)
        hovers[(t, segment, row, column)] = hover
    session["hovers"] = hovers
    info["thumbs"] = [(th, *renumber(segment, offset)) for th, segment, offset in
                      info.get("thumbs", [])]
    current = session["current"]
    if current and current["tab"] == tab:
        current["segment"], current["offset"] = renumber(current["segment"], current["offset"])
    note(session, f"{tab} tab: parts {keep + 1} and {other + 1} joined")
    return keep - (keep > other)


def place_view(session, tab, view, current):
    """(part, offset) for a new view, or None if it can't be placed. Joins parts
    that the view shows to be one stretch of rows."""
    info = session["tabs"][tab]
    segments = info["segments"]
    keys, thumb = view["keys"], view["thumb"]
    # The thumb always shows which way the list scrolled, even before the rate per row
    # is known: after scrolling down, the view can't sit above the last one (Jason,
    # Dec 30: a page jump with a repeated row was placed 5 rows up, not 6 down).
    before = current["view"].get("thumb") if current and current["tab"] == tab else None
    step = 0 if thumb is None or before is None or abs(thumb - before) <= 1 else thumb - before

    def right_way(segment, offset):
        if not step or segment != current["segment"]:
            return True
        return offset > current["offset"] if step > 0 else offset < current["offset"]

    found = []
    for i, rows in enumerate(segments):
        fits = [f for f in ig.link_fits(rows, keys) if right_way(i, f[1])]
        offset = choose_offset(fits, predicted_offset(info, i, thumb))
        if offset is not None:
            found.append((i, offset))
    if found:
        # Any other part the view overlaps is the same stretch of rows, so it is joined
        # into the first one (if the rows agree; part 1 keeps its row numbers) and
        # never counted twice.
        keep, keep_offset = found[0]
        rows = segments[keep]
        agree = [(other, keep_offset - other_offset) for other, other_offset in found[1:]
                 if all(rows.get(r + keep_offset - other_offset, row) == row
                        for r, row in segments[other].items())]
        for other, shift in sorted(agree, key=lambda f: -f[0]):
            keep = merge_segment(session, tab, keep, other, shift)
        return keep, keep_offset
    # No picture overlap (a page jump): trust the thumb if it knows the rate.
    if current and current["tab"] == tab and current["segment"] < len(segments):
        segment = current["segment"]
        predicted = predicted_offset(info, segment, thumb)
        if predicted is not None and ig.fits_at(segments[segment], keys, predicted):
            return segment, predicted
    return None


# ---------- Items moved during a scan ----------
MOVED_TEXT = ("Items moved: layout restarted, names kept. Scroll through the tab again "
              "so every slot is seen.")
SCROLLED_TEXT = ("Scrolled: move the cursor off the items once (e.g. onto the scrollbar) "
                 "so the new rows are read, then hover.")
MOVED_SHARE = 0.6    # this share of the new view's items already seen this scan = moved


def tab_keys(segments):
    counts = {}
    for rows in segments:
        for row in rows.values():
            for key in row:
                if key:
                    counts[key] = counts.get(key, 0) + 1
    return counts


def fits_somewhere(rows, view_keys):
    """Could the view be a scroll of these rows at all (even ambiguously)?"""
    if not rows:
        return False
    for offset in range(min(rows) - ig.ROWS + 1, max(rows) + 1):
        overlap = [(rows[offset + i], row) for i, row in enumerate(view_keys) if offset + i in rows]
        if overlap and any(any(r) for r, _ in overlap) and all(r == v for r, v in overlap):
            return True
    return False


def looks_rearranged(segments, view_keys):
    """A view that doesn't line up as a scroll, but whose items were mostly seen
    already this scan: the items were sorted or moved (some may be gone, sold)."""
    new = [key for row in view_keys for key in row if key]
    if not new or any(fits_somewhere(rows, view_keys) for rows in segments):
        return False
    seen, counts = tab_keys(segments), {}
    for key in new:
        counts[key] = counts.get(key, 0) + 1
    known = sum(min(n, seen.get(key, 0)) for key, n in counts.items())
    return known / len(new) >= MOVED_SHARE


def restart_tab(session, tab):
    """Drop the tab's slot layout but keep what was read: names by picture, the
    unread title lines, and how many copies of each picture showed Untradable."""
    kept = session["kept"].setdefault(tab, {})
    untradable = {}                     # copies seen as Untradable in this layout
    hovered = {}                        # copies hovered in this layout
    for place in [p for p in session["hovers"] if p[0] == tab]:
        hover = session["hovers"].pop(place)
        hovered[hover["key"]] = hovered.get(hover["key"], 0) + 1
        k = kept.setdefault(hover["key"], {"names": set(), "untradable": 0, "lines": None,
                                           "hovered": 0})
        if hover["name"]:
            k["names"].add(hover["name"])
        elif k["lines"] is None:
            k["lines"] = hover["lines"]
        if hover.get("untradable"):
            untradable[hover["key"]] = untradable.get(hover["key"], 0) + 1
    for key, n in untradable.items():   # the same copy may be hovered again after a move
        kept[key]["untradable"] = max(kept[key]["untradable"], n)
    for key, n in hovered.items():
        kept[key]["hovered"] = max(kept[key].get("hovered", 0), n)
    session["tabs"][tab] = {"segments": [{}], "thumbs": []}
    session["moved_tabs"].add(tab)
    session["current"] = None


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
                           "untradable": before.get("untradable") or untradable,
                           "slot": (row, column)}
        return "read", note(session, f"hover {place[2] + 1}:{column + 1}: already read "
                                     f"as {before['name']}")
    session["hovers"][place] = {"key": key, "name": name, "lines": lines,
                                "untradable": untradable}
    session["last"] = {"name": name, "key": key, "tab": current["tab"],
                       "untradable": untradable or ig.slot_badge(
                           current["view"]["pictures"][key]) == "A",
                       "slot": (row, column)}
    flag = " [Untradable]" if untradable else ""
    if name is None:
        return "unread", note(session, f"hover {place[2] + 1}:{column + 1}: "
                                       f"name not readable yet{flag}")
    extra = " (matched to the item list)" if how == "list" else ""
    return "read", note(session, f"hover {place[2] + 1}:{column + 1}: {name}{flag}{extra}")


def named_keys(session):
    """{picture key: set of names} read this scan, including layouts dropped by a move."""
    names = {}
    for hover in session["hovers"].values():
        if hover["name"]:
            names.setdefault(hover["key"], set()).add(hover["name"])
    for kept in session.get("kept", {}).values():
        for key, k in kept.items():
            if k["names"]:
                names.setdefault(key, set()).update(k["names"])
    return names


def finish(session, known_icons, model=None, names=None):
    """Summary of the scan. known_icons: {key: set of names} from earlier scans.

    Each occupied slot gets a name from (in order): its own hover; another slot
    with exactly the same picture that was hovered this scan; an earlier scan's
    picture -> name link, if that picture only ever had one name. Otherwise it
    is "unknown". Unreadable hovers are grouped by picture for typing; with the
    item-name list, each gets the listed names that fit its picture
    ("suggestions", fewest unlearned letters first).

    With session["hovered_only"], only hovered slots are in the summary; the
    others are counted in the tab's "unhovered". Copies hovered before a move
    are added back (as many as the most hovered in one layout), without a slot."""
    hovered_only = session.get("hovered_only", False)
    hovered_names = named_keys(session)
    unread, unread_tab = {}, {}
    tabs = {}
    for tab, info in session["tabs"].items():
        kept = session.get("kept", {}).get(tab, {})
        # Copies shown as Untradable before a move, not counted again by a fresh hover.
        untradable_left = {key: k["untradable"] for key, k in kept.items()}
        for place, hover in session["hovers"].items():
            if place[0] == tab and hover.get("untradable") and hover["key"] in untradable_left:
                untradable_left[hover["key"]] -= 1
        slots, unhovered, hovered_now = [], 0, {}
        for segment, rows in enumerate(info["segments"]):
            for row in sorted(rows):
                for column, key in enumerate(rows[row]):
                    if key is None:
                        continue
                    hover = session["hovers"].get((tab, segment, row, column))
                    if hovered_only and not hover:
                        unhovered += 1
                        continue
                    if hover:
                        hovered_now[key] = hovered_now.get(key, 0) + 1
                    if hover and hover["name"]:
                        name, how = hover["name"], "hovered"
                    elif len(hovered_names.get(key, ())) == 1:
                        name, how = next(iter(hovered_names[key])), "same picture"
                    elif len(known_icons.get(key, ())) == 1:
                        name, how = next(iter(known_icons[key])), "known picture"
                    elif hover or (key in kept and kept[key]["lines"] is not None):
                        name, how = None, "unreadable"
                        unread.setdefault(key, hover["lines"] if hover else kept[key]["lines"])
                        unread_tab.setdefault(key, tab)
                    else:
                        name, how = None, "unknown"
                    picture = session["pictures"].get(key)
                    badge = None if picture is None else ig.slot_badge(picture)
                    untradable = bool(hover and hover.get("untradable")) or badge == "A"
                    if not hover and untradable_left.get(key, 0) > 0:
                        untradable_left[key] -= 1
                        untradable = True
                    slots.append({"tab": tab, "segment": segment, "row": row,
                                  "column": column, "key": key, "name": name, "how": how,
                                  "badge": badge, "untradable": untradable})
        if hovered_only:
            for key, k in kept.items():
                for _ in range(k.get("hovered", 0) - hovered_now.get(key, 0)):
                    if len(hovered_names.get(key, ())) == 1:
                        name, how = next(iter(hovered_names[key])), "hovered"
                    elif k["lines"] is not None:
                        name, how = None, "unreadable"
                        unread.setdefault(key, k["lines"])
                        unread_tab.setdefault(key, tab)
                    else:
                        name, how = None, "unknown"
                    picture = session["pictures"].get(key)
                    badge = None if picture is None else ig.slot_badge(picture)
                    untradable = badge == "A"
                    if untradable_left.get(key, 0) > 0:
                        untradable_left[key] -= 1
                        untradable = True
                    slots.append({"tab": tab, "segment": None, "row": None, "column": None,
                                  "key": key, "name": name, "how": how,
                                  "badge": badge, "untradable": untradable})
        tabs[tab] = {"slots": slots, "parts": len(info["segments"]),
                     "moved": tab in session.get("moved_tabs", ()),
                     "unhovered": unhovered}
    suggestions = {}
    if model is not None and names is not None:
        for key, band in unread.items():
            suggestions[key] = item_names.fitting_names(band, model, names, unread_tab[key])
    return {"tabs": tabs, "unread": unread, "unread_tab": unread_tab,
            "suggestions": suggestions, "pictures": session["pictures"],
            "log": list(session["log"])}


def view_marks(session):
    """Marks for the slots in view: ((row, column, kind), ...). kind: "read",
    "unread", "untradable" (hovered this scan) or "known" (not hovered, but a slot
    with the same picture was read, so it needs no hover)."""
    current = session["current"]
    if current is None:
        return ()
    named = named_keys(session)
    marks = []
    for row, keys in enumerate(current["view"]["keys"]):
        for column, key in enumerate(keys):
            if key is None:
                continue
            hover = session["hovers"].get((current["tab"], current["segment"],
                                           current["offset"] + row, column))
            if hover:
                badge = ig.slot_badge(current["view"]["pictures"][key])
                kind = ("untradable" if hover.get("untradable") or badge == "A" else
                        "read" if hover["name"] or key in named else "unread")
            elif key in named and not session.get("hovered_only"):
                kind = "known"
            else:
                continue
            marks.append((row, column, kind))
    return tuple(marks)


def screen_marks(session, window):
    """What the slot-mark window draws: {"origin": grid's top-left on screen,
    "marks": view_marks}, or None when there's no view of the slots."""
    current = session["current"] if session else None
    if current is None or window is None:
        return None
    x, y = current["origin"]
    return {"origin": (window["left"] + x, window["top"] + y), "marks": view_marks(session)}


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
    ("moved", text), ("marks", screen_marks or None), ("finished", session) and
    ("error", text). info (read/unread hovers): name, key, picture, tab, untradable,
    box (the slot on screen: left, top, right, bottom). ("marks", ...) comes only when
    the slot marks change; None = hide them (no scan, or the game isn't in front).
    Plays sounds as it goes (unless live["beeps"] is False)."""
    live["in_front"] = False
    events = step(live, user32, screen, model, names, time.monotonic())
    marks = (screen_marks(live["session"], live["window"])
             if live["scanning"] and live["in_front"] else None)
    if marks is None and live["scanning"] and live.get("marks_sent") is not None \
            and live["in_front"] is None:
        marks = live["marks_sent"]           # cursor just outside the game: keep them
    if marks != live.get("marks_sent"):
        live["marks_sent"] = marks
        events.append(("marks", marks))
    return events


def step(live, user32, screen, model, names, now):
    import hover_recorder as hr
    events = []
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
            play(live, "error")
            return [("error", "No inventory window found. Open the inventory, then press F8.")]
        live.update(scanning=True, window=window, session=new_session(SAVE_HOVERED_ONLY), misses=0,
                    hover=hr.new_hover_state(), first=None, last_view=0.0, started=now)
        play(live, "start")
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
        live["in_front"] = None           # game in front, cursor elsewhere
        return events
    live["in_front"] = True
    session = live["session"]
    origin = session["current"]["origin"] if session["current"] else None
    off_slots = origin is None or ig.cursor_off_slots(origin, cursor)
    if not off_slots and now - live["last_view"] >= VIEW_EVERY_SECONDS:
        # Scrolled with the wheel while on the slots: the slots can't be re-read under
        # the cursor, so say so at once instead of refusing every hover silently.
        live["last_view"] = now
        thumb = ig.scroll_thumb(np.asarray(hr.grab(screen, window)), origin, cursor)
        before = session["current"]["view"].get("thumb")
        if thumb is not None and before is not None and abs(thumb - before) > 1:
            if not live.get("scroll_warned"):
                live["scroll_warned"] = True
                play(live, "error")
                events.append(("scrolled", SCROLLED_TEXT))
        elif thumb is not None and before is not None:
            live["scroll_warned"] = False
    if off_slots and now - live["last_view"] >= VIEW_EVERY_SECONDS:
        live["last_view"] = now
        message = take_view(session, np.asarray(hr.grab(screen, window)), cursor)
        if message:
            live["scroll_warned"] = False         # new rows read: warn again on the next scroll
        if session.get("moved_note"):
            events.append(("moved", session["moved_note"]))
            session["moved_note"] = None
            play(live, "moved")
        elif message:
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
    if status in ("read", "unread"):
        play(live, status)                        # refused hovers stay silent
    elif text.startswith("view out of date") and not live.get("scroll_warned"):
        live["scroll_warned"] = True              # (thumb hidden or unchanged: say it here)
        play(live, "error")
        events.append(("scrolled", SCROLLED_TEXT))
    info = {}
    if status in ("read", "unread") and session.get("last"):
        info = dict(session["last"])
        info["picture"] = session["pictures"].get(info["key"])
        slot = info.get("slot")
        if slot and session["current"]:
            left, top, right, bottom = ig.slot_box(session["current"]["origin"], *slot)
            info["box"] = (window["left"] + left, window["top"] + top,
                           window["left"] + right, window["top"] + bottom)
    events.append(("hover", status, text, info))
    return events


def play(live, name):
    """Play a scan sound, unless sounds are turned off (live["beeps"] = False)."""
    if not live.get("beeps", True):
        return
    import sounds
    sounds.play(name, live.get("volume", 70))


def stop(live):
    live["scanning"] = False
    play(live, "finish")
    session, live["session"] = live["session"], None
    return [("finished", session)]
