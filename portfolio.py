"""
Portfolio view of the inventory: categories, cost, value, profit and the
"value at risk" flags. Plain functions over item dicts (from
inventory_db.list_items) and prices (from market.latest). No Qt, no network.

Categories (how the item was acquired decides how profit is counted):
  flip        bought with mesos to sell for more      cost = mesos paid
  pure        drops, opened NX boxes, gifts            cost = 0 mesos (profit is "pure")
  investment  bought to hold for a later peak          cost = what was paid
  keep        worn / collection, not for sale          left out of value at risk
"""

from datetime import datetime

CATEGORIES = {"flip": "Flip", "pure": "Held: pure", "investment": "Investment", "keep": "Keep"}
FOR_SALE = ("flip", "pure", "investment")
PURE_WORDS = ("crate", "box", "drop", "gift", "gach", "event", "quest", "reward", "opened",
              "free", "coupon", "mystery", "surprise", "royal", "wisp")
BOUGHT_WORDS = ("bought", "buy", "fm", "free market", "purchase", "owl", "trade", "traded")

FALLING_TREND = -10        # 7-day trend at or below this (%): flagged, and Action "Watch"
LONG_HELD_DAYS = 60
STALE_PRICE_HOURS = 24


def label(category):
    return CATEGORIES.get(category or "", "")


def suggest_category(item):
    """A suggestion from what is already known, or None. Never applied on its own."""
    source = (item.get("source") or "").lower()
    if any(word in source for word in PURE_WORDS):
        return "pure"
    if any(word in source for word in BOUGHT_WORDS):
        return "flip"
    if item.get("price_paid"):
        return "flip"
    return None


def category_of(item):
    """The chosen category, else None (shown with the suggestion next to it)."""
    return item.get("category") or None


def cost(item):
    """Mesos this item cost, for profit, the first that applies:
    - a price paid typed in (flip / investment, or any item that isn't pure);
    - its share of the boxes it came from ("box_cost", see tracker.box_costs): boxes
      opened x the box's market price, split over what came out (Jason, Dec 31: the
      case is the base cost of an NX item, even one counted as pure);
    - 0 for pure items; otherwise None (not recorded)."""
    if item.get("price_paid") is not None and category_of(item) != "pure":
        return item["price_paid"]
    if item.get("box_cost") is not None:
        return item["box_cost"]
    if category_of(item) == "pure":
        return 0.0
    return item.get("price_paid")


def undercut(price):
    """A list price just under `price`, rounded down to a tidy number."""
    if not price:
        return None
    step = 10_000 if price >= 1_000_000 else 1_000 if price >= 100_000 else 100
    tidy = (price * 0.995) // step * step
    return tidy if tidy < price else price - step


def value_basis(price):
    """(mesos, basis) for one copy, the first that exists of:
    "Cozy 7-day": median of Cozy Markets' daily usual price over its last 7 days
      (cozy.merge's "cozy7"; Jason, Dec 31);
    "mesos 7-day": median of the daily lowest ask over the last 7 logged days
      (market.latest's "ask7"), kept as the cross-check (see tracker.record_checks);
    "30-day": mesos.watch's 30-day typical, which lags fast moves (Dec 30: Santa
      Girl Overall 165k typical, 280k cheapest ask, +73% in a week).
    (None, "") without a price."""
    if not price or price.get("typical") is None:
        return None, ""
    if price.get("cozy7") is not None:
        return price["cozy7"], "Cozy 7-day"
    if price.get("ask7") is not None:
        return price["ask7"], "mesos 7-day"
    return price["typical"], "30-day"


SOURCE_NAMES = {"mesos.watch": "mesos.watch", "meso.watch": "MesoWatch"}


def value_label(price):
    """Short label of where Value comes from: 'Cozy 7d', 'mesos.watch 7d',
    'mesos.watch 30d' or 'MesoWatch 30d' ('' without a price)."""
    _, basis = value_basis(price)
    if basis == "Cozy 7-day":
        return "Cozy 7d"
    if basis == "mesos 7-day":
        return "mesos.watch 7d"
    if basis == "30-day":
        return f"{SOURCE_NAMES.get(price.get('source'), price.get('source') or '?')} 30d"
    return ""


def value(item, prices):
    """Market value of one copy now (mesos), or None: see value_basis."""
    return value_basis(prices.get(item["name"]))[0]


SHOP_FEE = 0.03          # the shop keeps 3% of each sale (Jason, Dec 31)
TRADE_FEE = 0.05         # a trade to another player costs 5% (Jason, Dec 31)
FEES = {"shop": SHOP_FEE, "trade": TRADE_FEE}


def net(amount, via="shop"):
    """What you keep from a sale at this price after the fee: "shop" 3%, "trade" 5%."""
    return None if amount is None else amount * (1 - FEES.get(via or "shop", SHOP_FEE))


def fee_text(via="shop"):
    return f"{FEES.get(via or 'shop', SHOP_FEE) * 100:.0f}% {via or 'shop'} fee"


def profit(item, prices, paid=None, sale=None):
    """(amount, "realised" / "unrealised") or (None, "") when it can't be worked out:
    the sale less its fee (3% shop, 5% for a sold item marked "trade"), less the cost
    (`cost(item)` unless paid is given). Owned items sell at `sale` (the suggested
    List at) when given, else at Value."""
    paid = cost(item) if paid is None else paid
    if item.get("status") == "sold":
        if item.get("sold_price") is None or paid is None:
            return None, ""
        return net(item["sold_price"], item.get("sold_via")) - paid, "realised"
    now = value(item, prices) if sale is None else sale
    if now is None or paid is None:
        return None, ""
    return net(now) - paid, "unrealised"


def paid_profit(item, prices, sale=None):
    """Profit against a price paid that was typed in (the Profit column): sale less
    the fee less the price paid. (None, "") when no price paid is entered: then
    the item came from a box or a drop, shown in the From column instead."""
    if item.get("price_paid") is None:
        return None, ""
    return profit(item, prices, paid=item["price_paid"], sale=sale)


def sale_cost(item):
    """(cost, what) to set a sale against: the price paid, else the box cost, else 0
    for a drop. (None, "box") when a box item has no box price yet."""
    if item.get("price_paid") is not None:
        return item["price_paid"], "price paid"
    if item.get("box_id"):
        return item.get("box_cost"), "box"
    return 0, "drop"


def at_price(item, price):
    """What selling at this price leaves, both ways: {"shop": (kept, profit),
    "trade": (kept, profit), "cost", "what"}. Profit is None without a cost."""
    paid, what = sale_cost(item)
    out = {"cost": paid, "what": what}
    for via in FEES:
        kept = net(price, via)
        out[via] = (kept, None if kept is None or paid is None else kept - paid)
    return out


def is_nx(item, names=None):
    """True for Cash Shop (NX) items: linked to a box, or a Cash Shop record in the
    item-name list."""
    if item.get("box_id"):
        return True
    if not names:
        return False
    records = (names.get("by_name") or {}).get(item.get("name")) or []
    return any(r.get("source") == "cash" for r in records)


def origin(item, names=None):
    """(label, kind) for the From column: ("Bought", "paid") with a price paid, the
    box's name ("box"), "NX, box?" for an NX item not linked to a box, else "Drop"."""
    if item.get("price_paid") is not None:
        return "Bought", "paid"
    if item.get("box_name"):
        return item["box_name"], "box"
    if is_nx(item, names):
        return "NX, box?", "nx"
    return "Drop", "drop"


def days_held(item, today=None):
    start = item.get("acquired") or item.get("first_seen")
    if not start:
        return None
    today = today or datetime.now()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            began = datetime.strptime(start.strip()[:19], fmt).date()
            return max((today.date() - began).days, 0)          # calendar days
        except ValueError:
            continue
    return None


def risk_flags(item, prices, copies, today=None):
    """Why an owned item may be losing value (list of short reasons, most
    important first). copies: how many owned items share its name (no longer a
    risk by itself since Dec 30: several copies are normal when swing trading)."""
    flags = []
    category = category_of(item)
    if category == "keep":
        return flags
    price = prices.get(item["name"])
    move = momentum(price)
    if move is not None and move <= FALLING_TREND:
        flags.append(f"falling {move:+.0f}%")
    if not price or price.get("typical") is None:
        flags.append("no market price")
    elif price.get("stale_hours", 0) > STALE_PRICE_HOURS:
        flags.append("price is old")
    if category in ("flip", "investment") and item.get("price_paid") is None:
        flags.append("price paid missing")
    if category is None:
        flags.append("no category")
    held = days_held(item, today)
    if held is not None and held >= LONG_HELD_DAYS and category in (None, "pure"):
        flags.append(f"held {held} days")
    return flags


def momentum(price):
    """7-day trend in %: Cozy Markets' change in its usual price over 7 days, else
    MesoWatch's 7-day trend, else None. (Until Dec 31 this was the cheapest ask
    against mesos.watch's 30-day typical, too slow for these trades; that figure is
    still in the Trend tooltip as "premium".)"""
    if not price:
        return None
    if price.get("cozy_change7") is not None:
        return price["cozy_change7"] * 100
    return price.get("trend7d")


def vs_worth(price):
    """Lowest ask against Value, in % (+11 = the cheapest listing is 11% above what
    the item is worth): the "is now a good moment to sell?" signal. None if unknown."""
    worth, _ = value_basis(price)
    cheapest = (price or {}).get("cheapest")
    if not worth or not cheapest:
        return None
    return (cheapest / worth - 1) * 100


# ---------- Item type (from the game item id) ----------
# Equipment ids start with the slot: 100 hat, 101 face, 102 eye, 103 earrings, 104 top,
# 105 overall, 106 bottom, 107 shoes, 108 gloves, 109 shield, 110 cape, 111 ring,
# 112 pendant, 170 weapon (cash), 180-181 pet equipment. Checked Dec 30 against the
# Deco scan (beanies 100, lips 101, eye patch 102, earrings 103, jackets 104, Santa Girl
# Overall 105 = MesoWatch's cashSlot "Overall", slippers 107).
SLOT_PREFIXES = {100: "Hat", 101: "Face", 102: "Eye", 103: "Earrings", 104: "Top",
                 105: "Overall", 106: "Bottom", 107: "Shoes", 108: "Gloves", 109: "Shield",
                 110: "Cape", 111: "Ring", 112: "Pendant", 170: "Weapon", 180: "Pet equip",
                 181: "Pet equip"}


def slot_type(game_id):
    if not game_id:
        return ""
    game_id = int(game_id)
    if 1000000 <= game_id < 2000000:
        return SLOT_PREFIXES.get(game_id // 10000, "Equip")
    return {2: "Use", 3: "Set-up", 4: "Etc", 5: "Cash"}.get(game_id // 1000000, "")


# ---------- Seasons (a flag only) ----------
# Jason, Dec 31: holiday-themed items are reused all year with palette recolours (Santa Girl
# Overall is popular as the only short monotone dress), so the season is shown as a flag and
# kept as a possible model input, but no rule acts on it unless the model learns it matters.
# name words -> season; "ends" = month, day when its items have tended to drop.
SEASONS = {
    "Winter holidays": {"words": ("christmas", "santa", "xmas", "snowman", "snow", "rudolph",
                                  "reindeer", "padded", "knitted", "winter", "mitten",
                                  "earmuff", "holiday", "gingerbread"), "ends": (1, 10)},
    "Valentine": {"words": ("valentine", "cupid", "heartbreaker", "love"), "ends": (2, 15)},
    "Easter": {"words": ("easter", "bunny", "egg"), "ends": (4, 25)},
    "Summer": {"words": ("summer", "beach", "swim", "surf", "tropical", "bikini"),
               "ends": (9, 1)},
    "Halloween": {"words": ("halloween", "pumpkin", "ghost", "witch", "zombie", "skull",
                            "jack-o"), "ends": (11, 3)},
}
SEASON_WARN_BEFORE, SEASON_WARN_AFTER = 21, 10     # days around "ends" to warn


def season_of(item):
    """(season, "tag" / "guess" / ""): a season typed in Tags wins over a guess
    from the item name."""
    tags = [t.strip().lower() for t in (item.get("tags") or "").split(",") if t.strip()]
    for season in SEASONS:
        if season.lower() in tags or season.split()[0].lower() in tags:
            return season, "tag"
    if "no season" in tags:
        return "", ""
    words = item.get("name", "").lower().replace("-", " ").split()
    for season, info in SEASONS.items():
        if any(w in words or (" " in w and w in item.get("name", "").lower())
               for w in info["words"]):
            return season, "guess"
    return "", ""


def season_ending(season, today=None):
    """Days until the season's usual drop (negative = days since), if within the
    warning window, else None."""
    if not season:
        return None
    today = (today or datetime.now()).date()
    month, day = SEASONS[season]["ends"]
    best = None
    for year in (today.year - 1, today.year, today.year + 1):
        delta = (datetime(year, month, day).date() - today).days
        if -SEASON_WARN_AFTER <= delta <= SEASON_WARN_BEFORE:
            best = delta if best is None or abs(delta) < abs(best) else best
    return best



# ---------- Action (sell now / watch / hold) ----------
SELL_ABOVE_WORTH = 10    # Sell now: lowest ask at least this % above worth...
                         # ...while the 7-day trend is up and the item moves
BUY_BELOW_WORTH = 15     # watchlist Buy zone: lowest ask at least this % under worth
LIQUID_SALES = 30        # 30-day sales that count as "moves" (mesos.watch)
LIQUID_SALES_WEEK = 7    # or this many sales this week (Cozy Markets)


def liquid(price):
    """Does the item move? 30+ sales in 30 days (mesos.watch) or 7+ this week (Cozy),
    else MesoWatch's liquidity word."""
    if not price:
        return False
    if price.get("sales_30d") is not None and price["sales_30d"] >= LIQUID_SALES:
        return True
    if price.get("cozy_sales_week") is not None and price["cozy_sales_week"] >= LIQUID_SALES_WEEK:
        return True
    if price.get("sales_30d") is not None or price.get("cozy_sales_week") is not None:
        return False
    return price.get("liquidity") == "high"


def action(item, price, copies, today=None):
    """(label, reason) for an owned item: rules v2 (PRICING-PLAN.md), until a model
    replaces them. Labels: Sell now, Watch, Hold, Keep, "".
    - Sell now: it moves, the lowest ask is SELL_ABOVE_WORTH % or more above worth,
      and the 7-day trend is up.
    - Watch: the 7-day trend is FALLING_TREND % or lower.
    - Hold: everything else. Several copies are fine (Dec 30); seasons are a flag only
      (Dec 31)."""
    if item.get("status") != "owned":
        return "", ""
    if category_of(item) == "keep":
        return "Keep", "category Keep"
    if not price or price.get("typical") is None:
        return "", "no market price"
    reasons = []
    move = momentum(price)
    above = vs_worth(price)
    easy = liquid(price)
    if move is not None:
        reasons.append(f"{move:+.0f}% in 7 days")
    if above is not None:
        reasons.append(f"lowest ask {above:+.0f}% vs worth")
    if price.get("sales_30d") is not None:
        reasons.append(f"{price['sales_30d']:,} sales in 30 days")
    elif price.get("cozy_sales_week") is not None:
        reasons.append(f"{price['cozy_sales_week']:,} sales this week")
    if copies > 1:
        reasons.append(f"{copies} copies")
    if easy and above is not None and above >= SELL_ABOVE_WORTH and move is not None and move > 0:
        return "Sell now", "; ".join(reasons)
    if move is not None and move <= FALLING_TREND:
        return "Watch", "; ".join(reasons + ["falling: sell soon or wait for a rebound"])
    if not easy:
        reasons.append("few sales: may take time to sell")
    return "Hold", "; ".join(reasons)


def copies_by_name(items):
    counts = {}
    for item in items:
        if item.get("status") == "owned":
            counts[item["name"]] = counts.get(item["name"], 0) + 1
    return counts


def sale_price(item, prices, sale=None):
    """What an owned item would list at: sale[item id] (the suggested List at, from the
    non-outlier lowest ask) when known, else Value."""
    listed = (sale or {}).get(item.get("id"))
    return listed if listed is not None else value(item, prices)


def category_totals(items, prices, sale=None):
    """{category key or "": {"count", "cost", "value", "unrealised", "realised",
    "priced", "listed"}} over owned items (and sold ones for realised profit). Value
    is each item at its List at price (sale: {item id: price}) or Value without one;
    "listed" counts the items with a List at price."""
    totals = {}
    for item in items:
        status = item.get("status")
        if status not in ("owned", "sold"):
            continue
        t = totals.setdefault(category_of(item) or "", {"count": 0, "cost": 0.0, "value": 0.0,
                                                         "unrealised": 0.0, "realised": 0.0,
                                                         "priced": 0, "listed": 0})
        now = sale_price(item, prices, sale) if status == "owned" else None
        amount, kind = profit(item, prices, sale=now)
        if status == "sold":
            if kind == "realised":
                t["realised"] += amount
            continue
        t["count"] += 1
        t["cost"] += cost(item) or 0
        if now is not None:
            t["value"] += now
            t["priced"] += 1
            t["listed"] += (sale or {}).get(item.get("id")) is not None
        if kind == "unrealised":
            t["unrealised"] += amount
    return totals


def parse_mesos(text):
    """'2,500,000' / '2.5m' / '95k' / '1.2b' -> float; '' -> None; ValueError otherwise."""
    text = (text or "").strip().lower().replace(",", "").replace(" ", "")
    if not text:
        return None
    scale = {"k": 1e3, "m": 1e6, "b": 1e9}.get(text[-1])
    if scale:
        text = text[:-1]
    number = float(text) * (scale or 1)
    if number < 0:
        raise ValueError("negative price")
    return number


def short_mesos(amount):
    """2,000,000 -> '2.0m', 95,000 -> '95k', with sign kept."""
    if amount is None:
        return ""
    sign = "-" if amount < 0 else ""
    a = abs(amount)
    if a >= 1e9:
        return f"{sign}{a / 1e9:.2f}b"
    if a >= 1e6:
        return f"{sign}{a / 1e6:.1f}m"
    if a >= 1e3:
        return f"{sign}{a / 1e3:.0f}k"
    return f"{sign}{a:.0f}"
