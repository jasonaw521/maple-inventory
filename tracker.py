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
from datetime import datetime

DEAL_SHARE = 0.15            # cheapest ask this far below typical counts as a deal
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
    """(True / False, reason) for one watchlist row."""
    if not price or not price.get("cheapest"):
        return False, ""
    cheapest, typical, target = price["cheapest"], price.get("typical"), row.get("target")
    if target and cheapest <= target:
        return True, f"cheapest {cheapest:,.0f} at or under your target {target:,.0f}"
    if typical and cheapest <= typical * (1 - DEAL_SHARE):
        return True, f"cheapest {cheapest:,.0f} is {(1 - cheapest / typical) * 100:.0f}% under " \
                     f"the 30-day typical {typical:,.0f}"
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
    result = {"ev": ev if worth else None, "priced": priced, "missing": missing, "rows": table,
              "note": note,
              "low": min(w for w, _ in worth) if worth else None,
              "high": max(w for w, _ in worth) if worth else None, "profit_chance": None}
    if missing and worth:
        result["note"] = (result["note"] + "; " if result["note"] else "") + \
            f"{len(missing)} item(s) without a price are left out ({priced * 100:.0f}% priced)"
    if cost and worth:
        result["profit_chance"] = sum(p for w, p in worth if w > cost) / priced if priced else None
    return result


# ---------- Value over time ----------
def record_value(con, items, prices, now=None):
    """Write today's inventory value (owned items) to value_history, replacing an
    earlier row from today. Returns the row written."""
    import portfolio
    now = now or datetime.now()
    owned = [i for i in items if i.get("status") == "owned"]
    totals = portfolio.category_totals(owned, prices)
    value = sum(portfolio.value(i, prices) or 0 for i in owned)
    priced = sum(portfolio.value(i, prices) is not None for i in owned)
    cost = sum(portfolio.cost(i) or 0 for i in owned)
    by_category = {k or "none": round(t["value"]) for k, t in totals.items()}
    row = (now.strftime("%Y-%m-%d"), now_text(now), value, cost, len(owned), priced,
           json.dumps(by_category))
    with con:
        con.execute("INSERT OR REPLACE INTO value_history (day, at, value, cost, items, priced, "
                    "by_category) VALUES (?, ?, ?, ?, ?, ?, ?)", row)
    return {"day": row[0], "value": value, "cost": cost, "items": len(owned), "priced": priced}


def record_checks(con, names, prices, now=None):
    """Write today's cross-check row per owned item name to value_checks (replacing
    today's earlier one): Cozy's 7-day typical next to the one built from
    mesos.watch (median daily lowest ask, once 7 days are logged), the 30-day
    typical and the cheapest ask. The comparison data for a later, better model.
    Returns the number of rows written."""
    now = now or datetime.now()
    day, at, rows = now.strftime("%Y-%m-%d"), now_text(now), []
    for name in sorted(set(names)):
        p = prices.get(name)
        if not p or (p.get("cozy7") is None and p.get("typical") is None):
            continue
        rows.append((day, name, at, p.get("cozy7"), p.get("cozy_usual"), p.get("ask7"),
                     p.get("ask_days"), p.get("typical"), p.get("cheapest")))
    with con:
        con.executemany("INSERT OR REPLACE INTO value_checks (day, name, at, cozy7, cozy_usual, "
                        "mesos7, mesos_days, mesos_typical, cheapest) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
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


def list_high(rows, price, season_days=None, season=""):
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
    if season_days is not None and season_days <= 14:
        warning = True
        lines.append(f"Careful: {season} items usually drop "
                     + (f"in {season_days} days." if season_days >= 0 else "already (season over)."))
    if sales is not None and sales < 30:
        warning = True
        lines.append("Few sales: listing above the lowest may not sell at all.")
    return {"list_at": target, "ahead": ahead, "hours": hours, "under": under,
            "warning": warning, "text": " ".join(lines)}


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
    """{"list_at", "typical", "cheapest", "supply", "text"} for selling one item."""
    if not price or price.get("typical") is None:
        return {"text": "No market price yet."}
    typical, cheapest = price["typical"], price.get("cheapest")
    hours = supply_hours(price)
    advice = {"typical": typical, "cheapest": cheapest, "supply": hours}
    if cheapest:
        advice["list_at"] = undercut(cheapest)
        lines = [f"To be the cheapest: list at {advice['list_at']:,.0f} "
                 f"(cheapest ask now {cheapest:,.0f})."]
        if cheapest < typical:
            lines.append(f"The market is below its usual price ({typical:,.0f} typical): "
                         "consider waiting unless you need the slot or the mesos.")
        else:
            lines.append(f"It usually sells around {typical:,.0f} (30-day typical); listing "
                         "between the two balances speed and price.")
    else:
        advice["list_at"] = typical
        lines = [f"No listings right now: list near the typical {typical:,.0f}, or a little "
                 "above since you'd be the only seller."]
    if hours is not None:
        lines.append(f"Supply: current listings would sell out in about {supply_text(hours)} "
                     "at the 30-day pace" + (" - undercut to sell quickly." if hours > 72 else
                                              " - it moves fast." if hours < 12 else "."))
    advice["text"] = " ".join(lines)
    return advice
