"""
Market prices from MesoWatch's free public API (https://meso.watch/api/v1/),
used within its Terms of Use (Dec 25, 2026; see MARKET-PLAN.md):

- Only on-demand lookups of items the user owns. No crawling, no bulk copying.
- At most one call per item per 4 hours (CACHE_HOURS); calls spaced well under
  60 a minute (PAUSE_SECONDS).
- A running log of these lookups, at most one snapshot per item per day, kept on
  this PC only: never exported or shared. delete_all() removes it.
- Every price shown links to https://meso.watch/item/<slug> (CREDIT in the app).
- Never: the site's pages, live listings, /data/* files.

Network code (fetch) is separate from storage so tests run offline. Functions only.
"""

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

SOURCE = "meso.watch"
API = "https://meso.watch/api/v1/search?q={query}&locale=en"
ITEM_URL = "https://meso.watch/item/{slug}"
USER_AGENT = "MapleInventory/0.1 (personal inventory tool)"
CACHE_HOURS = 4
PAUSE_SECONDS = 1.5            # at most 40 calls a minute, under the 60 allowed
TIMEOUT_SECONDS = 15
CREDIT = "Prices from MesoWatch (meso.watch), 4-hour delayed. Double-click a price to open it there."
HISTORY_DAYS = 30
MIN_HISTORY_DAYS = 7           # before this, no buy / sell zone is shown
SELL_ZONE, BUY_ZONE = 0.8, 0.2  # share of the logged low-high range
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


# ---------- Names ----------
def base_name(name):
    """'Red Hwarang Shirt (M)' -> 'Red Hwarang Shirt'."""
    for suffix in (" (M)", " (F)"):
        if name.endswith(suffix):
            return name[:-len(suffix)]
    return name


def normal(text):
    return " ".join(text.replace("\u2019", "'").lower().split())


def pick(results, name):
    """The search result for exactly this item (full name first, then without
    (M)/(F)), or None. Only items count."""
    items = [r for r in results if r.get("type") == "item" and r.get("name")]
    for wanted in (name, base_name(name)):
        for r in items:
            if normal(r["name"]) == normal(wanted):
                return r
    return None


# ---------- Network ----------
def search(query, opener=None):
    """One API call. Returns the parsed JSON. opener(url, headers) -> bytes (for tests)."""
    url = API.format(query=urllib.parse.quote(query))
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if opener is not None:
        return json.loads(opener(url, headers))
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch(names, opener=None, pause=PAUSE_SECONDS, stop=None):
    """Look up each name (spaced by `pause` seconds). Returns {name: result or None
    (not found) or {"error": text}}. stop: optional callable; True ends early."""
    found = {}
    for i, name in enumerate(names):
        if stop and stop():
            break
        if i:
            time.sleep(pause)
        try:
            found[name] = pick(search(base_name(name), opener).get("results", []), name)
        except Exception as error:                   # offline, blocked, bad JSON
            found[name] = {"error": f"{type(error).__name__}: {error}"}
    return found


# ---------- Storage ----------
def now_text(now=None):
    return (now or datetime.now()).strftime(TIME_FORMAT)


def due(con, names, now=None):
    """Names not looked up in the last CACHE_HOURS (found or not)."""
    now = now or datetime.now()
    cutoff = now_text(now - timedelta(hours=CACHE_HOURS))
    recent = {row[0] for row in con.execute(
        "SELECT name FROM price_lookups WHERE source = ? AND checked_at > ?", (SOURCE, cutoff))}
    return [n for n in dict.fromkeys(names) if n not in recent]


def save(con, found, now=None):
    """Store lookups: the name -> slug link, and today's snapshot (replacing an
    earlier one from the same day: at most one per item per day). Errors are not
    stored, so they're retried next time. Returns (found, not found, errors)."""
    now = now or datetime.now()
    at, day = now_text(now), now.strftime("%Y-%m-%d")
    counts = [0, 0, 0]
    with con:
        for name, result in found.items():
            if isinstance(result, dict) and "error" in result:
                counts[2] += 1
                continue
            slug = result.get("slug") if result else None
            url = result.get("url") or (ITEM_URL.format(slug=slug) if slug else None) \
                if result else None
            con.execute("INSERT OR REPLACE INTO price_lookups (name, source, slug, url, "
                        "checked_at) VALUES (?, ?, ?, ?, ?)", (name, SOURCE, slug, url, at))
            market = (result or {}).get("market") or {}
            if not result or market.get("typical") is None:
                counts[1] += 1
                continue
            counts[0] += 1
            con.execute("INSERT OR REPLACE INTO prices (name, source, day, at, typical, low, "
                        "high, trend7d, liquidity, snapshot_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
                        "?, ?)", (name, SOURCE, day, at, market.get("typical"), market.get("low"),
                                  market.get("high"), market.get("trend7d"),
                                  market.get("liquidity"), market.get("snapshotAt")))
    return tuple(counts)


def latest(con, now=None):
    """{name: {"typical", "low", "high", "trend7d", "liquidity", "url", "at",
    "stale_hours", "history": [typical per logged day, oldest first]}}."""
    now = now or datetime.now()
    since = (now - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%d")
    history = {}
    for row in con.execute("SELECT name, typical FROM prices WHERE source = ? AND day >= ? "
                           "ORDER BY day", (SOURCE, since)):
        if row[1] is not None:
            history.setdefault(row[0], []).append(row[1])
    urls = {row[0]: row[1] for row in con.execute(
        "SELECT name, url FROM price_lookups WHERE source = ?", (SOURCE,))}
    prices = {}
    for row in con.execute(
            "SELECT p.* FROM prices p JOIN (SELECT name, MAX(day) AS day FROM prices "
            "WHERE source = ? GROUP BY name) m ON p.name = m.name AND p.day = m.day "
            "WHERE p.source = ?", (SOURCE, SOURCE)):
        row = dict(row)
        try:
            stale = (now - datetime.strptime(row["at"], TIME_FORMAT)).total_seconds() / 3600
        except ValueError:
            stale = 0
        prices[row["name"]] = {"typical": row["typical"], "low": row["low"], "high": row["high"],
                               "trend7d": row["trend7d"], "liquidity": row["liquidity"],
                               "url": urls.get(row["name"]), "at": row["at"],
                               "stale_hours": stale, "history": history.get(row["name"], [])}
    return prices


def not_found(con):
    """Names looked up that MesoWatch doesn't have."""
    return {row[0] for row in con.execute(
        "SELECT name FROM price_lookups WHERE source = ? AND slug IS NULL", (SOURCE,))}


def delete_all(con):
    """Remove every stored MesoWatch lookup and snapshot. Returns rows removed."""
    with con:
        a = con.execute("DELETE FROM prices WHERE source = ?", (SOURCE,)).rowcount
        b = con.execute("DELETE FROM price_lookups WHERE source = ?", (SOURCE,)).rowcount
    return a + b


# ---------- Signals ----------
def trend_text(price):
    if not price or price.get("trend7d") is None:
        return ""
    t = price["trend7d"]
    word = "rising" if t >= 10 else "falling" if t <= -10 else "steady"
    return f"{t:+.0f}% {word}"


def signal(price):
    """(label, reason). Buy / sell zones only once MIN_HISTORY_DAYS of own log
    exist; before that, the 7-day trend is described, not judged."""
    if not price or price.get("typical") is None:
        return "", ""
    history = price.get("history") or []
    if len(history) < MIN_HISTORY_DAYS:
        return "", f"{len(history)} of {MIN_HISTORY_DAYS} days logged before zones show"
    low, high = min(history), max(history)
    if high <= low:
        return "Hold", f"flat over {len(history)} logged days"
    where = (price["typical"] - low) / (high - low)
    trend = price.get("trend7d") or 0
    if where >= SELL_ZONE:
        cooling = " and cooling" if trend <= 5 else ""
        return "Sell zone", (f"top {100 - where * 100:.0f}% of the {len(history)}-day range"
                             f"{cooling}")
    if where <= BUY_ZONE:
        return "Buy zone", f"bottom {where * 100:.0f}% of the {len(history)}-day range"
    return "Hold", f"middle of the {len(history)}-day range ({where * 100:.0f}%)"
