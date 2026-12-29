"""
Item-name list for the MapleStory inventory manager: checks names against the
OSMS Data Explorer public dataset of MapleStory Classic World items.

    Data from OSMS Data Explorer (https://osmsdataexplorer.com), CC BY 4.0
    (item names are (c) Nexon; this app is unofficial)

What it does (see NAMES-PLAN.md):
  - refresh(): download items.json and cash_shop.json only when meta.json says
    they changed (sha256). Offline or failing: keep the last copy.
  - check_name(): "listed", "listed_gender" (the game adds " (M)"/" (F)" to
    gendered equips) or "not_listed". A name that isn't listed is never
    refused: new NX items appear in the game before they reach the list.
  - read_with_list() (option A): when the reader finds more than one spelling
    and exactly one is a listed name, take that one.
  - fitting_names() (option B): listed names that fit a name picture with
    up to 2 letters the reader doesn't know yet, as suggestions for typing.

Network: one small request (meta.json) per refresh, plus ~1.5 MB when a file
changed. Nothing about the user is sent. Functions only.
"""

import hashlib
import json
import urllib.request
from pathlib import Path

import tooltip_reader as tr

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data" / "osms"
BASE_URL = "https://osmsdataexplorer.com/data/api/v1/"
FILES = ("items.json", "cash_shop.json")
CREDIT = "Data from OSMS Data Explorer (https://osmsdataexplorer.com), CC BY 4.0"
USER_AGENT = "maple-inventory/1 (personal inventory app)"
TIMEOUT_SECONDS = 20
CASH_TABS = ("Deco", "Cash")
GENDER_SUFFIX = {" (M)": "male", " (F)": "female"}
MAX_UNKNOWN = 2
MAX_SUGGESTIONS = 8


# ---------- Download ----------
def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.read()


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def write_atomic(path, data):
    temp = path.with_suffix(path.suffix + ".part")
    temp.write_bytes(data)
    temp.replace(path)


def refresh(folder=DATA_DIR):
    """Bring the local copy up to date. Returns a list of report lines;
    never raises for network problems (the old copy stays usable)."""
    folder.mkdir(parents=True, exist_ok=True)
    try:
        meta_bytes = fetch(BASE_URL + "meta.json")
        meta = json.loads(meta_bytes)
    except Exception as error:                     # offline, site down, bad JSON
        return [f"name list: update check failed ({error}); using the saved copy"]
    report = []
    for name in FILES:
        want = meta.get("files", {}).get(name, {}).get("sha256")
        path = folder / name
        if want and sha256_of(path) == want:
            continue
        try:
            data = fetch(BASE_URL + name)
            json.loads(data)                       # must parse before it replaces the old copy
        except Exception as error:
            report.append(f"name list: {name} download failed ({error})")
            continue
        if want and hashlib.sha256(data).hexdigest() != want:
            report.append(f"name list: {name} didn't match meta.json; kept the old copy")
            continue
        write_atomic(path, data)
        report.append(f"name list: {name} updated")
    write_atomic(folder / "meta.json", meta_bytes)
    report.append(f"name list: data from {meta.get('data_updated_at', '?')}"
                  + ("" if len(report) else " (no changes)"))
    return report


# ---------- Loading and checking ----------
def clean(name):
    return " ".join(name.split())


def load_names(folder=DATA_DIR):
    """Index of listed names, or None if there is no local copy yet.
    {"by_name": {name: [record]}, "cash": [names], "items": [names], "updated": text}"""
    by_name, groups = {}, {"cash": set(), "items": set()}
    found = False
    for file_name, source, id_key in (("cash_shop.json", "cash", "item_id"),
                                      ("items.json", "items", "id")):
        path = folder / file_name
        if not path.exists():
            continue
        found = True
        for record in json.loads(path.read_text(encoding="utf-8")):
            name = clean(record.get("name") or "")
            if not name:
                continue
            by_name.setdefault(name, []).append({
                "id": record.get(id_key), "source": source,
                "gender": record.get("gender"), "category": record.get("category")})
            groups[source].add(name)
    if not found:
        return None
    updated = None
    meta = folder / "meta.json"
    if meta.exists():
        updated = json.loads(meta.read_text(encoding="utf-8")).get("data_updated_at")
    return {"by_name": by_name, "cash": sorted(groups["cash"]),
            "items": sorted(groups["items"]), "updated": updated}


def pick_record(records, tab):
    """Prefer a Cash Shop record for the Deco/Cash tabs, a regular item otherwise."""
    want = "cash" if tab in CASH_TABS else "items"
    return sorted(records, key=lambda r: (r["source"] != want, r["id"] or 0))[0]


def check_name(names, text, tab=None):
    """("listed" | "listed_gender" | "not_listed" | "no_list", game item id or None)."""
    if names is None:
        return "no_list", None
    text = clean(text or "")
    if text in names["by_name"]:
        return "listed", pick_record(names["by_name"][text], tab)["id"]
    for suffix, gender in GENDER_SUFFIX.items():
        if text.endswith(suffix):
            records = [r for r in names["by_name"].get(text[:-len(suffix)], ())
                       if r["gender"] == gender]
            if records:
                return "listed_gender", pick_record(records, tab)["id"]
    return "not_listed", None


def is_listed(names, text, tab=None):
    return check_name(names, text, tab)[0] in ("listed", "listed_gender")


def names_for_tab(names, tab):
    """Listed names to try for a tab, gendered equips with their (M)/(F) added."""
    if names is None:
        return []
    if tab in CASH_TABS:
        return names["cash"]
    if "items_shown" not in names:                 # cache: names as the tooltip shows them
        shown = []
        for name in names["items"]:
            genders = {r["gender"] for r in names["by_name"][name] if r["source"] == "items"}
            shown.append(name)
            shown += [name + s for s, g in GENDER_SUFFIX.items() if g in genders]
        names["items_shown"] = shown
    return names["items_shown"]


# ---------- Using the list while reading ----------
# Letters this font draws the same way (seen: capital I and small l, Dec 29).
LOOKALIKES = {"l": "I", "I": "l"}
MAX_LOOKALIKE_SWAPS = 6


def as_lines(title):
    """A title is a list of line bands; a single band is accepted too."""
    return list(title) if isinstance(title, (list, tuple)) else [title]


def word_splits(words, parts):
    """Every way to cut a word list into `parts` non-empty consecutive pieces."""
    if parts == 1:
        yield [words]
        return
    for i in range(1, len(words) - parts + 2):
        for tail in word_splits(words[i:], parts - 1):
            yield [words[:i]] + tail


def line_texts(lines, name, model, max_unknown):
    """Each way of splitting `name` over the title lines that fits: [[line text, ...]]."""
    if len(lines) == 1:
        return [[name]] if tr.name_fits(lines[0], name, model, max_unknown) else []
    words = name.split(" ")
    if len(words) < len(lines):
        return []
    found = []
    for parts in word_splits(words, len(lines)):
        texts = [" ".join(p) for p in parts]
        if all(tr.name_fits(band, t, model, max_unknown) for band, t in zip(lines, texts)):
            found.append(texts)
    return found


def lines_fit(lines, name, model, max_unknown):
    """Does `name` fit these title lines? For a wrapped title the name's words are
    split across the lines (every split is tried)."""
    return bool(line_texts(lines, name, model, max_unknown))


def save_typed_title(lines, name, model):
    """Keep a typed name as a learning sample. A wrapped title is saved line by
    line when exactly one split of the words fits; returns True if saved."""
    lines = as_lines(lines)
    if len(lines) == 1:
        tr.save_typed_sample(lines[0], name)
        return True
    texts = line_texts(lines, swap_to_known(name, model["letters"]), model, MAX_UNKNOWN + 1)
    if len(texts) != 1:
        return False
    words, start = name.split(" "), 0               # keep the typed spelling (I, not l)
    for band, text in zip(lines, texts[0]):
        count = len(text.split(" "))
        tr.save_typed_sample(band, " ".join(words[start:start + count]))
        start += count
    return True


def candidates(title, model, names, tab, max_unknown):
    """Listed names for this tab that fit the title. A quick first-letter check
    skips most names before the full check."""
    lines = as_lines(title)
    letters = model["letters"]
    band = lines[0]
    filled = band.any(axis=0)
    start = tr.first_ink(filled, 0)
    if start == band.shape[1]:
        return []
    first_ok = {ch for ch, bitmap in letters.items() if tr.matches_at(band, start, bitmap)}
    first_ok |= {LOOKALIKES[ch] for ch in first_ok if ch in LOOKALIKES}
    found = []
    for name in names_for_tab(names, tab):
        first = name[0]
        if first in letters and first not in first_ok:
            continue
        if lines_fit(lines, name, model, max_unknown) or lines_fit(
                lines, swap_to_known(name, letters), model, max_unknown):
            found.append(name)
    return found


def swap_to_known(name, letters):
    """Write a lookalike letter the reader doesn't know with the one it does (I -> l)."""
    return "".join(LOOKALIKES[c] if c not in letters and LOOKALIKES.get(c) in letters else c
                   for c in name)


def lookalike_variants(text):
    """Spellings of text with lookalike letters swapped (I <-> l), text excluded."""
    spots = [i for i, c in enumerate(text) if c in LOOKALIKES][:MAX_LOOKALIKE_SWAPS]
    variants = set()
    for mask in range(1, 2 ** len(spots)):
        chars = list(text)
        for bit, i in enumerate(spots):
            if mask >> bit & 1:
                chars[i] = LOOKALIKES[chars[i]]
        variants.add("".join(chars))
    return variants


def read_with_list(title, model, names, tab):
    """Option A. (name, how): how is "read" (the reader alone), "list" (the
    reader saw more than one spelling and exactly one is listed, or its reading
    isn't listed but exactly one I/l lookalike spelling is) or None."""
    lines = as_lines(title)
    name = tr.read_lines(lines, model)
    if name is not None:
        if names is None or is_listed(names, name, tab):
            return name, "read"
        listed = [v for v in lookalike_variants(name) if is_listed(names, v, tab)]
        return (listed[0], "list") if len(listed) == 1 else (name, "read")
    if names is None:
        return None, None
    found = candidates(lines, model, names, tab, max_unknown=0)
    if len(found) == 1:
        return found[0], "list"
    return None, None


def fitting_names(title, model, names, tab, max_unknown=MAX_UNKNOWN):
    """Option B: listed names that fit an unread band, letting up to
    `max_unknown` letters be ones the reader hasn't learned. Fewest unknown
    letters first; at most MAX_SUGGESTIONS."""
    if names is None:
        return []
    for allowed in range(max_unknown + 1):         # stop at the smallest number that fits
        found = candidates(title, model, names, tab, allowed)
        if found:
            return found[:MAX_SUGGESTIONS]
    return []
