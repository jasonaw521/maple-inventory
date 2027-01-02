"""
SQLite storage for the MapleStory inventory manager. Functions only.

Tables
  items    one row per physical item (slots are counted, not names)
  icons    slot picture -> name links learned from hovers, with the picture
  scans    one row per approved scan and tab
  history  added / removed / edited events
  price_lookups  item name -> meso.watch slug, and when it was last looked up
  prices   at most one price snapshot per item, source and day (see market.py)
  watchlist, boxes, box_items, value_history   see tracker.py
  news, news_items, crate_runs                 see news.py (Nexon's news feed)
  cozy_history, forecasts                      see collector.py and model/

Removal rule (from the handoff): an item is only marked removed by a scan that
covered the whole tab, and only if every occupied slot in that scan was
identified (and, when only hovered items are saved, every occupied slot was
hovered); a partial scan only adds.
"""

import io
import sqlite3
from datetime import datetime
from pathlib import Path

DB_FILE = Path(__file__).resolve().parent / "inventory.db"
EDITABLE = ("price_paid", "acquired", "source", "notes", "tags")
DETAIL_FIELDS = EDITABLE + ("category",)       # a copy with any of these set is "detailed"
NEW_ITEM_COLUMNS = {"game_id": "INTEGER", "category": "TEXT", "tags": "TEXT",
                    "sold_price": "REAL", "sold_at": "TEXT",
                    "box_id": "INTEGER",          # the box (case) it came out of
                    "listed_rung": "TEXT",        # where it was listed when sold: lowest / top 3 ...
                    "sold_via": "TEXT"}           # "shop" (3% fee) or "trade" (5% fee)
NEW_BOX_COLUMNS = {"market_name": "TEXT",         # the box as a tradable item, for its price
                   "opened": "INTEGER",           # how many of these boxes were opened
                   "stamps": "REAL"}              # cost in Aurora Stamps (Aurora crate: 20)
NEW_HISTORY_COLUMNS = {"worth": "REAL"}  # all at Value; value itself is at List at (Dec 31 on)
NEW_CHECK_COLUMNS = {"cozy_change7": "REAL", "cozy_basis": "TEXT", "cozy_window": "TEXT",
                     "cozy_sales_week": "INTEGER", "cozy_listings": "INTEGER",
                     "mesos_listings": "INTEGER", "mesos_sales30": "INTEGER", "action": "TEXT"}
NEW_PRICE_COLUMNS = {"sales_30d": "INTEGER", "listings": "INTEGER", "cheapest": "REAL"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    tab TEXT NOT NULL,
    name TEXT NOT NULL,
    icon TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'owned',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    price_paid REAL,
    acquired TEXT,
    source TEXT,
    notes TEXT,
    game_id INTEGER
);
CREATE TABLE IF NOT EXISTS icons (
    key TEXT NOT NULL,
    name TEXT NOT NULL,
    tab TEXT,
    picture BLOB,
    first_seen TEXT,
    PRIMARY KEY (key, name)
);
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    tab TEXT NOT NULL,
    whole_tab INTEGER NOT NULL,
    slots INTEGER NOT NULL,
    named INTEGER NOT NULL,
    added INTEGER NOT NULL,
    removed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY,
    item_id INTEGER,
    scan_id INTEGER,
    at TEXT NOT NULL,
    event TEXT NOT NULL,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS price_lookups (
    name TEXT NOT NULL,
    source TEXT NOT NULL,
    slug TEXT,
    url TEXT,
    checked_at TEXT NOT NULL,
    PRIMARY KEY (name, source)
);
CREATE TABLE IF NOT EXISTS prices (
    name TEXT NOT NULL,
    source TEXT NOT NULL,
    day TEXT NOT NULL,
    at TEXT NOT NULL,
    typical REAL,
    low REAL,
    high REAL,
    trend7d REAL,
    liquidity TEXT,
    snapshot_at TEXT,
    sales_30d INTEGER,
    listings INTEGER,
    cheapest REAL,
    PRIMARY KEY (name, source, day)
);
CREATE TABLE IF NOT EXISTS watchlist (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    game_id INTEGER,
    target REAL,
    note TEXT,
    added_at TEXT
);
CREATE TABLE IF NOT EXISTS boxes (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    cost REAL,
    note TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS box_items (
    box_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    game_id INTEGER,
    chance REAL,
    PRIMARY KEY (box_id, name)
);
CREATE TABLE IF NOT EXISTS cozy_snapshots (
    made_at TEXT NOT NULL,
    item_id INTEGER NOT NULL,
    game_id INTEGER,
    name TEXT,
    usual REAL,
    basis TEXT,
    win TEXT,
    listings INTEGER,
    sales INTEGER,
    PRIMARY KEY (made_at, item_id)
);
CREATE TABLE IF NOT EXISTS ladders (
    at TEXT NOT NULL,
    name TEXT NOT NULL,
    lowest REAL,
    second REAL,
    third REAL,
    fifth REAL,
    fresh INTEGER,
    total INTEGER,
    outlier_gap REAL,
    freshness_known INTEGER,
    PRIMARY KEY (name, at)
);
CREATE TABLE IF NOT EXISTS value_checks (
    day TEXT NOT NULL,
    name TEXT NOT NULL,
    at TEXT NOT NULL,
    cozy7 REAL,
    cozy_usual REAL,
    mesos7 REAL,
    mesos_days INTEGER,
    mesos_typical REAL,
    cheapest REAL,
    PRIMARY KEY (name, day)
);

CREATE TABLE IF NOT EXISTS news (
    id INTEGER PRIMARY KEY,         -- Nexon's post id
    at TEXT NOT NULL,               -- liveDate, UTC
    category TEXT,                  -- update / maintenance / sale / events / general
    title TEXT,
    summary TEXT,
    url TEXT,
    seen_at TEXT,                   -- when MIMS first saw it
    read_at TEXT                    -- when its text was read for item names (once)
);
CREATE TABLE IF NOT EXISTS news_items (
    news_id INTEGER NOT NULL,
    name TEXT NOT NULL,             -- an item name the post mentions
    PRIMARY KEY (news_id, name)
);
CREATE TABLE IF NOT EXISTS crate_runs (
    crate TEXT NOT NULL,
    post_id INTEGER NOT NULL,
    starts TEXT,                    -- UTC, 'YYYY-MM-DD HH:MM'
    ends TEXT,
    PRIMARY KEY (crate, post_id)
);
CREATE TABLE IF NOT EXISTS cozy_history (
    item_id INTEGER NOT NULL,       -- Cozy's item id
    day TEXT NOT NULL,
    usual REAL,
    fetched_at TEXT,
    PRIMARY KEY (item_id, day)
);
CREATE TABLE IF NOT EXISTS forecasts (
    made_at TEXT NOT NULL,
    item_id INTEGER NOT NULL,
    name TEXT,
    horizon INTEGER,                -- days ahead
    expected REAL,                  -- expected % change
    model TEXT,
    reasons TEXT,
    PRIMARY KEY (made_at, item_id, horizon)
);

CREATE TABLE IF NOT EXISTS value_history (
    day TEXT PRIMARY KEY,
    at TEXT NOT NULL,
    value REAL,
    cost REAL,
    items INTEGER,
    priced INTEGER,
    by_category TEXT
);
"""


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect(path=DB_FILE):
    con = sqlite3.connect(str(path))
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    columns = {row["name"] for row in con.execute("PRAGMA table_info(items)")}
    for column, kind in NEW_ITEM_COLUMNS.items():   # databases made by earlier versions
        if column not in columns:
            con.execute(f"ALTER TABLE items ADD COLUMN {column} {kind}")
    for table, new in (("prices", NEW_PRICE_COLUMNS), ("boxes", NEW_BOX_COLUMNS),
                       ("value_checks", NEW_CHECK_COLUMNS),
                       ("value_history", NEW_HISTORY_COLUMNS)):
        have = {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}
        for column, kind in new.items():
            if column not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    con.commit()
    return con


def game_id_for(names, name, tab):
    """Item id from the item-name list, or None (not listed / no list)."""
    if names is None:
        return None
    import item_names
    return item_names.check_name(names, name, tab)[1]


def png_bytes(picture):
    from PIL import Image
    buffer = io.BytesIO()
    Image.fromarray(picture).save(buffer, format="PNG")
    return buffer.getvalue()


# ---------- Reading ----------
def known_icons(con):
    """{icon key: set of names} learned from earlier scans."""
    links = {}
    for row in con.execute("SELECT key, name FROM icons"):
        links.setdefault(row["key"], set()).add(row["name"])
    return links


def owned_groups(con, tab, status="owned"):
    """{(name, icon): [item ids]} of items with this status in a tab (owned or
    untradeable), items with details last."""
    groups = {}
    rows = con.execute(
        f"SELECT id, name, icon, {', '.join(DETAIL_FIELDS)} FROM items "
        "WHERE tab = ? AND status = ? ORDER BY id DESC", (tab, status))
    for row in rows:
        has_details = any(row[f] not in (None, "") for f in DETAIL_FIELDS)
        groups.setdefault((row["name"], row["icon"]), []).append((has_details, row["id"]))
    return {k: [i for _, i in sorted(v)] for k, v in groups.items()}


def list_items(con, show_removed=False):
    sql = ("SELECT items.*, (SELECT picture FROM icons WHERE icons.key = items.icon "
           "AND icons.name = items.name) AS picture FROM items")
    if not show_removed:
        sql += " WHERE status = 'owned'"
    return [dict(row) for row in con.execute(sql + " ORDER BY tab, name, id")]


def set_box(con, item_ids, box_id):
    """Record which box (case) these items came out of (None to clear)."""
    with con:
        con.executemany("UPDATE items SET box_id = ? WHERE id = ?",
                        [(box_id, i) for i in item_ids])


def list_history(con, limit=500):
    return [dict(row) for row in con.execute(
        "SELECT history.at, history.event, history.detail, items.name, items.tab "
        "FROM history LEFT JOIN items ON items.id = history.item_id "
        "ORDER BY history.id DESC LIMIT ?", (limit,))]


# ---------- Planning and saving a scan ----------
def plan_changes(con, summary, whole_tabs):
    """What approving this scan would change, per tab:
    {tab: {"add": [(name, icon, count)], "remove": [(name, icon, [ids])],
           "seen": [(name, icon, count)], "unnamed": n, "whole_tab": bool,
           "removal_blocked": text or None}}"""
    plans = {}
    for tab, info in summary["tabs"].items():
        counts, counts_untradeable = {}, {}
        unnamed = 0
        for slot in info["slots"]:
            if slot["name"]:
                group = (slot["name"], slot["key"])
                bucket = counts_untradeable if slot.get("untradable") else counts
                bucket[group] = bucket.get(group, 0) + 1
            else:
                unnamed += 1
        owned = owned_groups(con, tab)
        untradeable = owned_groups(con, tab, "untradeable")
        plan = {"add": [], "add_untradeable": [], "convert": [], "remove": [], "seen": [],
                "unnamed": unnamed, "whole_tab": tab in whole_tabs, "removal_blocked": None}
        spare = {}                                  # owned ids not needed by this scan's owned count
        for group, ids in owned.items():
            if len(ids) > counts.get(group, 0):
                spare[group] = list(ids[:len(ids) - counts.get(group, 0)])
        for group, count in sorted(counts_untradeable.items()):
            plan["seen"].append((group[0], group[1], count))
            need = count - len(untradeable.get(group, []))
            if need <= 0:
                continue
            # An owned copy that became untradeable (equipped / coloured) is switched over,
            # keeping its details, rather than removed and added again.
            switch = spare.get(group, [])[:need]
            if switch:
                plan["convert"].append((group[0], group[1], switch))
                spare[group] = spare[group][len(switch):]
            if need > len(switch):
                plan["add_untradeable"].append((group[0], group[1], need - len(switch)))
        for group, count in sorted(counts.items()):
            have = len(owned.get(group, []))
            plan["seen"].append((group[0], group[1], count))
            if count > have:
                plan["add"].append((group[0], group[1], count - have))
        if plan["whole_tab"]:
            if unnamed:
                plan["removal_blocked"] = (f"{unnamed} slot(s) weren't identified, so nothing "
                                           "is marked removed this time.")
            elif info.get("unhovered"):
                plan["removal_blocked"] = (f"{info['unhovered']} slot(s) weren't hovered, so "
                                           "nothing is marked removed this time. Hover every "
                                           "item to clear sold ones.")
            elif info.get("moved"):
                plan["removal_blocked"] = ("Items were moved during the scan, so nothing is "
                                           "marked removed this time. Scan again without "
                                           "moving items to clear sold ones.")
            elif info["parts"] > 1:
                plan["removal_blocked"] = ("The scrolled views couldn't all be linked, so "
                                           "nothing is marked removed this time.")
            else:
                for group, ids in sorted(spare.items()):
                    if ids:
                        plan["remove"].append((group[0], group[1], ids))
                for group, ids in sorted(untradeable.items()):
                    extra = len(ids) - counts_untradeable.get(group, 0)
                    if extra > 0:
                        plan["remove"].append((group[0], group[1], ids[:extra]))
        plans[tab] = plan
    return plans


def apply_changes(con, summary, plans, names=None):
    """Save an approved scan. Returns {tab: scan id}. names: the item-name list,
    used to store each new item's game id (None if the name isn't listed)."""
    at = now_text()
    scan_ids = {}
    with con:
        for tab, plan in plans.items():
            slots = summary["tabs"][tab]["slots"]
            added = sum(n for _, _, n in plan["add"] + plan.get("add_untradeable", []))
            removed = sum(len(ids) for _, _, ids in plan["remove"])
            cursor = con.execute(
                "INSERT INTO scans (at, tab, whole_tab, slots, named, added, removed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (at, tab, int(plan["whole_tab"]), len(slots),
                 len(slots) - plan["unnamed"], added, removed))
            scan_id = scan_ids[tab] = cursor.lastrowid
            for name, icon, count in plan["add"]:
                game_id = game_id_for(names, name, tab)
                for _ in range(count):
                    item = con.execute(
                        "INSERT INTO items (tab, name, icon, first_seen, last_seen, game_id) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (tab, name, icon, at, at, game_id)).lastrowid
                    con.execute("INSERT INTO history (item_id, scan_id, at, event, detail) "
                                "VALUES (?, ?, ?, 'added', ?)", (item, scan_id, at, f"{tab} tab"))
            for name, icon, count in plan.get("add_untradeable", []):
                game_id = game_id_for(names, name, tab)
                for _ in range(count):
                    item = con.execute(
                        "INSERT INTO items (tab, name, icon, status, first_seen, last_seen, "
                        "game_id) VALUES (?, ?, ?, 'untradeable', ?, ?, ?)",
                        (tab, name, icon, at, at, game_id)).lastrowid
                    con.execute("INSERT INTO history (item_id, scan_id, at, event, detail) "
                                "VALUES (?, ?, ?, 'added', ?)",
                                (item, scan_id, at, f"{tab} tab, untradeable"))
            for name, icon, ids in plan.get("convert", []):
                for item in ids:
                    con.execute("UPDATE items SET status = 'untradeable' WHERE id = ?", (item,))
                    con.execute("INSERT INTO history (item_id, scan_id, at, event, detail) "
                                "VALUES (?, ?, ?, 'untradeable', 'tooltip says Untradable')",
                                (item, scan_id, at))
            for name, icon, ids in plan["remove"]:
                for item in ids:
                    con.execute("UPDATE items SET status = 'removed' WHERE id = ?", (item,))
                    con.execute("INSERT INTO history (item_id, scan_id, at, event, detail) "
                                "VALUES (?, ?, ?, 'removed', 'not in a whole-tab scan')",
                                (item, scan_id, at))
            for name, icon, _ in plan["seen"]:
                con.execute("UPDATE items SET last_seen = ? WHERE tab = ? AND name = ? "
                            "AND icon = ? AND status IN ('owned', 'untradeable')",
                            (at, tab, name, icon))
            for slot in slots:
                if slot["name"] and slot["how"] in ("hovered", "typed"):
                    picture = summary["pictures"].get(slot["key"])
                    con.execute(
                        "INSERT OR IGNORE INTO icons (key, name, tab, picture, first_seen) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (slot["key"], slot["name"], tab,
                         None if picture is None else png_bytes(picture), at))
    return scan_ids


def mark_badged_untradeable(con):
    """Owned items whose saved slot picture has the "A" badge become untradeable
    (for items saved before badges were detected). Returns their names."""
    import numpy as np
    from PIL import Image
    import inventory_grid as ig
    rows = con.execute(
        "SELECT items.id, items.name, icons.picture FROM items JOIN icons "
        "ON icons.key = items.icon AND icons.name = items.name "
        "WHERE items.status = 'owned' AND icons.picture IS NOT NULL").fetchall()
    names = []
    with con:
        for row in rows:
            picture = np.asarray(Image.open(io.BytesIO(row["picture"])).convert("RGB"))
            if ig.slot_badge(picture) != "A":
                continue
            con.execute("UPDATE items SET status = 'untradeable' WHERE id = ?", (row["id"],))
            con.execute("INSERT INTO history (item_id, at, event, detail) "
                        "VALUES (?, ?, 'untradeable', 'A badge on the slot picture')",
                        (row["id"], now_text()))
            names.append(row["name"])
    return names


def recheck_names(con, names):
    """After the item-name list updates: give a game id to saved items whose
    name is now listed. Returns (newly listed names, names still not listed)."""
    if names is None:
        return [], []
    newly, still = set(), set()
    rows = con.execute("SELECT DISTINCT name, tab FROM items WHERE game_id IS NULL").fetchall()
    with con:
        for row in rows:
            game_id = game_id_for(names, row["name"], row["tab"])
            if game_id is None:
                still.add(row["name"])
                continue
            newly.add(row["name"])
            con.execute("INSERT INTO history (item_id, at, event, detail) "
                        "SELECT id, ?, 'listed', 'name found in the item list' FROM items "
                        "WHERE name = ? AND tab = ? AND game_id IS NULL",
                        (now_text(), row["name"], row["tab"]))
            con.execute("UPDATE items SET game_id = ? WHERE name = ? AND tab = ? "
                        "AND game_id IS NULL", (game_id, row["name"], row["tab"]))
    return sorted(newly), sorted(still)


# ---------- Deleting ----------
def delete_items(con, item_ids):
    """Delete items outright (mistaken hovers, test data), unlike 'removed'/'sold'
    which keep them. A picture -> name link that no remaining item uses is
    forgotten too, so a wrong name isn't reused by later scans.
    Returns the number of items deleted."""
    item_ids = list(item_ids)
    if not item_ids:
        return 0
    marks = ",".join("?" * len(item_ids))
    rows = con.execute(f"SELECT id, name, icon FROM items WHERE id IN ({marks})",
                       item_ids).fetchall()
    with con:
        con.execute(f"DELETE FROM history WHERE item_id IN ({marks})", item_ids)
        con.execute(f"DELETE FROM items WHERE id IN ({marks})", item_ids)
        for name, icon in {(r["name"], r["icon"]) for r in rows}:
            still_used = con.execute("SELECT 1 FROM items WHERE name = ? AND icon = ? LIMIT 1",
                                     (name, icon)).fetchone()
            if not still_used:
                con.execute("DELETE FROM icons WHERE key = ? AND name = ?", (icon, name))
        names = sorted({r["name"] for r in rows})
        con.execute("INSERT INTO history (item_id, at, event, detail) VALUES (NULL, ?, 'deleted', ?)",
                    (now_text(), f"{len(rows)} item(s): " + ", ".join(names)))
    return len(rows)


def backup(con, folder=None):
    """Copy the whole database next to it (inventory.backup-YYYYmmdd-HHMMSS.db)."""
    folder = Path(folder) if folder else DB_FILE.parent
    path = folder / f"inventory.backup-{datetime.now():%Y%m%d-%H%M%S}.db"
    target = sqlite3.connect(str(path))
    with target:
        con.backup(target)
    target.close()
    return path


def clear_all(con, forget_pictures=False, backup_folder=None):
    """Delete every item, scan and history event (after a backup copy).
    forget_pictures also forgets the learned picture -> name links.
    Returns the backup file's path."""
    path = backup(con, backup_folder)
    with con:
        con.execute("DELETE FROM history")
        con.execute("DELETE FROM items")
        con.execute("DELETE FROM scans")
        if forget_pictures:
            con.execute("DELETE FROM icons")
    return path


# ---------- Editing ----------
def update_item(con, item_id, field, value):
    if field not in EDITABLE:
        raise ValueError(f"{field} can't be edited")
    if field == "price_paid":
        import portfolio
        value = portfolio.parse_mesos(None if value is None else str(value))   # "2.5m" ok
    old = con.execute(f"SELECT {field} FROM items WHERE id = ?", (item_id,)).fetchone()[0]
    if old == value:
        return
    with con:
        con.execute(f"UPDATE items SET {field} = ? WHERE id = ?", (value, item_id))
        con.execute("INSERT INTO history (item_id, at, event, detail) VALUES (?, ?, 'edited', ?)",
                    (item_id, now_text(), f"{field}: {old!r} -> {value!r}"))


def set_category(con, item_ids, category):
    """Set (or clear, with None) the category of items. Returns how many changed."""
    changed = 0
    with con:
        for item_id in item_ids:
            old = con.execute("SELECT category FROM items WHERE id = ?", (item_id,)).fetchone()
            if old is None or old[0] == category:
                continue
            con.execute("UPDATE items SET category = ? WHERE id = ?", (category, item_id))
            con.execute("INSERT INTO history (item_id, at, event, detail) "
                        "VALUES (?, ?, 'edited', ?)",
                        (item_id, now_text(), f"category: {old[0]!r} -> {category!r}"))
            changed += 1
    return changed


def mark_sold(con, item_id, price, reason, rung=None, via="shop"):
    """Sold, with the sale price (mesos, or None if not given) for realised profit,
    optionally where it was listed (lowest / top 3 / top 5 / other) for the model, and
    how: "shop" (3% fee) or "trade" to a player (5% fee)."""
    with con:
        con.execute("UPDATE items SET status = 'sold', sold_price = ?, sold_at = ?, "
                    "listed_rung = ?, sold_via = ? WHERE id = ?",
                    (price, now_text(), rung, via, item_id))
        detail = reason + (f" ({via}, sold for {price:,.0f})" if price is not None else "")
        con.execute("INSERT INTO history (item_id, at, event, detail) VALUES (?, ?, 'sold', ?)",
                    (item_id, now_text(), detail))


def set_status(con, item_id, status, reason):
    """Manual status change (e.g. sold, stamped) from the app."""
    with con:
        con.execute("UPDATE items SET status = ? WHERE id = ?", (status, item_id))
        con.execute("INSERT INTO history (item_id, at, event, detail) VALUES (?, ?, ?, ?)",
                    (item_id, now_text(), status, reason))
