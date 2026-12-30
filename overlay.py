"""
Scan overlay: a small dark card that sits in front of MapleStory and shows the
item just read (icon, name, item-list mark, Untradable tag) and the scan's progress.

- Never takes focus: the scan pauses whenever the game isn't the front window.
- Excluded from screen capture (SetWindowDisplayAffinity), so the app's own
  captures of the game never contain it. Checked on Jason's PC, Dec 29.
- Only displays; it never sends input to the game.
Functions only (Qt widgets used as-is). Settings live in settings.json.
"""

import ctypes
import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QVBoxLayout,
                               QWidget)

import theme

HERE = Path(__file__).resolve().parent
SETTINGS_FILE = HERE / "settings.json"
DEFAULTS = {"overlay_pos": None, "overlay_always": False, "overlay_on": True, "beeps": True,
            "volume": 70, "marks_on": True, "marks_dots": True, "market_on": True,
            "mesowatch_on": True}
WIDTH = 300
ICON_SCALE = 2                      # 32 px slot picture -> 64 px, kept crisp
FINISHED_SECONDS = 5
PREVIOUS_SHOWN = 4

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WDA_EXCLUDEFROMCAPTURE = 0x11


# ---------- Settings ----------
def load_settings():
    settings = dict(DEFAULTS)
    try:
        settings.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return settings


def save_settings(settings):
    try:
        SETTINGS_FILE.write_text(json.dumps(settings, indent=1), encoding="utf-8")
    except OSError:
        pass


# ---------- Windows helpers ----------
def make_unfocusable_and_hidden_from_capture(widget):
    """No-activate tool window + excluded from screen capture. Returns True if
    the capture exclusion worked."""
    try:
        user32 = ctypes.windll.user32
        hwnd = int(widget.winId())
        get = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_ = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get.restype = ctypes.c_ssize_t
        get.argtypes = [ctypes.c_void_p, ctypes.c_int]
        set_.restype = ctypes.c_ssize_t
        set_.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        return bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except (AttributeError, OSError):
        return False


def icon_pixmap(picture):
    if picture is None:
        return QPixmap()
    rgb = np.ascontiguousarray(picture, dtype=np.uint8)
    h, w = rgb.shape[:2]
    image = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(image.scaled(w * ICON_SCALE, h * ICON_SCALE))


# ---------- Building ----------
def build(settings):
    """Create the overlay (hidden). Returns its state dict."""
    window = QWidget(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                     | Qt.WindowDoesNotAcceptFocus)
    window.setAttribute(Qt.WA_TranslucentBackground)
    window.setAttribute(Qt.WA_ShowWithoutActivating)
    window.setStyleSheet(theme.OVERLAY_QSS)
    outer = QVBoxLayout(window)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSizeConstraint(QLayout.SetFixedSize)   # the window always fits its contents
    card = QFrame()
    card.setObjectName("card")
    card.setFixedWidth(WIDTH)
    outer.addWidget(card)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(12, 8, 12, 10)
    layout.setSpacing(6)

    w = {}
    head = QHBoxLayout()
    w["state"] = QLabel("IDLE")
    w["state"].setObjectName("state")
    w["count"] = QLabel("")
    w["count"].setObjectName("count")
    grip = QPushButton("\u2807\u2807")          # drag handle
    grip.setObjectName("grip")
    grip.setCursor(Qt.SizeAllCursor)
    grip.setToolTip("Drag to move")
    grip.setFocusPolicy(Qt.NoFocus)
    head.addWidget(w["state"])
    head.addStretch(1)
    head.addWidget(w["count"])
    head.addWidget(grip)
    layout.addLayout(head)
    line = QFrame()
    line.setObjectName("line")
    layout.addWidget(line)

    body = QHBoxLayout()
    body.setSpacing(10)
    w["icon"] = QLabel()
    w["icon"].setObjectName("icon")
    w["icon"].setFixedSize(32 * ICON_SCALE + 8, 32 * ICON_SCALE + 8)
    w["icon"].setAlignment(Qt.AlignCenter)
    text = QVBoxLayout()
    text.setSpacing(3)
    name_row = QHBoxLayout()
    w["name"] = QLabel("Press F8 in the game to scan")
    w["name"].setObjectName("name")
    w["name"].setWordWrap(True)
    w["mark"] = QLabel("")
    w["mark"].setObjectName("name")
    name_row.addWidget(w["name"], 1)
    name_row.addWidget(w["mark"], 0, Qt.AlignTop)
    text.addLayout(name_row)
    tags = QHBoxLayout()
    w["tag"] = QLabel("UNTRADABLE")
    w["tag"].setObjectName("tag")
    w["tag"].hide()
    tags.addWidget(w["tag"])
    tags.addStretch(1)
    text.addLayout(tags)
    w["detail"] = QLabel("")
    w["detail"].setObjectName("detail")
    w["detail"].setWordWrap(True)
    text.addWidget(w["detail"])
    text.addStretch(1)
    body.addWidget(w["icon"])
    body.addLayout(text, 1)
    layout.addLayout(body)
    w["previous"] = QLabel("")
    w["previous"].setObjectName("previous")
    w["previous"].setWordWrap(True)
    layout.addWidget(w["previous"])

    o = {"window": window, "w": w, "settings": settings, "previous": [], "excluded": False,
         "ready": False, "hide_timer": QTimer()}
    o["hide_timer"].setSingleShot(True)
    o["hide_timer"].timeout.connect(lambda: hide_unless_pinned(o))

    def start_move():
        handle = window.windowHandle()
        if handle is not None:
            handle.startSystemMove()

    grip.pressed.connect(start_move)
    return o


def ensure_ready(o, game_window=None):
    """First show: Win32 styles (after the native window exists) and position."""
    window = o["window"]
    if not o["ready"]:
        window.winId()
        o["excluded"] = make_unfocusable_and_hidden_from_capture(window)
        o["ready"] = True
        pos = o["settings"].get("overlay_pos")
        if pos:
            window.move(pos[0], pos[1])
        elif game_window:
            window.move(game_window["left"] + 16, game_window["top"] + 90)
        else:
            window.move(40, 120)


def remember_position(o):
    if o["ready"]:
        pos = o["window"].pos()
        o["settings"]["overlay_pos"] = [pos.x(), pos.y()]
        save_settings(o["settings"])


def show(o, game_window=None):
    if not o["settings"].get("overlay_on", True):
        return
    ensure_ready(o, game_window)
    o["hide_timer"].stop()
    o["window"].adjustSize()
    o["window"].show()
    o["window"].raise_()


def hide_unless_pinned(o):
    remember_position(o)
    if not o["settings"].get("overlay_always") and not o.get("scanning"):
        o["window"].hide()


# ---------- Updating ----------
def set_state(o, text, colour, count=""):
    o["w"]["state"].setText("\u25cf " + text)
    o["w"]["state"].setStyleSheet(f"color: {colour};")
    o["w"]["count"].setText(count)


def scan_started(o, game_window=None):
    o["scanning"] = True
    o["previous"] = []
    o["tab"] = ""
    set_state(o, "SCANNING", theme.GOOD, "0 read")
    w = o["w"]
    w["icon"].clear()
    w["name"].setText("Rest the cursor on an item")
    w["name"].setStyleSheet("")
    w["mark"].setText("")
    w["tag"].hide()
    w["detail"].setText("Move the cursor off the slots after scrolling.")
    w["previous"].setText("")
    show(o, game_window)


def hover(o, status, text, info, mark, counts):
    """Show one hover. status: read / unread / rejected; info: name, picture,
    untradable, tab (from scanner.tick); mark: item-list mark for the name."""
    w = o["w"]
    read = counts.get("read", 0)
    tab = info.get("tab") or o.get("tab") or ""
    o["tab"] = tab
    set_state(o, "SCANNING" + (f" \u00b7 {tab}" if tab else ""), theme.GOOD,
              f"{read} read" + (f" \u00b7 {counts['unread']} to type" if counts.get("unread") else ""))
    if status == "rejected":
        w["detail"].setText(text)
        w["detail"].setStyleSheet(f"color: {theme.BAD};")
        return
    w["detail"].setStyleSheet("")
    w["icon"].setPixmap(icon_pixmap(info.get("picture")))
    name = info.get("name")
    if status == "read" and name:
        w["name"].setText(name)
        w["name"].setStyleSheet("")
        w["mark"].setText(mark)
        w["mark"].setStyleSheet(f"color: {theme.GOOD if mark == chr(0x2713) else theme.WARN};")
        w["detail"].setText("in the item list" if mark == "\u2713" else
                            ("not in the item list: new item or misread?" if mark else ""))
        if not o["previous"] or o["previous"][0] != name:
            o["previous"].insert(0, name)
    else:
        w["name"].setText("Name not readable yet")
        w["name"].setStyleSheet(f"color: {theme.WARN};")
        w["mark"].setText("")
        w["detail"].setText("You can type it in the summary at the end.")
    w["tag"].setVisible(bool(info.get("untradable")))
    earlier = o["previous"][1:1 + PREVIOUS_SHOWN]
    w["previous"].setText("Before: " + " \u00b7 ".join(earlier) if earlier else "")
    w["previous"].setVisible(bool(earlier))
    o["window"].adjustSize()


def scan_finished(o, counts):
    o["scanning"] = False
    set_state(o, "FINISHED", theme.ACCENT, f"{counts.get('read', 0)} read")
    w = o["w"]
    w["detail"].setStyleSheet("")
    w["detail"].setText("Approve the scan in the app window.")
    o["hide_timer"].start(FINISHED_SECONDS * 1000)


def message(o, text, colour=None):
    """A one-off note (e.g. 'no inventory window found')."""
    w = o["w"]
    w["detail"].setText(text)
    w["detail"].setStyleSheet(f"color: {colour or theme.WARN};")
    if o["window"].isVisible():
        o["window"].adjustSize()


def idle(o):
    set_state(o, "IDLE", theme.MUTED, "")
