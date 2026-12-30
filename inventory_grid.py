"""
Inventory window geometry for the MapleStory inventory manager.

Finds the item inventory window in a screen picture, which tab is open, the 30
visible slots, which slot the cursor is on, and links views taken before and
after scrolling. Pixels only. Functions only, no classes.

Measured Dec 29, 2026 on 1920x1080 frames (windowed and fullscreen; Deco,
Use and Equip tabs), with the window in three different places:
  - Anchor: a vertical frame line of colour (91,123,158), 279 px tall. Its
    top is 46 px above, and it is 7 px left of, the first slot's top-left.
  - Slots are 32x32, 36 px apart across and 34 px apart down; 5 x 6 visible.
  - The selected tab is pink (234,101,129) along a row 24 px above the first
    slot; its left edge is at -2 + 33 * index px from the first slot.
  - If the game's hand cursor is over the grid, it changes slot pixels, so a
    clean view must be taken with the cursor off the slots.
"""

import hashlib

import numpy as np

ANCHOR_COLOUR = (91, 123, 158)
ANCHOR_LENGTH = 279
ANCHOR_DX, ANCHOR_DY = 7, 46          # first slot = anchor top + (7, 46)
INNER_COLOUR = (245, 246, 247)        # 2 px left of the slots, all the way down
SLOT_BORDER = (206, 201, 190)         # 1 px left of / above the first slot
SLOT_FILL = (225, 223, 213)
SLOT_SIZE = 32
PITCH_X, PITCH_Y = 36, 34
COLUMNS, ROWS = 5, 6
GRID_W = (COLUMNS - 1) * PITCH_X + SLOT_SIZE      # 176
GRID_H = (ROWS - 1) * PITCH_Y + SLOT_SIZE         # 202
EMPTY_FILL_SHARE = 0.85               # a slot this full of fill colour is empty
TAB_NAMES = ("Equip", "Use", "Set Up", "Etc", "Cash", "Deco")
TAB_PITCH, TAB_FIRST = 33, -2
TAB_ROW = -24                         # a row through the tabs, relative to the first slot
TAB_COLOUR = (234, 101, 129)          # selected tab
# Areas a tooltip and the game's cursor can cover, relative to the cursor tip.
TOOLTIP_AREA = (-8, 12)               # tooltip: everything right of x-8 and below y+12
CURSOR_AREA = (-8, -8, 34, 36)        # the hand cursor


# ---------- Finding the window ----------
def colour_mask(rgb, colour):
    return np.all(rgb == colour, axis=2)


def find_grid(rgb):
    """(x, y) of the first slot's top-left, or None if no inventory window is seen."""
    line = colour_mask(rgb, ANCHOR_COLOUR)
    height = line.shape[0]
    if height < ANCHOR_LENGTH:
        return None
    last = ANCHOR_LENGTH - 1
    maybe = line[:height - last] & line[last:] & line[last // 2:height - last + last // 2]
    for top, x in zip(*np.nonzero(maybe)):
        if not line[top:top + ANCHOR_LENGTH, x].all():
            continue
        x0, y0 = x + ANCHOR_DX, top + ANCHOR_DY
        if y0 + GRID_H > rgb.shape[0] or x0 + GRID_W > rgb.shape[1]:
            continue
        if (tuple(rgb[y0 + 100, x0 - 2]) == INNER_COLOUR
                and tuple(rgb[y0 - 1, x0 - 1]) == SLOT_BORDER):
            return int(x0), int(y0)
    return None


def active_tab(rgb, origin):
    """Name of the open tab, or None."""
    x0, y0 = origin
    y = y0 + TAB_ROW
    if y < 0:
        return None
    start = max(x0 - 6, 0)
    row = rgb[y, start:x0 + GRID_W + 20]
    pink = np.flatnonzero(np.all(row == TAB_COLOUR, axis=1))
    if pink.size < 15:
        return None
    left = pink[0] + start - x0
    index = round((left - TAB_FIRST) / TAB_PITCH)
    return TAB_NAMES[index] if 0 <= index < len(TAB_NAMES) else None


def grid_box(origin):
    x0, y0 = origin
    return x0, y0, x0 + GRID_W, y0 + GRID_H


# ---------- Slots ----------
def slot_box(origin, row, column):
    x = origin[0] + column * PITCH_X
    y = origin[1] + row * PITCH_Y
    return x, y, x + SLOT_SIZE, y + SLOT_SIZE


def slot_picture(rgb, origin, row, column):
    left, top, right, bottom = slot_box(origin, row, column)
    return rgb[top:bottom, left:right]


def is_empty(picture):
    return colour_mask(picture, SLOT_FILL).mean() >= EMPTY_FILL_SHARE


# Cash item badge, bottom-right of the slot picture (measured Dec 29 on 30 Deco slots):
# "C" = red coin drawn with exactly these two reds (54 pixels); "A" = blue-purple coin,
# which Jason says marks an item that can be coloured and so becomes untradeable.
BADGE_AREA = (slice(19, 30), slice(19, 30))
BADGE_C_REDS = ((222, 0, 49), (194, 0, 31))
BADGE_C_MIN = 45
BADGE_A_MIN_BLUE = 25


def slot_badge(picture):
    """"C", "A" or None (no badge found / not sure)."""
    coin = np.asarray(picture)[BADGE_AREA].astype(int)
    reds = sum(int(np.all(coin == c, axis=2).sum()) for c in BADGE_C_REDS)
    if reds >= BADGE_C_MIN:
        return "C"
    r, g, b = coin[..., 0], coin[..., 1], coin[..., 2]
    blue = int(((b > r + 30) & (b > g + 20)).sum())
    if reds < 10 and blue >= BADGE_A_MIN_BLUE:
        return "A"
    return None


def picture_key(picture):
    """Short stable id for a slot picture (exact pixels)."""
    return hashlib.sha1(np.ascontiguousarray(picture).tobytes()).hexdigest()[:16]


def read_view(rgb, origin):
    """The 30 visible slots: {"keys": [[key or None] * 5] * 6, "pictures": {key: 32x32x3},
    "pixels": the grid area, to check later that the view is still current}."""
    keys, pictures = [], {}
    for row in range(ROWS):
        row_keys = []
        for column in range(COLUMNS):
            picture = slot_picture(rgb, origin, row, column)
            if is_empty(picture):
                row_keys.append(None)
                continue
            key = picture_key(picture)
            pictures[key] = picture.copy()
            row_keys.append(key)
        keys.append(tuple(row_keys))
    left, top, right, bottom = grid_box(origin)
    return {"keys": keys, "pictures": pictures, "pixels": rgb[top:bottom, left:right].copy()}


def slot_at(origin, cursor):
    """(row, column) of the slot under the cursor tip, or None (outside or in a gap)."""
    dx, dy = cursor[0] - origin[0], cursor[1] - origin[1]
    if dx < 0 or dy < 0:
        return None
    column, inside_x = divmod(dx, PITCH_X)
    row, inside_y = divmod(dy, PITCH_Y)
    if column >= COLUMNS or row >= ROWS or inside_x >= SLOT_SIZE or inside_y >= SLOT_SIZE:
        return None
    return int(row), int(column)


def cursor_off_slots(origin, cursor):
    """True if the hand cursor can't be covering any slot."""
    left, top, right, bottom = grid_box(origin)
    a, b, c, d = CURSOR_AREA
    cx, cy = cursor
    return cx + c < left or cx + a >= right or cy + d < top or cy + b >= bottom


def view_still_current(rgb, origin, view, cursor, minimum=300):
    """Do the grid pixels that the tooltip and cursor can't cover still match the view?
    Returns True, False, or None when too little is uncovered to tell."""
    left, top, right, bottom = grid_box(origin)
    now = rgb[top:bottom, left:right]
    if now.shape != view["pixels"].shape:
        return False
    keep = np.ones(now.shape[:2], dtype=bool)
    cx, cy = cursor[0] - left, cursor[1] - top
    tx, ty = TOOLTIP_AREA
    keep[max(cy + ty, 0):, max(cx + tx, 0):] = False
    a, b, c, d = CURSOR_AREA
    keep[max(cy + b, 0):max(cy + d, 0), max(cx + a, 0):max(cx + c, 0)] = False
    if keep.sum() < minimum:
        return None
    return bool(np.all(now[keep] == view["pixels"][keep]))


# ---------- Scrollbar ----------
# Measured Dec 30 on the Deco recording (UI size Ideal): 186 px right of the first slot
# the scrollbar's track is plain (231, 231, 231) from 12 to 187 px below the slots' top;
# the thumb (25 px, blue) sits somewhere in it. The thumb moves when you scroll and
# stays put when items are sorted or moved, which is how a scroll is told from a move.
SCROLL_X = 186
SCROLL_RANGE = (12, 188)
TRACK_COLOUR = (231, 231, 231)


def scroll_thumb(rgb, origin, cursor=None):
    """Top of the scrollbar thumb (pixels below the slots' top), or None when it
    can't be read (cursor over the scrollbar, no clean track)."""
    x = origin[0] + SCROLL_X
    top, bottom = origin[1] + SCROLL_RANGE[0], origin[1] + SCROLL_RANGE[1]
    if cursor is not None:
        a, b, c, d = CURSOR_AREA
        if cursor[0] + a - 2 <= x <= cursor[0] + c + 2 and \
                cursor[1] + b - 2 <= bottom and cursor[1] + d + 2 >= top:
            return None
    if bottom > rgb.shape[0] or x >= rgb.shape[1]:
        return None
    column = np.asarray(rgb[top:bottom, x]).astype(int)
    track = np.all(column == TRACK_COLOUR, axis=1)
    thumb = np.flatnonzero(~track)
    if len(thumb) < 10 or track.sum() < 40:
        return None
    if thumb[-1] - thumb[0] + 1 != len(thumb):     # thumb must be one solid run
        return None
    return int(thumb[0]) + SCROLL_RANGE[0]


# ---------- Linking views across scrolling ----------
def link_fits(known_rows, view_keys):
    """Every offset where the view fits the known rows with at least one shared
    non-empty row and no clash: [(evidence rows, offset)], best first."""
    if not known_rows:
        return []
    low, high = min(known_rows), max(known_rows)
    fits = []
    for offset in range(low - ROWS + 1, high + 1):
        evidence, clash = 0, False
        for i, row in enumerate(view_keys):
            seen = known_rows.get(offset + i)
            if seen is None:
                continue
            if seen != row:
                clash = True
                break
            if any(row):
                evidence += 1
        if not clash and evidence:
            fits.append((evidence, offset))
    return sorted(fits, reverse=True)


def fits_at(known_rows, view_keys, offset):
    """No known row under the view (placed at offset) disagrees with it."""
    return all(known_rows.get(offset + i, row) == row for i, row in enumerate(view_keys))


def link_view(known_rows, view_keys):
    """Where does this view sit among rows already seen?

    known_rows: {absolute_row: tuple of 5 keys}. Returns the absolute row of the
    view's top row, or None if it can't be placed exactly one way. Only rows
    with at least one item count as evidence (empty rows match anything)."""
    if not known_rows:
        return 0
    low, high = min(known_rows), max(known_rows)
    fits = []
    for offset in range(low - ROWS + 1, high + 1):
        evidence, clash = 0, False
        for i, row in enumerate(view_keys):
            seen = known_rows.get(offset + i)
            if seen is None:
                continue
            if seen != row:
                clash = True
                break
            if any(row):
                evidence += 1
        if not clash and evidence:
            fits.append((evidence, offset))
    if not fits:
        return None
    fits.sort(reverse=True)
    if len(fits) > 1 and fits[1][0] == fits[0][0]:
        return None
    return fits[0][1]
