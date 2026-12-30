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

FALLING_TREND = -15        # 7-day trend at or below this (%) is flagged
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
    """Mesos this item cost, for profit: 0 for pure items, price paid otherwise
    (None if not recorded)."""
    if category_of(item) == "pure":
        return 0.0
    return item.get("price_paid")


def value(item, prices):
    """Typical market price now (mesos) from the price data, or None."""
    price = prices.get(item["name"])
    return price.get("typical") if price else None


def profit(item, prices):
    """(amount, "realised" / "unrealised") or (None, "") when it can't be worked out."""
    paid = cost(item)
    if item.get("status") == "sold":
        if item.get("sold_price") is None or paid is None:
            return None, ""
        return item["sold_price"] - paid, "realised"
    now = value(item, prices)
    if now is None or paid is None:
        return None, ""
    return now - paid, "unrealised"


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
    important first). copies: how many owned items share its name."""
    flags = []
    category = category_of(item)
    if category == "keep":
        return flags
    price = prices.get(item["name"])
    if copies > 1:
        flags.append(f"{copies} copies")
    if price and price.get("trend7d") is not None and price["trend7d"] <= FALLING_TREND:
        flags.append(f"falling {price['trend7d']:+.0f}% (7d)")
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


def copies_by_name(items):
    counts = {}
    for item in items:
        if item.get("status") == "owned":
            counts[item["name"]] = counts.get(item["name"], 0) + 1
    return counts


def category_totals(items, prices):
    """{category key or "": {"count", "cost", "value", "unrealised", "realised",
    "priced"}} over owned items (and sold ones for realised profit)."""
    totals = {}
    for item in items:
        status = item.get("status")
        if status not in ("owned", "sold"):
            continue
        t = totals.setdefault(category_of(item) or "", {"count": 0, "cost": 0.0, "value": 0.0,
                                                         "unrealised": 0.0, "realised": 0.0,
                                                         "priced": 0})
        amount, kind = profit(item, prices)
        if status == "sold":
            if kind == "realised":
                t["realised"] += amount
            continue
        t["count"] += 1
        t["cost"] += cost(item) or 0
        now = value(item, prices)
        if now is not None:
            t["value"] += now
            t["priced"] += 1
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
