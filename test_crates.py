"""Offline tests for crates.py: made-up posts, a fake opener, a temp database."""
import io
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

import crates
import inventory_db as db
import tracker

problems = 0


def check(label, got, expected):
    global problems
    ok = got == expected
    problems += not ok
    print(f"    {label}: {got!r} {'ok' if ok else f'WRONG (expected {expected!r})'}")


POST = """<p>Snow Crate</p><p>UTC: Wednesday 8:00 AM</p><p>Available in Classic World:</p>
<p>Price (1):</p><p>4,900 NX</p><p>The</p><p>Snow Crate</p>
<p>contains one random festive equip item from the below list:</p>
<p>Snow Hat, Snow Hat Deluxe, and Snow Boots. All items are</p><p>Dyeable</p>
<p>Snow Hat Deluxe can be equipped with any hat.</p>
<p>Unused crates can be turned into an Aurora Stamp.</p>
<p>Ice Chair</p><p>UTC: Wednesday 8:00 AM</p><p>Ice Chair is a chair.</p>
<p>The</p><p>Mystery Fashion Crate</p>
<p>contains one random equip item from the below list:</p><p>Snow Boots, Old Cape</p>
<p>See all the reward rates for this item <a href="https://www.nexon.com/maplestory/general-post/77">here</a>.</p>"""
RATES = """<p>Mystery Fashion Crate Rates</p><table><tr><th>Item Name</th><th>Rate</th></tr>
<tr><td>Snow Boots</td><td>60.00%</td></tr><tr><td>Old Cape</td><td>40.00%</td></tr></table>"""
KNOWN = {"Snow Hat", "Snow Hat Deluxe", "Snow Boots", "Old Cape", "Deluxe", "Ice Chair"}


def fake(responses, calls):
    def opener(request, timeout=None):
        calls.append(request.full_url)
        body = responses[request.full_url]
        return io.BytesIO(json.dumps(body).encode())
    return opener


def main():
    print("Parsing a post:")
    found = crates.parse_post(POST, KNOWN)
    check("two crates found", sorted(found), ["Mystery Fashion Crate", "Snow Crate"])
    check("items in order, the longer name wins", found["Snow Crate"],
          ["Snow Hat", "Snow Hat Deluxe", "Snow Boots"])
    check("a word inside a longer name is not an item", "Deluxe" in found["Snow Crate"], False)
    check("the next sale item is not in the list", "Ice Chair" in found["Snow Crate"], False)
    check("second crate", found["Mystery Fashion Crate"], ["Snow Boots", "Old Cape"])
    names = {"by_name": {"Snow Hat": [{"id": 1002000}], "Aurora Stamp": [{"id": 4000000}],
                         "Apple": [{"id": 2000000}]}}
    check("known names: equipment only", crates.known_equips(
        names, [{"name": "Old Cape", "game_id": 1102000}, {"name": "Chocolate", "game_id": 4031000}]),
        {"Snow Hat", "Old Cape"})

    print("Fetching (fake, offline):")
    now = datetime(2026, 12, 31, tzinfo=timezone.utc)
    index = [{"id": 2, "name": "Classic World Cash Shop Update: Dec. 16", "isMSCW": True,
              "liveDate": "2026-12-15T16:00:00Z"},
             {"id": 3, "name": "MapleStory Cash Shop Update: Dec. 16", "isMSCW": False,
              "liveDate": "2026-12-15T16:00:00Z"},
             {"id": 4, "name": "Classic World Patch Notes", "isMSCW": True,
              "liveDate": "2026-12-15T16:00:00Z"}]
    responses = {crates.INDEX_URL: index, crates.POST_URL.format(id=2): {"body": POST},
                 crates.RATES_URL.format(id=77): {"name": "Mystery Fashion Crate Rates",
                                                  "body": RATES}}
    check("rates table read", crates.parse_rates(RATES), [("Snow Boots", 60.0), ("Old Cape", 40.0)])
    calls, pauses = [], []
    cache = {"index_at": None, "posts": {}}
    result = crates.refresh(cache, KNOWN, fake(responses, calls), now, sleep=pauses.append)
    check("index + the one Classic Cash Shop post + its rates post", calls,
          [crates.INDEX_URL, crates.POST_URL.format(id=2), crates.RATES_URL.format(id=77)])
    check("fetched", result, {"fetched": 2, "errors": []})
    check("2 s between requests", pauses, [crates.PAUSE])
    check("only the crate sections are kept, not the post",
          "Available in Classic World:" not in "\n".join(cache["posts"]["2"]["body_lines"])
          and len(cache["posts"]["2"]["body_lines"]) < 40, True)
    calls.clear()
    crates.refresh(cache, KNOWN, fake(responses, calls), now + timedelta(hours=5))
    check("same day: nothing asked again", calls, [])
    crates.refresh(cache, KNOWN, fake(responses, calls), now + timedelta(days=1, minutes=1))
    check("next day: the index only (posts are kept)", calls, [crates.INDEX_URL])
    lists = crates.crate_lists(cache, KNOWN)
    check("lists from the kept text", lists["Snow Crate"]["items"],
          ["Snow Hat", "Snow Hat Deluxe", "Snow Boots"])
    check("date and link", (lists["Snow Crate"]["date"], lists["Snow Crate"]["url"]),
          ("2026-12-15", crates.SITE_POST.format(id=2)))
    check("official rates attached to their crate", lists["Mystery Fashion Crate"].get("rates"),
          {"Snow Boots": 60.0, "Old Cape": 40.0})
    check("no rates post: none", "rates" in lists["Snow Crate"], False)
    only = crates.crate_lists({"posts": {}, "rates": {
        "9": {"name": "Sale Crate Rates", "date": "2026-11-22", "rows": [["Old Cape", 100.0]]},
        "8": {"name": "Mystery Face Coupon Rates", "date": "2026-11-22",
              "rows": [["Face A", 100.0]]}}}, KNOWN)
    check("a crate known only from its rates post", (sorted(only), only["Sale Crate"]["items"]),
          (["Sale Crate"], ["Old Cape"]))

    print("Which crate:")
    two = {"Old": {"items": ["Snow Boots"], "date": "2026-11-01"},
           "New": {"items": ["Snow Boots", "Snow Hat"], "date": "2026-12-15"}}
    check("only one crate has it", crates.crate_for("Snow Hat", two), "New")
    check("both: the latest before first seen", crates.crate_for("Snow Boots", two, "2026-12-01"),
          "Old")
    check("both, no date: the latest", crates.crate_for("Snow Boots", two), "New")
    check("none", crates.crate_for("Old Cape", two), None)

    print("Boxes and links (temp database):")
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(os.path.join(folder, "t.db"))
        con.executemany("INSERT INTO items (tab, name, icon, first_seen, last_seen, status) "
                        "VALUES ('Deco', ?, 'k', '2026-12-20', '2026-12-20', ?)",
                        [("Snow Hat", "owned"), ("Snow Boots", "owned"), ("Old Cape", "owned"),
                         ("Snow Hat", "removed")])
        con.commit()
        db.set_box(con, [3], 0)                 # the user said: not from a box
        ids = tracker.box_sync(con, lists, None)
        check("a box per crate, priced by its own name", sorted(
            (b["name"], b["market_name"]) for b in tracker.box_list(con)),
            [("Mystery Fashion Crate", "Mystery Fashion Crate"), ("Snow Crate", "Snow Crate")])
        tracker.box_add_item(con, ids["Snow Crate"], "Snow Hat", None, 5)
        tracker.box_sync(con, lists, None)
        check("typed chances survive a sync", {r["name"]: r["chance"] for r in
              tracker.box_items(con, ids["Snow Crate"])}["Snow Hat"], 5)
        check("official rates become the box's chances", {r["name"]: r["chance"] for r in
              tracker.box_items(con, ids["Mystery Fashion Crate"])},
              {"Snow Boots": 60.0, "Old Cape": 40.0})
        linked = tracker.auto_link_boxes(con, lists, ids)
        rows = {r["id"]: r["box_id"] for r in db.list_items(con, show_removed=True)}
        check("owned items linked", (rows[1], rows[2]), (ids["Snow Crate"], ids["Snow Crate"]))
        check("'not from a box' is kept", rows[3], 0)
        check("removed items left alone", rows[4], None)
        check("count", linked, 2)
        check("linking twice changes nothing", tracker.auto_link_boxes(con, lists, ids), 0)
        con.close()

    print(f"\n{'ALL OK' if not problems else f'{problems} PROBLEM(S)'}")


if __name__ == "__main__":
    main()
