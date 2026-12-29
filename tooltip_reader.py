"""
Tooltip reader for the MapleStory inventory manager.

Reads the hovered item's name from a screen picture by matching the game's
pixel font against one exact picture per letter, and checking every gap
between letters against the font's learned spacing. Anything it can't match
exactly, or that could be read two ways, returns None instead of a guess.

How a name is found (measured on 1920x1080 windowed frames, Dec 29, 2026):
  - The name line starts with a cyan dot, colour #55ccff, in a 5x5 diamond
    (rows of 1-3-5-3-1 pixels). Its top-left sits about cursor + (11, 35).
    Same in the Deco and Use tabs.
  - The name is pure white text starting just right of the dot. Capitals are
    10 rows tall, descenders go 3 rows lower.
  - Some letters touch (e.g. "tt"); some have a 1-column gap inside (K, h).
  - Gaps: the empty columns between two letters = right[first] + left[second],
    plus `space` when there is a space between them. A fixed "5 columns = space"
    rule is wrong: "Ancient Tree" has a narrow gap because T's bar reaches left.
  - A second "equipped item" tooltip appears to the right; it is ignored by
    stopping at the first wide empty gap after the name.

A "model" is a plain dict:
  {"letters": {letter: bitmap}, "right": {letter: float},
   "left": {letter: float}, "space": float or None}

Functions only, no classes. Needs: pillow, numpy.
"""

import json
from pathlib import Path

import numpy as np
from PIL import Image

# ---------- Settings ----------
DOT_COLOUR = (0x55, 0xCC, 0xFF)
DOT_OFFSET = (11, 35)        # dot top-left relative to the cursor tip
DOT_SEARCH = 8               # pixels of slack around DOT_OFFSET
DOT_SHAPE = np.array([       # exact pixels of the dot, 5x5
    [0, 0, 1, 0, 0],
    [0, 1, 1, 1, 0],
    [1, 1, 1, 1, 1],
    [0, 1, 1, 1, 0],
    [0, 0, 1, 0, 0],
], dtype=bool)
BAND_TOP = -3                # name band rows, relative to the dot's top row
BAND_BOTTOM = 12             # exclusive
BAND_HEIGHT = BAND_BOTTOM - BAND_TOP
TEXT_START = 6               # name band starts this many columns right of the dot
MAX_NAME_WIDTH = 330
WHITE_MIN = 230              # every channel at least this = name pixel. Name text is 255 and its
                             # shading stays <= 219 (no pixel 220-249 in 172 recorded frames);
                             # 230 also keeps text tinted by an item's sparkle effect (247,246,255,
                             # Dark Seraphim, Dec 29)
END_GAP = 12                 # empty columns at least this wide = end of the name
WORD_GAP = 5                 # while learning only: rough word split, checked against labels
SURE_GAP = 2                 # while learning: a gap this wide is always between letters

GLYPHS_FILE = Path(__file__).resolve().parent / "glyphs" / "glyphs.json"
TYPED_FILE = Path(__file__).resolve().parent / "glyphs" / "typed.json"
RECORDINGS = Path(__file__).resolve().parent / "recordings"


# ---------- Loading ----------
def load_rgb(path):
    """Picture file -> numpy array (height, width, 3) of uint8."""
    return np.asarray(Image.open(path).convert("RGB"))


# ---------- Finding the name ----------
def find_dot(rgb, cursor):
    """Top-left (x, y) of the name dot near the cursor, or None.

    cursor is in the picture's own coordinates."""
    cyan = np.all(rgb == DOT_COLOUR, axis=2)
    want_x, want_y = cursor[0] + DOT_OFFSET[0], cursor[1] + DOT_OFFSET[1]
    best = None
    for y in range(want_y - DOT_SEARCH, want_y + DOT_SEARCH + 1):
        for x in range(want_x - DOT_SEARCH, want_x + DOT_SEARCH + 1):
            if y < 0 or x < 0 or y + 5 > rgb.shape[0] or x + 5 > rgb.shape[1]:
                continue
            if np.array_equal(cyan[y:y + 5, x:x + 5] & DOT_SHAPE, DOT_SHAPE):
                distance = abs(x - want_x) + abs(y - want_y)
                if best is None or distance < best[0]:
                    best = (distance, x, y)
    return None if best is None else (best[1], best[2])


def column_runs(filled):
    """[(start, end_exclusive), ...] of consecutive True values."""
    runs, start = [], None
    for i, value in enumerate(filled):
        if value and start is None:
            start = i
        elif not value and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(filled)))
    return runs


def name_band(rgb, dot):
    """Boolean picture of the name's white pixels, cut at the end of the name.
    Returns None if there is no text next to the dot."""
    x, y = dot
    top, bottom = y + BAND_TOP, y + BAND_BOTTOM
    left = x + TEXT_START
    right = min(left + MAX_NAME_WIDTH, rgb.shape[1])
    if top < 0 or bottom > rgb.shape[0] or left >= right:
        return None
    white = np.all(rgb[top:bottom, left:right] >= WHITE_MIN, axis=2)
    runs = column_runs(white.any(axis=0))
    if not runs or runs[0][0] > END_GAP:
        return None
    end = runs[0][1]
    for start, stop in runs[1:]:
        if start - end >= END_GAP:
            break
        end = stop
    return white[:, runs[0][0]:end]


def split_at_gaps(band, min_gap):
    """Band -> list of pieces, split where min_gap or more empty columns appear."""
    runs = column_runs(band.any(axis=0))
    pieces, first = [], 0
    for i in range(1, len(runs)):
        if runs[i][0] - runs[i - 1][1] >= min_gap:
            pieces.append(band[:, runs[first][0]:runs[i - 1][1]])
            first = i
    if runs:
        pieces.append(band[:, runs[first][0]:runs[-1][1]])
    return pieces


def trim(bitmap):
    """Drop empty columns on both sides."""
    filled = np.flatnonzero(bitmap.any(axis=0))
    if filled.size == 0:
        return bitmap[:, :0]
    return bitmap[:, filled[0]:filled[-1] + 1]


def first_ink(filled, start):
    """First filled column at or after start (len(filled) if none)."""
    rest = np.flatnonzero(filled[start:])
    return start + rest[0] if rest.size else len(filled)


def last_ink_end(filled, end):
    """One past the last filled column before end (0 if none)."""
    before = np.flatnonzero(filled[:end])
    return before[-1] + 1 if before.size else 0


# ---------- Model storage ----------
def empty_model():
    return {"letters": {}, "right": {}, "left": {}, "space": None}


def bitmap_key(bitmap):
    """Text form of a letter picture: 'width:hexbits'."""
    return f"{bitmap.shape[1]}:{np.packbits(bitmap.flatten()).tobytes().hex()}"


def key_to_bitmap(key):
    width, bits = key.split(":")
    width = int(width)
    flat = np.unpackbits(np.frombuffer(bytes.fromhex(bits), dtype=np.uint8))
    return flat[:BAND_HEIGHT * width].reshape(BAND_HEIGHT, width).astype(bool)


def load_glyphs(path=GLYPHS_FILE):
    """The saved model, or an empty one."""
    path = Path(path)
    if not path.exists():
        return empty_model()
    stored = json.loads(path.read_text(encoding="utf-8"))
    if "letters" not in stored:                     # first format: letters only
        stored = {"letters": stored}
    model = empty_model()
    model["letters"] = {k: key_to_bitmap(v) for k, v in stored["letters"].items()}
    for part in ("right", "left", "space"):
        if part in stored:
            model[part] = stored[part]
    return model


def save_glyphs(model, path=GLYPHS_FILE):
    """Save the model as JSON, plus a PNG sheet of the letters to check by eye."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    letters = model["letters"]
    stored = {
        "letters": {k: bitmap_key(letters[k]) for k in sorted(letters)},
        "right": {k: round(v, 3) for k, v in sorted(model["right"].items())},
        "left": {k: round(v, 3) for k, v in sorted(model["left"].items())},
        "space": None if model["space"] is None else round(model["space"], 3),
    }
    path.write_text(json.dumps(stored, indent=1), encoding="utf-8")
    save_glyph_sheet(letters, path.with_suffix(".png"))


def save_glyph_sheet(letters, path, scale=4):
    from PIL import ImageDraw
    cell_w, cell_h = 16 * scale, (BAND_HEIGHT + 2) * scale
    per_row = 13
    names = sorted(letters)
    rows = max(1, (len(names) + per_row - 1) // per_row)
    sheet = Image.new("RGB", (per_row * cell_w, rows * (cell_h + 14)), (40, 40, 70))
    draw = ImageDraw.Draw(sheet)
    for i, letter in enumerate(names):
        bitmap = letters[letter]
        tile = Image.fromarray((bitmap * 255).astype(np.uint8)).resize(
            (bitmap.shape[1] * scale, BAND_HEIGHT * scale), Image.NEAREST)
        x, y = (i % per_row) * cell_w, (i // per_row) * (cell_h + 14)
        sheet.paste(tile, (x + 4, y + 4))
        draw.text((x + 4, y + cell_h), letter, fill=(255, 220, 80))
    sheet.save(path)


# ---------- Reading ----------
def matches_at(band, p, bitmap):
    w = bitmap.shape[1]
    return p + w <= band.shape[1] and np.array_equal(band[:, p:p + w], bitmap)


def gap_meaning(model, before, after, gap):
    """'' if gap is the normal gap between the two letters, ' ' if it is a
    space, None if it fits neither or the spacing isn't known yet."""
    if before not in model["right"] or after not in model["left"] or model["space"] is None:
        return None
    normal = round(model["right"][before] + model["left"][after])
    if gap == normal:
        return ""
    if gap == normal + round(model["space"]):
        return " "
    return None


def read_band(band, model):
    """Name text from a name band, or None if it can't be read exactly one way."""
    letters = model["letters"]
    filled = band.any(axis=0)
    width = band.shape[1]
    memo = {}

    def readings(end, before):        # up to 2 readings of the columns after `end`
        p = first_ink(filled, end)
        if p == width:
            return [""]
        if (p, before) not in memo:
            found = []
            for letter, bitmap in letters.items():
                if not matches_at(band, p, bitmap):
                    continue
                joint = "" if before is None else gap_meaning(model, before, letter, p - end)
                if joint is None:
                    continue
                for rest in readings(p + bitmap.shape[1], letter):
                    found.append(joint + letter + rest)
                    if len(found) > 1:
                        break
                if len(found) > 1:
                    break
            memo[(p, before)] = found
        return memo[(p, before)]

    found = readings(0, None)
    return found[0] if len(found) == 1 else None


def read_name(rgb, cursor, model):
    """Hovered item's name from one picture, or None."""
    title = find_title(rgb, cursor)
    return None if title is None else read_lines(title["lines"], model)


# ---------- The whole title: one line with a dot, or a wrapped centred title ----------
# Measured on Jason's screenshots (Dec 29): the tooltip's centre is 108 px right of the
# dot's left column; a long name wraps onto centred lines 15 px apart and has no dot;
# "Untradable" (orange, 255,170,0) is centred on the line below the name.
TOOLTIP_CENTRE = 108          # from the dot's left column
TITLE_PITCH = 15              # rows from one title line to the next
TITLE_HALF_WIDTH = 112        # text area half width
CLUSTER_GAP = 20              # empty columns that separate the title from other text
CENTRE_SLACK = 1.5            # wrapped lines share a centre within this
MAX_TITLE_LINES = 3
UNTRADABLE_FILE = Path(__file__).resolve().parent / "glyphs" / "untradable.json"
_cache = {}


def ink_top(letters):
    """Row (within a band) where the tallest letters start."""
    rows = [np.flatnonzero(b.any(axis=1)) for b in letters.values()]
    return min((r[0] for r in rows if r.size), default=1)


def centred_cluster(white, x0, want_centre, slack):
    """Columns of the run of text whose centre is nearest want_centre (runs are
    separated by CLUSTER_GAP empty columns). Returns (start, end, centre) in
    picture columns, or None if no run is centred within slack."""
    runs = column_runs(white.any(axis=0))
    if not runs:
        return None
    clusters, start, end = [], runs[0][0], runs[0][1]
    for s, e in runs[1:]:
        if s - end >= CLUSTER_GAP:
            clusters.append((start, end))
            start = s
        end = e
    clusters.append((start, end))
    best = min(clusters, key=lambda c: abs(x0 + (c[0] + c[1] - 1) / 2 - want_centre))
    centre = x0 + (best[0] + best[1] - 1) / 2
    if abs(centre - want_centre) > slack:
        return None
    return x0 + best[0], x0 + best[1], centre


def wrapped_title(rgb, cursor, white_all):
    """Centred title lines (no dot) near the cursor: (lines, centre, last top) or None."""
    guess_x = cursor[0] + DOT_OFFSET[0] + TOOLTIP_CENTRE
    guess_top = cursor[1] + DOT_OFFSET[1] + BAND_TOP
    x0 = max(int(guess_x - TITLE_HALF_WIDTH - DOT_SEARCH), 0)
    x1 = min(int(guess_x + TITLE_HALF_WIDTH + DOT_SEARCH), rgb.shape[1])
    if x1 - x0 < 2 * TITLE_HALF_WIDTH // 2:
        return None
    if "ink_top" not in _cache:
        _cache["ink_top"] = ink_top(load_glyphs()["letters"]) if GLYPHS_FILE.exists() else 1
    rise = _cache["ink_top"]
    top = None
    for t in range(max(guess_top - DOT_SEARCH, 0),
                   min(guess_top + DOT_SEARCH + 1, rgb.shape[0] - BAND_HEIGHT)):
        found = centred_cluster(white_all[t:t + BAND_HEIGHT, x0:x1], x0, guess_x, DOT_SEARCH)
        if found is None:
            continue
        rows = np.flatnonzero(white_all[t:t + BAND_HEIGHT, found[0]:found[1]].any(axis=1))
        if rows.size and rows[0] == rise:        # the line's letters start where letters start
            top = t
            break
    if top is None:
        return None
    lines, centre = [], None
    for n in range(MAX_TITLE_LINES):
        t = top + n * TITLE_PITCH
        if t < 0 or t + BAND_HEIGHT > rgb.shape[0]:
            break
        block = white_all[t:t + BAND_HEIGHT, x0:x1]
        found = centred_cluster(block, x0, guess_x if centre is None else centre,
                                DOT_SEARCH if centre is None else CENTRE_SLACK)
        if found is None:
            break
        start, end, c = found
        centre = c if centre is None else centre
        lines.append(white_all[t:t + BAND_HEIGHT, start:end])
    if len(lines) < 2:                     # a dotless title has only been seen wrapped
        return None
    return lines, centre, top + (len(lines) - 1) * TITLE_PITCH


def untradable_template():
    if "untradable" not in _cache:
        data = {"rows": []}
        if UNTRADABLE_FILE.exists():
            import json
            data = json.loads(UNTRADABLE_FILE.read_text(encoding="utf-8"))
        rows = data["rows"]
        _cache["untradable"] = (np.array([[c == "#" for c in r] for r in rows], dtype=bool)
                                if rows else None)
    return _cache["untradable"]


def has_untradable(rgb, centre, last_top):
    """True if the orange 'Untradable' line is right below the title."""
    template = untradable_template()
    if template is None:
        return False
    h, w = template.shape
    top, bottom = last_top + TITLE_PITCH - 2, last_top + 2 * TITLE_PITCH + 2
    left = int(centre - TITLE_HALF_WIDTH)
    right = int(centre + TITLE_HALF_WIDTH)
    top, left = max(top, 0), max(left, 0)
    bottom, right = min(bottom, rgb.shape[0]), min(right, rgb.shape[1])
    orange = np.all(rgb[top:bottom, left:right] == (255, 170, 0), axis=2)
    if orange.sum() < template.sum():
        return False
    for y, x in zip(*np.nonzero(orange)):
        if y + h <= orange.shape[0] and x + w <= orange.shape[1] \
                and np.array_equal(orange[y:y + h, x:x + w], template):
            return True
    return False


def find_title(rgb, cursor, model=None):
    """The hovered item's title near the cursor, or None if there is no tooltip:
    {"lines": [band, ...], "dot": (x, y) or None, "untradable": bool}.
    One line next to the cyan dot, or (long names) 2-3 centred lines, no dot."""
    if model is not None:
        _cache["ink_top"] = ink_top(model["letters"])
    dot = find_dot(rgb, cursor)
    if dot is not None:
        band = name_band(rgb, dot)
        if band is None:
            return None
        lines, centre, last_top = [band], dot[0] + TOOLTIP_CENTRE, dot[1] + BAND_TOP
    else:
        white_all = np.all(rgb >= WHITE_MIN, axis=2)
        found = wrapped_title(rgb, cursor, white_all)
        if found is None:
            return None
        lines, centre, last_top = found
    return {"lines": lines, "dot": dot, "untradable": has_untradable(rgb, centre, last_top)}


def read_lines(lines, model):
    """Name from title lines (joined with spaces), or None if any line can't be read."""
    words = [read_band(band, model) for band in lines]
    return None if any(w is None for w in words) else " ".join(words)


def lines_to_band(lines):
    """Stack title lines into one picture (for showing it)."""
    width = max(b.shape[1] for b in lines)
    return np.vstack([np.pad(b, ((0, 0), (0, width - b.shape[1]))) for b in lines])


def same_title(a, b):
    """Two pictures show the same title (all lines identical)."""
    return (a is not None and b is not None and len(a["lines"]) == len(b["lines"])
            and all(x.shape == y.shape and np.array_equal(x, y)
                    for x, y in zip(a["lines"], b["lines"])))


def read_hover(rgb_a, cursor_a, rgb_b, cursor_b, model):
    """Name only if both pictures of a hover read the same, else None."""
    first = read_name(rgb_a, cursor_a, model)
    if first is None:
        return None
    return first if read_name(rgb_b, cursor_b, model) == first else None


# ---------- Checking a given name against a picture (for the item-name list) ----------
LOOSE_GAP = (0, 4)           # gap next to a letter the reader doesn't know yet
LOOSE_SPACE_GAP = (4, 9)     # the same, with a space
UNKNOWN_WIDTHS = range(1, 14)


def name_fits(band, name, model, max_unknown=0):
    """True if `name` could have drawn this name band. Letters the model knows
    must match their pictures exactly, with the learned spacing (where it is
    learned; next to a letter whose spacing isn't learned yet, gaps only need
    to look roughly right). Up to
    `max_unknown` letters the model doesn't know yet are allowed; each takes
    any width and the gaps next to it only need to look roughly right."""
    letters = model["letters"]
    chars = name.replace(" ", "")
    if sum(ch not in letters for ch in set(chars)) > max_unknown:
        return False
    if len(chars) - sum(ch not in letters for ch in chars) < 3:
        return False                                  # too little known to judge
    filled = band.any(axis=0)
    width = band.shape[1]
    seen = set()

    def gap_ok(prev, ch, gap, space):
        if prev is None:
            return True                               # start of the band
        if (prev in model["right"] and ch in model["left"] and model["space"] is not None
                and prev in letters and ch in letters):
            return gap_meaning(model, prev, ch, gap) == (" " if space else "")
        low, high = LOOSE_SPACE_GAP if space else LOOSE_GAP
        return low <= gap <= high

    def walk(col, i, prev, space):
        if (col, i, prev, space) in seen:
            return False
        seen.add((col, i, prev, space))
        if i == len(name):
            return first_ink(filled, col) == width
        ch = name[i]
        if ch == " ":
            return not space and prev is not None and walk(col, i + 1, prev, True)
        p = first_ink(filled, col)
        if p == width or not gap_ok(prev, ch, p - col, space):
            return False
        if ch in letters:
            bitmap = letters[ch]
            return matches_at(band, p, bitmap) and walk(p + bitmap.shape[1], i + 1, ch, False)
        for w in UNKNOWN_WIDTHS:                      # unknown letter: try each width
            if p + w <= width and filled[p + w - 1] and walk(p + w, i + 1, "\0", False):
                return True
        return False

    return walk(0, 0, None, False)


# ---------- Learning letter pictures from labelled names ----------
def learn_word(word, letters, known):
    """Try to learn new letter pictures from one labelled piece of text.
    Returns ("done", {new letters}), ("wait", None) or ("bad", reason)."""
    filled = word.any(axis=0)
    i, pos = 0, 0                                  # match known letters from the left
    while i < len(letters) and letters[i] in known:
        p = first_ink(filled, pos)
        if not matches_at(word, p, known[letters[i]]):
            break
        pos = p + known[letters[i]].shape[1]
        i += 1
    j, end = len(letters) - 1, word.shape[1]       # and from the right
    while j >= i and letters[j] in known:
        q = last_ink_end(filled, end)
        w = known[letters[j]].shape[1]
        if q - w < pos or not np.array_equal(word[:, q - w:q], known[letters[j]]):
            break
        end = q - w
        j -= 1
    middle = letters[i:j + 1]
    span = word[:, pos:end]
    if not middle:
        return ("done", {}) if not span.any() else ("bad", "leftover pixels")
    chunks = [trim(span)] if len(middle) == 1 else split_at_gaps(span, SURE_GAP)
    if len(chunks) != len(middle):
        return ("wait", None)
    new = {}
    for letter, chunk in zip(middle, chunks):
        seen = known.get(letter, new.get(letter))
        if seen is not None and not np.array_equal(seen, chunk):
            return ("wait", None) if letter in known else ("bad", f"two shapes for {letter!r}")
        new[letter] = chunk
    for letter, chunk in new.items():
        for other, bitmap in known.items():
            if other != letter and np.array_equal(bitmap, chunk):
                return ("bad", f"{letter!r} looks the same as {other!r}")
    return ("done", {k: v for k, v in new.items() if k not in known})


def learning_units(band, name):
    """Pieces of a labelled band to learn from: words when the rough word split
    agrees with the label, otherwise the whole name without its spaces."""
    words, labels = split_at_gaps(band, WORD_GAP), name.split()
    if len(words) == len(labels):
        return list(zip(words, labels))
    return [(band, name.replace(" ", ""))]


def learn_letters(samples, known=None):
    """{letter: bitmap} from [(band, name), ...], plus report lines."""
    known = dict(known or {})
    report, pending = [], []
    for band, name in samples:
        pending.extend(learning_units(band, name))
    while pending:
        still = []
        for piece, letters in pending:
            status, result = learn_word(piece, letters, known)
            if status == "done":
                known.update(result)
            elif status == "wait":
                still.append((piece, letters))
            else:
                report.append(f"{letters!r}: {result}")
        if len(still) == len(pending):
            break
        pending = still
    for piece, letters in pending:
        report.append(f"could not work out the letters of {letters!r}")
    return known, report


def letter_positions(band, text, letters):
    """[(letter, start, end), ...] for a band whose text (no spaces) is known,
    or None if the letter pictures don't line up with it."""
    filled = band.any(axis=0)
    out, pos = [], 0
    for letter in text:
        if letter not in letters:
            return None
        p = first_ink(filled, pos)
        if not matches_at(band, p, letters[letter]):
            return None
        pos = p + letters[letter].shape[1]
        out.append((letter, p, pos))
    return out if first_ink(filled, pos) == band.shape[1] else None


def fit_spacing(samples, letters):
    """Learn right/left spacing per letter and the space width from labelled
    names. Returns (right, left, space, report lines)."""
    rows, gaps = [], []
    for band, name in samples:
        placed = letter_positions(band, name.replace(" ", ""), letters)
        if placed is None:
            continue
        spaced = [False]                          # space before each letter?
        for k in range(1, len(name)):
            if name[k] != " ":
                spaced.append(name[k - 1] == " ")
        for k in range(1, len(placed)):
            rows.append((placed[k - 1][0], placed[k][0], spaced[k]))
            gaps.append(placed[k][1] - placed[k - 1][2])
    if not rows:
        return {}, {}, None, ["no names to learn spacing from"]
    rights = sorted({r[0] for r in rows})
    lefts = sorted({r[1] for r in rows})
    columns = len(rights) + len(lefts) + 1
    matrix = np.zeros((len(rows), columns))
    for n, (before, after, spaced) in enumerate(rows):
        matrix[n, rights.index(before)] = 1
        matrix[n, len(rights) + lefts.index(after)] = 1
        matrix[n, -1] = 1 if spaced else 0
    solution = np.linalg.lstsq(matrix, np.array(gaps, dtype=float), rcond=None)[0]
    misses = int(np.sum(np.abs(matrix @ solution - gaps) >= 0.5))
    right = {k: float(solution[i]) for i, k in enumerate(rights)}
    left = {k: float(solution[len(rights) + i]) for i, k in enumerate(lefts)}
    space = float(solution[-1])
    report = [f"spacing: {len(rows)} gaps measured, space = {space:.2f} columns, "
              f"{misses} gaps don't fit the model"]
    return right, left, space, report


def band_to_text(band):
    return f"{band.shape[0]}x{band.shape[1]}:{np.packbits(band.flatten()).tobytes().hex()}"


def text_to_band(text):
    size, bits = text.split(":")
    height, width = (int(n) for n in size.split("x"))
    flat = np.unpackbits(np.frombuffer(bytes.fromhex(bits), dtype=np.uint8))
    return flat[:height * width].reshape(height, width).astype(bool)


def save_typed_sample(band, name, path=TYPED_FILE):
    """Keep a name Jason typed for a band the reader couldn't read."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    samples = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    samples.append({"band": band_to_text(band), "name": name})
    path.write_text(json.dumps(samples, indent=1), encoding="utf-8")


def training_samples(recordings=RECORDINGS, typed=TYPED_FILE):
    """[(band, name), ...] from every labelled recording and every typed name."""
    samples = []
    for labels_file in sorted(Path(recordings).glob("*/labels.json")):
        folder = labels_file.parent
        labels = json.loads(labels_file.read_text(encoding="utf-8"))
        log = json.loads((folder / "log.json").read_text(encoding="utf-8"))
        for hover in log["hovers"]:
            name = labels.get(hover["file"][6:8])
            if not name:
                continue
            rgb = load_rgb(folder / hover["file"])
            cursor = (hover["cursor"][0] - hover["crop"][0], hover["cursor"][1] - hover["crop"][1])
            dot = find_dot(rgb, cursor)
            band = None if dot is None else name_band(rgb, dot)
            if band is not None:
                samples.append((band, name))
    if Path(typed).exists():
        for sample in json.loads(Path(typed).read_text(encoding="utf-8")):
            samples.append((text_to_band(sample["band"]), sample["name"]))
    return samples


def relearn_and_save():
    """Learn the model from all recordings and typed names, save it, return (model, report)."""
    model, report = learn_glyphs(training_samples())
    save_glyphs(model)
    return model, report


def learn_glyphs(samples, model=None):
    """Learn letters and spacing from [(band, true_name), ...].
    Returns (model, report lines)."""
    model = model or empty_model()
    letters, report = learn_letters(samples, model["letters"])
    right, left, space, spacing_report = fit_spacing(samples, letters)
    return ({"letters": letters, "right": right, "left": left, "space": space},
            report + spacing_report)
