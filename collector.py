"""MIMS background collector: keeps the market data (and the model) up to date while
MIMS is closed. Windows Task Scheduler runs it every hour (see MODEL-PLAN.md), without
admin rights. It never touches the game.

Each run, in order:
1. Cozy Markets usual prices, only when Cozy has made a new 6-hourly file (about 4
   calls a day; a 304 costs nothing). Each new file goes into cozy_snapshots.
2. Nexon's news index, at most once an hour; each new post's text is read once
   (news.py).
3. Cozy 30-day histories, once per item, spaced HISTORY_PAUSE seconds apart (30 a
   minute, half of Cozy's 60 a minute limit): the followed items first
   (screener.universe: the top 500 by mesos traded a week plus every NX item selling 10+
   a week), then every other item Cozy prices (BACKFILL_ALL; about 1,830 in all, a
   one-time catch-up of about 35 minutes). After that the 6-hourly snapshots extend
   them, so no daily re-fetching. Items Cozy adds later get their history once.
4. The model (model/), retrained at most once a day.

Its own small cache (collector_cache.json) keeps Cozy's file tag and times, separate
from the app's, so the two never overwrite each other. Log: collector.log (no keys).
Functions only.
"""
import json
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import cozy             # noqa: E402
import crates           # noqa: E402
import inventory_db as db   # noqa: E402
import item_names       # noqa: E402
import news             # noqa: E402
import secret_store     # noqa: E402

CACHE_FILE = HERE / "collector_cache.json"
LOG_FILE = HERE / "collector.log"
LOCK_FILE = HERE / "collector.lock"
LOCK_STALE = timedelta(hours=2)
UNIVERSE = None                   # None: screener.TOP (tests set a small number)
HISTORY_PAUSE = 2.0               # seconds between history calls: 30 a minute
BACKFILL_ALL = True               # after the followed items, every other Cozy item
MODEL_EVERY = timedelta(hours=20)
LOG_KEEP_BYTES = 2_000_000


def log(message):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n"
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_KEEP_BYTES:
            LOG_FILE.write_text(LOG_FILE.read_text(encoding="utf-8")[-LOG_KEEP_BYTES // 2:],
                                encoding="utf-8")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def load_cache(path=CACHE_FILE):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(cache, path=CACHE_FILE):
    temp = Path(str(path) + ".part")
    temp.write_text(json.dumps(cache), encoding="utf-8")
    os.replace(temp, path)


def take_lock(path=LOCK_FILE, now=None):
    """True if this run may go ahead (no other run, or a stale lock)."""
    now = now or datetime.now()
    try:
        started = datetime.fromisoformat(Path(path).read_text(encoding="utf-8").strip())
        if now - started < LOCK_STALE:
            return False
    except (OSError, ValueError):
        pass
    Path(path).write_text(now.isoformat(), encoding="utf-8")
    return True


def drop_lock(path=LOCK_FILE):
    try:
        Path(path).unlink()
    except OSError:
        pass


def parse(text):
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


def universe(rows, size=None, cash=None):
    """Cozy item ids to follow (screener.universe), busiest by mesos traded first."""
    import screener
    size = UNIVERSE if size is None else size
    return screener.universe(rows, screener.cash_names() if cash is None else cash, size)


def history_order(rows, cash=None):
    """Item ids to hold a history for: the followed items first, then (BACKFILL_ALL)
    every other Cozy item, most sales first."""
    ids = universe(rows, cash=cash)
    if BACKFILL_ALL:
        have = set(ids)
        rest = sorted((r for r in rows if r.get("item_id") and r["item_id"] not in have),
                      key=lambda r: r.get("sales") or 0, reverse=True)
        ids += [r["item_id"] for r in rest]
    return ids


def histories_missing(con, ids):
    have = {r[0] for r in con.execute("SELECT DISTINCT item_id FROM cozy_history")}
    return [i for i in ids if i not in have]


def store_history(con, item_id, entry):
    """Write one item's fetched 30-day history (cozy.fetch_histories format)."""
    points = [(item_id, day, usual, entry.get("fetched_at"))
              for day, usual in entry.get("points") or [] if day]
    if not points:                  # no usual price: remember it was asked
        points = [(item_id, "0000-00-00", None, entry.get("fetched_at"))]
    with con:
        con.executemany("INSERT OR REPLACE INTO cozy_history (item_id, day, usual, fetched_at) "
                        "VALUES (?, ?, ?, ?)", points)


def fetch_histories(con, key, ids, opener=None, pause=HISTORY_PAUSE, sleep=time.sleep,
                    stop=None):
    """One history call per item id, pause seconds apart; stops at the first auth /
    rate-limit error. Returns (fetched, errors)."""
    fetched, errors = 0, []
    for n, item_id in enumerate(ids):
        if stop and stop():
            break
        if n:
            sleep(pause)
        temp = {}
        got, errs = cozy.fetch_histories(key, temp, [item_id], opener, pause=0)
        if errs:
            errors += errs
            if any(code in e for e in errs for code in ("401", "403", "429")):
                break
            continue
        entry = (temp.get("history") or {}).get(str(item_id))
        if entry is not None:
            store_history(con, item_id, entry)
            fetched += 1
    return fetched, errors


def known_names(rows):
    """Names to look for in posts: equipment a crate can give, and every Cozy item."""
    known = crates.known_equips(item_names.load_names(), rows)
    known |= {r["name"] for r in rows if r.get("name") and len(r["name"]) >= 5}
    return known


def run(con, cache, key, opener=None, now=None, sleep=time.sleep, train=None,
        history_limit=None):
    """One collector pass. Returns a report dict (also logged)."""
    now = now or datetime.now(timezone.utc)
    report = {"usual": None, "snapshot": 0, "news": None, "histories": 0, "model": None,
              "errors": []}
    usual = cache.setdefault("usual", {})
    if key:
        try:
            report["usual"] = cozy.fetch_file("/usual-prices", key, usual, "items",
                                              cozy.keep_items, opener, now)
            if report["usual"] == "new":
                report["snapshot"] = cozy.save_snapshot(con, cache)
        except (cozy.CozyError, OSError, ValueError) as error:
            report["errors"].append(f"cozy usual: {error}")
    rows = usual.get("rows") or []
    try:
        result = news.refresh(con, known_names(rows), opener, now, sleep,
                              last_index=parse(cache.get("news_index_at")))
        if result["checked"]:
            cache["news_index_at"] = now.isoformat()
        report["news"] = {"new": result["new"], "read": result["read"]}
        report["errors"] += result["errors"]
    except Exception as error:
        report["errors"].append(f"news: {error}")
    if key and rows:
        missing = histories_missing(con, history_order(rows))
        if history_limit is not None:
            missing = missing[:history_limit]
        if missing:
            got, errors = fetch_histories(con, key, missing, opener, sleep=sleep)
            report["histories"] = got
            report["errors"] += errors
    last_model = parse(cache.get("model_at"))
    if train and (last_model is None or now - last_model >= MODEL_EVERY):
        try:
            report["model"] = train(con)
            cache["model_at"] = now.isoformat()
        except Exception as error:
            report["errors"].append(f"model: {error}")
            log(traceback.format_exc(limit=3).replace("\n", " | "))
    return report


def main():
    if not take_lock():
        log("another collector run is still going: skipped")
        return 0
    try:
        con = db.connect(db.DB_FILE)
        cache = load_cache()
        key = secret_store.load_token(secret_store.COZY_FILE)
        if not key:
            log("no Cozy key saved (enter it in MIMS): Cozy steps skipped")
        try:
            from model import train as model_train
            train = model_train.run
        except ImportError as error:
            train = None
            log(f"model not available: {error}")
        report = run(con, cache, key, train=train)
        save_cache(cache)
        news_part = report["news"] or {}
        log(f"usual: {report['usual']}, snapshot rows: {report['snapshot']}, "
            f"news new: {len(news_part.get('new') or [])}, read: {news_part.get('read', 0)}, "
            f"histories: {report['histories']}, model: {report['model']}"
            + (f", errors: {report['errors'][:5]}" if report["errors"] else ""))
        for title in news_part.get("new") or []:
            log(f"news: {title}")
        return 0
    except Exception:
        log("failed: " + traceback.format_exc(limit=4).replace("\n", " | "))
        return 1
    finally:
        drop_lock()


if __name__ == "__main__":
    sys.exit(main())
