"""
Slot marks: a see-through window over the inventory grid during a scan.

- A ring flashes around the slot just read (green = read, amber = name not read,
  orange = untradeable) and fades out in about 0.6 s.
- A small dot stays on every slot read this scan (grey ring = same picture as a
  read slot, so no hover needed), so you can see what's left. Dots follow scrolling.

It only draws: mouse clicks and moves go straight through to the game
(WindowTransparentForInput), it never takes focus, and it is excluded from
screen capture like the overlay, so the reader never sees it.
Placed with Win32 in real screen pixels (the same numbers as the captures).
Functions only.
"""

import ctypes

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel

import inventory_grid as ig
import overlay
import theme

MARGIN = 6                     # room around the grid for the flash ring
FLASH_STEPS = 6
FLASH_STEP_MS = 100
HIDE_AFTER_FINISH_MS = 1200
DOT = 7
COLOURS = {"read": theme.GOOD, "unread": theme.WARN, "untradable": theme.UNTRADABLE,
           "known": theme.MUTED}
SWP_NOACTIVATE = 0x0010
SWP_NOZORDER = 0x0004
HWND_TOPMOST = -1


def build(settings):
    """Create the mark window (hidden). Returns its state dict."""
    label = QLabel(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                   | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
    label.setAttribute(Qt.WA_TranslucentBackground)
    label.setAttribute(Qt.WA_ShowWithoutActivating)
    label.setAttribute(Qt.WA_TransparentForMouseEvents)
    label.setStyleSheet("background: transparent;")
    width, height = ig.GRID_W + 2 * MARGIN, ig.GRID_H + 2 * MARGIN
    label.setFixedSize(width, height)
    m = {"window": label, "settings": settings, "ready": False, "excluded": False,
         "origin": None, "marks": (), "flash": None, "timer": QTimer(), "hide_timer": QTimer()}
    m["timer"].setInterval(FLASH_STEP_MS)
    m["timer"].timeout.connect(lambda: flash_step(m))
    m["hide_timer"].setSingleShot(True)
    m["hide_timer"].timeout.connect(lambda: hide(m))
    return m


def enabled(m):
    return m["settings"].get("marks_on", True)


def ensure_ready(m):
    if not m["ready"]:
        m["window"].winId()
        m["excluded"] = overlay.make_unfocusable_and_hidden_from_capture(m["window"])
        m["ready"] = True


def place(m, origin):
    """Put the window over the grid; origin = the grid's top-left in screen pixels."""
    ensure_ready(m)
    x, y = origin[0] - MARGIN, origin[1] - MARGIN
    try:
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        user32.SetWindowPos(int(m["window"].winId()), ctypes.c_void_p(HWND_TOPMOST), x, y, 0, 0,
                            SWP_NOACTIVATE | 0x0001)          # SWP_NOSIZE
    except (AttributeError, OSError):
        m["window"].move(x, y)


# ---------- Drawing ----------
def slot_rect(row, column):
    left, top, right, bottom = ig.slot_box((MARGIN, MARGIN), row, column)
    return QRectF(left, top, right - left, bottom - top)


def render(m):
    window = m["window"]
    ratio = window.devicePixelRatioF() or 1.0
    pixmap = QPixmap(int(window.width() * ratio), int(window.height() * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    for row, column, kind in m["marks"]:
        rect = slot_rect(row, column)
        dot = QRectF(rect.left() + 2, rect.top() + 2, DOT, DOT)
        colour = QColor(COLOURS.get(kind, theme.MUTED))
        if kind == "known":
            painter.setPen(QPen(colour, 1.6))
            painter.setBrush(Qt.NoBrush)
        else:
            painter.setPen(QPen(QColor(0, 0, 0, 170), 1.2))
            painter.setBrush(colour)
        painter.drawEllipse(dot)
    if m["flash"]:
        row, column, kind, step = m["flash"]
        colour = QColor(COLOURS.get(kind, theme.GOOD))
        colour.setAlpha(int(255 * (1 - step / FLASH_STEPS)))
        grow = 1.5 + step * 0.6
        rect = slot_rect(row, column).adjusted(-grow, -grow, grow, grow)
        painter.setPen(QPen(colour, 2.6))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, 5, 5)
    painter.end()
    window.setPixmap(pixmap)


# ---------- Updating (from app.on_tick) ----------
def set_marks(m, screen_marks):
    """screen_marks from scanner ("marks" event): {"origin", "marks"} or None = hide."""
    if screen_marks is None:
        if m["hide_timer"].isActive():
            return                              # scan just finished: hides on its timer
        if m["flash"] is None:
            hide(m)
        else:
            m["origin"] = None                  # hide once the flash is done
        return
    if not enabled(m):
        return
    m["hide_timer"].stop()
    moved = screen_marks["origin"] != m["origin"] or not m["window"].isVisible()
    m["origin"] = screen_marks["origin"]
    m["marks"] = screen_marks["marks"] if m["settings"].get("marks_dots", True) else ()
    render(m)
    m["window"].show()
    if moved:
        place(m, m["origin"])                   # after show, so Qt can't put it back


def flash(m, box, kind):
    """Flash a ring around a slot. box: the slot on screen (left, top, right, bottom)."""
    if not enabled(m) or m["origin"] is None:
        return
    column, inside_x = divmod(box[0] - m["origin"][0], ig.PITCH_X)
    row, inside_y = divmod(box[1] - m["origin"][1], ig.PITCH_Y)
    if inside_x or inside_y or not (0 <= row < ig.ROWS and 0 <= column < ig.COLUMNS):
        return                                  # not on this grid (it just moved)
    m["flash"] = (int(row), int(column), kind, 0)
    render(m)
    m["window"].show()
    m["timer"].start()


def flash_step(m):
    if m["flash"] is None:
        m["timer"].stop()
        return
    row, column, kind, step = m["flash"]
    step += 1
    m["flash"] = None if step >= FLASH_STEPS else (row, column, kind, step)
    if m["flash"] is None:
        m["timer"].stop()
        if m["origin"] is None:
            hide(m)
            return
    render(m)


def scan_finished(m):
    """Leave the last flash and the dots up briefly, then hide."""
    m["hide_timer"].start(HIDE_AFTER_FINISH_MS)


def hide(m):
    m["timer"].stop()
    m["flash"], m["origin"], m["marks"] = None, None, ()
    m["window"].hide()
