"""
Cozy Markets Data API (https://cozy.markets/developers), with the user's own key.

What it gives (Windia unless ?world=zenith): every item's usual price ("usual",
from listings or sales over a day, 3 days or a week, with this week's listings
and sales), one item's last 30 days of usual prices, and the scammer list. Made
fresh every 6 hours (00:00, 06:00, 12:00, 18:00 UTC); 60 requests a minute per
key on each endpoint.

How the app uses it (the rules, as the user pasted them on Dec 31, 2026):
- The key stays private: entered in the app, kept DPAPI-encrypted (secret_store),
  never logged, never in the repo.
- Go easy: the usual-prices file is fetched only when a new one is due
  (next_update_at), with If-None-Match (a 304 costs nothing); item histories once
  a day per owned item; requests paced under 60 a minute.
- A local copy is kept (cozy_cache.json, gitignored) for this app only: never
  sold or shared.
- "Prices from Cozy Markets" links to https://cozy.markets (or the item's url)
  wherever its prices show. The app doesn't claim to be or be backed by Cozy.
Functions only.
"""

import gzip
import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = "https://cozy.markets/trade-api/dev/v1"
SITE = "https://cozy.markets"
CREDIT = "Prices from Cozy Markets"
SOURCE = "cozy.markets"
CACHE_FILE = Path(__file__).resolve().parent / "cozy_cache.json"
USER_AGENT = "MIMS/0.1 (personal inventory tool)"
TIMEOUT_SECONDS = 30
PAUSE_SECONDS = 1.1             # between item lookups: under 60 a minute
GRACE_MINUTES = 5               # wait this long after next_update_at before asking again
MIN_REFETCH_MINUTES = 30        # and never more often than this for one file
ITEM_FIELDS = ("item_id", "game_id", "name", "gender", "usual", "basis", "window",
               "listings", "sales", "url")


class CozyError(Exception):
    """An API error with its HTTP status (401 bad key, 403 not approved, 429 ...)."""

    def __init__(self, status, message):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


# ---------- Network ----------
def request(path, key, etag=None, opener=None):
    """GET BASE + path -> (data or None on 304, ETag). opener(url, headers) ->
    (status, bytes, headers) for tests."""
    url = BASE + path
    headers = {"Authorization": f"Bearer {key}", "User-Agent": USER_AGENT,
               "Accept": "application/json", "Accept-Encoding": "gzip"}
    if etag:
        headers["If-None-Match"] = etag
    if opener is not None:
        status, body, got = opener(url, headers)
    else:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                        timeout=TIMEOUT_SECONDS) as response:
                status, body, got = response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as error:
            status, body, got = error.code, error.read() or b"", dict(error.headers or {})
    if status == 304:
        return None, etag
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    if status != 200:
        try:
            message = json.loads(body.decode("utf-8")).get("error") or ""
        except (ValueError, AttributeError):
            message = ""
        raise CozyError(status, message or "request failed")
    lower = {k.lower(): v for k, v in got.items()}
    return json.loads(body.decode("utf-8")), lower.get("etag")


# ---------- The local copy ----------
def load_cache(path=None):
    try:
        return json.loads(Path(path or CACHE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(cache, path=None):
    Path(path or CACHE_FILE).write_text(json.dumps(cache), encoding="utf-8")


def utc_now():
    return datetime.now(timezone.utc)


def parse_time(text):
    """ISO 8601 UTC ('2026-12-31T06:04:29.118Z') -> aware datetime, or None."""
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def due(part, now=None):
    """Is a new copy of this file (a cache part with next_update_at, fetched_at) due?"""
    now = now or utc_now()
    if not part or not part.get("fetched_at"):
        return True
    fetched = parse_time(part["fetched_at"])
    if fetched and now - fetched < timedelta(minutes=MIN_REFETCH_MINUTES):
        return False
    upcoming = parse_time(part.get("next_update_at"))
    return upcoming is None or now >= upcoming + timedelta(minutes=GRACE_MINUTES)


def fetch_file(path, key, part, field, keep, opener=None, now=None):
    """Refresh one cached file (usual prices or scammers) in place if due.
    keep(rows) -> what to store from data[field]. Returns "new", "same" or "skipped"."""
    if not due(part, now):
        return "skipped"
    data, etag = request(path, key, part.get("etag"), opener)
    part["fetched_at"] = (now or utc_now()).isoformat()
    if data is None:                               # 304: our copy is current
        part["next_update_at"] = None              # unknown; ask again after the minimum wait
        return "same"
    part.update(etag=etag, updated_at=data.get("updated_at"),
                next_update_at=data.get("next_update_at"), world=data.get("world"),
                rows=keep(data.get(field) or []))
    return "new"


def keep_items(rows):
    return [{k: r.get(k) for k in ITEM_FIELDS} for r in rows]


def keep_scammers(rows):
    return [{k: r.get(k) for k in ("name", "level", "source", "labelled_at", "until",
                                   "evidence", "reports")} for r in rows]


# ---------- Matching our items ----------
def match(cache, wanted):
    """{our name: Cozy item row} for {name: game id or None}: by game id, else by a
    name that only one Cozy item has."""
    rows = (cache.get("usual") or {}).get("rows") or []
    by_id = {r["game_id"]: r for r in rows if r.get("game_id")}
    by_name = {}
    for r in rows:
        by_name.setdefault((r.get("name") or "").lower(), []).append(r)
    found = {}
    for name, game_id in wanted.items():
        row = by_id.get(game_id) if game_id else None
        if row is None and len(by_name.get(name.lower(), [])) == 1:
            row = by_name[name.lower()][0]
        if row is not None:
            found[name] = row
    return found


# ---------- Item histories ----------
def history_due(cache, item_id, now=None):
    """Once per Cozy update day per item: due if not fetched since the usual-prices
    file we hold was made (its history then has the newest day)."""
    entry = (cache.get("history") or {}).get(str(item_id))
    if not entry:
        return True
    usual_made = parse_time((cache.get("usual") or {}).get("updated_at"))
    fetched = parse_time(entry.get("fetched_at"))
    if fetched is None:
        return True
    if usual_made and usual_made.date() > fetched.date():
        return True
    return (now or utc_now()) - fetched > timedelta(days=1)


def fetch_histories(key, cache, item_ids, opener=None, pause=PAUSE_SECONDS, stop=None,
                    now=None):
    """Fetch /items/{id} for the item ids that are due. Returns (fetched, errors)."""
    history = cache.setdefault("history", {})
    fetched, errors = 0, []
    for n, item_id in enumerate(i for i in item_ids if history_due(cache, i, now)):
        if stop and stop():
            break
        if n:
            time.sleep(pause)
        try:
            data, _ = request(f"/items/{int(item_id)}", key, None, opener)
        except CozyError as error:
            if error.status == 404:                # no usual price right now
                history[str(item_id)] = {"fetched_at": (now or utc_now()).isoformat(),
                                         "points": []}
                continue
            errors.append(str(error))
            if error.status in (401, 403, 429):
                break
            continue
        except OSError as error:
            errors.append(f"{type(error).__name__}: {error}")
            break
        item = (data or {}).get("item") or {}
        history[str(item_id)] = {
            "fetched_at": (now or utc_now()).isoformat(),
            "change_7d": item.get("change_7d"), "low_7d": item.get("low_7d"),
            "high_7d": item.get("high_7d"),
            "points": [(p.get("day"), p.get("usual")) for p in item.get("history") or []]}
        fetched += 1
    return fetched, errors


WEEK_MIN_POINTS = 4             # a 7-day typical needs this many priced days of the 7


def week_typical(points):
    """Median usual price over the last 7 days of a history ([(day, usual)], oldest
    first; the newest day counts as day 7), or None with fewer than WEEK_MIN_POINTS."""
    if not points:
        return None
    newest = datetime.strptime(points[-1][0], "%Y-%m-%d")
    start = (newest - timedelta(days=6)).strftime("%Y-%m-%d")
    week = sorted(u for d, u in points if d >= start)
    if len(week) < WEEK_MIN_POINTS:
        return None
    middle = len(week) // 2
    return week[middle] if len(week) % 2 else (week[middle - 1] + week[middle]) / 2


def change_1d(points):
    """Change from the day before to the newest day, as a fraction (0.05 = up 5%), or
    None. Only two consecutive priced days count."""
    if len(points) < 2:
        return None
    (day_a, a), (day_b, b) = points[-2], points[-1]
    gap = (datetime.strptime(day_b, "%Y-%m-%d") - datetime.strptime(day_a, "%Y-%m-%d")).days
    return (b / a - 1) if a and gap == 1 else None


def merge(prices, cache, wanted):
    """Add Cozy's figures to each priced item in market.latest's {name: price}:
    cozy7 (7-day typical from its history, used for Value), cozy_usual with its
    basis / window, this week's sales and listings, cozy_change7 and cozy_change1
    (fractions), cozy_url. In place; returns prices. Items Cozy doesn't have are left
    as they are."""
    history = cache.get("history") or {}
    for name, row in match(cache, wanted).items():
        price = prices.get(name)
        if price is None:
            continue
        points = series(cache, row.get("item_id"))
        entry = history.get(str(row.get("item_id"))) or {}
        price.update(cozy_usual=row.get("usual"), cozy_url=row.get("url"),
                     cozy_basis=row.get("basis"), cozy_window=row.get("window"),
                     cozy_sales_week=row.get("sales"), cozy_listings=row.get("listings"),
                     cozy7=week_typical(points), cozy_change7=entry.get("change_7d"),
                     cozy_change1=change_1d(points))
    return prices


def save_snapshot(con, cache):
    """Store the whole usual-prices file we hold (every item) in cozy_snapshots,
    keyed by when Cozy made it, for the model (Part B of PRICING-PLAN.md). Local
    only, never shared. Returns rows written (0 if this file was stored already)."""
    usual = cache.get("usual") or {}
    made, rows = usual.get("updated_at"), usual.get("rows") or []
    if not made or not rows:
        return 0
    if con.execute("SELECT 1 FROM cozy_snapshots WHERE made_at = ? LIMIT 1", (made,)).fetchone():
        return 0
    with con:
        con.executemany(
            "INSERT OR IGNORE INTO cozy_snapshots (made_at, item_id, game_id, name, usual, basis, "
            "win, listings, sales) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(made, r.get("item_id"), r.get("game_id"), r.get("name"), r.get("usual"),
              r.get("basis"), r.get("window"), r.get("listings"), r.get("sales"))
             for r in rows if r.get("item_id") is not None])
    return len(rows)


def basis_text(price):
    """'sold 1d' / 'listed 1w' / 'sold 3d' for the Cozy column, or ''."""
    if not price or not price.get("cozy_basis"):
        return ""
    window = {"day": "1d", "3d": "3d", "week": "1w"}.get(price.get("cozy_window"),
                                                         price.get("cozy_window") or "?")
    return f"{price['cozy_basis']} {window}"


def series(cache, item_id):
    """[(day, usual)] oldest first, days without a price left out."""
    entry = (cache.get("history") or {}).get(str(item_id)) or {}
    return [(d, u) for d, u in entry.get("points", []) if d and u]


# ---------- One refresh ----------
def refresh(key, cache, wanted, opener=None, stop=None, now=None, pause=PAUSE_SECONDS):
    """Bring the cache up to date for {name: game id}: usual prices and scammers
    when due, then histories of the matched items. Returns a report dict."""
    report = {"usual": None, "scammers": None, "histories": 0, "errors": []}
    try:
        report["usual"] = fetch_file("/usual-prices", key, cache.setdefault("usual", {}),
                                     "items", keep_items, opener, now)
        report["scammers"] = fetch_file("/scammers", key, cache.setdefault("scammers", {}),
                                        "scammers", keep_scammers, opener, now)
    except (CozyError, OSError, ValueError) as error:
        report["errors"].append(str(error))
        return report
    ids = sorted({row["item_id"] for row in match(cache, wanted).values() if row.get("item_id")})
    report["histories"], errors = fetch_histories(key, cache, ids, opener, pause, stop, now)
    report["errors"] += errors
    return report


def check_key(key, opener=None):
    """(True, "") or (False, reason), with one small request (the scammer list)."""
    try:
        request("/scammers", key, None, opener)
        return True, ""
    except CozyError as error:
        return False, {401: "Cozy didn't recognise this key (an old one, after you made a "
                            "new one?)", 403: "this app isn't approved any more"}.get(
            error.status, str(error))
    except OSError as error:
        return False, f"{type(error).__name__}: {error}"


# ---------- Reading ----------
def scammer(cache, owner):
    """The scammer-list entry for a seller name (case ignored), or None."""
    if not owner:
        return None
    for row in (cache.get("scammers") or {}).get("rows") or []:
        if (row.get("name") or "").lower() == owner.lower():
            return row
    return None


def status_text(cache, now=None):
    """'data from 06:04 UTC (3 h ago), next 12:00 UTC' or ''."""
    usual = cache.get("usual") or {}
    made = parse_time(usual.get("updated_at"))
    if made is None:
        return ""
    now = now or utc_now()
    text = f"data from {made:%H:%M} UTC ({ago(now - made)})"
    upcoming = parse_time(usual.get("next_update_at"))
    return text + (f", next {upcoming:%H:%M} UTC" if upcoming and upcoming > now else "")


def ago(delta):
    minutes = int(delta.total_seconds() // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // 1440} days ago"
