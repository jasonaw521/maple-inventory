"""Offline tests: news.py, collector.py and the model (temp database, fake network)."""
import io
import json
import math
import random
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import collector
import cozy
import inventory_db as db
import news

failures = []


def check(label, got, want):
    ok = got == want
    print(f"    {label}: {got!r} {'ok' if ok else f'WANT {want!r}'}")
    if not ok:
        failures.append(label)


SALE_BODY = ("<p>Holiday Mystery Fashion Crate</p><p>UTC: Wednesday, December 16 8:00 AM - "
             "Wednesday, December 30 7:59 AM</p><p>Available in Classic World:</p><p>Price (1):"
             "</p><p>The</p><p>Holiday Mystery Fashion Crate</p><p>contains one random festive "
             "equip item from the below list:</p><p>Santa Boy Hat and Santa Sack.</p>"
             "<p>Duration: 7 days</p>"
             "<p>Aurora Mystery Fashion Crate</p><p>UTC: Tuesday, October 6, 2026 (End of "
             "Maintenance) -</p><p>Wednesday, January 13, 2027 7:59 AM</p><p>The</p>"
             "<p>Aurora Mystery Fashion Crate</p><p>contains one random equip item from the "
             "below list:</p><p>White Choco Bunny.</p><p>Duration: 7 days</p>")
PATCH_BODY = ("<p>Balance changes</p><p>The Santa Sack drop rate is lower. Orange potions "
              "heal more.</p>")
INDEX = [
    {"id": 100, "isMSCW": True, "category": "sale", "name": "Classic World Cash Shop Update: Dec. 16",
     "liveDate": "2026-12-15T16:00:00Z", "summary": "New crate"},
    {"id": 101, "isMSCW": True, "category": "update", "name": "December Update: Patch Notes",
     "liveDate": "2026-12-20T16:00:00Z", "summary": "Patch"},
    {"id": 102, "isMSCW": False, "category": "update", "name": "Main world post",
     "liveDate": "2026-12-20T16:00:00Z"},
]


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def news_opener(calls):
    def opener(request, timeout=20):
        url = request.full_url
        calls.append(url)
        if url.endswith("/news"):
            return Response(json.dumps(INDEX).encode())
        body = SALE_BODY if url.endswith("/100") else PATCH_BODY
        return Response(json.dumps({"body": body}).encode())
    return opener


def cozy_opener(calls, rows, fail_after=None):
    def opener(url, headers):
        calls.append(url)
        if "/usual-prices" in url:
            return 200, json.dumps({"items": rows, "updated_at": "2027-01-01T06:00:00Z",
                                    "next_update_at": "2027-01-01T12:00:00Z"}).encode(), {}
        n = sum("/items/" in c for c in calls)
        if fail_after is not None and n > fail_after:
            return 429, b'{"error": "slow down"}', {}
        item_id = int(url.rsplit("/", 1)[1])
        return 200, json.dumps({"item": {"change_7d": 0.1, "history": [
            {"day": f"2026-12-{d:02d}", "usual": 100_000 + item_id + d} for d in range(3, 31)]}}
        ).encode(), {}
    return opener


print("News:")
with tempfile.TemporaryDirectory() as folder:
    con = db.connect(Path(folder) / "t.db")
    calls, sleeps = [], []
    now = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
    known = {"Santa Boy Hat", "Santa Sack", "White Choco Bunny", "Orange"}
    result = news.refresh(con, known, news_opener(calls), now, sleeps.append)
    check("index checked, 2 Classic posts new", (result["checked"], len(result["new"])), (True, 2))
    check("each post read once, 2 s apart", (result["read"], sleeps), (2, [2.0]))
    runs = con.execute("SELECT crate, starts, ends FROM crate_runs ORDER BY crate").fetchall()
    check("sale windows", [tuple(r) for r in runs],
          [("Aurora Mystery Fashion Crate", "2026-10-06 00:00", "2027-01-13 07:59"),
           ("Holiday Mystery Fashion Crate", "2026-12-16 08:00", "2026-12-30 07:59")])
    check("patch notes name the item (not one-word names like Orange)",
          [r[0] for r in con.execute("SELECT name FROM news_items WHERE news_id = 101")],
          ["Santa Sack"])
    again = news.refresh(con, known, news_opener(calls), now + timedelta(minutes=20),
                         sleeps.append, last_index=now)
    check("index not re-checked within the hour, nothing re-read",
          (again["checked"], again["read"]), (False, 0))
    later = news.refresh(con, known, news_opener(calls), now + timedelta(hours=1),
                         sleeps.append, last_index=now)
    check("checked again after an hour, no duplicates", (later["checked"], later["new"]),
          (True, []))
    state = news.crate_state(con, datetime(2027, 1, 5, tzinfo=timezone.utc))
    check("Aurora on sale, Holiday ended", (state["Aurora Mystery Fashion Crate"]["on_sale"],
                                            state["Holiday Mystery Fashion Crate"]["on_sale"]),
          (True, False))
    check("recent list with items", news.recent(con, 30, now)[0]["items"], ["Santa Sack"])
    check("year rolls over", news.parse_date("Wednesday, January 13 7:59 AM", 2026),
          datetime(2026, 1, 13, 7, 59))
    con.close()

print("Collector:")
with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    con = db.connect(folder / "t.db")
    rows = [{"item_id": i, "game_id": 1000000 + i, "name": f"Item {i}", "usual": 100_000 + i,
             "basis": "sold", "window": "day", "listings": 10, "sales": 500 - i}
            for i in range(1, 11)]
    check("universe: busiest by mesos traded first", collector.universe(rows, 3, cash=set()),
          [1, 2, 3])
    nx_rows = rows + [{"item_id": 50, "name": "NX Hat", "usual": 1_000, "sales": 12},
                      {"item_id": 51, "name": "NX Cape", "usual": 1_000, "sales": 3}]
    check("universe: plus NX items selling 10+ a week beyond the top",
          collector.universe(nx_rows, 3, cash={"NX Hat", "NX Cape"}), [1, 2, 3, 50])
    calls, sleeps = [], []
    cache = {}
    collector.news.crates.get_json = lambda url, opener=None: (
        INDEX if url.endswith("/news") else {"body": PATCH_BODY})
    now = datetime(2027, 1, 1, 7, tzinfo=timezone.utc)
    collector.news.PAUSE = 2.5            # tell the news pauses apart from history pauses
    orig_universe = collector.UNIVERSE
    collector.UNIVERSE = 5
    report = collector.run(con, cache, "fake-key", cozy_opener(calls, rows), now, sleeps.append)
    check("new usual file stored as a snapshot", (report["usual"], report["snapshot"]),
          ("new", 10))
    check("histories: the followed 5 first, then every other item", report["histories"], 10)
    check("followed items fetched first",
          [int(c.rsplit("/", 1)[1]) for c in calls if "/items/" in c][:5], [1, 2, 3, 4, 5])
    check("history calls spaced 2 s (30 a minute)",
          [s for s in sleeps if s == collector.HISTORY_PAUSE], [2.0] * 9)
    check("stored", con.execute("SELECT COUNT(DISTINCT item_id) FROM cozy_history").fetchone()[0], 10)
    calls.clear()
    report = collector.run(con, cache, "fake-key", cozy_opener(calls, rows),
                           now + timedelta(hours=1), sleeps.append)
    check("next hour: no Cozy calls (file not due, histories done)",
          [c for c in calls], [])
    with con:
        con.execute("DELETE FROM cozy_history WHERE item_id IN (6, 7, 8)")
    calls.clear()
    report = collector.run(con, cache, "fake-key", cozy_opener(calls, rows, fail_after=1),
                           now + timedelta(hours=2), sleeps.append)
    check("missing items fetched once; stops at a 429", (report["histories"],
          sum("/items/" in c for c in calls), any("429" in e for e in report["errors"])),
          (1, 2, True))
    collector.UNIVERSE = orig_universe
    check("no key: no Cozy calls", collector.run(con, {}, None, cozy_opener(calls, rows),
                                                 now, sleeps.append)["usual"], None)
    lock = folder / "lock"
    check("lock taken", collector.take_lock(lock), True)
    check("second run skipped while locked", collector.take_lock(lock), False)
    check("stale lock ignored", collector.take_lock(lock, datetime.now() + timedelta(hours=3)),
          True)
    collector.drop_lock(lock)
    con.close()

print("Model (synthetic prices):")
with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    con = db.connect(folder / "t.db")
    rng = random.Random(1)
    start = datetime(2026, 11, 1)
    history = []
    for item in range(1, 61):
        price = rng.uniform(50_000, 500_000)
        drift = 0.01 if item % 2 else -0.01          # half rise, half fall: learnable
        for d in range(50):
            price *= math.exp(drift + rng.gauss(0, 0.02))
            history.append((item, (start + timedelta(days=d)).strftime("%Y-%m-%d"), price,
                            "x"))
    with con:
        con.executemany("INSERT INTO cozy_history (item_id, day, usual, fetched_at) VALUES "
                        "(?, ?, ?, ?)", history)
        con.executemany("INSERT INTO cozy_snapshots (made_at, item_id, game_id, name, usual, "
                        "basis, win, listings, sales) VALUES (?, ?, ?, ?, ?, 'sold', 'day', 5, ?)",
                        [("2026-12-20T06:00:00Z", i, 1000000 + i, f"Item {i}", 100_000, 100 - i)
                         for i in range(1, 61)])
        con.execute("INSERT INTO news (id, at, category, title) VALUES (1, '2026-11-20 16:00', "
                    "'update', 'Patch')")
    from model import features, train
    data = features.build(con, folder / "none.json", folder / "none.json")
    check("table: 60 items x 50 days", (len(set(data["items"])), len(set(data["days"]))), (60, 50))
    check("7-day target known except the last 7 days",
          int((~__import__("numpy").isnan(data["targets"][7])).sum()), 60 * 43)
    status = train.run(con, folder / "out", datetime(2026, 12, 21), folder / "none.json",
                       folder / "none.json")
    print("   ", status)
    saved = json.loads((folder / "out" / "status.json").read_text(encoding="utf-8"))
    ridge_ic = saved["horizons"]["7"]["scores"]["ridge"]["ic"]
    check("ridge finds the planted trend (rank corr > 0.3)", ridge_ic > 0.3, True)
    check("forecasts for every item at 3, 7 and 14 days",
          con.execute("SELECT DISTINCT horizon FROM forecasts ORDER BY horizon").fetchall() and
          [tuple(r) for r in con.execute("SELECT horizon, COUNT(*) FROM forecasts GROUP BY "
                                         "horizon ORDER BY horizon")], [(3, 60), (7, 60), (14, 60)])
    check("no 1-day input", "r1" in features.NAMES, False)
    import numpy as np
    day_rows = np.array(data["days"]) == "2026-12-01"
    check("whole-market 7-day change: one value per day",
          len(set(np.round(data["rows"][day_rows, features.COL["mkt_r7"]], 9))), 1)
    check("item-type change filled (60 items share a type)",
          bool(np.isnan(data["rows"][day_rows, features.COL["group_r7"]]).any()), False)
    check("crate reruns counted", features.crate_times(
        "Hat", "2026-12-20", {"Hat": [("MFC", 1.0)]},
        {"MFC": [("2026-06-01 08:00", "x"), ("2026-11-01 08:00", "x"), ("2027-01-01 08:00", "x")]}),
        2.0)
    check("tradeable: the followed items from the newest snapshot",
          len(train.tradeable_ids(con, cash=set())), 60)
    half = train.subset(data, np.isin(np.array(data["items"]), list(range(1, 31))))
    check("subset keeps only those items", (len(set(half["items"])), len(half["names"])), (30, 30))
    check("report written", (folder / "out" / "report.md").exists(), True)
    data_nx = features.build(con, folder / "none.json", folder / "none.json",
                             cash={f"Item {i}" for i in range(1, 61, 2)})
    check("is_nx input: the odd (rising) items", int(data_nx["rows"][:, features.COL["is_nx"]]
                                                     .sum()), 30 * 50)
    nx = train.nx_check(data_nx)
    check("NX check: rising NX items beat fees more often over 14 days than others",
          nx[("NX", 14)]["beat_fees"] > nx[("other", 14)]["beat_fees"], True)
    reason = con.execute("SELECT reasons FROM forecasts LIMIT 1").fetchone()[0]
    check("reasons in plain words", reason.startswith("pushes"), True)
    con.close()

print("Market screen:")
with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    con = db.connect(folder / "t.db")
    import screener
    with con:
        con.executemany("INSERT INTO cozy_snapshots (made_at, item_id, game_id, name, usual, "
                        "basis, win, listings, sales) VALUES ('2027-01-02T00:00:00Z', ?, ?, ?, ?, "
                        "'sold', 'day', 5, ?)", [(1, 1001, "Patched Hat", 1_000_000, 100),
                                                (2, 1002, "Crate Hat", 500_000, 100),
                                                (3, 1003, "Quiet Hat", 50_000, 100)])
        con.execute("INSERT INTO news (id, at, category, title) VALUES (1, '2026-12-30 16:00', "
                    "'update', 'Patch Notes')")
        con.execute("INSERT INTO news (id, at, category, title) VALUES (2, '2026-12-30 16:00', "
                    "'sale', 'Cash Shop Update')")
        con.execute("INSERT INTO news_items VALUES (1, 'Patched Hat')")
        con.execute("INSERT INTO news_items VALUES (2, 'Crate Hat')")
    got = screener.rows(con, now=datetime(2027, 1, 2, tzinfo=timezone.utc),
                        app_cache=folder / "x.json", crates_cache=folder / "x.json",
                        status_file=folder / "x.json")
    check("busiest by mesos traded first", [r["name"] for r in got],
          ["Patched Hat", "Crate Hat", "Quiet Hat"])
    check("swing: patch news yes, Cash Shop post no, nothing no",
          [r["swing"] for r in got], [True, False, False])
    check("no 1-day column", "ch1" in got[0], False)
    con.close()

print()
print("ALL OK" if not failures else f"FAILED: {failures}")
sys.exit(1 if failures else 0)
