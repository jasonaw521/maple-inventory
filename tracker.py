"""
Buy watchlist, box value calculator, inventory value over time, and the
sell-price helper. Plain functions over the database and prices (market.latest).
No Qt, no network. Functions only.

- Watchlist: items you'd buy or flip (owned or not). Their prices come in the same
  batched mesos.watch call as the inventory. A "deal" is a cheapest ask at or below
  your target price, or DEAL_SHARE below the 30-day typical.
- Boxes: what a box can give (with chances if known); expected value from prices.
- Value history: one row per day with the inventory's total market value and cost,
  written after each price update (the day's row is replaced, not added to).
"""

import json
import statistics
from datetime import datetime

DEAL_SHARE = 0.15            # cheapest ask this far below worth counts as a deal (Buy zone)
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def now_text(now=None):
    return (now or datetime.now()).strftime(TIME_FORMAT)


def game_id_for_name(names, name):
    """(game id or None, the name as listed). Cash Shop records first."""
    if names is None:
        return None, name
    import item_names
    status, game_id = item_names.check_name(names, name, "Deco")
    if game_id is None:
        status, game_id = item_names.check_name(names, name, "Equip")
    return game_id, name


# ---------- Watchlist ----------
def watch_add(con, name, game_id, target=None, note=None):
    with con:
        con.execute("INSERT INTO watchlist (name, game_id, target, note, added_at) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
                    "game_id = excluded.game_id, target = COALESCE(excluded.target, target), "
                    "note = COALESCE(excluded.note, note)",
                    (name.strip(), game_id, target, note, now_text()))


def watch_remove(con, names):
    with con:
        for name in names:
            con.execute("DELETE FROM watchlist WHERE name = ?", (name,))


def watch_set_target(con, name, target):
    with con:
        con.execute("UPDATE watchlist SET target = ? WHERE name = ?", (target, name))


def watch_list(con):
    return [dict(r) for r in con.execute("SELECT * FROM watchlist ORDER BY name")]


def deal(row, price):
    """(True / False, reason) for one watchlist row: your target, or Buy zone (rules
    v2): the lowest ask DEAL_SHARE or more under worth (Value) and not falling."""
    import portfolio
    if not price or not price.get("cheapest"):
        return False, ""
    cheapest, target = price["cheapest"], row.get("target")
    if target and cheapest <= target:
        return True, f"cheapest {cheapest:,.0f} at or under your target {target:,.0f}"
    worth, _ = portfolio.value_basis(price)
    move = portfolio.momentum(price)
    if worth and cheapest <= worth * (1 - DEAL_SHARE):
        if move is not None and move <= portfolio.FALLING_TREND:
            return False, f"under worth but falling {move:+.0f}% in 7 days"
        return True, f"Buy zone: cheapest {cheapest:,.0f} is {(1 - cheapest / worth) * 100:.0f}% " \
                     f"under worth {worth:,.0f} ({portfolio.value_label(price)})"
    return False, ""


def deals(con, prices):
    """[(row, reason)] for watchlist items that are deals right now."""
    found = []
    for row in watch_list(con):
        is_deal, reason = deal(row, prices.get(row["name"]))
        if is_deal:
            found.append((row, reason))
    return found


# ---------- Boxes ----------
def box_save(con, name, cost=None, note=None):
    with con:
        con.execute("INSERT INTO boxes (name, cost, note, created_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET cost = excluded.cost, note = excluded.note",
                    (name.strip(), cost, note, now_text()))
    return con.execute("SELECT id FROM boxes WHERE name = ?", (name.strip(),)).fetchone()[0]


def box_delete(con, box_id):
    with con:
        con.execute("DELETE FROM box_items WHERE box_id = ?", (box_id,))
        con.execute("DELETE FROM boxes WHERE id = ?", (box_id,))


def box_list(con):
    return [dict(r) for r in con.execute("SELECT * FROM boxes ORDER BY name")]


def box_add_item(con, box_id, name, game_id, chance=None):
    with con:
        con.execute("INSERT OR REPLACE INTO box_items (box_id, name, game_id, chance) "
                    "VALUES (?, ?, ?, ?)", (box_id, name.strip(), game_id, chance))


def box_remove_item(con, box_id, name):
    with con:
        con.execute("DELETE FROM box_items WHERE box_id = ? AND name = ?", (box_id, name))


def box_items(con, box_id):
    return [dict(r) for r in con.execute(
        "SELECT * FROM box_items WHERE box_id = ? ORDER BY name", (box_id,))]


def chances(rows):
    """Chance (0-1) for each row: the given % where typed, the rest shared equally
    among rows without one. Returns ([chance], note or "")."""
    given = sum(r["chance"] for r in rows if r.get("chance") is not None)
    blank = [r for r in rows if r.get("chance") is None]
    note = ""
    if given > 100.0001:
        note = f"chances add up to {given:g}%: scaled down to 100%"
    rest = max(100 - given, 0)
    share = rest / len(blank) if blank else 0
    out = [(r["chance"] if r.get("chance") is not None else share) for r in rows]
    total = sum(out)
    if total and abs(total - 100) > 0.001 and (given > 100 or not blank):
        out = [c * 100 / total for c in out]
        if not note and given < 100:
            note = f"chances add up to {given:g}%: scaled up to 100%"
    return [c / 100 for c in out], note


def box_value(rows, prices, cost=None):
    """Expected value of one box from typical prices. Returns {"ev", "low", "high",
    "priced", "missing": [names], "rows": [(row, chance, typical)], "note",
    "profit_chance" (share of outcomes worth more than cost, if cost given)}."""
    probs, note = chances(rows)
    ev, priced, missing, table = 0.0, 0.0, [], []
    worth = []
    for row, p in zip(rows, probs):
        typical = (prices.get(row["name"]) or {}).get("typical")
        table.append((row, p, typical))
        if typical is None:
            missing.append(row["name"])
            continue
        ev += p * typical
        priced += p
        worth.append((typical, p))
    result = {"ev": ev / priced if worth else None,      # average over the priced outcomes
              "priced": priced, "missing": missing, "rows": table,
              "note": note,
              "low": min(w for w, _ in worth) if worth else None,
              "high": max(w for w, _ in worth) if worth else None, "profit_chance": None}
    if missing and worth:
        result["note"] = (result["note"] + "; " if result["note"] else "") + \
            f"{len(missing)} item(s) without a price are left out ({priced * 100:.0f}% priced)"
    if cost and worth:
        result["profit_chance"] = sum(p for w, p in worth if w > cost) / priced if priced else None
    return result


AURORA_STAMPS = 20      # the Aurora crate costs 20 Aurora Stamps (Jason, Dec 31)


def box_price(box, prices, stamp_value=None):
    """(mesos for one box, where from), the first that applies (what you type wins):
    - a cost typed in (mesos);
    - its cost in stamps x your stamp value (the going trash-NX rate per stamp);
    - the box's own market price (its market_name priced like any item: Cozy 7-day
      first);
    else (None, "")."""
    import portfolio
    if box.get("cost"):
        return box["cost"], "typed in"
    if box.get("stamps") and stamp_value:
        return box["stamps"] * stamp_value, \
            f"{box['stamps']:g} stamps x {stamp_value:,.0f}"
    market_name = box.get("market_name")
    if market_name:
        worth, _ = portfolio.value_basis(prices.get(market_name))
        if worth:
            return worth, f"market, {portfolio.value_label(prices.get(market_name))}"
    return None, ""


def box_set_stamps(con, box_id, stamps):
    with con:
        con.execute("UPDATE boxes SET stamps = ? WHERE id = ?", (stamps, box_id))


def box_set(con, box_id, market_name=None, opened=None):
    with con:
        con.execute("UPDATE boxes SET market_name = ?, opened = ? WHERE id = ?",
                    (market_name or None, opened, box_id))


def box_costs(boxes, items, prices, stamp_value=None):
    """Cost basis of items that came out of boxes (Jason, Dec 31: the case's market
    price is the base cost of an NX item). A crate gives one item, so each linked
    item costs one box price; if more boxes were opened than items are linked
    (some turned into stamps or thrown away), the extra boxes' cost is split over
    the linked items by their worth (equally when none is priced). Linked = owned
    or sold items with the box's id. Returns ({item_id: mesos}, {box_id: summary})
    with summary {"price", "from", "opened", "spent", "items", "extra"}."""
    import portfolio
    by_box = {}
    for item in items:
        if item.get("box_id") and item.get("status") in ("owned", "sold"):
            by_box.setdefault(item["box_id"], []).append(item)
    costs, summary = {}, {}
    for box in boxes:
        linked = by_box.get(box["id"], [])
        price, where = box_price(box, prices, stamp_value)
        opened = max(box.get("opened") or 0, len(linked))
        extra = opened - len(linked)
        spent = price * opened if price and opened else None
        summary[box["id"]] = {"price": price, "from": where, "opened": opened, "spent": spent,
                              "items": len(linked), "extra": extra}
        if not spent or not linked:
            continue
        worths = [portfolio.value_basis(prices.get(i["name"]))[0] or 0 for i in linked]
        total = sum(worths)
        for item, worth in zip(linked, worths):
            share = worth / total if total else 1 / len(linked)
            costs[item["id"]] = price + extra * price * share
    return costs, summary


CRATE_NOTE = "From Nexon's news"      # note on boxes made from a crate list


def box_sync(con, crates, names=None):
    """Make a box for each crate found in Nexon's news ({name: {"items", "date",
    "url"}}): new boxes get the crate's own name as their market name; the item
    list gains any missing items (chances you typed are kept). Returns
    {crate name: box id}."""
    ids = {}
    with con:
        for name, crate in crates.items():
            row = con.execute("SELECT id, market_name FROM boxes WHERE name = ?", (name,)).fetchone()
            if row is None:
                con.execute("INSERT INTO boxes (name, note, created_at, market_name, stamps) "
                            "VALUES (?, ?, ?, ?, ?)",
                            (name, f"{CRATE_NOTE} ({crate.get('date')}): {crate.get('url')}",
                             now_text(), name,
                             AURORA_STAMPS if name.lower().startswith("aurora") else None))
                row = con.execute("SELECT id, market_name FROM boxes WHERE name = ?",
                                  (name,)).fetchone()
            ids[name] = row[0]
            if name.lower().startswith("aurora"):   # NULL only: a cleared field is stored as 0
                con.execute("UPDATE boxes SET stamps = ? WHERE id = ? AND stamps IS NULL",
                            (AURORA_STAMPS, row[0]))
            rates = crate.get("rates")
            if rates:
                # Nexon's official rates: the box's list and chances follow the current list
                con.execute("DELETE FROM box_items WHERE box_id = ?", (row[0],))
                for item, rate in rates.items():
                    game_id, _ = game_id_for_name(names, item)
                    con.execute("INSERT OR REPLACE INTO box_items (box_id, name, game_id, chance) "
                                "VALUES (?, ?, ?, ?)", (row[0], item, game_id, rate))
                continue
            for item in crate["items"]:
                game_id, _ = game_id_for_name(names, item)
                con.execute("INSERT OR IGNORE INTO box_items (box_id, name, game_id, chance) "
                            "VALUES (?, ?, ?, NULL)", (row[0], item, game_id))
    return ids


def auto_link_boxes(con, crates, ids):
    """Link items not linked yet (box_id NULL; 0 = 'not from a box', your choice)
    to the crate that lists them (crates.crate_for). Returns how many were linked."""
    import crates as crate_lists
    linked = 0
    with con:
        for item_id, name, first_seen in con.execute(
                "SELECT id, name, first_seen FROM items WHERE box_id IS NULL "
                "AND status IN ('owned', 'sold')").fetchall():
            crate = crate_lists.crate_for(name, crates, first_seen)
            if crate and crate in ids:
                con.execute("UPDATE items SET box_id = ? WHERE id = ?", (ids[crate], item_id))
                linked += 1
    return linked


# ---------- Value over time ----------
def record_value(con, items, prices, now=None, sale=None):
    """Write today's inventory value (owned items) to value_history, replacing an
    earlier row from today: each item at its List at price (sale: {item id: price},
    the non-outlier lowest ask playbook), else Value; worth keeps the all-Value total.
    Returns the row written."""
    import portfolio
    now = now or datetime.now()
    owned = [i for i in items if i.get("status") == "owned"]
    totals = portfolio.category_totals(owned, prices, sale)
    each = [portfolio.sale_price(i, prices, sale) for i in owned]
    value = sum(v or 0 for v in each)
    priced = sum(v is not None for v in each)
    worth = sum(portfolio.value(i, prices) or 0 for i in owned)
    cost = sum(portfolio.cost(i) or 0 for i in owned)
    by_category = {k or "none": round(t["value"]) for k, t in totals.items()}
    row = (now.strftime("%Y-%m-%d"), now_text(now), value, cost, len(owned), priced,
           json.dumps(by_category), worth)
    with con:
        con.execute("INSERT OR REPLACE INTO value_history (day, at, value, cost, items, priced, "
                    "by_category, worth) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row)
    return {"day": row[0], "value": value, "cost": cost, "items": len(owned), "priced": priced,
            "worth": worth}


def record_checks(con, names, prices, now=None, actions=None):
    """Write today's cross-check row per owned item name to value_checks (replacing
    today's earlier one): Cozy's 7-day typical next to the one built from
    mesos.watch (median daily lowest ask, once 7 days are logged), the 30-day
    typical and the cheapest ask, plus Cozy's change / basis / weekly sales and
    listings, mesos.watch's listings and 30-day sales, and the Action shown
    (actions: {name: label}). The data for the model (PRICING-PLAN.md Part B).
    Returns the number of rows written."""
    now = now or datetime.now()
    day, at, rows = now.strftime("%Y-%m-%d"), now_text(now), []
    for name in sorted(set(names)):
        p = prices.get(name)
        if not p or (p.get("cozy7") is None and p.get("typical") is None):
            continue
        rows.append((day, name, at, p.get("cozy7"), p.get("cozy_usual"), p.get("ask7"),
                     p.get("ask_days"), p.get("typical"), p.get("cheapest"),
                     p.get("cozy_change7"), p.get("cozy_basis"), p.get("cozy_window"),
                     p.get("cozy_sales_week"), p.get("cozy_listings"), p.get("listings"),
                     p.get("sales_30d"), (actions or {}).get(name)))
    with con:
        con.executemany("INSERT OR REPLACE INTO value_checks (day, name, at, cozy7, cozy_usual, "
                        "mesos7, mesos_days, mesos_typical, cheapest, cozy_change7, cozy_basis, "
                        "cozy_window, cozy_sales_week, cozy_listings, mesos_listings, "
                        "mesos_sales30, action) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return len(rows)


def value_series(con):
    """[{"day", "value", "cost", "items", "priced", "by_category"}] oldest first."""
    rows = []
    for r in con.execute("SELECT * FROM value_history ORDER BY day"):
        r = dict(r)
        r["by_category"] = json.loads(r["by_category"] or "{}")
        rows.append(r)
    return rows


def item_series(con, name):
    """[(day, typical, cheapest)] from the own price log, mesos.watch preferred
    for each day (else MesoWatch)."""
    days = {}
    for r in con.execute("SELECT day, source, typical, cheapest FROM prices WHERE name = ? "
                         "ORDER BY day", (name,)):
        if r["source"] == "mesos.watch" or r["day"] not in days:
            days[r["day"]] = (r["typical"], r["cheapest"])
    return [(day, t, c) for day, (t, c) in sorted(days.items())]


def recent_series(con, days=30, now=None):
    """{name: [(day, price)]} over the last `days` days, oldest first, for the chart
    column: the typical price (else the cheapest), mesos.watch preferred per day."""
    from datetime import datetime, timedelta
    since = ((now or datetime.now()) - timedelta(days=days)).strftime("%Y-%m-%d")
    picked = {}
    for r in con.execute("SELECT name, day, source, typical, cheapest FROM prices "
                         "WHERE day >= ? ORDER BY day", (since,)):
        value = r["typical"] if r["typical"] is not None else r["cheapest"]
        if value is None:
            continue
        by_day = picked.setdefault(r["name"], {})
        if r["source"] == "mesos.watch" or r["day"] not in by_day:
            by_day[r["day"]] = value
    return {name: sorted(by_day.items()) for name, by_day in picked.items()}


# ---------- Selling ----------
def undercut(price):
    """A list price just under `price` (the rule lives in portfolio, shared with Value)."""
    import portfolio
    return portfolio.undercut(price)


HIGH_PLACE = 5          # List high: at most this many listings from the lowest


def list_high(rows, price):
    """Listing above the lowest, betting a rising price keeps rising: just under the
    5th cheapest listing, so at most 4 cheaper listings sell before yours.
    rows: current listings, cheapest first (market.listings). Returns {"list_at",
    "ahead", "hours", "under" (row index), "warning", "text"}, or {} when there's no
    room above the lowest (fewer than 2 listings, or the 5 cheapest at one price)."""
    asks = [r["price"] for r in rows if r.get("price")]
    if len(asks) < 2:
        return {}
    under = min(HIGH_PLACE, len(asks)) - 1
    target = undercut(asks[under])
    lowest = undercut(asks[0])
    if target is None or target <= lowest:
        return {}
    ahead = sum(a < target for a in asks)
    sales = (price or {}).get("sales_30d")
    hours = ahead / (sales / (30 * 24)) if sales else None
    lines = [f"List high: {target:,.0f}, place {ahead + 1} in line ({ahead} cheaper listing(s)"
             + (f", about {supply_text(hours)} at the 30-day pace)." if hours is not None
                else ").")
             + f" That's {(target / lowest - 1) * 100:.0f}% over List at, if the price keeps "
             "rising; drop to the lowest if cheaper listings keep appearing."]
    warning = False
    if sales is not None and sales < 30:
        warning = True
        lines.append("Few sales: listing above the lowest may not sell at all.")
    return {"list_at": target, "ahead": ahead, "hours": hours, "under": under,
            "warning": warning, "text": " ".join(lines)}


FRESH_MINUTES = 15      # a listing not seen this recently is probably sold (Jason's rule)
OUTLIER_SHARE = 0.10    # lowest ask this far under the median of the next ones = outlier
OUTLIER_NEXT = 4        # ...the next this many asks


def epoch(value):
    """Seconds since 1970 from a number or an ISO time ('...Z' allowed), or None."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value) / (1000 if value > 1e11 else 1)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def age_minutes(row, now=None):
    """Minutes since the listing was last seen (or listed, if no last-seen time)."""
    at = epoch(row.get("seen_at")) or epoch(row.get("listed_at"))
    if at is None:
        return None
    return max(0.0, ((now or datetime.now()).timestamp() - at) / 60)


def ladder(rows, now=None, scammer=None):
    """Sort the live listings (cheapest first) for the playbook. scammer(owner) ->
    a mark or None (Cozy's list). Returns {"asks": [(row index, price, age)] usable,
    fresh and not scam-marked, "stale", "scam" (counts), "outliers": [(index,
    price, gap %)] skipped, "known": times known}."""
    known = any(age_minutes(r, now) is not None for r in rows)
    asks, stale, scam = [], 0, 0
    for i, r in enumerate(rows):
        if not r.get("price"):
            continue
        age = age_minutes(r, now)
        if scammer and r.get("owner") and scammer(r["owner"]):
            scam += 1
            continue
        if known and (age is None or age > FRESH_MINUTES):
            stale += 1
            continue
        asks.append((i, r["price"], age))
    outliers = []
    while len(asks) > OUTLIER_NEXT // 2:
        nxt = sorted(p for _, p, _ in asks[1:1 + OUTLIER_NEXT])
        median = statistics.median(nxt)
        gap = 1 - asks[0][1] / median
        if gap <= OUTLIER_SHARE:
            break
        outliers.append((asks[0][0], asks[0][1], gap * 100))
        asks = asks[1:]
    return {"asks": asks, "stale": stale, "scam": scam, "outliers": outliers, "known": known}


def playbook(rows, price, now=None, scammer=None):
    """List at from the live listings, the user's way (PRICING-PLAN.md):
    - drop listings not seen in FRESH_MINUTES, scam-marked sellers, and an outlier
      lowest ask (more than OUTLIER_SHARE under the median of the next asks);
    - slow item (few sales): near worth, or just under the lowest if that's higher;
    - 7d trend up and it moves: overnight, just under the 3rd lowest (Top 5 too);
    - otherwise a quick sale just under the lowest.
    Returns {"list_at", "case", "top3", "top5", "under" (row index), "fresh_age",
    "ladder", "summary" (for the ladders table), "text"}."""
    import portfolio
    info = ladder(rows, now, scammer)
    asks = info["asks"]
    worth, _ = portfolio.value_basis(price)
    move = portfolio.momentum(price)
    moves = portfolio.liquid(price)
    notes = []
    if info["outliers"]:
        notes.append("skipped " + ", ".join(f"{p:,.0f} ({g:.0f}% under the next asks)"
                                            for _, p, g in info["outliers"]) + " as an outlier")
    if info["stale"]:
        notes.append(f"{info['stale']} listing(s) older than {FRESH_MINUTES} min left out "
                     "(probably sold)")
    if info["scam"]:
        notes.append(f"{info['scam']} listing(s) from scammer-listed sellers left out")
    if not info["known"] and rows:
        notes.append("listing times unknown, so freshness wasn't checked")
    result = {"ladder": info, "list_at": None, "case": "", "under": None, "fresh_age": None,
              "top3": None, "top5": None}
    prices_only = [p for _, p, _ in asks]
    result["summary"] = {
        "lowest": prices_only[0] if prices_only else None,
        "second": prices_only[1] if len(prices_only) > 1 else None,
        "third": prices_only[2] if len(prices_only) > 2 else None,
        "fifth": prices_only[4] if len(prices_only) > 4 else None,
        "fresh": len(asks), "total": len(rows),
        "outlier_gap": info["outliers"][0][2] if info["outliers"] else None,
        "freshness_known": int(info["known"])}
    if not asks:
        result.update(list_at=worth, case="no fresh listings")
        text = (f"No fresh listings: list near worth {worth:,.0f}." if worth
                else "No fresh listings and no worth to go by.")
        result["text"] = " ".join([text] + [n[0].upper() + n[1:] + "." for n in notes])
        return result
    index, lowest, age = asks[0]
    result["fresh_age"] = age
    fresh = f" (seen {age:.0f} min ago)" if age is not None else ""
    if len(asks) >= 3:
        result["top3"] = undercut(asks[2][1])
    if len(asks) >= 5:
        result["top5"] = undercut(asks[4][1])
    if not moves:
        target = max(worth or 0, undercut(lowest) or 0) or None
        result.update(list_at=target, case="slow: near worth", under=None)
        text = (f"Slow seller: list near worth, {target:,.0f}, and expect a wait; the lowest "
                f"fresh ask is {lowest:,.0f}{fresh}.")
    elif move is not None and move > 0 and result["top3"] and result["top3"] > undercut(lowest):
        result.update(list_at=result["top3"], case="overnight: top 3", under=asks[2][0])
        text = (f"Rising ({move:+.0f}% in 7 days): for the overnight shop list in the top 3 at "
                f"{result['top3']:,.0f}" + (f", or the top 5 at {result['top5']:,.0f}"
                                            if result["top5"] else "")
                + f". Quick sale: {undercut(lowest):,.0f}, under the lowest fresh ask "
                  f"{lowest:,.0f}{fresh}.")
    else:
        result.update(list_at=undercut(lowest), case="quick: under lowest", under=index)
        text = (f"Quick sale: list at {undercut(lowest):,.0f}, just under the lowest fresh ask "
                f"{lowest:,.0f}{fresh}.")
    result["text"] = " ".join([text] + [n[0].upper() + n[1:] + "." for n in notes])
    return result


def save_ladder(con, name, summary, now=None):
    """Keep the compact ladder summary (prices and counts only, no sellers) for the
    model: how fast ladders clear."""
    if not summary:
        return
    with con:
        con.execute("INSERT OR REPLACE INTO ladders (at, name, lowest, second, third, fifth, "
                    "fresh, total, outlier_gap, freshness_known) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
                    "?, ?)", (now_text(now), name, summary.get("lowest"), summary.get("second"),
                              summary.get("third"), summary.get("fifth"), summary.get("fresh"),
                              summary.get("total"), summary.get("outlier_gap"),
                              summary.get("freshness_known")))


def supply_hours(price):
    """Hours until the current listings would sell at the 30-day pace, or None."""
    if not price or not price.get("sales_30d") or price.get("listings") is None:
        return None
    per_hour = price["sales_30d"] / (30 * 24)
    return price["listings"] / per_hour if per_hour else None


def supply_text(hours):
    if hours is None:
        return ""
    if hours < 1:
        return f"{hours * 60:.0f} min"
    if hours < 48:
        return f"{hours:.0f} h"
    return f"{hours / 24:.0f} days"


def sell_advice(price):
    """{"list_at", "worth", "cheapest", "supply", "case", "text"} for selling one item
    from the prices call alone (no live listings: see playbook for those). A quick
    sale under the lowest ask if the item moves, else near worth."""
    import portfolio
    worth, _ = portfolio.value_basis(price)
    if worth is None:
        return {"text": "No market price yet."}
    cheapest = price.get("cheapest")
    hours = supply_hours(price)
    advice = {"worth": worth, "cheapest": cheapest, "supply": hours}
    if not cheapest:
        advice.update(list_at=worth, case="no listings")
        lines = [f"No listings right now: list near worth {worth:,.0f}, or a little above "
                 "since you'd be the only seller."]
    elif not portfolio.liquid(price):
        advice.update(list_at=max(worth, undercut(cheapest) or 0), case="slow: near worth")
        lines = [f"Slow seller: list near worth, {advice['list_at']:,.0f}, and expect a wait "
                 f"(lowest ask {cheapest:,.0f})."]
    else:
        advice.update(list_at=undercut(cheapest), case="quick: under lowest")
        lines = [f"Quick sale: list at {advice['list_at']:,.0f}, under the lowest ask "
                 f"{cheapest:,.0f}."]
        if cheapest < worth:
            lines.append(f"That's under worth ({worth:,.0f}): consider waiting unless you need "
                         "the slot or the mesos.")
    lines.append("Open Listings to check the lowest ask is fresh and not an outlier.")
    if hours is not None:
        lines.append(f"Supply: current listings would sell out in about {supply_text(hours)} "
                     "at the 30-day pace.")
    advice["text"] = " ".join(lines)
    return advice
