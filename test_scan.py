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
    # A jump with no overlap must start a new part, not be forced in.
    jump = [row[::-1] for row in pictures]          # rows never seen before
    assert not any(all(np.array_equal(a, b) for a, b in zip(j, t)) for j in jump for t in tall)
    scanner.take_view(session, paint_view(grid, origin, jump), FAR)
    rows = session["tabs"]["Deco"]["segments"]
    print(f"    after a jump with no overlap: {len(rows)} parts (expect 2)")
    problems += len(rows) != 2
    occupied = sum(k is not None for row in rows[0].values() for k in row)
    expected = sum(not ig.is_empty(p) for row in tall for p in row)
    print(f"    part 1 has {len(rows[0])} rows and {occupied} occupied slots (expect 10 and {expected})")
    problems += len(rows[0]) != 10 or occupied != expected
    return problems


def deco_summary(model, drop=None, forget=None, names=None):
    """Summary of the Deco recording replayed; drop = (row, col) to remove from the
    view (as if sold); forget = (row, col) to leave unidentified; names = the
    item-name list (tie-break while reading, suggestions for unread names)."""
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


def main():
    model = tr.load_glyphs()
    wrong = 0
    print("Replay of recordings:")
    for labels in sorted((HERE / "recordings").glob("*/labels.json")):
        wrong += replay(labels.parent, model)
    print("Scrolling:")
    problems = scrolling_test()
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
