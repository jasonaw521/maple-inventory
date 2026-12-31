"""Cash Shop crates, what they give and at what rates, from Nexon's own Classic
World news.

Nexon's news pages load their text from a public JSON feed on its CDN
(g.nexonstatic.com, the address the site's own script uses; robots.txt allows
all paths). Each Classic World Cash Shop update post names its crates and lists
what each can give ("contains one random ... item from the below list"), and
links a separate rates post ("See all the reward rates for this item here"): a
table of item name and rate.

Going easy: the news index is read at most once a day, each update post and each
rates post only once (kept in crates_cache.json, local and gitignored). Requests
are made one at a time, 2 s apart, on demand, with the app's plain User-Agent.
Only crate names, item names, rates and dates are kept, never whole posts.

Prices of the crates themselves come from Cozy / mesos.watch like any item.
"""
import html
import json
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from market import USER_AGENT

BASE = "https://g.nexonstatic.com/maplestory/cms/v1"
INDEX_URL = BASE + "/news"
POST_URL = BASE + "/news/{id}"
RATES_URL = BASE + "/general-posts/{id}"          # "See all the reward rates for this item here"
RATES_LINK = re.compile(r"reward rates[^<]{0,80}<a [^>]*href=\"[^\"]*/general-post/(\d+)", re.I)
RATE_CELL = re.compile(r"^(\d+(?:\.\d+)?)\s*%$")
SITE_POST = "https://www.nexon.com/maplestory/news/sale/{id}"
CACHE_FILE = Path(__file__).with_name("crates_cache.json")
INDEX_EVERY = timedelta(days=1)
PAUSE = 2.0                       # seconds between post requests
CREDIT = "Crate lists from Nexon's MapleStory Classic World news"
START = re.compile(r"contains one random .*?(?:from the below list|following)", re.I)
END = re.compile(r"^(UTC:|PDT:|PST:|Available in Classic World|Price \(\d+\)|Duration:)", re.I)


def utc_now():
    return datetime.now(timezone.utc)


def get_json(url, opener=None):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Accept": "application/json"})
    with (opener or urllib.request.urlopen)(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def load_cache(path=CACHE_FILE):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"index_at": None, "posts": {}}


def save_cache(cache, path=CACHE_FILE):
    Path(path).write_text(json.dumps(cache, indent=1), encoding="utf-8")


def is_cash_shop_post(entry):
    """A Classic World Cash Shop update post in the news index."""
    name = (entry.get("name") or "").lower()
    return bool(entry.get("isMSCW")) and "cash shop update" in name


def lines_of(body):
    """The post's HTML body as plain text lines."""
    text = html.unescape(re.sub(r"<[^>]+>", "\n", body or ""))
    return [line.strip() for line in text.split("\n") if line.strip()]


def find_names(text, known):
    """Known item names that appear in the text, longest first (so 'Santa Hat'
    isn't also counted inside 'Santa Hat Deluxe'), in order of appearance."""
    found, taken = [], []
    for name in sorted(known, key=len, reverse=True):
        if len(name) < 4:
            continue
        first = None
        for match in re.finditer(r"(?<![\w'])" + re.escape(name) + r"(?![\w'])", text):
            span = match.span()
            if not any(a < span[1] and span[0] < b for a, b in taken):
                taken.append(span)              # every mention blocks shorter names inside it
                first = span[0] if first is None else first
        if first is not None:
            found.append((first, name))
    return [name for _, name in sorted(found)]


def parse_post(body, known):
    """{crate name: [item names]} from one update post. A crate's list starts at
    'contains one random ... from the below list' (the crate's name is the line
    just before) and runs to the next item's date or price lines."""
    lines = lines_of(body)
    crates = {}
    for i, line in enumerate(lines):
        if not START.search(line):
            continue
        name = next((lines[k] for k in range(i - 1, max(i - 4, -1), -1)
                     if re.search(r"crate|box", lines[k], re.I)), None)
        if name is None:
            continue
        section = []
        for following in lines[i + 1:]:
            if START.search(following):
                break
            if END.match(following):
                section = section[:-1]      # the line before is the next item's title
                break
            section.append(following)
        items = find_names("\n".join(section), known)
        if items:
            crates[name.strip()] = items
    return crates


def parse_rates(body):
    """[(item name, rate %)] from a rates post's table rows (Item Name | Rate)."""
    rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body or "", re.S | re.I):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)]
        if len(cells) >= 2 and RATE_CELL.match(cells[-1]) and cells[0]:
            rows.append((cells[0], float(RATE_CELL.match(cells[-1]).group(1))))
    return rows


def refresh(cache, known, opener=None, now=None, stop=None, sleep=time.sleep):
    """Bring the cache up to date: the index at most once a day, then every Cash
    Shop update post not read yet (one request each, PAUSE apart). Re-parses all
    kept posts with the current known names. Returns {"fetched": n, "errors": []}."""
    now = now or utc_now()
    result = {"fetched": 0, "errors": []}
    last = cache.get("index_at")
    if not last or now - datetime.fromisoformat(last) >= INDEX_EVERY:
        try:
            index = get_json(INDEX_URL, opener)
            cache["index"] = [{"id": e.get("id"), "name": e.get("name"),
                               "date": (e.get("liveDate") or "")[:10]}
                              for e in index if is_cash_shop_post(e)]
            cache["index_at"] = now.isoformat()
        except Exception as error:
            result["errors"].append(f"news index: {error}")
    posts = cache.setdefault("posts", {})
    rates = cache.setdefault("rates", {})

    def fetch(url):
        if result["fetched"]:
            sleep(PAUSE)
        result["fetched"] += 1
        return get_json(url, opener)

    for entry in cache.get("index") or []:
        if stop and stop():
            break
        key = str(entry["id"])
        if key in posts and posts[key].get("rate_ids") is not None:
            continue
        try:
            data = fetch(POST_URL.format(id=entry["id"]))
            # keep only the crate sections' text and the rates links, not the whole post
            lines = lines_of(data.get("body"))
            keep = [i for i, line in enumerate(lines) if START.search(line)]
            kept = []
            for i in keep:
                kept += lines[max(i - 3, 0): i + 80]
            posts[key] = {"name": entry["name"], "date": entry["date"], "body_lines": kept,
                          "rate_ids": sorted(set(RATES_LINK.findall(data.get("body") or "")))}
        except Exception as error:
            result["errors"].append(f"{entry.get('name')}: {error}")
    for key, post in list(posts.items()):
        for rate_id in post.get("rate_ids") or []:
            if stop and stop():
                return result
            if rate_id in rates:
                continue
            try:
                data = fetch(RATES_URL.format(id=rate_id))
                rates[rate_id] = {"name": data.get("name") or "", "date": post.get("date"),
                                  "rows": parse_rates(data.get("body"))}
            except Exception as error:
                result["errors"].append(f"rates {rate_id}: {error}")
    return result


def crate_lists(cache, known):
    """{crate name: {"items": [names], "date": first post date, "post": id, "url"}}
    from the kept posts. A crate sold again later keeps its first date and gains
    any new items."""
    crates = {}
    for key, post in sorted((cache.get("posts") or {}).items(),
                            key=lambda kv: kv[1].get("date") or ""):
        body = "\n".join(f"<p>{html.escape(line)}</p>" for line in post.get("body_lines") or [])
        for name, items in parse_post(body, known).items():
            entry = crates.setdefault(name, {"items": [], "date": post.get("date"),
                                             "post": key, "url": SITE_POST.format(id=key)})
            entry["items"] += [i for i in items if i not in entry["items"]]
    # Official rates: the latest rates post per crate ("<crate> Rates") gives the current
    # list and each item's chance.
    for rate_id, post in sorted((cache.get("rates") or {}).items(),
                                key=lambda kv: kv[1].get("date") or ""):
        name = re.sub(r"\s*Rates\s*$", "", post.get("name") or "").strip()
        if name not in crates and post.get("rows") and re.search(r"crate|box", name, re.I):
            crates[name] = {"items": [], "date": post.get("date"), "post": None,  # rates only
                            "url": f"https://www.nexon.com/maplestory/general-post/{rate_id}"}
        if name in crates and post.get("rows"):
            crates[name]["rates"] = {item: rate for item, rate in post["rows"]}
            crates[name]["rates_url"] = f"https://www.nexon.com/maplestory/general-post/{rate_id}"
            crates[name]["items"] += [i for i, _ in post["rows"] if i not in crates[name]["items"]]
    return crates


def known_equips(names_index, cozy_rows=()):
    """Item names a crate can give: equipment (game id below 2,000,000) from the
    item-name list and Cozy's items. Leaves out stamps, food and other words that
    are also item names (Aurora Stamp, Apple, Chocolate)."""
    known = set()
    for name, records in ((names_index or {}).get("by_name") or {}).items():
        if any(r.get("id") and int(r["id"]) < 2_000_000 for r in records):
            known.add(name)
    for row in cozy_rows:
        if row.get("game_id") and int(row["game_id"]) < 2_000_000 and row.get("name"):
            known.add(row["name"])
    return known


def crate_for(name, crates, first_seen=None):
    """The crate an item most likely came from: the only crate listing it, else
    the latest crate released on or before the day it was first seen, else the
    latest. None if no crate lists it."""
    having = [(c["date"] or "", crate) for crate, c in crates.items() if name in c["items"]]
    if not having:
        return None
    if len(having) == 1:
        return having[0][1]
    having.sort()
    if first_seen:
        before = [crate for date, crate in having if date <= first_seen[:10]]
        if before:
            return before[-1]
    return having[-1][1]
