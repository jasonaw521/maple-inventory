"""
Market prices for owned items, from two sources:

mesos.watch (main, when a token is saved): Jason's paid Merchant plan. Live data,
  batched by game item id: 30-day typical price and sales count, current listings,
  shops, cheapest listing. 60 calls a minute and 1,000 market calls a day per
  account. All owned items fit in one call (up to BATCH ids), so the app makes
  about one call every MESOS_CACHE_MINUTES at most. Listings are fetched only when
  you ask (listings()) and are never stored.
meso.watch (fallback, free public API, Terms of Use Dec 25, 2026): 4-hour delayed
  aggregates. On-demand lookups of owned items only, at most one call per item per
  4 hours, credit + link wherever prices are shown, never the site's pages or
  /data/*. Used for items mesos.watch can't price (no game id) or with no token.

Both: a running log on this PC only, at most one snapshot per item, source and day
(updated during the day), never exported or shared, removable with delete_all().
Seller names and shop locations are shown when asked but never stored.

Network code is separate from storage so tests run offline. Functions only.
"""

import json
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

MESOWATCH = "meso.watch"
MESOS = "mesos.watch"
SOURCE = MESOWATCH                      # kept for older callers
API = "https://meso.watch/api/v1/search?q={query}&locale=en"
ITEM_URL = "https://meso.watch/item/{slug}"
MESOS_PRICES = "https://api.mesos.watch/v1/prices?ids={ids}"
MESOS_LISTINGS = "https://api.mesos.watch/v1/items/{item_id}/listings"
USER_AGENT = "MIMS/0.1 (personal inventory tool)"
CACHE_HOURS = 4                         # meso.watch: per item
MESOS_CACHE_MINUTES = 15                # mesos.watch: one batched call at most this often
BATCH = 50                              # ids per mesos.watch prices call
PAUSE_SECONDS = 1.5                     # between calls: at most 40 a minute (limit 60)
TIMEOUT_SECONDS = 15
CREDIT = ("Prices from mesos.watch (live) and MesoWatch (meso.watch, 4-hour delayed). "
          "Double-click a price to open its MesoWatch page.")
HISTORY_DAYS = 30
ASK_DAYS = 7                            # Value: median lowest ask over this many logged days,
ASK_WITHIN_DAYS = 14                    # all within this many days (else the 30-day typical)
MIN_HISTORY_DAYS = 7                    # before this, no buy / sell zone from the own log
SELL_ZONE, BUY_ZONE = 0.8, 0.2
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
    """The meso.watch search result for exactly this item (full name first, then
    without (M)/(F)), or None. Only items count."""
    items = [r for r in results if r.get("type") == "item" and r.get("name")]
    for wanted in (name, base_name(name)):
        for r in items:
            if normal(r["name"]) == normal(wanted):
                return r
    return None


# ---------- Network ----------
def get_json(url, headers, opener=None):
    """GET url -> (parsed JSON, response headers dict). opener(url, headers) -> bytes,
    or (bytes, headers), for tests."""
    if opener is not None:
        answer = opener(url, headers)
        body, got = answer if isinstance(answer, tuple) else (answer, {})
        return json.loads(body), got
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8")), dict(response.headers)
    except urllib.error.HTTPError as error:        # the API explains errors in "message"
        try:
            message = json.loads(error.read().decode("utf-8")).get("message")
        except (ValueError, AttributeError):
            message = None
        raise RuntimeError(f"HTTP {error.code}" + (f": {message}" if message else "")) from None


def search(query, opener=None):
    """One meso.watch call. Returns the parsed JSON."""
    url = API.format(query=urllib.parse.quote(query))
    return get_json(url, {"User-Agent": USER_AGENT, "Accept": "application/json"}, opener)[0]


def fetch(names, opener=None, pause=PAUSE_SECONDS, stop=None):
    """meso.watch lookups by name (spaced by `pause`). Returns {name: normalised
    price or None (not found) or {"error": text}}."""
    found = {}
    for i, name in enumerate(names):
        if stop and stop():
            break
        if i:
            time.sleep(pause)
        try:
            hit = pick(search(base_name(name), opener).get("results", []), name)
            found[name] = from_mesowatch(hit) if hit else None
        except Exception as error:                   # offline, blocked, bad JSON
            found[name] = {"error": f"{type(error).__name__}: {error}"}
    return found


def from_mesowatch(hit):
    market = hit.get("market") or {}
    slug = hit.get("slug")
    return {"slug": slug, "url": hit.get("url") or (ITEM_URL.format(slug=slug) if slug else None),
            "typical": market.get("typical"), "low": market.get("low"),
            "high": market.get("high"), "trend7d": market.get("trend7d"),
            "liquidity": market.get("liquidity"), "snapshot_at": market.get("snapshotAt")}


def mesos_headers(token):
    return {"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT,
            "Accept": "application/json"}


def fetch_mesos(ids_by_name, token, opener=None, pause=PAUSE_SECONDS, stop=None):
    """mesos.watch prices for {name: game item id}, BATCH ids per call. Returns
    ({name: normalised price or None or {"error": text}}, calls left today or None)."""
    names_by_id = {}
    for name, item_id in ids_by_name.items():
        names_by_id.setdefault(int(item_id), []).append(name)
    ids, found, left = list(names_by_id), {}, None
    for start in range(0, len(ids), BATCH):
        if stop and stop():
            break
        if start:
            time.sleep(pause)
        chunk = ids[start:start + BATCH]
        try:
            data, headers = get_json(MESOS_PRICES.format(ids=",".join(map(str, chunk))),
                                     mesos_headers(token), opener)
            left = headers.get("X-RateLimit-Daily-Remaining", left)
            rows = {int(r["item_id"]): r for r in data.get("items", []) if "item_id" in r}
            for item_id in chunk:
                row = rows.get(item_id)
                for name in names_by_id[item_id]:
                    found[name] = from_mesos(row) if row else None
        except Exception as error:
            for item_id in chunk:
                for name in names_by_id[item_id]:
                    found[name] = {"error": f"{type(error).__name__}: {error}"}
    return found, (int(left) if left not in (None, "") else None)


def from_mesos(row):
    seen = row.get("newest_seen_at")
    return {"typical": row.get("typical"), "sales_30d": row.get("sales_30d", row.get("sales")),
            "listings": row.get("listings"), "cheapest": row.get("cheapest_unit"),
            "stores": row.get("stores"), "where": row.get("cheapest_where") or {},
            "snapshot_at": datetime.fromtimestamp(seen).strftime(TIME_FORMAT) if seen else None}


LISTING_FIELDS = set()   # every field name seen in listings (names only, never values)


def listings(item_id, token, opener=None):
    """Current Free Market listings for one item (cheapest first), shown to the user
    and never stored: [{"price", "channel", "room", "owner", "title", "listed_at"}]."""
    data, _ = get_json(MESOS_LISTINGS.format(item_id=int(item_id)), mesos_headers(token), opener)
    rows = []
    for r in data.get("listings", []):
        LISTING_FIELDS.update(r)              # field names only, to learn what the API sends
        seen = next((r.get(k) for k in ("seen_at", "last_seen_at", "last_seen", "updated_at")
                     if r.get(k)), None)
        rows.append({"price": r.get("unit_price") or r.get("price"), "channel": r.get("channel"),
                     "room": r.get("room"), "owner": r.get("owner"), "title": r.get("title"),
                     "bundles": r.get("bundles"), "listed_at": r.get("listed_at"),
                     "seen_at": seen})
    rows.sort(key=lambda r: (r["price"] is None, r["price"] or 0))
    return rows


def check_token(token, opener=None):
    """(True, calls left today) or (False, reason). Costs one market call."""
    try:
        _, headers = get_json(MESOS_PRICES.format(ids="1002140"), mesos_headers(token), opener)
        left = headers.get("X-RateLimit-Daily-Remaining")
        return True, (int(left) if left not in (None, "") else None)
    except Exception as error:
        return False, str(error)


# ---------- Storage ----------
def now_text(now=None):
    return (now or datetime.now()).strftime(TIME_FORMAT)


def due(con, names, now=None, source=MESOWATCH):
    """Names not looked up recently on this source (4 hours for meso.watch,
    MESOS_CACHE_MINUTES for mesos.watch), found or not."""
    now = now or datetime.now()
    wait = (timedelta(minutes=MESOS_CACHE_MINUTES) if source == MESOS
            else timedelta(hours=CACHE_HOURS))
    cutoff = now_text(now - wait)
    recent = {row[0] for row in con.execute(
        "SELECT name FROM price_lookups WHERE source = ? AND checked_at > ?", (source, cutoff))}
    return [n for n in dict.fromkeys(names) if n not in recent]


def save(con, found, now=None, source=MESOWATCH):
    """Store lookups: the name -> slug/link, and today's snapshot (replacing an
    earlier one from the same day: at most one per item, source and day). Errors
    are not stored, so they're retried. Returns (found, not found, errors)."""
    now = now or datetime.now()
    at, day = now_text(now), now.strftime("%Y-%m-%d")
    counts = [0, 0, 0]
    with con:
        for name, result in found.items():
            if isinstance(result, dict) and "error" in result:
                counts[2] += 1
                continue
            result = result or {}
            con.execute("INSERT OR REPLACE INTO price_lookups (name, source, slug, url, "
                        "checked_at) VALUES (?, ?, ?, ?, ?)",
                        (name, source, result.get("slug"), result.get("url"), at))
            if result.get("typical") is None:
                counts[1] += 1
                continue
            counts[0] += 1
            con.execute("INSERT OR REPLACE INTO prices (name, source, day, at, typical, low, "
                        "high, trend7d, liquidity, snapshot_at, sales_30d, listings, cheapest) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (name, source, day, at, result.get("typical"), result.get("low"),
                         result.get("high"), result.get("trend7d"), result.get("liquidity"),
                         result.get("snapshot_at"), result.get("sales_30d"),
                         result.get("listings"), result.get("cheapest")))
    return tuple(counts)


def latest(con, now=None):
    """{name: price} with the newest snapshot of the preferred source (mesos.watch
    when it has one, else meso.watch). price keys: typical, low, high, trend7d,
    liquidity, sales_30d, listings, cheapest, premium (cheapest vs typical), source,
    url (MesoWatch page if known), at, stale_hours, history (own log, oldest first),
    ask_yesterday (the last lowest ask logged yesterday, or None)."""
    now = now or datetime.now()
    since = (now - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%d")
    history, asks = {}, {}
    for row in con.execute("SELECT name, source, typical, cheapest, day FROM prices "
                           "WHERE day >= ? ORDER BY day", (since,)):
        if row[2] is not None:
            history.setdefault((row[0], row[1]), []).append(row[2])
        if row[1] == MESOS and row[3]:
            asks.setdefault(row[0], []).append((row[4], row[3]))
    ask_since = (now - timedelta(days=ASK_WITHIN_DAYS)).strftime("%Y-%m-%d")
    urls = {row[0]: row[1] for row in con.execute(
        "SELECT name, url FROM price_lookups WHERE source = ? AND url IS NOT NULL", (MESOWATCH,))}
    newest = {}
    for row in con.execute(
            "SELECT p.* FROM prices p JOIN (SELECT name, source, MAX(day) AS day FROM prices "
            "GROUP BY name, source) m ON p.name = m.name AND p.source = m.source "
            "AND p.day = m.day"):
        newest.setdefault(row["name"], {})[row["source"]] = dict(row)
    prices = {}
    for name, by_source in newest.items():
        row = by_source.get(MESOS) or by_source.get(MESOWATCH)
        other = by_source.get(MESOWATCH, {}) if row is by_source.get(MESOS) else {}
        try:
            stale = (now - datetime.strptime(row["at"], TIME_FORMAT)).total_seconds() / 3600
        except ValueError:
            stale = 0
        premium = None
        if row.get("cheapest") and row.get("typical"):
            premium = (row["cheapest"] / row["typical"] - 1) * 100
        prices[name] = {
            "typical": row["typical"], "low": row["low"] or other.get("low"),
            "high": row["high"] or other.get("high"),
            "trend7d": row["trend7d"] if row["trend7d"] is not None else other.get("trend7d"),
            "liquidity": row["liquidity"] or other.get("liquidity"),
            "sales_30d": row.get("sales_30d"), "listings": row.get("listings"),
            "cheapest": row.get("cheapest"), "premium": premium, "source": row["source"],
            "url": urls.get(name), "at": row["at"], "stale_hours": stale,
            "history": history.get((name, row["source"]), [])}
        recent = [a for d, a in asks.get(name, []) if d >= ask_since][-ASK_DAYS:]
        yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
        prices[name]["ask_yesterday"] = next((a for d, a in asks.get(name, [])
                                              if d == yesterday), None)
        prices[name]["ask_days"] = len(recent)
        prices[name]["ask7"] = statistics.median(recent) if len(recent) >= ASK_DAYS else None
    return prices


def last_checked(con):
    """{source: datetime of the newest lookup} (local time), for "prices updated"."""
    times = {}
    for source, at in con.execute("SELECT source, MAX(checked_at) FROM price_lookups "
                                  "GROUP BY source"):
        try:
            times[source] = datetime.strptime(at, TIME_FORMAT)
        except (TypeError, ValueError):
            pass
    return times


def not_found(con, source=MESOWATCH):
    """Names looked up that the source doesn't have."""
    return {row[0] for row in con.execute(
        "SELECT l.name FROM price_lookups l WHERE l.source = ? AND NOT EXISTS (SELECT 1 FROM "
        "prices p WHERE p.name = l.name AND p.source = l.source)", (source,))}


def delete_all(con, source=None):
    """Remove stored lookups and snapshots (of one source, or all). Returns rows removed."""
    where, args = ("WHERE source = ?", (source,)) if source else ("", ())
    with con:
        a = con.execute(f"DELETE FROM prices {where}", args).rowcount
        b = con.execute(f"DELETE FROM price_lookups {where}", args).rowcount
    return a + b


# ---------- Signals ----------
def trend_text(price):
    """'+44% vs 30d' (mesos.watch: cheapest listing vs 30-day typical) or
    '+73% (7d)' (meso.watch trend), with a word."""
    if not price:
        return ""
    if price.get("premium") is not None:
        t, tail = price["premium"], " vs 30d"
    elif price.get("trend7d") is not None:
        t, tail = price["trend7d"], " (7d)"
    else:
        return ""
    word = "rising" if t >= 10 else "falling" if t <= -10 else "steady"
    return f"{t:+.0f}%{tail} {word}"


def momentum(price):
    """The % used for rising / falling: premium (mesos.watch) else 7-day trend."""
    if not price:
        return None
    return price["premium"] if price.get("premium") is not None else price.get("trend7d")


def signal(price):
    """(label, reason) from the own price log: buy / sell zone once
    MIN_HISTORY_DAYS are logged, else ("", how many days are logged)."""
    if not price or price.get("typical") is None:
        return "", ""
    history = price.get("history") or []
    if len(history) < MIN_HISTORY_DAYS:
        return "", f"{len(history)} of {MIN_HISTORY_DAYS} days logged before zones show"
    low, high = min(history), max(history)
    if high <= low:
        return "Hold", f"flat over {len(history)} logged days"
    where = (price["typical"] - low) / (high - low)
    trend = momentum(price) or 0
    if where >= SELL_ZONE:
        cooling = " and cooling" if trend <= 5 else ""
        return "Sell zone", (f"top {100 - where * 100:.0f}% of the {len(history)}-day range"
                             f"{cooling}")
    if where <= BUY_ZONE:
        return "Buy zone", f"bottom {where * 100:.0f}% of the {len(history)}-day range"
    return "Hold", f"middle of the {len(history)}-day range ({where * 100:.0f}%)"
