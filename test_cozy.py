"""
Tests for cozy.py with fake API answers (no network, no key, no real files).
Run: python test_cozy.py
"""

import gzip
import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cozy

problems = 0


def check(label, got, want):
    global problems
    ok = got == want
    problems += not ok
    print(f"    {label}: {got!r} {'ok' if ok else 'WRONG (expected ' + repr(want) + ')'}")


T0 = datetime(2026, 12, 31, 7, 0, tzinfo=timezone.utc)
USUAL = {"source": "Cozy Markets", "attribution": "Prices from Cozy Markets (https://cozy.markets)",
         "updated_at": "2026-12-31T06:04:29.118Z", "next_update_at": "2026-12-31T12:00:00.000Z",
         "world": "windia", "count": 3, "items": [
             {"item_id": 272, "game_id": 2000002, "name": "White Potion", "gender": None,
              "usual": 321, "basis": "sold", "window": "day", "listings": 6807, "sales": 8646,
              "url": "https://cozy.markets/items/272", "avg_stats": None},
             {"item_id": 900, "game_id": 1051000, "name": "Santa Girl Overall", "gender": None,
              "usual": 240000, "basis": "listed", "window": "week", "listings": 30, "sales": 12,
              "url": "https://cozy.markets/items/900"},
             {"item_id": 901, "game_id": None, "name": "Red Cloth Vest", "gender": "men",
              "usual": 5000, "basis": "sold", "window": "week", "listings": 3, "sales": 1,
              "url": "https://cozy.markets/items/901"},
             {"item_id": 902, "game_id": None, "name": "Red Cloth Vest", "gender": "women",
              "usual": 6000, "basis": "sold", "window": "week", "listings": 3, "sales": 1,
              "url": "https://cozy.markets/items/902"}]}
SCAMMERS = {"source": "Cozy Markets", "updated_at": "2026-12-31T06:04:29.118Z",
            "next_update_at": "2026-12-31T12:00:00.000Z", "count": 1, "scammers": [
                {"name": "OtherSeller", "level": "caution", "source": "manual",
                 "labelled_at": "2026-12-19T08:40:00.000Z", "until": "2026-12-22T08:40:00.000Z",
                 "evidence": "Single potions at a 100-stack's price", "reports": 0}]}


def item(item_id):
    return {"source": "Cozy Markets", "updated_at": USUAL["updated_at"], "item": {
        "item_id": item_id, "usual": 240000, "change_7d": 0.25, "low_7d": 190000,
        "high_7d": 250000, "history": [{"day": "2026-12-29", "usual": 200000},
                                       {"day": "2026-12-30", "usual": None},
                                       {"day": "2026-12-31", "usual": 240000}]}}


def fake(log, status_for=None):
    def opener(url, headers):
        log.append((url.replace(cozy.BASE, ""), dict(headers)))
        path = url.replace(cozy.BASE, "")
        if status_for and path in status_for:
            return status_for[path], json.dumps({"error": "nope"}).encode(), {}
        if headers.get("If-None-Match") == '"v1"':
            return 304, b"", {"ETag": '"v1"'}
        body = (USUAL if path == "/usual-prices" else SCAMMERS if path == "/scammers"
                else item(int(path.rsplit("/", 1)[1])))
        return 200, gzip.compress(json.dumps(body).encode()), {"ETag": '"v1"'}
    return opener


def main():
    print("Fetching:")
    log, cache = [], {}
    wanted = {"Santa Girl Overall": 1051000, "Red Cloth Vest": None, "Not on Cozy": 123}
    report = cozy.refresh("cozy_test", cache, wanted, fake(log), now=T0, pause=0)
    check("usual + scammers fetched", (report["usual"], report["scammers"]), ("new", "new"))
    check("Bearer key and gzip asked for", (log[0][1]["Authorization"],
                                            log[0][1]["Accept-Encoding"]),
          ("Bearer cozy_test", "gzip"))
    check("only the needed fields kept", sorted(cache["usual"]["rows"][0]),
          sorted(cozy.ITEM_FIELDS))
    check("history fetched for the matched item only", report["histories"], 1)
    check("histories: one call each", [p for p, _ in log], ["/usual-prices", "/scammers",
                                                            "/items/900"])
    check("history points skip empty days", cozy.series(cache, 900),
          [("2026-12-29", 200000), ("2026-12-31", 240000)])

    print("Matching:")
    found = cozy.match(cache, wanted)
    check("by game id", found["Santa Girl Overall"]["usual"], 240000)
    check("a name two items share isn't guessed", "Red Cloth Vest" in found, False)
    check("by unique name when the game id is missing",
          cozy.match(cache, {"White Potion": None})["White Potion"]["item_id"], 272)

    print("Going easy:")
    log.clear()
    report = cozy.refresh("cozy_test", cache, wanted, fake(log), now=T0 + timedelta(hours=1),
                          pause=0)
    check("before next_update_at: no calls", (report["usual"], len(log)), ("skipped", 0))
    later = datetime(2026, 12, 31, 12, 10, tzinfo=timezone.utc)
    report = cozy.refresh("cozy_test", cache, wanted, fake(log), now=later, pause=0)
    check("after it: asks with the ETag, 304 keeps the copy",
          (report["usual"], log[0][1].get("If-None-Match"), len(cache["usual"]["rows"])),
          ("same", '"v1"', 4))
    check("history not fetched again the same day", report["histories"], 0)
    log.clear()
    report = cozy.refresh("cozy_test", cache, wanted, fake(log),
                          now=later + timedelta(minutes=10), pause=0)
    check("after a 304: waits the minimum before asking again", len(log), 0)
    check("history due again a day later",
          cozy.history_due(cache, 900, T0 + timedelta(days=1, hours=1)), True)

    print("Errors:")
    log, cache = [], {}
    report = cozy.refresh("bad", cache, wanted, fake(log, {"/usual-prices": 401}), now=T0)
    check("401: reported, nothing stored", (report["errors"][0][:8], cache["usual"].get("rows")),
          ("HTTP 401", None))
    cache = {}
    cozy.refresh("cozy_test", cache, wanted, fake([], {"/items/900": 404}), now=T0, pause=0)
    check("404 item: stored as no history (not retried all day)",
          (cozy.series(cache, 900), cozy.history_due(cache, 900, T0)), ([], False))
    check("check_key: bad key explained",
          cozy.check_key("bad", fake([], {"/scammers": 401}))[1][:20], "Cozy didn't recognis")
    check("check_key: good key", cozy.check_key("cozy_test", fake([])), (True, ""))

    print("7-day typical:")
    days = [(f"2026-12-{d:02d}", 100 + d) for d in range(20, 32)]
    check("median of the last 7 days", cozy.week_typical(days), 128)
    check("empty days left out, still enough",
          cozy.week_typical(days[:-7] + [(d, u) for d, u in days[-7:] if u % 2]), 128)
    check("too few days: None", cozy.week_typical(days[-3:]), None)
    check("no history: None", cozy.week_typical([]), None)
    prices = {"Santa Girl Overall": {"typical": 165000}}
    cozy.merge(prices, cache, {"Santa Girl Overall": 1051000, "Gone": 5})
    check("merge adds Cozy figures to priced items only",
          (prices["Santa Girl Overall"]["cozy_usual"], "Gone" in prices), (240000, False))

    check("merge brings basis, window and weekly sales",
          (prices["Santa Girl Overall"].get("cozy_basis") is not None,
           "cozy_change1" in prices["Santa Girl Overall"]), (True, True))
    check("1-day change", round(cozy.change_1d([("2026-12-30", 200), ("2026-12-31", 210)]), 3),
          0.05)
    check("1-day change needs consecutive days",
          cozy.change_1d([("2026-12-28", 200), ("2026-12-31", 210)]), None)
    check("basis text", cozy.basis_text({"cozy_basis": "sold", "cozy_window": "day"}), "sold 1d")
    check("basis text, none", cozy.basis_text({}), "")

    print("Whole-market snapshots (local only):")
    import sqlite3, tempfile, os
    import inventory_db
    with tempfile.TemporaryDirectory() as folder:
        con = inventory_db.connect(os.path.join(folder, "t.db"))
        wrote = cozy.save_snapshot(con, cache)
        check("every item of the file stored", wrote, len(cache["usual"]["rows"]))
        check("the same file is stored once", cozy.save_snapshot(con, cache), 0)
        check("rows in the table", con.execute("SELECT COUNT(*) FROM cozy_snapshots").fetchone()[0],
              wrote)
        con.close()

    print("Reading:")
    check("scammer found, case ignored", cozy.scammer(cache, "otherseller")["level"], "caution")
    check("other sellers not flagged", cozy.scammer(cache, "Seller"), None)
    check("status text", cozy.status_text(cache, T0),
          "data from 06:04 UTC (55 min ago), next 12:00 UTC")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "c.json"
        cozy.save_cache(cache, path)
        check("cache saved and read back", cozy.load_cache(path) == cache, True)
        check("missing cache = empty", cozy.load_cache(Path(folder) / "none.json"), {})
    print("\nALL OK" if not problems else f"\n{problems} PROBLEM(S)")


if __name__ == "__main__":
    main()
