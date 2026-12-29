"""
Offline tests for the item-name list (item_names.py) on the labelled recordings.

  py test_names.py            check, option A and option B tests (local copy of the list)
  py test_names.py --refresh  first bring the local list up to date (network)

1. Check: every confirmed name should be listed.
2. Option A (list tie-break), fair test: for each recording, learn letters from
   the others, then read it with and without the list. Must stay 0 wrong.
3. Option B (unknown letters): for each hover and each letter of its name, the
   reader "forgets" that letter, then we ask which listed names fit. Best case:
   exactly one, the right one. The dangerous case: exactly one, a wrong one.
"""

import sys
import time
from pathlib import Path

import item_names as names_mod
import tooltip_reader as tr
from test_reader import bands_for, load_frames

HERE = Path(__file__).resolve().parent
TAB_OF = {"20261229_042713": "Deco", "20261229_044524": "Use",
          "20261229_044801": "Use", "20261229_045324": "Equip"}


def one_band_per_hover(frames):
    seen, out = set(), []
    for frame in frames:
        if frame[0] in seen:
            continue
        seen.add(frame[0])
        (band, truth), = bands_for([frame])[0] or [(None, None)]
        if band is not None:
            out.append((band, truth))
    return out


def test_check(names, folders):
    print("1. Check confirmed names against the list")
    bad = 0
    for folder in folders:
        tab = TAB_OF.get(folder.name)
        truths = sorted({f[4] for f in load_frames(folder)})
        for truth in truths:
            status, game_id = names_mod.check_name(names, truth, tab)
            if status == "not_listed":
                bad += 1
                print(f"   NOT LISTED: {truth}")
            elif status == "listed_gender":
                print(f"   listed with the (M)/(F) rule: {truth} -> id {game_id}")
    print(f"   {'all listed' if not bad else f'{bad} not listed'}\n")
    return bad == 0


def test_option_a(names, folders):
    print("2. Option A, fair test (learn from the other recordings)")
    frames = {f: load_frames(f) for f in folders}
    totals = {"plain": 0, "with_list": 0, "list_used": 0, "wrong": 0, "n": 0}
    for folder in folders:
        train = [x for other in folders if other != folder for x in frames[other]]
        model, _ = tr.learn_glyphs(bands_for(train)[0])
        tab = TAB_OF.get(folder.name)
        for band, truth in one_band_per_hover(frames[folder]):
            totals["n"] += 1
            plain = tr.read_band(band, model)
            got, how = names_mod.read_with_list(band, model, names, tab)
            totals["plain"] += plain == truth
            totals["with_list"] += got == truth
            totals["list_used"] += how == "list"
            if got is not None and got != truth:
                totals["wrong"] += 1
                print(f"   WRONG: {truth!r} read as {got!r} ({how})")
            if how == "list":
                print(f"   list tie-break: {got}")
            if got is None:
                found = names_mod.fitting_names(band, model, names, tab)
                totals["b_right"] = totals.get("b_right", 0) + (found == [truth])
                missing = "".join(sorted({c for c in truth if c not in model["letters"]
                                          and c != " "}))
                print(f"   unread {truth!r} (letters not learned: {missing or 'none'}); "
                      f"option B suggests {found[:3]}")
    print(f"   {totals['n']} hovers: reader alone {totals['plain']} right; with the list "
          f"{totals['with_list']} right ({totals['list_used']} by tie-break); "
          f"{totals['wrong']} WRONG; option B suggested exactly the right name for "
          f"{totals.get('b_right', 0)} of the unread\n")
    return totals["wrong"] == 0


def forget(model, letter):
    letters = {k: v for k, v in model["letters"].items() if k != letter}
    return dict(model, letters=letters)


def test_option_b(names, folders):
    print("3. Option B: forget one letter, which listed names fit?")
    model = tr.load_glyphs()
    results = {"unique_right": 0, "several_incl_right": 0, "none": 0, "unique_wrong": 0,
               "several_wrong": 0}
    started, checks = time.perf_counter(), 0
    for folder in folders:
        tab = TAB_OF.get(folder.name)
        for band, truth in one_band_per_hover(load_frames(folder)):
            for letter in sorted(set(truth.replace(" ", ""))):
                if letter not in model["letters"]:
                    continue
                checks += 1
                found = names_mod.fitting_names(band, forget(model, letter), names, tab)
                if found == [truth]:
                    results["unique_right"] += 1
                elif truth in found:
                    results["several_incl_right"] += 1
                elif not found:
                    results["none"] += 1
                    print(f"   none fit: {truth!r} without {letter!r}")
                elif len(found) == 1:
                    results["unique_wrong"] += 1
                    print(f"   UNIQUE WRONG: {truth!r} without {letter!r} -> {found}")
                else:
                    results["several_wrong"] += 1
                    print(f"   wrong set: {truth!r} without {letter!r} -> {found[:3]}")
    seconds = time.perf_counter() - started
    print(f"   {checks} checks: " + ", ".join(f"{k} {v}" for k, v in results.items())
          + f"; {1000 * seconds / max(checks, 1):.0f} ms per band\n")
    return results["unique_wrong"] == 0


def test_option_b_two(names, folders):
    """Harder: forget two letters of the name at once (a sample of pairs)."""
    print("4. Option B: forget two letters at once")
    model = tr.load_glyphs()
    results = {"unique_right": 0, "several_incl_right": 0, "none": 0, "unique_wrong": 0}
    for folder in folders:
        tab = TAB_OF.get(folder.name)
        for band, truth in one_band_per_hover(load_frames(folder)):
            known = sorted(c for c in set(truth.replace(" ", "")) if c in model["letters"])
            for a, b in list(zip(known, known[1:]))[::2]:
                found = names_mod.fitting_names(band, forget(forget(model, a), b), names, tab)
                if found == [truth]:
                    results["unique_right"] += 1
                elif truth in found:
                    results["several_incl_right"] += 1
                elif not found:
                    results["none"] += 1
                elif len(found) == 1:
                    results["unique_wrong"] += 1
                    print(f"   UNIQUE WRONG: {truth!r} without {a!r}{b!r} -> {found}")
    print("   " + ", ".join(f"{k} {v}" for k, v in results.items()) + "\n")
    return results["unique_wrong"] == 0


def main():
    if "--refresh" in sys.argv:
        for line in names_mod.refresh():
            print(line)
    names = names_mod.load_names()
    if names is None:
        raise SystemExit("No local name list. Run: py test_names.py --refresh")
    print(f"List: {len(names['cash'])} Cash Shop names, {len(names['items'])} item names, "
          f"data from {names['updated']}\n")
    folders = sorted(p.parent for p in (HERE / "recordings").glob("*/labels.json"))
    ok = [test_check(names, folders), test_option_a(names, folders),
          test_option_b(names, folders), test_option_b_two(names, folders)]
    print("ALL OK" if all(ok) else "PROBLEMS FOUND (see above)")


if __name__ == "__main__":
    main()
