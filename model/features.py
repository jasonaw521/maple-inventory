"""The model's data table: one row per item and day, built from what MIMS saved locally.

Prices, per Cozy item and UTC day:
- cozy_history (30-day histories the collector fetched for the busiest items),
- the app's cozy_cache.json histories (owned items), read only,
- cozy_snapshots (every 6-hourly file: the last one of each day, plus listings, sales
  and whether the price is from sales).
Crate life cycle from crate_runs (news.py) and the crate lists (crates_cache.json);
news from the news table. Functions only; numpy.
"""
import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
APP_COZY_CACHE = ROOT / "cozy_cache.json"
CRATES_CACHE = ROOT / "crates_cache.json"
MIN_DAYS = 10                     # an item needs this many priced days to be used
HORIZONS = (3, 7, 14)              # days ahead; no 1-day swings (the user, Jan 2)

# name, plain words (for reasons)
FEATURES = [
    ("r3", "3-day change"), ("r7", "7-day change"),
    ("r14", "14-day change"), ("vol7", "how bumpy the price is"),
    ("range7", "where it sits in its 7-day range"), ("logp", "price level"),
    ("listings", "listings"), ("d_listings", "change in listings"),
    ("sales", "sales this week"), ("sold_basis", "price from real sales"),
    ("in_crate", "comes from a crate"), ("crate_on_sale", "its crate is on sale"),
    ("crate_days_on", "days its crate has been on sale"),
    ("crate_days_off", "days since its crate left the Cash Shop"),
    ("crate_rate", "crate drop rate"), ("patch_days", "days since the last patch"),
    ("news_days", "days since news named it"), ("news_7d", "news posts in the last week"),
    ("dow", "day of the week"), ("slot", "item type"), ("is_nx", "an NX item"),
    ("d_listings3", "listings change over 3 days"),
    ("crate_times", "times its crate has been sold before"),
    ("mkt_r3", "whole market's 3-day change"), ("mkt_r7", "whole market's 7-day change"),
    ("group_r7", "its item type's 7-day change"),
]
GROUP_MIN = 5                     # items of a type needed that day for its type's change
NAMES = [f for f, _ in FEATURES]
WORDS = dict(FEATURES)
COL = {n: i for i, n in enumerate(NAMES)}
COL_LOGP = COL["logp"]


def day_of(text):
    return (text or "")[:10]


def to_date(text):
    return datetime.strptime(text[:10], "%Y-%m-%d").date()


def load_prices(con, app_cache=APP_COZY_CACHE):
    """({item_id: {day: price}}, {item_id: {day: (listings, sales, sold)}}, {item_id:
    (name, game_id)})."""
    prices, extra, info = {}, {}, {}
    for item_id, day, usual in con.execute("SELECT item_id, day, usual FROM cozy_history "
                                           "WHERE usual IS NOT NULL"):
        prices.setdefault(item_id, {})[day] = usual
    try:
        cache = json.loads(Path(app_cache).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    for key, entry in (cache.get("history") or {}).items():
        for day, usual in entry.get("points") or []:
            if day and usual:
                prices.setdefault(int(key), {}).setdefault(day, usual)
    latest = {}
    for made, item_id, game_id, name, usual, basis, listings, sales in con.execute(
            "SELECT made_at, item_id, game_id, name, usual, basis, listings, sales "
            "FROM cozy_snapshots ORDER BY made_at"):
        info[item_id] = (name, game_id)
        day = day_of(made)
        if usual:
            latest[(item_id, day)] = usual
        extra.setdefault(item_id, {})[day] = (listings, sales, 1.0 if basis == "sold" else 0.0)
    for (item_id, day), usual in latest.items():
        prices.setdefault(item_id, {})[day] = usual     # the newest snapshot of the day wins
    return prices, extra, info


def load_crates(con, crates_cache=CRATES_CACHE):
    """({item name: [(crate, rate)]}, {crate: [(starts, ends)]})."""
    try:
        cache = json.loads(Path(crates_cache).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    items = {}
    for rate_post in (cache.get("rates") or {}).values():
        crate = (rate_post.get("name") or "").replace(" Rates", "").strip()
        for item, rate in rate_post.get("rows") or []:
            items.setdefault(item, []).append((crate, rate))
    runs = {}
    for crate, starts, ends in con.execute("SELECT crate, starts, ends FROM crate_runs"):
        if starts:
            runs.setdefault(crate, []).append((starts, ends or "9999-12-31 00:00"))
    return items, runs


def load_news(con):
    """([(day, category)], {item name: [days]})."""
    posts = [(day_of(at), category) for at, category in con.execute(
        "SELECT at, category FROM news ORDER BY at")]
    named = {}
    for name, at in con.execute("SELECT ni.name, n.at FROM news_items ni JOIN news n "
                                "ON n.id = ni.news_id"):
        named.setdefault(name, []).append(day_of(at))
    return posts, named


def crate_features(name, day, items, runs):
    """in_crate, on_sale, days on sale (current run), days since it left, best rate."""
    entries = items.get(name) or []
    if not entries:
        return 0.0, 0.0, math.nan, math.nan, math.nan
    moment = day + " 12:00"
    on, days_on, days_off = 0.0, math.nan, math.nan
    for crate, _ in entries:
        for starts, ends in runs.get(crate) or []:
            if starts <= moment <= ends:
                on = 1.0
                days_on = (to_date(day) - to_date(starts)).days
            elif ends < moment:
                gap = (to_date(day) - to_date(ends)).days
                days_off = gap if math.isnan(days_off) else min(days_off, gap)
    rate = max(r for _, r in entries)
    return 1.0, on, days_on, days_off if not on else math.nan, rate


def crate_times(name, day, items, runs):
    """How many sale runs its crate(s) had started before this day (0 if in no crate:
    nan). Crates that keep coming back flood the market again."""
    entries = items.get(name) or []
    if not entries:
        return math.nan
    moment = day + " 00:00"
    return float(sum(1 for crate, _ in entries for starts, _ in runs.get(crate) or []
                     if starts < moment))


def add_market_trends(rows, days):
    """Fill mkt_r3 / mkt_r7 (median change over every item that day) and group_r7 (median
    7-day change of items of the same type, when GROUP_MIN of them have one)."""
    if not len(rows):
        return rows
    days = np.array(days)
    for day in np.unique(days):
        at = days == day
        for src, dst in (("r3", "mkt_r3"), ("r7", "mkt_r7")):
            v = rows[at, COL[src]]
            v = v[~np.isnan(v)]
            rows[at, COL[dst]] = float(np.median(v)) if len(v) else math.nan
        slots = rows[at, COL["slot"]]
        r7 = rows[at, COL["r7"]]
        out = np.full(at.sum(), math.nan)
        for slot in np.unique(slots[~np.isnan(slots)]):
            same = (slots == slot) & ~np.isnan(r7)
            if same.sum() >= GROUP_MIN:
                out[slots == slot] = float(np.median(r7[same]))
        rows[at, COL["group_r7"]] = out
    return rows


def cash_names():
    try:
        import item_names
        return set((item_names.load_names() or {}).get("cash") or [])
    except Exception:
        return set()


def build(con, app_cache=APP_COZY_CACHE, crates_cache=CRATES_CACHE, cash=None):
    """{"rows": np.array (n, len(NAMES)), "targets": {h: np.array}, "days": [day], "items":
    [item_id], "names": {item_id: name}, "last_day": day}. Targets are log price changes
    h days later (nan when not known yet)."""
    prices, extra, info = load_prices(con, app_cache)
    cash = cash_names() if cash is None else set(cash)
    crate_items, runs = load_crates(con, crates_cache)
    posts, named = load_news(con)
    patch_days = sorted(d for d, c in posts if c == "update")
    all_days = sorted({d for p in prices.values() for d in p})
    if not all_days:
        return {"rows": np.zeros((0, len(NAMES))), "targets": {h: np.zeros(0) for h in HORIZONS},
                "days": [], "items": [], "names": {}, "last_day": None}
    first, last = to_date(all_days[0]), to_date(all_days[-1])
    grid = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
    index = {d: i for i, d in enumerate(grid)}
    rows, targets, days, items = [], {h: [] for h in HORIZONS}, [], []
    names = {}
    for item_id, series in prices.items():
        if len(series) < MIN_DAYS:
            continue
        name, game_id = info.get(item_id, (None, None))
        names[item_id] = name or str(item_id)
        p = np.full(len(grid), np.nan)
        for d, v in series.items():
            if d in index and v:
                p[index[d]] = v
        lp = np.log(p)
        ex = extra.get(item_id, {})
        named_days = sorted(named.get(name) or [])
        for t, d in enumerate(grid):
            if math.isnan(lp[t]):
                continue

            def change(k):
                return lp[t] - lp[t - k] if t - k >= 0 and not math.isnan(lp[t - k]) else math.nan
            window = lp[max(t - 7, 0): t + 1]
            window = window[~np.isnan(window)]
            steps = np.diff(window)
            vol = float(np.std(steps)) if len(steps) >= 3 else math.nan
            lo, hi = (window.min(), window.max()) if len(window) else (math.nan, math.nan)
            rng = (lp[t] - lo) / (hi - lo) if len(window) and hi > lo else math.nan
            listings, sales, sold = ex.get(d, (None, None, None))
            before = ex.get(grid[t - 1]) if t else None
            d_list = (math.log((listings + 1) / (before[0] + 1))
                      if listings is not None and before and before[0] is not None else math.nan)
            before3 = ex.get(grid[t - 3]) if t >= 3 else None
            d_list3 = (math.log((listings + 1) / (before3[0] + 1))
                       if listings is not None and before3 and before3[0] is not None
                       else math.nan)
            crate = crate_features(name, d, crate_items, runs)
            patches = [x for x in patch_days if x <= d]
            mentions = [x for x in named_days if x <= d]
            week_ago = grid[max(t - 7, 0)]
            rows.append([change(3), change(7), change(14), vol, rng, lp[t],
                         math.log1p(listings) if listings is not None else math.nan, d_list,
                         math.log1p(sales) if sales is not None else math.nan,
                         sold if sold is not None else math.nan, *crate,
                         (to_date(d) - to_date(patches[-1])).days if patches else math.nan,
                         (to_date(d) - to_date(mentions[-1])).days if mentions else math.nan,
                         sum(1 for x, _ in posts if week_ago < x <= d),
                         to_date(d).weekday(),
                         (game_id // 10000) if game_id else math.nan,
                         1.0 if name in cash else 0.0,
                         d_list3, crate_times(name, d, crate_items, runs),
                         math.nan, math.nan, math.nan])     # market trends: filled below
            for h in HORIZONS:
                targets[h].append(lp[t + h] - lp[t] if t + h < len(grid)
                                  and not math.isnan(lp[t + h]) else math.nan)
            days.append(d)
            items.append(item_id)
    table = add_market_trends(np.array(rows, dtype=float).reshape(-1, len(NAMES)), days)
    return {"rows": table,
            "targets": {h: np.array(v, dtype=float) for h, v in targets.items()},
            "days": days, "items": items, "names": names, "last_day": grid[-1]}


def today():
    return date.today().isoformat()
