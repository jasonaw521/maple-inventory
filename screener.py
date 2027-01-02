"""The Market tab's data: the busiest items on the market (owned or not), their recent
moves, the model's forecasts, their crate's state and the news that named them. Read
from the local database only (filled by MIMS and collector.py); no network.
Functions only.
"""
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import news
from model import features

STATUS_FILE = Path(__file__).resolve().parent / "model" / "out" / "status.json"
TOP = 500                         # the busiest items by mesos traded a week (price x sales),
NX_MIN_SALES = 10                 # plus every NX item selling at least this many a week
SWING_FORECAST = 8.0              # a 3 / 7 / 14-day forecast this big, or
NEWS_FRESH_DAYS = 7               # update / event news naming it this recently: a swing candidate
SWING_NEWS = ("update", "events")  # patch notes and events (not Cash Shop or maintenance)
HORIZONS = (3, 7, 14)             # no 1-day swings (the user, Jan 2)


def change(series, day, k):
    """% change from k days before day, or None."""
    then = (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=k)).strftime("%Y-%m-%d")
    if day in series and then in series and series[then]:
        return (series[day] / series[then] - 1) * 100
    return None


def latest_forecasts(con):
    made = con.execute("SELECT MAX(made_at) FROM forecasts").fetchone()[0]
    out = {}
    if made:
        for item_id, horizon, expected, reasons in con.execute(
                "SELECT item_id, horizon, expected, reasons FROM forecasts WHERE made_at = ?",
                (made,)):
            out.setdefault(item_id, {})[horizon] = (expected, reasons)
    return made, out


def crate_text(name, crate_items, state, now):
    """'Holiday MFC: on sale' / 'Holiday MFC: ended 3d ago' / ''."""
    bits = []
    for crate, rate in crate_items.get(name) or []:
        info = state.get(crate) or {}
        short = crate.replace("Mystery Fashion Crate", "MFC")
        if info.get("on_sale"):
            bits.append(f"{short}: on sale ({rate:g}%)")
        elif info.get("last_end"):
            ended = datetime.strptime(info["last_end"][:10], "%Y-%m-%d")
            bits.append(f"{short}: ended {(now.replace(tzinfo=None) - ended).days}d ago")
        else:
            bits.append(f"{short} ({rate:g}%)")
    return "; ".join(bits)


def cash_names():
    """NX (Cash Shop) item names from the local item-name list."""
    import item_names
    return set((item_names.load_names() or {}).get("cash") or [])


def universe(rows, cash=(), top=None, nx_min_sales=NX_MIN_SALES):
    """Cozy item ids to follow, busiest first: the top `top` by mesos traded a week
    (usual x sales), plus every NX item that sells at least nx_min_sales a week."""
    top = TOP if top is None else top
    ranked = sorted((r for r in rows if r.get("item_id") and r.get("usual")),
                    key=lambda r: (r["usual"] or 0) * (r.get("sales") or 0), reverse=True)
    keep = ranked[:top] + [r for r in ranked[top:]
                           if r.get("name") in cash and (r.get("sales") or 0) >= nx_min_sales]
    return [r["item_id"] for r in keep]


def trusted_horizons(path=STATUS_FILE):
    """Horizons whose model passed the backtest (GO): only their forecasts flag swings."""
    try:
        status = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {int(h) for h, info in status.get("horizons", {}).items() if info.get("go")}


def rows(con, owned_names=(), now=None, top=None, app_cache=features.APP_COZY_CACHE,
         crates_cache=features.CRATES_CACHE, status_file=STATUS_FILE, cash=None):
    """[{item_id, name, usual, sales, turnover, listings, sold, nx, ch3, ch7, ch14, f3, f7,
    f14, why, crate, news, news_days, swing_news, owned, swing}] for the followed items
    (universe) in the newest Cozy snapshot, busiest first."""
    now = now or datetime.now(timezone.utc)
    made = con.execute("SELECT MAX(made_at) FROM cozy_snapshots").fetchone()[0]
    if not made:
        return []
    cash = cash_names() if cash is None else set(cash)
    everything = con.execute("SELECT item_id, game_id, name, usual, basis, listings, sales "
                             "FROM cozy_snapshots WHERE made_at = ? AND usual IS NOT NULL",
                             (made,)).fetchall()
    by_id = {r[0]: r for r in everything}
    follow = universe([{"item_id": r[0], "name": r[2], "usual": r[3], "sales": r[6]}
                       for r in everything], cash, top)
    snap = [by_id[i] for i in follow]
    prices, _, _ = features.load_prices(con, app_cache)
    _, forecasts = latest_forecasts(con)
    crate_items, _ = features.load_crates(con, crates_cache)
    state = news.crate_state(con, now)
    named, patch_named = {}, {}
    for name, at, title, category in con.execute(
            "SELECT ni.name, n.at, n.title, n.category FROM news_items ni JOIN news n "
            "ON n.id = ni.news_id ORDER BY n.at"):
        named[name] = (at, title)
        if category in SWING_NEWS:
            patch_named[name] = (at, title)
    owned = set(owned_names)
    trusted = trusted_horizons(status_file)
    out = []
    for item_id, game_id, name, usual, basis, listings, sales in snap:
        series = prices.get(item_id) or {}
        day = max(series) if series else None
        f = forecasts.get(item_id) or {}
        mention = named.get(name)
        news_days = ((now.replace(tzinfo=None) - datetime.strptime(mention[0][:10], "%Y-%m-%d"))
                     .days if mention else None)
        patch = patch_named.get(name)
        patch_days = ((now.replace(tzinfo=None) - datetime.strptime(patch[0][:10], "%Y-%m-%d"))
                      .days if patch else None)
        row = {"item_id": item_id, "game_id": game_id, "name": name, "usual": usual,
               "sales": sales, "turnover": (usual or 0) * (sales or 0),
               "listings": listings, "sold": basis == "sold", "nx": name in cash,
               "ch3": change(series, day, 3) if day else None,
               "ch7": change(series, day, 7) if day else None,
               "ch14": change(series, day, 14) if day else None,
               "f3": (f.get(3) or (None,))[0], "f7": (f.get(7) or (None,))[0],
               "f14": (f.get(14) or (None,))[0],
               "why": (f.get(7) or f.get(14) or f.get(3) or (None, ""))[1],
               "crate": crate_text(name, crate_items, state, now),
               "news": f"{mention[1]} ({mention[0][:10]})" if mention else "",
               "news_days": news_days,
               "swing_news": f"{patch[1]} ({patch[0][:10]})"
               if patch_days is not None and patch_days <= NEWS_FRESH_DAYS else "",
               "owned": name in owned}
        row["swing"] = bool(
            row["swing_news"]
            or any(row[f"f{h}"] is not None and abs(row[f"f{h}"]) >= SWING_FORECAST
                   for h in HORIZONS if h in trusted))
        out.append(row)
    return out


def model_status(path=STATUS_FILE):
    """One line on the model: when it ran and whether it's trusted yet."""
    try:
        status = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "Model: not run yet (the background collector trains it once a day)."
    parts = []
    for h, info in sorted(status.get("horizons", {}).items(), key=lambda kv: int(kv[0])):
        parts.append(f"{h}-day {'GO' if info.get('go') else 'not yet'} ({info.get('why')})")
    return (f"Model run {status.get('made_at')} on {status.get('items')} items x "
            f"{status.get('days')} days: " + "; ".join(parts)
            + ". Forecasts are experimental until GO.")


def pct(value):
    return "" if value is None or (isinstance(value, float) and math.isnan(value)) \
        else f"{value:+.0f}%"
