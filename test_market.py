"""
Offline tests for categories, profit, value at risk and the MesoWatch price log.
No network: MesoWatch answers are faked. Temp databases only.

  py test_market.py
"""

import json
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import inventory_db as db
import market
import portfolio

problems = 0


def check(label, got, want):
    global problems
    ok = got == want
    problems += not ok
    print(f"    {label}: {got!r} {'ok' if ok else 'WRONG (expected ' + repr(want) + ')'}")


def fake_api(table):
    """opener for market.search: answers from {query: [results]}; counts calls."""
    calls = []

    def opener(url, headers):
        calls.append((url, headers["User-Agent"]))
        query = url.split("q=", 1)[1].split("&", 1)[0]
        from urllib.parse import unquote
        return json.dumps({"results": table.get(unquote(query), [])}).encode()
    return opener, calls


def result(name, typical, trend=0, slug=None):
    slug = slug or name.lower().replace(" ", "-")
    return {"type": "item", "slug": slug, "name": name, "category": "Cash Shop",
            "market": {"typical": typical, "low": typical * 0.8, "high": typical * 1.3,
                       "trend7d": trend, "liquidity": "high",
                       "snapshotAt": "2026-12-30T04:00:00.000Z"},
            "url": f"https://meso.watch/item/{slug}"}


def main():
    print("Prices typed by hand:")
    check("2.5m", portfolio.parse_mesos("2.5m"), 2_500_000)
    check("95k", portfolio.parse_mesos("95k"), 95_000)
    check("1,200,000", portfolio.parse_mesos("1,200,000"), 1_200_000)
    check("empty", portfolio.parse_mesos(" "), None)
    try:
        portfolio.parse_mesos("abc")
        check("abc refused", False, True)
    except ValueError:
        check("abc refused", True, True)
    check("short 2,000,000", portfolio.short_mesos(2_000_000), "2.0m")
    check("short -95,000", portfolio.short_mesos(-95_000), "-95k")

    print("Category suggestions:")
    check("source crate", portfolio.suggest_category({"source": "Crate"}), "pure")
    check("source monster drop", portfolio.suggest_category({"source": "monster drop"}), "pure")
    check("source bought (FM)", portfolio.suggest_category({"source": "bought FM"}), "flip")
    check("price paid only", portfolio.suggest_category({"price_paid": 500000}), "flip")
    check("nothing known", portfolio.suggest_category({}), None)

    print("Profit:")
    prices = {"Dark Seraphim": {"typical": 2_000_000, "trend7d": -22},
              "Jacket": {"typical": 95_000, "trend7d": 0}}
    flip = {"name": "Dark Seraphim", "category": "flip", "price_paid": 1_500_000, "status": "owned"}
    pure = {"name": "Dark Seraphim", "category": "pure", "price_paid": None, "status": "owned"}
    sold = {"name": "Jacket", "category": "flip", "price_paid": 80_000, "status": "sold",
            "sold_price": 100_000}
    check("flip, unrealised: 2m less 3% fee less 1.5m paid", portfolio.profit(flip, prices),
          (440_000, "unrealised"))
    check("pure: whole value less the fee", portfolio.profit(pure, prices),
          (1_940_000, "unrealised"))
    check("sold: 100k less 3% less 80k", portfolio.profit(sold, prices), (17_000, "realised"))
    check("Profit column: only with a price paid", portfolio.paid_profit(pure, prices), (None, ""))
    check("Profit column with a price paid", portfolio.paid_profit(flip, prices),
          (440_000, "unrealised"))
    check("a price paid counts even on a pure item", portfolio.paid_profit(
        {**pure, "price_paid": 1_000_000}, prices), (940_000, "unrealised"))
    check("trade fee 5%", portfolio.net(1_000_000, "trade"), 950_000)
    check("sold by trade: 100k less 5% less 80k",
          portfolio.profit({**sold, "sold_via": "trade"}, prices), (15_000, "realised"))
    check("Profit at the List at price, shop fee",
          portfolio.paid_profit(flip, prices, sale=1_800_000), (246_000, "unrealised"))
    at = portfolio.at_price(flip, 1_800_000)
    check("at price: shop keep / profit", at["shop"], (1_746_000, 246_000))
    check("at price: trade keep / profit", at["trade"], (1_710_000, 210_000))
    check("at price: drop costs 0", portfolio.at_price(pure, 100_000)["trade"], (95_000, 95_000))
    check("at price: box without a price", portfolio.at_price(
        {**pure, "box_id": 2}, 100_000)["shop"], (97_000, None))
    check("at price: box cost", portfolio.at_price(
        {**pure, "box_id": 2, "box_cost": 50_000}, 100_000)["shop"], (97_000, 47_000))
    names = {"by_name": {"Santa Beard": [{"id": 1012000, "source": "cash"}],
                         "Brown Skullcap": [{"id": 1002000, "source": "items"}]}}
    check("From: price paid", portfolio.origin({"price_paid": 5}), ("Bought", "paid"))
    check("From: the box", portfolio.origin({"box_id": 3, "box_name": "Holiday Crate"}),
          ("Holiday Crate", "box"))
    check("From: NX not linked", portfolio.origin({"name": "Santa Beard"}, names),
          ("NX, box?", "nx"))
    check("From: non-NX is a drop", portfolio.origin({"name": "Brown Skullcap"}, names),
          ("Drop", "drop"))
    check("flip without price paid", portfolio.profit({**flip, "price_paid": None}, prices),
          (None, ""))
    check("no market price", portfolio.profit({**flip, "name": "Unknown"}, prices), (None, ""))
    santa = {"typical": 165_000, "cheapest": 280_000, "sales_30d": 3916, "listings": 25,
             "ask7": None, "ask_days": 1}
    check("value: no 7-day figure = 30-day typical",
          portfolio.value_basis(santa), (165_000, "30-day"))
    check("value: mesos.watch 7-day when logged",
          portfolio.value_basis({**santa, "ask7": 250_000}), (250_000, "mesos 7-day"))
    check("value: Cozy 7-day first",
          portfolio.value_basis({**santa, "ask7": 250_000, "cozy7": 240_000}),
          (240_000, "Cozy 7-day"))
    check("labels: Cozy, mesos.watch 7d, 30d by source",
          [portfolio.value_label(p) for p in ({**santa, "cozy7": 1}, {**santa, "ask7": 1},
                                              {**santa, "source": "mesos.watch"},
                                              {**santa, "source": "meso.watch"}, None)],
          ["Cozy 7d", "mesos.watch 7d", "mesos.watch 30d", "MesoWatch 30d", ""])

    print("List high:")
    import tracker
    asks = [{"price": p} for p in (280_000, 284_000, 290_000, 295_000, 310_000, 400_000)]
    high = tracker.list_high(asks, santa)
    check("just under the 5th cheapest, 4 ahead", (high["list_at"], high["ahead"], high["under"]),
          (308_000, 4, 4))
    check("wait at the 30-day pace", tracker.supply_text(high["hours"]), "44 min")
    check("no warning for a busy item", high["warning"], False)
    check("thin market: warning", tracker.list_high(asks, {**santa, "sales_30d": 5})["warning"],
          True)
    check("fewer than 5 listings: under the last", tracker.list_high(asks[:3], santa)["list_at"],
          288_000)
    check("one listing: no hint", tracker.list_high(asks[:1], santa), {})
    check("five at one price: no hint",
          tracker.list_high([{"price": 280_000}] * 6, santa), {})

    print("Value at risk:")
    today = datetime(2026, 12, 30)
    old = {"name": "Jacket", "category": None, "status": "owned", "price_paid": None,
           "first_seen": "2026-10-01 10:00:00"}
    check("2 copies, falling, no category, long held",
          portfolio.risk_flags({**old, "name": "Dark Seraphim"}, prices, 2, today),
          ["falling -22%", "no category", "held 90 days"])
    check("flip without price paid, no market price",
          portfolio.risk_flags({**old, "name": "Nope", "category": "flip"}, prices, 1, today),
          ["no market price", "price paid missing"])
    check("keep: never flagged",
          portfolio.risk_flags({**old, "category": "keep"}, prices, 3, today), [])
    check("healthy flip", portfolio.risk_flags(
        {**old, "category": "flip", "price_paid": 80_000, "first_seen": "2026-12-28 10:00:00"},
        prices, 1, today), [])

    print("Category totals:")
    totals = portfolio.category_totals([flip, pure, sold], prices)
    check("flip: count, cost, value, unrealised, realised",
          (totals["flip"]["count"], totals["flip"]["cost"], totals["flip"]["value"],
           totals["flip"]["unrealised"], totals["flip"]["realised"]),
          (1, 1_500_000, 2_000_000, 440_000, 17_000))
    check("pure: cost 0, all profit after the fee",
          (totals["pure"]["cost"], totals["pure"]["unrealised"]), (0.0, 1_940_000))
    flip_id, pure_id = {**flip, "id": 1}, {**pure, "id": 2}
    totals = portfolio.category_totals([flip_id, pure_id], prices, sale={1: 1_800_000})
    check("totals at the List at price (worth when none)",
          (totals["flip"]["value"], totals["flip"]["listed"], totals["pure"]["value"],
           totals["pure"]["listed"]), (1_800_000, 1, 2_000_000, 0))
    check("...profit at the List at price after the fee", totals["flip"]["unrealised"], 246_000)

    print("MesoWatch lookups (faked, offline):")
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "t.db")
        api = {"Dark Seraphim": [result("Dark Seraphim", 2_000_000, -22)],
               "Red Hwarang Shirt": [result("Red Hwarang Shirt", 300_000)],
               "Snow": [result("Snow Bear Beanie", 50_000)]}
        opener, calls = fake_api(api)
        names = ["Dark Seraphim", "Red Hwarang Shirt (M)", "Snow", "Not An Item"]
        found = market.fetch(names, opener, pause=0)
        check("(M) name matched without the suffix",
              found["Red Hwarang Shirt (M)"]["slug"], "red-hwarang-shirt")
        check("no exact match = not found (Snow != Snow Bear Beanie)", found["Snow"], None)
        check("User-Agent sent", calls[0][1], market.USER_AGENT)
        t0 = datetime(2026, 12, 30, 9, 0)
        check("saved: found, not found, errors", market.save(con, found, t0), (2, 2, 0))
        check("due right after: none (4-hour cache)", market.due(con, names, t0), [])
        check("due 3 h later: none", market.due(con, names, t0 + timedelta(hours=3)), [])
        check("due 4 h later: all again",
              len(market.due(con, names, t0 + timedelta(hours=4, minutes=1))), 4)
        api["Dark Seraphim"] = [result("Dark Seraphim", 2_200_000, -10)]
        market.save(con, market.fetch(["Dark Seraphim"], opener, pause=0),
                    t0 + timedelta(hours=5))
        rows = con.execute("SELECT COUNT(*) FROM prices WHERE name = 'Dark Seraphim'").fetchone()[0]
        check("same day twice: one snapshot (updated)", rows, 1)
        p = market.latest(con, t0 + timedelta(hours=5))["Dark Seraphim"]
        check("latest is the newer one", (p["typical"], p["trend7d"]), (2_200_000, -10))
        check("link kept", p["url"], "https://meso.watch/item/dark-seraphim")
        check("not found remembered", market.not_found(con), {"Snow", "Not An Item"})

        def broken(url, headers):
            raise OSError("offline")
        failed = market.fetch(["Jacket"], broken, pause=0)
        check("offline: error, not stored", market.save(con, failed, t0), (0, 0, 1))
        check("offline item is retried next time", market.due(con, ["Jacket"], t0), ["Jacket"])

        print("Own price log and signals:")
        check("1 day logged: no zone yet", market.signal(p)[0], "")
        for d, typical in enumerate([1.0, 1.2, 1.4, 1.3, 1.1, 1.0, 1.6, 2.4]):   # day 0: 2.2m
            day = t0 + timedelta(days=d + 1)
            market.save(con, {"Dark Seraphim": market.from_mesowatch(
                result("Dark Seraphim", typical * 1e6, 3))}, day)
        p = market.latest(con, t0 + timedelta(days=8))["Dark Seraphim"]
        check("days in the log", len(p["history"]), 9)
        check("at the top of its range: sell zone", market.signal(p)[0], "Sell zone")
        market.save(con, {"Dark Seraphim": market.from_mesowatch(
            result("Dark Seraphim", 1.05e6, -20))}, t0 + timedelta(days=9))
        p = market.latest(con, t0 + timedelta(days=9))["Dark Seraphim"]
        check("near the bottom: buy zone", market.signal(p)[0], "Buy zone")
        check("trend words", market.trend_text({"trend7d": -22}), "-22% (7d) falling")
        check("delete all removes every row", market.delete_all(con) > 0
              and not market.latest(con), True)
        con.close()

    print("mesos.watch (faked, offline):")
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "t.db")
        calls = []

        def mesos(url, headers):
            calls.append((url, headers["Authorization"]))
            ids = [int(x) for x in url.split("ids=", 1)[1].split(",")]
            rows = [{"item_id": i, "name": f"item {i}", "typical": 100_000 + i % 1000,
                     "sales_30d": 3827, "listings": 44, "stores": 33,
                     "cheapest_unit": 144_000 + i % 1000, "newest_seen_at": 1798618024}
                    for i in ids if i != 1000099]                  # 1000099: no data
            return json.dumps({"items": rows}).encode(), {"X-RateLimit-Daily-Remaining": "997"}
        wanted = {f"Item {k}": 1000000 + k for k in range(120)}
        wanted["Item 5 copy"] = 1000005                            # two names, one id
        found, left = market.fetch_mesos(wanted, "mw_x", mesos, pause=0)
        check("batched: calls for 120 ids", len(calls), 3)
        check("token sent as Bearer", calls[0][1], "Bearer mw_x")
        check("calls left read from headers", left, 997)
        check("same id, both names priced", (found["Item 5"]["typical"],
                                             found["Item 5 copy"]["typical"]), (100_005, 100_005))
        check("id without data = None", found["Item 99"], None)
        t0 = datetime(2026, 12, 30, 9, 0)
        check("saved", market.save(con, found, t0, source=market.MESOS), (120, 1, 0))
        check("mesos due after 10 min: none",
              market.due(con, ["Item 1"], t0 + timedelta(minutes=10), market.MESOS), [])
        check("mesos due after 16 min: again",
              market.due(con, ["Item 1"], t0 + timedelta(minutes=16), market.MESOS), ["Item 1"])
        market.save(con, {"Item 1": market.from_mesowatch(result("Item 1", 90_000, -22))}, t0)
        p = market.latest(con, t0)["Item 1"]
        check("mesos.watch preferred, trend + link from MesoWatch",
              (p["source"], p["typical"], p["trend7d"], p["url"] is not None),
              ("mesos.watch", 100_001, -22, True))
        check("premium: cheapest vs typical", round(p["premium"]), 44)
        check("trend text uses the premium", market.trend_text(p), "+44% vs 30d rising")
        check("1 logged day: no 7-day value yet", (p["ask_days"], p["ask7"]), (1, None))
        for d, ask in enumerate([150_000, 160_000, 170_000, 400_000, 180_000, 190_000, 200_000]):
            market.save(con, {"Item 3": {**found["Item 3"], "cheapest": ask}},
                        t0 + timedelta(days=d + 1), source=market.MESOS)
        p = market.latest(con, t0 + timedelta(days=7))["Item 3"]
        check("8 logged days: 7-day median of the daily lowest ask (spike ignored)",
              (p["ask_days"], p["ask7"]), (7, 180_000))
        check("... and Value uses it", portfolio.value_basis(p), (180_000, "mesos 7-day"))
        check("lowest ask yesterday", p["ask_yesterday"], 190_000)
        check("no ask logged yesterday",
              market.latest(con, t0 + timedelta(days=30))["Item 3"]["ask_yesterday"], None)
        p["cozy7"], p["cozy_usual"] = 170_000, 175_000
        check("cross-check rows written", tracker.record_checks(
            con, ["Item 3", "Item 3", "Nothing"], {"Item 3": p}, t0 + timedelta(days=7)), 1)
        row = dict(con.execute("SELECT * FROM value_checks").fetchone())
        check("cross-check keeps both 7-day figures",
              (row["cozy7"], row["mesos7"], row["mesos_days"], row["mesos_typical"]),
              (170_000, 180_000, 7, 100_003))
        tracker.record_checks(con, ["Item 3"], {"Item 3": p}, t0 + timedelta(days=7, hours=2))
        check("one row per item and day", con.execute(
            "SELECT COUNT(*) FROM value_checks").fetchone()[0], 1)
        p = market.latest(con, t0 + timedelta(days=30))["Item 3"]
        check("days older than 2 weeks don't count", p["ask7"], None)

        def broken(url, headers):
            raise RuntimeError("HTTP 401: invalid token")
        found, left = market.fetch_mesos({"Item 1": 1000001}, "bad", broken, pause=0)
        check("bad token: error kept, not stored", market.save(con, found, t0, market.MESOS),
              (0, 0, 1))

        def listing_api(url, headers):
            return json.dumps({"listings": [
                {"unit_price": 249_999, "channel": 9, "room": 7, "owner": "A", "title": "x",
                 "listed_at": 1798561688},
                {"unit_price": 240_000, "channel": 8, "room": 4, "owner": "B", "title": "y",
                 "listed_at": 1798615493}]}).encode()
        rows = market.listings(1057179, "mw_x", listing_api)
        check("listings cheapest first", [r["price"] for r in rows], [240_000, 249_999])
        check("delete one source only", (market.delete_all(con, market.MESOWATCH) > 0,
                                         market.latest(con, t0)["Item 2"]["source"]),
              (True, "mesos.watch"))
        con.close()

    print("Type, season flag and action:")
    check("Santa Girl Overall: winter flag (guess)",
          portfolio.season_of({"name": "Santa Girl Overall"}), ("Winter holidays", "guess"))
    check("tag wins", portfolio.season_of({"name": "Santa Beard", "tags": "valentine"}),
          ("Valentine", "tag"))
    check("'no season' tag", portfolio.season_of({"name": "Santa Beard", "tags": "no season"}),
          ("", ""))
    check("hat id", portfolio.slot_type(1007145), "Hat")
    check("overall id", portfolio.slot_type(1057179), "Overall")
    check("shoes id", portfolio.slot_type(1077059), "Shoes")
    check("no id", portfolio.slot_type(None), "")
    dec30 = datetime(2026, 12, 30)
    owned = {"name": "Black Cat Beanie", "status": "owned", "category": "pure"}
    # Rules v2 (PRICING-PLAN.md): Sell now = moves, lowest ask >= +10% vs worth, 7d up.
    hot = {"typical": 163_000, "cozy7": 200_000, "cheapest": 230_000, "cozy_change7": 0.20,
           "premium": 44, "sales_30d": 3827}
    check("vs worth: 230k ask on 200k worth", round(portfolio.vs_worth(hot)), 15)
    check("trend comes from Cozy's 7-day change", portfolio.momentum(hot), 20.0)
    check("no Cozy change: MesoWatch 7-day", portfolio.momentum({"trend7d": -4}), -4)
    check("premium alone is no trend any more", portfolio.momentum({"premium": 44}), None)
    check("asks +15% over worth, rising, sells easily: Sell now",
          portfolio.action(owned, hot, 1, dec30)[0], "Sell now")
    check("asks over worth but trend down: Hold",
          portfolio.action(owned, {**hot, "cozy_change7": -0.05}, 1, dec30)[0], "Hold")
    check("rising but ask only +5% over worth: Hold",
          portfolio.action(owned, {**hot, "cheapest": 210_000}, 1, dec30)[0], "Hold")
    check("Cozy weekly sales count as moving",
          portfolio.liquid({"cozy_sales_week": 12}), True)
    check("few sales on both: not moving",
          portfolio.liquid({"sales_30d": 4, "cozy_sales_week": 2}), False)
    calm = {"typical": 100_000, "cheapest": 101_000, "cozy_change7": 0.03, "sales_30d": 900}
    check("steady, 2 copies: Hold (no Sell spare)", portfolio.action(owned, calm, 2, dec30)[0],
          "Hold")
    check("steady, 1 copy: Hold", portfolio.action(owned, calm, 1, dec30)[0], "Hold")
    check("falling -12% in 7 days: Watch",
          portfolio.action(owned, {**calm, "cozy_change7": -0.12}, 1, dec30)[0], "Watch")
    check("-8% is not falling yet: Hold",
          portfolio.action(owned, {**calm, "cozy_change7": -0.08}, 1, dec30)[0], "Hold")
    check("holiday name is no reason to sell (no seasons)", portfolio.action(
        {**owned, "name": "Snowman Padded Jacket"}, calm, 1, dec30)[0], "Hold")
    check("thin market: Hold with a note", portfolio.action(
        owned, {**hot, "sales_30d": 4}, 1, dec30), ("Hold",
        "+20% in 7 days; lowest ask +15% vs worth; 4 sales in 30 days; "
        "few sales: may take time to sell"))
    check("keep", portfolio.action({**owned, "category": "keep"}, hot, 3, dec30)[0], "Keep")

    print("Watchlist, boxes, value over time, selling:")
    import tracker
    with tempfile.TemporaryDirectory() as folder:
        con = db.connect(Path(folder) / "t.db")
        tracker.watch_add(con, "Dark Seraphim", 1702000, 1_500_000)
        tracker.watch_add(con, "Blue Bandana", 1002000)
        tracker.watch_add(con, "Dark Seraphim", 1702000)          # again: target kept
        rows = {r["name"]: r for r in tracker.watch_list(con)}
        check("watchlist: 2 rows, target kept", (len(rows), rows["Dark Seraphim"]["target"]),
              (2, 1_500_000))
        prices = {"Dark Seraphim": {"typical": 2_000_000, "cheapest": 1_450_000},
                  "Blue Bandana": {"typical": 100_000, "cheapest": 95_000}}
        check("deal: under target", tracker.deal(rows["Dark Seraphim"],
                                                 prices["Dark Seraphim"])[0], True)
        check("no deal: 5% under typical", tracker.deal(rows["Blue Bandana"],
                                                        prices["Blue Bandana"])[0], False)
        check("deal: 20% under typical", tracker.deal(
            rows["Blue Bandana"], {"typical": 100_000, "cheapest": 80_000})[0], True)
        check("deals list", [r["name"] for r, _ in tracker.deals(con, prices)], ["Dark Seraphim"])
        tracker.watch_remove(con, ["Blue Bandana"])
        check("removed", len(tracker.watch_list(con)), 1)

        box = tracker.box_save(con, "Winter Box", 2_000_000)
        tracker.box_add_item(con, box, "A", 1, 10)
        tracker.box_add_item(con, box, "B", 2, None)
        tracker.box_add_item(con, box, "C", 3, None)
        rows = tracker.box_items(con, box)
        probs, note = tracker.chances(rows)
        check("chances: 10% given, rest shared", [round(p, 3) for p in probs], [0.1, 0.45, 0.45])
        boxed = tracker.box_value(rows, {"A": {"typical": 10_000_000}, "B": {"typical": 1_000_000},
                                         "C": {"typical": 200_000}}, 2_000_000)
        check("expected value", round(boxed["ev"]), 1_540_000)
        check("chance one box beats its cost", round(boxed["profit_chance"], 2), 0.1)
        boxed = tracker.box_value(rows, {"A": {"typical": 10_000_000}})
        check("missing prices noted", (boxed["missing"], "left out" in boxed["note"]),
              (["B", "C"], True))
        check("chances over 100% scaled", [round(p, 2) for p in tracker.chances(
            [{"chance": 80}, {"chance": 80}])[0]], [0.5, 0.5])

        items = [{"name": "A", "status": "owned", "category": "pure"},
                 {"name": "B", "status": "owned", "category": "flip", "price_paid": 500_000},
                 {"name": "C", "status": "sold", "category": "flip"}]
        day1, day2 = datetime(2026, 12, 30, 10), datetime(2026, 12, 31, 10)
        tracker.record_value(con, items, {"A": {"typical": 1_000_000}, "B": {"typical": 600_000}},
                             day1)
        tracker.record_value(con, items, {"A": {"typical": 900_000}}, day1 + timedelta(hours=3))
        tracker.record_value(con, items, {"A": {"typical": 1_100_000}, "B": {"typical": 700_000}},
                             day2)
        series = tracker.value_series(con)
        check("value history: one row per day, latest kept",
              [(r["day"], r["value"], r["priced"]) for r in series],
              [("2026-12-30", 900_000, 1), ("2026-12-31", 1_800_000, 2)])
        check("cost: flip price paid only", series[-1]["cost"], 500_000)
        items_ids = [{**i, "id": n} for n, i in enumerate(items, 1)]
        row = tracker.record_value(con, items_ids, {"A": {"typical": 1_100_000},
                                                    "B": {"typical": 700_000}}, day2,
                                   sale={1: 1_000_000})
        check("value at List at, worth kept", (row["value"], row["worth"]),
              (1_700_000, 1_800_000))
        market.save(con, {"A": {"typical": 1, "cheapest": 2}}, day1, source=market.MESOS)
        market.save(con, {"A": market.from_mesowatch({"slug": "a", "market":
                    {"typical": 5}})}, day1)
        market.save(con, {"A": market.from_mesowatch({"slug": "a", "market": {"typical": 7}})},
                    day2)
        check("item series: mesos.watch preferred per day",
              tracker.item_series(con, "A"), [("2026-12-30", 1, 2), ("2026-12-31", 7, None)])
        con.close()
    check("undercut 234,999", tracker.undercut(234_999), 233_000)
    check("undercut 2,000,000", tracker.undercut(2_000_000), 1_990_000)
    check("undercut 950", tracker.undercut(950), 900)
    check("supply: 44 listings, 3,827 sales/30d (hours)",
          round(tracker.supply_hours({"listings": 44, "sales_30d": 3827}), 1), 8.3)
    advice = tracker.sell_advice({"typical": 163_000, "cheapest": 234_999, "listings": 44,
                                  "sales_30d": 3827})
    check("sell advice: list at", advice["list_at"], 233_000)
    check("sell advice: quick case", advice["case"], "quick: under lowest")
    check("sell advice: under-worth warning", "under worth" in tracker.sell_advice(
        {"typical": 200_000, "cheapest": 150_000, "sales_30d": 900})["text"], True)
    slow = tracker.sell_advice({"typical": 200_000, "cheapest": 150_000, "sales_30d": 4})
    check("sell advice: slow item lists near worth", (slow["list_at"], slow["case"]),
          (200_000, "slow: near worth"))

    print("Selling playbook (live listings):")
    now = datetime(2026, 12, 31, 12, 0)
    t = now.timestamp()

    def rows(*pairs):           # (price, minutes ago)
        return [{"price": p, "listed_at": t - m * 60, "owner": f"s{i}"}
                for i, (p, m) in enumerate(pairs)]
    moving = {"typical": 200_000, "cozy7": 200_000, "sales_30d": 900, "cozy_change7": -0.02}
    ladder = rows((205_000, 3), (210_000, 5), (212_000, 2), (215_000, 9), (220_000, 1))
    quick = tracker.playbook(ladder, moving, now)
    check("quick sale: under the lowest fresh ask", (quick["list_at"], quick["case"]),
          (203_000, "quick: under lowest"))
    check("says how fresh", "seen 3 min ago" in quick["text"], True)
    stale = tracker.playbook(rows((190_000, 40), *[(p, 2) for p in
                                                   (205_000, 210_000, 212_000, 215_000)]),
                             moving, now)
    check("40-min-old lowest is skipped (probably sold)", stale["list_at"], 203_000)
    check("...and said so", "older than 15 min" in stale["text"], True)
    bait = tracker.playbook(rows((150_000, 1), (205_000, 3), (210_000, 2), (212_000, 4),
                                 (215_000, 5)), moving, now)
    check("outlier 150k (27% under the next four) skipped", bait["list_at"], 203_000)
    check("...gap recorded for the model", round(bait["summary"]["outlier_gap"]), 29)
    small = tracker.playbook(rows((198_000, 1), (205_000, 3), (210_000, 2), (212_000, 4)),
                             moving, now)
    check("a small undercut (5%) is not an outlier", small["list_at"], 197_000)
    scam = tracker.playbook(ladder, moving, now, scammer=lambda o: o == "s0")
    check("scammer-listed seller left out", scam["list_at"], 208_000)
    rising = tracker.playbook(ladder, {**moving, "cozy_change7": 0.15}, now)
    check("rising: overnight in the top 3", (rising["list_at"], rising["case"], rising["top5"]),
          (210_000, "overnight: top 3", 218_000))
    check("...row 3 is the one to go under", rising["under"], 2)
    slowp = tracker.playbook(ladder, {**moving, "sales_30d": 3}, now)
    check("slow item: near worth (or under the lowest if higher)",
          (slowp["list_at"], slowp["case"]), (203_000, "slow: near worth"))
    nofresh = tracker.playbook(rows((205_000, 60)), moving, now)
    check("nothing fresh: worth", (nofresh["list_at"], nofresh["case"]),
          (200_000, "no fresh listings"))
    untimed = tracker.playbook([{"price": 205_000}, {"price": 210_000}], moving, now)
    check("no times known: freshness not checked", (untimed["list_at"],
          "times unknown" in untimed["text"]), (203_000, True))
    check("ISO last-seen time read", tracker.age_minutes(
        {"seen_at": "2026-12-31T11:50:00"}, now), 10.0)
    check("summary for the ladders table", (quick["summary"]["lowest"],
          quick["summary"]["third"], quick["summary"]["fresh"]), (205_000, 212_000, 5))

    print("Box cost basis (Dec 31: the case is the base cost):")
    boxes = [{"id": 1, "name": "Holiday Case", "market_name": "Holiday Case Item", "cost": 1_000_000,
              "opened": 4},
             {"id": 2, "name": "Old Box", "market_name": None, "cost": 300_000, "opened": 2},
             {"id": 3, "name": "No count", "market_name": None, "cost": 500_000, "opened": None}]
    box_prices = {"Holiday Case Item": {"typical": 2_000_000, "cozy7": 2_500_000},
                  "A": {"typical": 6_000_000, "cozy7": 6_000_000},
                  "B": {"typical": 2_000_000, "cozy7": 2_000_000}}
    check("a typed cost wins over the market", tracker.box_price(boxes[0], box_prices),
          (1_000_000, "typed in"))
    check("no typed cost: the market (Cozy 7d)", tracker.box_price(
        {**boxes[0], "cost": None}, box_prices), (2_500_000, "market, Cozy 7d"))
    aurora = {"id": 9, "name": "Aurora Mystery Fashion Crate", "cost": None, "stamps": 20,
              "market_name": "Aurora Mystery Fashion Crate"}
    check("Aurora: 20 stamps x your stamp value", tracker.box_price(aurora, box_prices, 15_000),
          (300_000, "20 stamps x 15,000"))
    check("no stamp value yet: no price", tracker.box_price(aurora, box_prices), (None, ""))
    boxes[0] = {**boxes[0], "cost": None}
    check("unlisted box: the typed cost", tracker.box_price(boxes[1], box_prices),
          (300_000, "typed in"))
    linked = [{"id": 10, "name": "A", "status": "owned", "box_id": 1, "category": "pure"},
              {"id": 11, "name": "B", "status": "sold", "box_id": 1, "category": "pure"},
              {"id": 12, "name": "C", "status": "owned", "box_id": 2},
              {"id": 13, "name": "D", "status": "owned", "box_id": 2},
              {"id": 14, "name": "E", "status": "owned", "box_id": 3},
              {"id": 15, "name": "A", "status": "removed", "box_id": 1}]
    costs, summary = tracker.box_costs(boxes, linked, box_prices)
    check("4 cases x 2.5m = 10m spent", summary[1]["spent"], 10_000_000)
    check("one case each, the 2 extra split by worth (75/25)", (costs[10], costs[11]),
          (6_250_000, 3_750_000))
    check("opened = items: one box price each", (costs[12], costs[13]), (300_000, 300_000))
    check("no opened count: one box per linked item", costs[14], 500_000)
    check("removed items take no share", 15 in costs, False)
    pure_from_box = {**linked[0], "box_cost": costs[10]}
    check("pure item from a box: cost is its box share", portfolio.cost(pure_from_box), 6_250_000)
    check("...profit against it (6m less 3% less 6.25m)",
          portfolio.profit(pure_from_box, box_prices), (-430_000, "unrealised"))
    check("pure item not from a box: still 0", portfolio.cost({"category": "pure"}), 0.0)
    check("a price paid beats the box share", portfolio.cost(
        {"category": "flip", "price_paid": 5_000_000, "box_cost": 1}), 5_000_000)

    print("Buy zone (watchlist, rules v2):")
    check("15% under worth, not falling: Buy zone", tracker.deal(
        {"target": None}, {"cheapest": 170_000, "typical": 150_000, "cozy7": 200_000})[0], True)
    check("under worth but falling: not yet", tracker.deal(
        {"target": None}, {"cheapest": 170_000, "typical": 150_000, "cozy7": 200_000,
                           "cozy_change7": -0.2}), (False, "under worth but falling -20% in 7 days"))
    check("10% under worth: no", tracker.deal(
        {"target": None}, {"cheapest": 180_000, "typical": 150_000, "cozy7": 200_000})[0], False)

    print("Database:")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "old.db"
        raw = sqlite3.connect(str(path))          # a database from before categories
        raw.executescript("""CREATE TABLE items (id INTEGER PRIMARY KEY, tab TEXT NOT NULL,
            name TEXT NOT NULL, icon TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'owned',
            first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, price_paid REAL, acquired TEXT,
            source TEXT, notes TEXT);
            INSERT INTO items (tab, name, icon, first_seen, last_seen, price_paid, source)
            VALUES ('Deco', 'Dark Seraphim', 'k1', '2026-12-29', '2026-12-29', 1500000, 'FM'),
                   ('Deco', 'Dark Seraphim', 'k1', '2026-12-29', '2026-12-29', NULL, NULL);""")
        raw.commit()
        raw.close()
        con = db.connect(path)
        columns = {r["name"] for r in con.execute("PRAGMA table_info(items)")}
        check("old database gains the new columns",
              {"category", "tags", "sold_price", "sold_at", "game_id"} <= columns, True)
        check("its items are kept", len(db.list_items(con)), 2)
        check("set category on both", db.set_category(con, [1, 2], "flip"), 2)
        check("setting it again changes nothing", db.set_category(con, [1, 2], "flip"), 0)
        groups = db.owned_groups(con, "Deco")
        check("copies with a category count as detailed", len(groups[("Dark Seraphim", "k1")]), 2)
        db.update_item(con, 2, "price_paid", "1.2m")
        check("price typed as 1.2m", db.list_items(con)[1]["price_paid"], 1_200_000)
        db.mark_sold(con, 1, 2_100_000, "sold on FM", rung="top 3")
        item = {i["id"]: i for i in db.list_items(con, show_removed=True)}[1]
        check("sold with price", (item["status"], item["sold_price"]), ("sold", 2_100_000))
        check("...and the rung it was listed on", item["listed_rung"], "top 3")
        check("...sold in the shop by default", item["sold_via"], "shop")
        db.mark_sold(con, 1, 2_100_000, "traded", via="trade")
        item = {i["id"]: i for i in db.list_items(con, show_removed=True)}[1]
        check("...or by trade", item["sold_via"], "trade")
        db.set_box(con, [2], 7)
        check("item linked to a box", db.list_items(con)[0]["box_id"], 7)
        box_cols = {r["name"] for r in con.execute("PRAGMA table_info(boxes)")}
        check("boxes gain market name and opened", {"market_name", "opened"} <= box_cols, True)
        tracker.save_ladder(con, "Dark Seraphim", quick["summary"], now)
        row = dict(con.execute("SELECT * FROM ladders").fetchone())
        check("ladder summary saved, no sellers", (row["lowest"], row["fresh"],
                                                   "owner" in row), (205_000, 5, False))
        tracker.record_checks(con, ["Dark Seraphim"], {"Dark Seraphim": {
            "typical": 1, "cozy7": 2, "cozy_change7": 0.1, "listings": 9, "sales_30d": 40}},
            now, actions={"Dark Seraphim": "Hold"})
        row = dict(con.execute("SELECT * FROM value_checks").fetchone())
        check("checks keep change, listings, sales and the Action",
              (row["cozy_change7"], row["mesos_listings"], row["mesos_sales30"], row["action"]),
              (0.1, 9, 40, "Hold"))
        events = [r["event"] for r in db.list_history(con)]
        check("history has category edits and the sale", ("sold" in events,
                                                          events.count("edited") >= 2), (True, True))
        con.close()

    print(f"\n{'ALL OK' if not problems else f'{problems} PROBLEM(S)'}")


if __name__ == "__main__":
    main()
