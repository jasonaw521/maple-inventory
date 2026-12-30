"""
Replay tests for the scan flow (no game needed).

  py test_scan.py

1. Replay: each labelled recording is played through scanner.take_view /
   take_hover / finish, with full frames rebuilt from grid.png plus each
   hover's saved crop. Checks every accepted name against labels.json.
2. Scrolling: builds a 10-row inventory from real Deco slot pictures, shows
   it at several scroll positions, and checks the views link into one stretch
   with the right absolute rows.
"""

import json
from pathlib import Path

import numpy as np
from PIL import Image

import inventory_grid as ig
import scanner
import tooltip_reader as tr

HERE = Path(__file__).resolve().parent
FAR = (5, 5)                 # a cursor position well away from the slots


def load(path):
    return np.asarray(Image.open(path).convert("RGB"))


def replay(folder, model):
    grid = load(folder / "grid.png")
    log = json.loads((folder / "log.json").read_text(encoding="utf-8"))["hovers"]
    labels = json.loads((folder / "labels.json").read_text(encoding="utf-8"))
    session = scanner.new_session()
    scanner.take_view(session, grid, FAR)
    by_file = {h["file"]: h for h in log}
    counts = {"read right": 0, "READ WRONG": 0, "unread": 0, "rejected": 0}
    reasons = {}
    for hover in log:
        if not hover["file"].endswith("_a.png"):
            continue
        other = by_file.get(hover["file"].replace("_a.png", "_b.png"))
        if other is None:
            continue
        frames = []
        for h in (hover, other):
            frame = grid.copy()
            left, top, right, bottom = h["crop"]
            frame[top:bottom, left:right] = load(folder / h["file"])
            frames.append((frame, tuple(h["cursor"])))
        status, text = scanner.take_hover(session, frames[0][0], frames[0][1],
                                          frames[1][0], frames[1][1], model)
        truth = labels.get(hover["file"][6:8])
        if status == "read":
            name = text.split(": ", 1)[1].split(" [Untradable]")[0].split(" (matched")[0]
            counts["read right" if name == truth else "READ WRONG"] += 1
        elif status == "unread":
            counts["unread"] += 1
        else:
            counts["rejected"] += 1
            reasons[text] = reasons.get(text, 0) + 1
    summary = scanner.finish(session, {})
    slots = [s for tab in summary["tabs"].values() for s in tab["slots"]]
    how = {}
    for slot in slots:
        how[slot["how"]] = how.get(slot["how"], 0) + 1
    tab = next(iter(summary["tabs"]), None)
    print(f"{folder.name} ({tab} tab): {counts}")
    for reason, n in reasons.items():
        print(f"    rejected x{n}: {reason}")
    print(f"    summary: {len(slots)} occupied slots seen; named by {how}")
    return counts["READ WRONG"]


def paint_view(base, origin, rows):
    """A copy of base with the 6 visible rows replaced by the given slot pictures."""
    frame = base.copy()
    for r, row in enumerate(rows):
        for c, picture in enumerate(row):
            left, top, right, bottom = ig.slot_box(origin, r, c)
            frame[top:bottom, left:right] = picture
    return frame


def scrolling_test():
    grid = load(HERE / "recordings" / "20261229_042713" / "grid.png")
    origin = ig.find_grid(grid)
    pictures = [[ig.slot_picture(grid, origin, r, c).copy() for c in range(5)] for r in range(6)]
    empty = ig.slot_picture(load(HERE / "recordings" / "20261229_044801" / "grid.png"),
                            ig.find_grid(load(HERE / "recordings" / "20261229_044801" / "grid.png")),
                            5, 4).copy()
    # 10 rows: the 6 Deco rows, then 2 of them again shifted, then 2 rows half empty.
    tall = pictures + [pictures[2][1:] + pictures[2][:1], pictures[4][2:] + pictures[4][:2],
                       pictures[1][:2] + [empty] * 3, [pictures[5][0]] + [empty] * 4]
    session = scanner.new_session()
    problems = 0
    for top in (0, 2, 4, 3, 1):
        frame = paint_view(grid, origin, tall[top:top + 6])
        scanner.take_view(session, frame, FAR)
        current = session["current"]
        got = (current["segment"], current["offset"])
        ok = got == (0, top)
        problems += not ok
        print(f"    scrolled to row {top + 1}: linked as part {got[0] + 1}, row {got[1] + 1}"
              f" {'ok' if ok else 'WRONG'}")
    # A jump with no overlap must start a new part, not be forced in. Its rows hold
    # pictures never seen (from another tab's recording); the same pictures in a new
    # order would count as items moved (see moved_test).
    other = load(HERE / "recordings" / "20261229_044524" / "grid.png")
    other_origin = ig.find_grid(other)
    jump = [[ig.slot_picture(other, other_origin, r, c).copy() for c in range(5)]
            for r in range(6)]
    seen = {ig.picture_key(p) for row in tall for p in row}
    assert not any(ig.picture_key(p) in seen for row in jump for p in row if not ig.is_empty(p))
    scanner.take_view(session, paint_view(grid, origin, jump), FAR)
    rows = session["tabs"]["Deco"]["segments"]
    print(f"    after a jump with no overlap: {len(rows)} parts (expect 2)")
    problems += len(rows) != 2
    occupied = sum(k is not None for row in rows[0].values() for k in row)
    expected = sum(not ig.is_empty(p) for row in tall for p in row)
    print(f"    part 1 has {len(rows[0])} rows and {occupied} occupied slots (expect 10 and {expected})")
    problems += len(rows[0]) != 10 or occupied != expected
    return problems


def deco_session(model, names=None):
    """The Deco recording replayed into a scan session (all 30 hovers). Returns
    (session, grid picture)."""
    folder = HERE / "recordings" / "20261229_042713"
    grid = load(folder / "grid.png")
    log = json.loads((folder / "log.json").read_text(encoding="utf-8"))["hovers"]
    session = scanner.new_session()
    scanner.take_view(session, grid, FAR)
    by_file = {h["file"]: h for h in log}
    for hover in log:
        other = by_file.get(hover["file"].replace("_a.png", "_b.png"))
        if not hover["file"].endswith("_a.png") or other is None:
            continue
        frames = []
        for h in (hover, other):
            frame = grid.copy()
            left, top, right, bottom = h["crop"]
            frame[top:bottom, left:right] = load(folder / h["file"])
            frames.append((frame, tuple(h["cursor"])))
        scanner.take_hover(session, frames[0][0], frames[0][1], frames[1][0], frames[1][1],
                           model, names)
    return session, grid


def name_counts(summary, tab="Deco", untradable=None):
    counts = {}
    for slot in summary["tabs"][tab]["slots"]:
        if untradable is None or slot["untradable"] == untradable:
            counts[slot["name"]] = counts.get(slot["name"], 0) + 1
    return counts


def moved_test(model):
    """Items sorted / moved / sold during a scan: never counted twice."""
    import random
    import tempfile
    import inventory_db as db
    problems = 0

    def check(label, got, want):
        nonlocal problems
        ok = got == want
        problems += not ok
        print(f"    {label}: {got if not isinstance(got, dict) else len(got)} "
              f"{'ok' if ok else 'WRONG (expected ' + str(want) + ')'}")

    session, grid = deco_session(model)
    origin = ig.find_grid(grid)
    before = scanner.finish(session, {})
    want = name_counts(before)
    kinds = [k for _, _, k in scanner.view_marks(session)]
    check("marks before the move (read, untradable)",
          (kinds.count("read"), kinds.count("untradable")), (29, 1))
    pictures = [ig.slot_picture(grid, origin, r, c).copy() for r in range(6) for c in range(5)]
    empty = ig.slot_picture(load(HERE / "recordings" / "20261229_044801" / "grid.png"),
                            ig.find_grid(load(HERE / "recordings" / "20261229_044801" /
                                              "grid.png")), 5, 4).copy()

    # 1. Sorted: the same 30 items in a new order.
    order = list(range(30))
    random.Random(7).shuffle(order)
    shuffled = [pictures[i] for i in order]
    frame = paint_view(grid, origin, [shuffled[r * 5:(r + 1) * 5] for r in range(6)])
    text = scanner.take_view(session, frame, FAR)
    check("sorted: noticed as moved", bool(session["moved_note"]) and "moved" in text, True)
    after = scanner.finish(session, {})
    check("sorted: same names and counts", name_counts(after), want)
    check("sorted: untradeable copies kept", name_counts(after, untradable=True),
          name_counts(before, untradable=True))
    check("sorted: one part, marked moved", (after["tabs"]["Deco"]["parts"],
                                             after["tabs"]["Deco"]["moved"]), (1, True))
    kinds = [k for _, _, k in scanner.view_marks(session)]
    check("sorted: marks show 'known' (no hover needed)", kinds.count("known"), 30)
    session["moved_note"] = None

    # 2. Then two sold and the rest sorted again: counts drop by exactly those two.
    sold = {order[3], order[17]}
    left_over = [p for i, p in zip(order, shuffled) if i not in sold][::-1] + [empty, empty]
    frame = paint_view(grid, origin, [left_over[r * 5:(r + 1) * 5] for r in range(6)])
    scanner.take_view(session, frame, FAR)
    after2 = scanner.finish(session, {})
    want2 = dict(want)
    for i in sold:
        name = before["tabs"]["Deco"]["slots"][i]["name"]
        want2[name] -= 1
        if not want2[name]:
            del want2[name]
    check("two sold + sorted again: counts", name_counts(after2), want2)

    # 3. Approving such a scan adds nothing twice and removes nothing.
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "test.db")
        db.apply_changes(con, before, db.plan_changes(con, before, {"Deco"}))
        plans = db.plan_changes(con, after2, {"Deco"})
        check("approve after the move: adds",
              plans["Deco"]["add"] + plans["Deco"]["add_untradeable"], [])
        check("approve after the move: removes (blocked)", plans["Deco"]["remove"], [])
        check("... and explains why", "moved" in (plans["Deco"]["removal_blocked"] or ""), True)
        con.close()

    # 3b. Jason's case (Dec 30): scrolling a whole page down. Page 2 has no rows in
    # common with page 1 and is full of duplicates of page-1 items, but the
    # scrollbar thumb moved, so it is a scroll: both pages are kept and counted.
    scrolled = load(HERE / "recordings" / "20261229_044801" / "grid.png")
    s_origin = ig.find_grid(scrolled)
    strip = scrolled[s_origin[1] + 12:s_origin[1] + 188, s_origin[0] + 178:s_origin[0] + 196]
    fresh = scanner.new_session()
    scanner.take_view(fresh, grid, FAR)
    page1 = scanner.finish(fresh, {})
    order2 = list(range(30))
    random.Random(3).shuffle(order2)
    page2_pictures = [pictures[i] for i in order2[:24]] + [empty] * 6
    frame = paint_view(grid, origin, [page2_pictures[r * 5:(r + 1) * 5] for r in range(6)])
    frame[origin[1] + 12:origin[1] + 188, origin[0] + 178:origin[0] + 196] = strip
    check("page scroll: thumb read (moved)", (ig.scroll_thumb(grid, origin),
                                              ig.scroll_thumb(frame, origin)), (12, 137))
    scanner.take_view(fresh, frame, FAR)
    both = scanner.finish(fresh, {})
    slots1 = len(page1["tabs"]["Deco"]["slots"])
    check("page scroll with duplicates: not a move", fresh["moved_tabs"], set())
    check("page scroll: both pages counted", len(both["tabs"]["Deco"]["slots"]), slots1 + 24)
    # Same page-2 picture with the thumb hidden under the cursor: not called a move.
    fresh = scanner.new_session()
    scanner.take_view(fresh, grid, FAR)
    hidden = paint_view(grid, origin, [page2_pictures[r * 5:(r + 1) * 5] for r in range(6)])
    scanner.take_view(fresh, hidden, (origin[0] + ig.SCROLL_X, origin[1] + 60))
    check("thumb under the cursor: not a move", fresh["moved_tabs"], set())

    # 4. A normal scroll with a slot that only scrolled (same order) is not a move.
    fresh = scanner.new_session()
    scanner.take_view(fresh, grid, FAR)
    rows = [pictures[r * 5:(r + 1) * 5] for r in range(6)]
    scanner.take_view(fresh, paint_view(grid, origin, rows[1:] + [[empty] * 5]), FAR)
    check("plain scroll: not a move", (fresh["moved_tabs"], fresh["current"]["offset"]),
          (set(), 1))
    return problems


def deco_summary(model, drop=None, forget=None, names=None):
    """Summary of the Deco recording replayed; drop = (row, col) to remove from the
    view (as if sold); forget = (row, col) to leave unidentified; names = the
    item-name list (tie-break while reading, suggestions for unread names)."""
    session, grid = deco_session(model, names)
    summary = scanner.finish(session, {}, model, names)
    slots = summary["tabs"]["Deco"]["slots"]
    if drop:
        slots[:] = [s for s in slots if (s["row"], s["column"]) != drop]
    if forget:
        for s in slots:
            if (s["row"], s["column"]) == forget:
                s["name"], s["how"] = None, "unknown"
    return summary


def database_test(model):
    import tempfile
    import inventory_db as db
    problems = 0
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "test.db")

        def check(label, got, expect):
            nonlocal problems
            ok = got == expect
            problems += not ok
            print(f"    {label}: {got} {'ok' if ok else f'WRONG, expected {expect}'}")

        full = deco_summary(model)
        plan = db.plan_changes(con, full, {"Deco"})
        db.apply_changes(con, full, plan)
        check("first scan adds", len(db.list_items(con, show_removed=True)), 30)
        check("... of which untradeable (A badge + 'Untradable')",
              [i["name"] for i in db.list_items(con, show_removed=True)
               if i["status"] == "untradeable"], ["Snow Bear Beanie"])
        jackets = [i for i in db.list_items(con) if i["name"] == "Christmas Padded Jacket"]
        check("jackets owned", len(jackets), 3)
        plan = db.plan_changes(con, deco_summary(model), {"Deco"})
        check("same scan again adds", sum(n for *_, n in plan["Deco"]["add"]), 0)
        # A whole-tab scan with one Christmas jacket gone (row 4, col 1).
        plan = db.plan_changes(con, deco_summary(model, drop=(3, 0)), {"Deco"})
        check("whole-tab scan, one jacket gone, removes",
              [(n, len(ids)) for n, _, ids in plan["Deco"]["remove"]],
              [("Christmas Padded Jacket", 1)])
        plan = db.plan_changes(con, deco_summary(model, drop=(3, 0)), set())
        check("partial scan, one jacket gone, removes", plan["Deco"]["remove"], [])
        plan = db.plan_changes(con, deco_summary(model, drop=(3, 0), forget=(0, 0)), {"Deco"})
        check("whole-tab scan with an unidentified slot removes", plan["Deco"]["remove"], [])
        check("... and explains why", bool(plan["Deco"]["removal_blocked"]), True)
        db.update_item(con, jackets[0]["id"], "price_paid", "1,500,000")
        db.update_item(con, jackets[0]["id"], "source", "crate")
        item = [i for i in db.list_items(con) if i["id"] == jackets[0]["id"]][0]
        check("edit details", (item["price_paid"], item["source"]), (1500000.0, "crate"))
        check("icons learned", len(db.known_icons(con)), 19)
        check("history events", len(db.list_history(con)), 32)
        con.close()
    return problems


def names_test(model):
    """Deco replay with the item list while the reader 'forgets' the letter N:
    unread names should get exactly the right suggestion; saved items get game
    ids; an item saved while unlisted is picked up by the re-check."""
    import tempfile
    import inventory_db as db
    import item_names
    names = item_names.load_names()
    if names is None:
        print("    no local item list: run py test_names.py --refresh first")
        return 1
    problems = 0

    def check(label, got, expect):
        nonlocal problems
        ok = got == expect
        problems += not ok
        print(f"    {label}: {got} {'ok' if ok else f'WRONG, expected {expect}'}")

    labels = json.loads((HERE / "recordings" / "20261229_042713" / "labels.json")
                        .read_text(encoding="utf-8"))
    with_n = sorted({v for k, v in labels.items() if not k.startswith("_") and v and "N" in v})
    no_n = dict(model, letters={k: v for k, v in model["letters"].items() if k != "N"})
    summary = deco_summary(no_n, names=names)
    suggested = sorted(s for found in summary["suggestions"].values() for s in found)
    check("names with N left unread, then suggested", suggested, with_n)
    check("each unread picture has exactly one suggestion",
          all(len(found) == 1 for found in summary["suggestions"].values()), True)
    typed = {key: found[0] for key, found in summary["suggestions"].items()}
    scanner.apply_typed_names(summary, typed)
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "test.db")
        plan = db.plan_changes(con, summary, {"Deco"})
        db.apply_changes(con, summary, plan, names)
        items = db.list_items(con, show_removed=True)
        check("items saved", len(items), 30)
        check("items with a game id", sum(i["game_id"] is not None for i in items), 30)
        con.close()
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "test.db")
        missing = with_n[0]
        old_list = dict(names, by_name={k: v for k, v in names["by_name"].items() if k != missing})
        full = deco_summary(model)
        db.apply_changes(con, full, db.plan_changes(con, full, {"Deco"}), old_list)
        check(f"saved while the list lacked {missing!r}: items without id",
              sum(i["game_id"] is None for i in db.list_items(con)) > 0, True)
        check("re-check after the list updates", db.recheck_names(con, names), ([missing], []))
        check("no items left without id", sum(i["game_id"] is None
                                              for i in db.list_items(con, show_removed=True)), 0)
        con.close()
    return problems


def delete_test(model):
    """Delete selected items and clear all (temp DB)."""
    import tempfile
    import inventory_db as db
    problems = 0

    def check(label, got, expect):
        nonlocal problems
        ok = got == expect
        problems += not ok
        print(f"    {label}: {got} {'ok' if ok else f'WRONG, expected {expect}'}")

    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "test.db")
        full = deco_summary(model)
        db.apply_changes(con, full, db.plan_changes(con, full, {"Deco"}))
        items = db.list_items(con)
        jackets = [i["id"] for i in items if i["name"] == "Christmas Padded Jacket"]
        lips = [i["id"] for i in items if i["name"] == "Heartbreaker Lips"]
        check("delete 1 of 3 jackets", db.delete_items(con, jackets[:1]), 1)
        check("jackets left", sum(i["name"] == "Christmas Padded Jacket"
                                  for i in db.list_items(con)), 2)
        check("jacket picture still known", any("Christmas Padded Jacket" in n
                                                for n in db.known_icons(con).values()), True)
        db.delete_items(con, lips)
        check("all lips deleted: picture link forgotten", any("Heartbreaker Lips" in n
                                                              for n in db.known_icons(con).values()), False)
        check("rescan re-adds the deleted ones",
              sorted((n, c) for n, _, c in db.plan_changes(con, full, set())["Deco"]["add"]),
              sorted([("Christmas Padded Jacket", 1), ("Heartbreaker Lips", len(lips))]))
        check("history has a 'deleted' event",
              sum(h["event"] == "deleted" for h in db.list_history(con)), 2)
        path = db.clear_all(con, forget_pictures=False, backup_folder=folder)
        check("clear all: items left", len(db.list_items(con, show_removed=True)), 0)
        check("clear all: history left", len(db.list_history(con)), 0)
        check("clear all: pictures kept", len(db.known_icons(con)) > 0, True)
        backup = db.connect(path)
        check("backup has the items", len(db.list_items(backup, show_removed=True)),
              30 - 1 - len(lips))
        backup.close()
        db.clear_all(con, forget_pictures=True, backup_folder=folder)
        check("clear all + forget pictures", len(db.known_icons(con)), 0)
        con.close()
    return problems


def untradeable_test(model):
    """Untradeable items: A badge / 'Untradable' line, owned copy switching over,
    start-up fix for old saves, and Jason's two screenshots (wrapped title, no dot)."""
    import tempfile
    import inventory_db as db
    import item_names
    problems = 0

    def check(label, got, expect):
        nonlocal problems
        ok = got == expect
        problems += not ok
        print(f"    {label}: {got} {'ok' if ok else f'WRONG, expected {expect}'}")

    full = deco_summary(model)
    badges = [s["badge"] for s in full["tabs"]["Deco"]["slots"]]
    check("slot badges (C, A, unknown)", (badges.count("C"), badges.count("A"), badges.count(None)),
          (29, 1, 0))
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "test.db")
        db.apply_changes(con, full, db.plan_changes(con, full, {"Deco"}))
        jacket = [i for i in db.list_items(con) if i["name"] == "Christmas Padded Jacket"][0]
        db.update_item(con, jacket["id"], "price_paid", "900000")
        equipped = deco_summary(model)
        first = [s for s in equipped["tabs"]["Deco"]["slots"]
                 if s["name"] == "Christmas Padded Jacket"][0]
        first["untradable"] = True                 # as if its tooltip now says Untradable
        plan = db.plan_changes(con, equipped, {"Deco"})["Deco"]
        check("jacket now untradeable: switched, not removed/added",
              ([(n, len(ids)) for n, _, ids in plan["convert"]], plan["add_untradeable"],
               plan["remove"], plan["add"]), ([("Christmas Padded Jacket", 1)], [], [], []))
        db.apply_changes(con, equipped, {"Deco": plan})
        statuses = sorted(i["status"] for i in db.list_items(con, show_removed=True)
                          if i["name"] == "Christmas Padded Jacket")
        check("jacket statuses", statuses, ["owned", "owned", "untradeable"])
        kept = [i for i in db.list_items(con, show_removed=True) if i["price_paid"]]
        # Identical copies can't be told apart: a copy without details is switched,
        # so the priced one stays in the tradeable list (same rule as removals).
        check("priced copy stays tradeable", [i["status"] for i in kept], ["owned"])
        con.close()
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "test.db")
        old = deco_summary(model)
        for s in old["tabs"]["Deco"]["slots"]:
            s["untradable"] = False                # saved before badges were detected
        db.apply_changes(con, old, db.plan_changes(con, old, {"Deco"}))
        check("start-up fix marks A-badge items", db.mark_badged_untradeable(con),
              ["Snow Bear Beanie"])
        check("... only once", db.mark_badged_untradeable(con), [])
        con.close()
    names = item_names.load_names()
    shots = HERE / "recordings"
    two = tr.load_rgb(shots / "screenshot_two_line_title.png")
    title = tr.find_title(two, (75, 13), model)
    check("wrapped title: lines found", None if title is None else len(title["lines"]), 2)
    if title:
        check("wrapped title read with the list (I vs l)",
              item_names.read_with_list(title["lines"], model, names, "Deco"),
              ("Ink-and-Wash Thought Bubble Ring", "list"))
        check("wrapped title: not untradable", title["untradable"], False)
    halo = tr.load_rgb(shots / "screenshot_untradable.png")
    for cursor, name in (((10, 6), "Snow Bear Beanie"), ((248, 6), "Angel Halo")):
        t = tr.find_title(halo, cursor, model)
        check(f"{name}: read + Untradable",
              None if t is None else (tr.read_lines(t["lines"], model), t["untradable"]),
              (name, True))
    return problems


def long_tab_test():
    import random
    """Jason, Dec 30: in a tab longer than one page, scrolling read items several
    times. Views that overlapped two parts started a third; now parts are joined
    and the scrollbar thumb places views. A 14-row Deco tab full of duplicates is
    scrolled in different ways; every pattern must count each slot once."""
    problems = 0

    def check(label, got, want):
        nonlocal problems
        ok = got == want
        problems += not ok
        print(f"    {label}: {got} {'ok' if ok else 'WRONG (expected ' + str(want) + ')'}")

    grid = load(HERE / "recordings" / "20261229_042713" / "grid.png")
    origin = ig.find_grid(grid)
    x, y = origin
    pictures = [ig.slot_picture(grid, origin, r, c).copy() for r in range(6) for c in range(5)]
    empty = ig.slot_picture(load(HERE / "recordings" / "20261229_044801" / "grid.png"),
                            ig.find_grid(load(HERE / "recordings" / "20261229_044801" /
                                              "grid.png")), 5, 4).copy()
    rng = random.Random(11)
    total_rows = 14
    tab = [[rng.choice(pictures[:12]) for _ in range(5)] for _ in range(total_rows - 1)]
    tab.append([rng.choice(pictures[:12]), rng.choice(pictures[:12]), empty, empty, empty])
    occupied = 5 * (total_rows - 1) + 2
    last = total_rows - ig.ROWS
    strip_x = slice(x + 178, x + 196)
    thumb_pixels = grid[y + 12:y + 37, strip_x].copy()
    track_row = grid[y + 100, strip_x].copy()

    def frame_at(offset, cursor_on_thumb=False):
        frame = paint_view(grid, origin, tab[offset:offset + ig.ROWS])
        frame[y + 12:y + 188, strip_x] = track_row
        top = 12 + int(offset * scanner.THUMB_TRAVEL / last)
        frame[y + top:y + top + 25, strip_x] = thumb_pixels
        return frame

    def run(label, offsets):
        session = scanner.new_session()
        for offset in offsets:
            scanner.take_view(session, frame_at(offset), FAR)
        summary = scanner.finish(session, {})
        info = summary["tabs"]["Deco"]
        seen = {r for o in offsets for r in range(o, o + ig.ROWS)}
        want = sum(1 for r in seen for p in tab[r] if p is not empty)
        check(f"{label}: slots counted, parts", (len(info["slots"]), info["parts"]),
              (want, 1))
        return session

    check("thumb read at the bottom", ig.scroll_thumb(frame_at(last), origin),
          12 + scanner.THUMB_TRAVEL)
    run("one row at a time down", list(range(last + 1)))
    run("down then back up", list(range(last + 1)) + list(range(last, -1, -1)))
    run("page jump, then one row up (joins the parts)", [0, 6, 5, 4, 3])
    run("page jumps down and up again", [0, 6, 8, 2, 0, 6, 8])
    run("one row, then a page jump (thumb places it)", [0, 1, 7, 8])
    run("rows here and there", [0, 3, 8, 7, 2, 1, 4, 8, 0])

    # A hover read in part 2 follows its slot when the parts are joined.
    session = scanner.new_session()
    scanner.take_view(session, frame_at(0), FAR)
    scanner.take_view(session, frame_at(6), FAR)
    key = session["current"]["view"]["keys"][0][0]
    session["hovers"][("Deco", 1, 0, 0)] = {"key": key, "name": "Test", "lines": None,
                                           "untradable": False}
    check("before joining: two parts", len(session["tabs"]["Deco"]["segments"]), 2)
    scanner.take_view(session, frame_at(5), FAR)
    check("after one row up: one part", len(session["tabs"]["Deco"]["segments"]), 1)
    check("hover moved with its slot", ("Deco", 0, 6, 0) in session["hovers"], True)
    check("current view renumbered", (session["current"]["segment"],
                                      session["current"]["offset"]), (0, 5))

    # Jason, Dec 31: save only hovered items. Slots never hovered are left out
    # (counted as "unhovered"), a slot hovered twice counts once, and no "known" dots.
    def hover(session, row, column, name):
        current = session["current"]
        key = current["view"]["keys"][row][column]
        session["hovers"][("Deco", current["segment"], current["offset"] + row, column)] = {
            "key": key, "name": name, "lines": None, "untradable": False}
        return key

    session = scanner.new_session(hovered_only=True)
    hovered = set()
    for offset, slots in ((0, [(0, 0), (1, 2), (5, 4)]), (6, [(0, 1), (3, 3)]),
                          (8, [(0, 0)]), (2, []), (0, [(0, 0)]), (6, [(0, 1)])):
        scanner.take_view(session, frame_at(offset), FAR)
        for row, column in slots:
            hover(session, row, column, f"Item {offset + row}-{column}")
            hovered.add((offset + row, column))
    summary = scanner.finish(session, {})
    info = summary["tabs"]["Deco"]
    seen = {r for o in (0, 6, 8, 2) for r in range(o, o + ig.ROWS)}
    occupied_seen = sum(1 for r in seen for p in tab[r] if p is not empty)
    check("hovered only: slots saved", len(info["slots"]), len(hovered))
    check("hovered only: all hovered", {s["how"] for s in info["slots"]}, {"hovered"})
    check("hovered only: unhovered counted", info["unhovered"], occupied_seen - len(hovered))
    check("hovered only: no 'known' dots",
          [k for _, _, k in scanner.view_marks(session) if k == "known"], [])
    import tempfile
    import inventory_db as db
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "test.db")
        plans = db.plan_changes(con, summary, {"Deco"})
        check("hovered only: adds just the hovered", sum(n for _, _, n in plans["Deco"]["add"]),
              len(hovered))
        check("hovered only: whole tab with unhovered slots removes nothing",
              (plans["Deco"]["remove"], "hovered" in (plans["Deco"]["removal_blocked"] or "")),
              ([], True))
        con.close()

    # Jason, Dec 30 evening: a page jump whose page repeats a row of page 1 was placed
    # 5 rows UP (on top of page 1), though the thumb moved down. Never against the thumb.
    jump = [pictures[r * 5:(r + 1) * 5] for r in range(6)] + \
           [pictures[r * 5 + 2:r * 5 + 7] for r in range(5)] + [pictures[0:5]]

    def jump_frame(offset):
        frame = paint_view(grid, origin, jump[offset:offset + ig.ROWS])
        frame[y + 12:y + 188, strip_x] = track_row
        top = 12 + int(offset * scanner.THUMB_TRAVEL / 6)
        frame[y + top:y + top + 25, strip_x] = thumb_pixels
        return frame

    session = scanner.new_session(hovered_only=True)
    scanner.take_view(session, jump_frame(0), FAR)
    scanner.take_view(session, jump_frame(6), FAR)
    current = session["current"]
    check("page jump with a repeated row: not placed above page 1",
          current["segment"] > 0 or current["offset"] > 0, True)

    # Items moved mid-scan: copies hovered before the move are kept, and hovering
    # one of them again afterwards doesn't count it twice.
    session = scanner.new_session(hovered_only=True)
    scanner.take_view(session, frame_at(0), FAR)
    keys = [hover(session, 0, c, f"Pre {c}") for c in range(3)]
    scanner.restart_tab(session, "Deco")
    scanner.take_view(session, frame_at(0), FAR)
    hover(session, 0, 0, "Pre 0")
    summary = scanner.finish(session, {})
    check("moved, hovered only: copies kept once", len(summary["tabs"]["Deco"]["slots"]), 3)
    return problems


def main():
    model = tr.load_glyphs()
    wrong = 0
    print("Replay of recordings:")
    for labels in sorted((HERE / "recordings").glob("*/labels.json")):
        wrong += replay(labels.parent, model)
    print("Scrolling:")
    problems = scrolling_test()
    print("Long tab (several pages):")
    problems += long_tab_test()
    print("Items moved during a scan:")
    problems += moved_test(model)
    print("Database:")
    problems += database_test(model)
    print("Delete and clear:")
    problems += delete_test(model)
    print("Item list:")
    problems += names_test(model)
    print("Untradeable and wrapped titles:")
    problems += untradeable_test(model)
    print(f"\nWRONG names: {wrong}; other problems: {problems}")


if __name__ == "__main__":
    main()
