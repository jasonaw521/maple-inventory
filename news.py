"""MapleStory Classic World news from Nexon's public news feed: patch notes, events,
maintenance and Cash Shop updates, as they are posted.

Same feed as crates.py (g.nexonstatic.com, robots.txt allows all paths). Going easy:
- the news index (one small JSON request) is checked at most once an hour;
- each post's text is read once, 2 s apart, back to Classic World's first posts (May 2025;
  about 60 posts in all, so the one-time catch-up is about a minute);
- only the title, date, category, Nexon's own one-line summary, the item names a post
  mentions and crate sale windows are kept, never whole posts.

Used for the Events list (the model's news inputs) and the crate life cycle (is an
item's crate on sale now, and since when). Functions only.
"""
import re
import time
from datetime import datetime, timedelta, timezone

import crates

INDEX_EVERY = timedelta(hours=1)
READ_DAYS = 730                   # read every Classic post once (the feed starts May 2025)
READ_MAX = 40                     # at most this many post texts per refresh
PAUSE = crates.PAUSE
SITE = "https://www.nexon.com/maplestory/news/{category}/{id}"
UTC_LINE = re.compile(r"^UTC:", re.I)
EXTENDED = re.compile(r"extended until\s+(.+?)(?:\.|$)", re.I)
MONTHS = {m: n for n, m in enumerate(["january", "february", "march", "april", "may", "june",
                                      "july", "august", "september", "october", "november",
                                      "december"], 1)}
DATE = re.compile(r"(?:[A-Za-z]+day,?\s*)?([A-Za-z]+)\.?\s+(\d{1,2})(?:,\s*(\d{4}))?"
                  r"(?:\s*\(End of Maintenance\))?(?:\s+(\d{1,2}):(\d{2})\s*([AP]M))?", re.I)


def utc_now():
    return datetime.now(timezone.utc)


def is_classic(entry):
    return bool(entry.get("isMSCW"))


def url_of(post_id, category):
    return SITE.format(category=category or "general", id=post_id)


def parse_date(text, year):
    """'Wednesday, December 16 8:00 AM' -> 'YYYY-MM-DD HH:MM' (no time: 00:00), with the
    year given unless the text names one. None if no date."""
    for match in DATE.finditer(text or ""):
        month = MONTHS.get(match.group(1).lower())
        if not month:
            continue
        day, hour, minute = int(match.group(2)), 0, 0
        if match.group(4):
            hour, minute = int(match.group(4)) % 12, int(match.group(5))
            hour += 12 if match.group(6).upper() == "PM" else 0
        try:
            return datetime(int(match.group(3) or year), month, day, hour, minute)
        except ValueError:
            return None
    return None


def sale_window(lines, year):
    """(starts, ends) from the lines above a crate's list: its 'UTC: start - end' line
    (which can wrap onto the next line) and any 'extended until ...' note."""
    starts = ends = None
    for i, line in enumerate(lines):
        if UTC_LINE.match(line):
            text = line[4:]
            if text.rstrip().endswith("-") and i + 1 < len(lines):
                text += " " + lines[i + 1]
            left, _, right = text.partition(" - ")
            starts = parse_date(left, year)
            ends = parse_date(right, starts.year if starts else year)
            if starts and ends and ends < starts:
                ends = ends.replace(year=ends.year + 1)
        extended = EXTENDED.search(line)
        if extended:
            ends = parse_date(extended.group(1), year) or ends
            if ends and ends.hour == 0:
                ends = ends.replace(hour=7, minute=59)     # Cash Shop days end 7:59 AM UTC
    return starts, ends


def parse_runs(body, post_date, known):
    """[(crate, starts, ends, [items])] from one Cash Shop update post."""
    lines = crates.lines_of(body)
    year = int((post_date or "2026")[:4])
    runs = []
    for i, line in enumerate(lines):
        if not crates.START.search(line):
            continue
        name = next((lines[k] for k in range(i - 1, max(i - 4, -1), -1)
                     if re.search(r"crate|box", lines[k], re.I)), None)
        if name is None:
            continue
        starts, ends = sale_window(lines[max(i - 15, 0):i], year)
        items = (crates.parse_post("\n".join(f"<p>{line}</p>" for line in lines[i - 1:]),
                                   known).get(name.strip()) or [])
        runs.append((name.strip(), starts, ends, items))
    return runs


def stamp(moment):
    return moment.strftime("%Y-%m-%d %H:%M") if moment else None


def refresh(con, known, opener=None, now=None, sleep=time.sleep, last_index=None,
            stop=None):
    """Check the news index (if an hour has passed since last_index), store new Classic
    posts, then read the text of unread recent posts once each for item names and crate
    sale windows. Returns {"checked": bool, "new": [titles], "read": n, "errors": []}."""
    now = now or utc_now()
    result = {"checked": False, "new": [], "read": 0, "errors": []}
    if last_index is None or now - last_index >= INDEX_EVERY:
        try:
            index = crates.get_json(crates.INDEX_URL, opener)
            result["checked"] = True
            with con:
                for e in index:
                    if not is_classic(e) or not e.get("id"):
                        continue
                    done = con.execute("INSERT OR IGNORE INTO news (id, at, category, title, "
                                       "summary, url, seen_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                       (int(e["id"]), (e.get("liveDate") or "")[:16].replace(
                                           "T", " "), e.get("category"), e.get("name"),
                                        (e.get("summary") or "")[:300],
                                        url_of(e["id"], e.get("category")),
                                        stamp(now)))
                    if done.rowcount:
                        result["new"].append(e.get("name"))
        except Exception as error:
            result["errors"].append(f"news index: {error}")
    since = stamp(now - timedelta(days=READ_DAYS))
    unread = con.execute("SELECT id, at, category FROM news WHERE read_at IS NULL AND at >= ? "
                         "ORDER BY at DESC LIMIT ?", (since, READ_MAX)).fetchall()
    for n, (post_id, at, category) in enumerate(unread):
        if stop and stop():
            break
        if n:
            sleep(PAUSE)
        try:
            body = crates.get_json(crates.POST_URL.format(id=post_id), opener).get("body") or ""
        except Exception as error:
            result["errors"].append(f"news {post_id}: {error}")
            continue
        names = set()
        with con:
            if category == "sale":
                for crate, starts, ends, items in parse_runs(body, at, known):
                    con.execute("INSERT OR REPLACE INTO crate_runs (crate, post_id, starts, ends) "
                                "VALUES (?, ?, ?, ?)", (crate, post_id, stamp(starts), stamp(ends)))
                    names.update(items)
            else:                   # one-word names ("Orange") match ordinary words
                names.update(crates.find_names("\n".join(crates.lines_of(body)),
                                               {n for n in known if " " in n.strip()}))
            con.executemany("INSERT OR IGNORE INTO news_items (news_id, name) VALUES (?, ?)",
                            [(post_id, name) for name in names])
            con.execute("UPDATE news SET read_at = ? WHERE id = ?", (stamp(now), post_id))
        result["read"] += 1
    return result


def recent(con, days=30, now=None):
    """[{id, at, category, title, summary, url, items}] newest first."""
    since = stamp((now or utc_now()) - timedelta(days=days))
    rows = []
    for r in con.execute("SELECT * FROM news WHERE at >= ? ORDER BY at DESC", (since,)):
        r = dict(r)
        r["items"] = [x[0] for x in con.execute(
            "SELECT name FROM news_items WHERE news_id = ? ORDER BY name", (r["id"],))]
        rows.append(r)
    return rows


def crate_state(con, now=None):
    """{crate: {"on_sale": bool, "first": first start, "last_end": latest end}} from
    the stored sale windows."""
    now_text = stamp(now or utc_now())
    out = {}
    for crate, starts, ends in con.execute("SELECT crate, starts, ends FROM crate_runs "
                                           "ORDER BY starts"):
        entry = out.setdefault(crate, {"on_sale": False, "first": starts, "last_end": ends})
        if starts and (entry["first"] is None or starts < entry["first"]):
            entry["first"] = starts
        if ends and (entry["last_end"] is None or ends > entry["last_end"]):
            entry["last_end"] = ends
        if starts and ends and starts <= now_text <= ends:
            entry["on_sale"] = True
    return out
