"""
MIMS, the MapleStory Inventory Management System (v1): scan by hover, view and
manage items, track their market value.

  py app.py            (asks for admin: the game hides F8 from normal programs)
  py app.py --no-admin (UI only; F8 won't work while the game is in front)

Scan: in the game, open the inventory tab, press F8, rest the cursor on items
(soft pop = read, low double tap = needs typing; a ring flashes on the slot),
press F8 again, then approve the summary here. Nothing is saved before you approve.

Screen pixels only; captures only during a scan and only while the game is in
front. Functions only (Qt widgets are used as-is; the one exception is NumberCell,
a table cell that sorts by number).
"""

import ctypes
import json
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QFont, QImage, QKeySequence,
                           QPainter, QPainterPath, QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox,
    QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QListWidget, QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSlider, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

import hover_recorder as hr
import inventory_db as db
import item_names
import market
import marker
import overlay
import portfolio
import charts
import news
import screener
import cozy
import crates
import secret_store
import tracker
import scanner
import sounds
import theme
import tooltip_reader as tr

HERE = Path(__file__).resolve().parent
LOG_FILE = HERE / "app.log"
# Order (the user, Dec 31): the item, then the sell-or-not signals up front (worth,
# trend, the market now, Action, where to list, profit), then the details further right.
ITEM_COLUMNS = ["", "Name", "Value", "Value from", "Chart", "Trend", "1d",
                "Lowest ask", "Yesterday", "vs worth", "Action", "List at", "Profit", "Price paid", "From",
                "Cozy", "Supply", "Type", "Category", "Tab", "Days held",
                "Season", "Flags", "Status", "Date acquired", "Source", "Tags", "Notes",
                "First seen", "Last seen", "In list"]
COL = {name: i for i, name in enumerate(ITEM_COLUMNS)}
EDIT_FIELDS = {COL["Price paid"]: "price_paid", COL["Date acquired"]: "acquired",
               COL["Source"]: "source", COL["Tags"]: "tags", COL["Notes"]: "notes"}
GROUP_COLUMNS = ["", "Name", "Value each", "Value from", "Chart", "Trend", "1d",
                 "Lowest ask", "Yesterday", "vs worth", "Action", "From", "Count", "Total value", "Cozy", "Type",
                 "Category", "Tab", "Total paid", "Season", "Flags", "In list"]
# Header labels: the group on the first line, the column on the second.
COLUMN_GROUPS = {"Value": "Worth", "Value each": "Worth", "Total value": "Worth",
                 "Value from": "Worth", "Cozy": "Trend (Cozy)", "Trend": "Trend (Cozy)",
                 "1d": "Trend (Cozy)", "Chart": "Trend (Cozy)", "Lowest ask": "Market now",
                 "Yesterday": "Market now", "vs worth": "Market now", "Supply": "Market now", "List at": "Market now"}
HEADER_NAMES = {"Trend": "7d", "Cozy": "Cozy usual", "Yesterday": "Ask yesterday"}
SELL_NOW_LISTINGS_MINUTES = 10      # live listings for Sell now items: at most this often
LISTINGS_PER_REFRESH = 8            # ...and at most this many per prices refresh
LISTINGS_RESERVE = 200              # ...only while more than this many calls are left today
LADDER_KEEP_MINUTES = 30            # a fetched ladder drives List at for this long
GCOL = {name: i for i, name in enumerate(GROUP_COLUMNS)}
CATEGORY_FILTERS = ["All categories"] + list(portfolio.CATEGORIES.values()) + ["No category"]
PRICE_REFRESH_MS = 15 * 60 * 1000       # mesos.watch: one batched call per 15 min at most;
                                        # meso.watch: each item at most every 4 h
ACTION_COLOURS = {"Sell now": theme.GOOD, "Watch": theme.WARN,
                  "Sell zone": theme.GOOD, "Buy zone": theme.ACCENT}
# Columns hidden until switched on in the Columns menu (the choice is saved in settings).
HIDDEN_BY_DEFAULT = {
    "items": ["Tab", "Supply", "Days held", "Status", "Date acquired", "Source", "Tags", "Notes",
              "First seen", "Last seen", "In list"],
    "groups": ["Tab", "Season", "In list"]}
TICK_MS = 50
LISTED_MARK = "\u2713"          # check mark: name is in the item list
UNLISTED_MARK = "?"             # not in the list: new item, or a misread to check
UNLISTED_TIP = ("Not in the item list. Either a new item the list doesn't have yet, "
                "or a misread name. It is re-checked each time the list updates.")


# ---------- Small helpers ----------
def log_error(text):
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")


def pixmap_from_rgb(rgb, scale=1):
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    height, width = rgb.shape[:2]
    image = QImage(rgb.data, width, height, 3 * width, QImage.Format_RGB888).copy()
    if scale != 1:
        image = image.scaled(width * scale, height * scale)
    return QPixmap.fromImage(image)


def pixmap_from_png(data):
    pixmap = QPixmap()
    if data:
        pixmap.loadFromData(data)
    return pixmap


def pixmap_from_band(band, scale=3):
    rgb = np.zeros(band.shape + (3,), dtype=np.uint8)
    rgb[band] = 255
    rgb[~band] = (40, 40, 80)
    return pixmap_from_rgb(rgb, scale)


def text_item(value, editable=False):
    item = QTableWidgetItem("" if value is None else str(value))
    flags = item.flags()
    item.setFlags(flags | Qt.ItemIsEditable if editable else flags & ~Qt.ItemIsEditable)
    return item


def money(value):
    return "" if value in (None, "") else f"{value:,.0f}"


def list_mark(names, name, tab):
    """Check mark if the name is in the item list, '?' if not, '' without a list."""
    status, _ = item_names.check_name(names, name, tab)
    if status == "no_list":
        return ""
    return LISTED_MARK if status in ("listed", "listed_gender") else UNLISTED_MARK


def mark_item(mark):
    item = text_item(mark)
    item.setTextAlignment(Qt.AlignCenter)
    if mark == UNLISTED_MARK:
        item.setToolTip(UNLISTED_TIP)
        item.setForeground(QBrush(QColor(theme.WARN)))
    elif mark == LISTED_MARK:
        item.setForeground(QBrush(QColor(theme.GOOD)))
    return item


def picture_label(path, size):
    """A QLabel showing an image file scaled to size x size (empty if it's missing)."""
    label = QLabel()
    pixmap = QPixmap(str(path))
    if not pixmap.isNull():
        ratio = 2.0
        pixmap = pixmap.scaled(int(size * ratio), int(size * ratio), Qt.KeepAspectRatio,
                               Qt.SmoothTransformation)
        pixmap.setDevicePixelRatio(ratio)
        label.setPixmap(pixmap)
    label.setFixedSize(size, size)
    return label


def stat_card(label, colour=None, icon=None):
    """A small card: a big number over a muted label, with an optional note line
    and an optional medallion picture on the left (theme.CHEST / theme.BAG).
    Returns (card, value label, note label)."""
    card = QFrame()
    card.setObjectName("card")
    outer = QHBoxLayout(card)
    outer.setContentsMargins(12 if icon else 14, 9, 14, 10)
    outer.setSpacing(10)
    if icon:
        outer.addWidget(picture_label(icon, 42), 0, Qt.AlignVCenter)
    box = QVBoxLayout()
    box.setSpacing(0)
    outer.addLayout(box, 1)
    value = QLabel("0")
    value.setObjectName("statValue")
    if colour:
        value.setStyleSheet(f"color: {colour};")
    name = QLabel(label)
    name.setObjectName("statLabel")
    note = QLabel("")
    note.setObjectName("statNote")
    for widget in (value, name, note):
        box.addWidget(widget)
    return card, value, note


NUMERIC_HEADERS = {"Value", "Cozy", "Lowest ask", "Yesterday", "List at", "Profit", "Price paid", "Days held", "Count",
                   "1d", "vs worth",
                   "Value each", "Total value", "Total paid", "Trend", "Qty", "Target", "Typical",
                   "Cheapest", "Price", "Chance", "Cost", "Each", "Market value", "Change",
                   "Items", "Priced", "vs typical", "Worth", "Sales 30d", "Adds to value"}


def header_labels(headers, hidden=()):
    """Two-line labels for the items table: the group ('Worth', 'Market now') over
    the first shown column of each group, the column name below."""
    labels, last = [], None
    for h in headers:
        group = COLUMN_GROUPS.get(h)
        top = group if group and group != last else ""
        if h not in hidden:
            last = group
        labels.append(f"{top}\n{HEADER_NAMES.get(h, h)}" if h else "")
    return labels


def align_headers(table, headers=None):
    """Header text sits over its column: numbers right, the rest left. headers:
    the column names when the shown labels differ (header_labels)."""
    for c in range(table.columnCount()):
        item = table.horizontalHeaderItem(c)
        if item is not None:
            right = (headers[c] if headers else item.text()) in NUMERIC_HEADERS
            item.setTextAlignment((Qt.AlignRight if right else Qt.AlignLeft) | Qt.AlignVCenter)


def set_stat(value_label, text, colour, active):
    """A card number in its colour when it matters, grey when it is zero."""
    value_label.setText(text)
    value_label.setStyleSheet(f"color: {colour if active else theme.MUTED};")


def hidden_columns(state, view):
    settings = state.get("settings") or {}
    return set(settings.get(f"hidden_{view}", HIDDEN_BY_DEFAULT[view]))


def set_column_shown(state, view, name, shown):
    settings = state.get("settings")
    if settings is None:
        return
    hidden = hidden_columns(state, view)
    (hidden.discard if shown else hidden.add)(name)
    settings[f"hidden_{view}"] = sorted(hidden)
    overlay.save_settings(settings)
    refresh_items(state)


def reset_columns(state, view):
    settings = state.get("settings")
    if settings is not None:
        settings.pop(f"hidden_{view}", None)
        overlay.save_settings(settings)
    refresh_items(state)


def fill_columns_menu(state, menu):
    """Checkable list of the current view's columns (built each time it opens)."""
    menu.clear()
    grouped = state["widgets"]["grouped"].isChecked()
    view, headers = ("groups", GROUP_COLUMNS) if grouped else ("items", ITEM_COLUMNS)
    hidden = hidden_columns(state, view)
    for name in headers[2:]:                       # the picture and Name always show
        action = menu.addAction(name)
        action.setCheckable(True)
        action.setChecked(name not in hidden)
        action.toggled.connect(lambda on, name=name: set_column_shown(state, view, name, on))
    menu.addSeparator()
    menu.addAction("Default columns", lambda: reset_columns(state, view))


def apply_hidden_columns(state, headers, view):
    table = state["widgets"]["items"]
    hidden = hidden_columns(state, view)
    if state["widgets"]["show_removed"].isChecked():
        hidden.discard("Status")                   # removed / sold rows need their status
    for c, name in enumerate(headers):
        table.setColumnHidden(c, name in hidden)
    table.setHorizontalHeaderLabels(header_labels(headers, hidden))
    align_headers(table, headers)


STATUS_COLOURS = {"untradeable": theme.UNTRADABLE, "removed": theme.MUTED, "sold": theme.MUTED,
                  "stamped": theme.MUTED}


def update_chips(state):
    """Header cards: market value, owned, value at risk, paid, untradeable, not listed."""
    items = db.list_items(state["con"], show_removed=True)
    owned = [i for i in items if i["status"] == "owned"]
    untradeable = sum(i["status"] == "untradeable" for i in items)
    unlisted = sum(item_row_mark(state, i) == UNLISTED_MARK for i in owned)
    paid = sum(i["price_paid"] or 0 for i in owned)
    prices = state.get("prices", {})
    priced = [portfolio.value(i, prices) for i in owned]
    worth = sum(v or 0 for v in priced)
    copies = portfolio.copies_by_name(owned)
    at_risk = sum(bool(portfolio.risk_flags(i, prices, copies.get(i["name"], 1))) for i in owned)
    chips, notes = state["widgets"]["chips"], state["widgets"]["chip_notes"]
    set_stat(chips["value"], portfolio.short_mesos(worth) or "0", theme.ACCENT, worth)
    notes["value"].setText(f"{sum(v is not None for v in priced)} of {len(owned)} priced"
                           if owned else "nothing owned yet")
    chips["owned"].setText(str(len(owned)))
    notes["owned"].setText(f"{len(copies)} different names")
    set_stat(chips["risk"], str(at_risk), theme.WARN, at_risk)
    notes["risk"].setText("click to show them" if at_risk else "all good")
    chips["paid"].setText(portfolio.short_mesos(paid) or "0")
    notes["paid"].setText("price paid, owned items")
    set_stat(chips["untradeable"], str(untradeable), theme.UNTRADABLE, untradeable)
    notes["untradeable"].setText("kept out of the list")
    set_stat(chips["unlisted"], str(unlisted), theme.WARN, unlisted)
    notes["unlisted"].setText("check these names" if unlisted else "all names listed")


# ---------- Inventory and history views ----------
def item_row_mark(state, item):
    if item.get("game_id") is not None:
        return LISTED_MARK
    return list_mark(state.get("names"), item["name"], item["tab"])


SORT_ROLE = Qt.UserRole + 3


class NumberCell(QTableWidgetItem):
    """The one class in the app: Qt sorts table cells by their text, and its
    tables drop thousands separators from real numbers, so a cell that shows
    "2,000,000" but sorts by the number needs its own comparison."""

    def __lt__(self, other):
        a, b = self.data(SORT_ROLE), other.data(SORT_ROLE)
        if a is None or b is None:
            return (a is None) and (b is not None)     # empty cells sort first
        return a < b


def number_item(value, text=None):
    """A cell showing the number with commas (sorts by number). text: tooltip."""
    item = NumberCell("" if value is None else f"{value:,.0f}")
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    if value is not None:
        item.setData(SORT_ROLE, float(value))
    if text:
        item.setToolTip(text)
    return item


def editable_number(item):
    item.setFlags(item.flags() | Qt.ItemIsEditable)
    return item


def price_item(price, amount):
    """Value cell: number, tooltip with range and liquidity, link kept for double-click."""
    item = number_item(amount)
    if price:
        _, basis = portfolio.value_basis(price)
        lines = [{"Cozy 7-day": "Value: Cozy Markets' 7-day typical (median of its daily "
                                "usual price over the last 7 days).",
                  "mesos 7-day": "Value: 7-day typical from mesos.watch (median of the daily "
                                 "lowest ask over the last 7 logged days).",
                  }.get(basis, "Value: 30-day typical (no 7-day figure yet).")]
        mesos7, days = price.get("ask7"), price.get("ask_days", 0)
        if basis == "Cozy 7-day":
            lines.append(f"Cross-check, mesos.watch 7-day: {mesos7:,.0f} ("
                         f"{(mesos7 / price['cozy7'] - 1) * 100:+.0f}% vs Cozy)" if mesos7 else
                         f"Cross-check, mesos.watch 7-day: {days} of {market.ASK_DAYS} days "
                         "logged so far")
        lines.append(f"30-day typical {portfolio.short_mesos(price.get('typical'))} "
                     f"(from {price.get('source')}, {price.get('at', '?')[:16]})")
        if price.get("sales_30d") is not None:
            lines.append(f"{price['sales_30d']:,} sales in 30 days, {price.get('listings') or 0} "
                         f"listings now, cheapest {portfolio.short_mesos(price.get('cheapest'))}")
        if price.get("low") is not None:
            lines.append(f"MesoWatch range {portfolio.short_mesos(price.get('low'))} - "
                         f"{portfolio.short_mesos(price.get('high'))}, liquidity "
                         f"{price.get('liquidity') or '?'}")
        if price.get("url"):
            lines.append(f"Double-click to open {price['url']}")
        item.setToolTip("\n".join(lines))
        item.setData(Qt.UserRole + 2, price.get("url"))
    return item


CASE_WORDS = {"quick: under lowest": "quick", "overnight: top 3": "top 3",
              "slow: near worth": "slow", "no listings": "worth", "no fresh listings": "worth"}


def fresh_ladder(state, name):
    """The playbook result from listings fetched in the last LADDER_KEEP_MINUTES, or None."""
    at, result = (state.get("ladders") or {}).get(name, (0, None))
    return result if time.time() - at < LADDER_KEEP_MINUTES * 60 else None


def list_advice(price, ladder=None):
    """The suggested listing: the playbook from live listings when fetched recently
    (ladder), else from the prices call."""
    return ladder or tracker.sell_advice(price)


def fees_text(item, value):
    """What a sale at this price keeps after each fee, and the profit against the price
    paid / box / drop (portfolio.at_price)."""
    if value is None:
        return ""
    info = portfolio.at_price(item, value)
    (shop, shop_p), (trade, trade_p) = info["shop"], info["trade"]
    lines = [f"At {value:,.0f} you keep {shop:,.0f} in the shop "
             f"({portfolio.fee_text('shop')}) or {trade:,.0f} traded to a player "
             f"({portfolio.fee_text('trade')})."]
    what = {"price paid": "the price paid", "box": "the box", "drop": "a drop (cost 0)"}
    if shop_p is None:
        lines.append("Profit: no box price yet (Boxes tab).")
    else:
        cost = "" if info["what"] == "drop" else f" {info['cost']:,.0f}"
        lines.append(f"Profit vs {what[info['what']]}{cost}: {shop_p:+,.0f} shop, "
                     f"{trade_p:+,.0f} trade.")
    return "\n".join(lines)


def list_at_item(price, ladder=None, item=None):
    """List at: the playbook from live listings when they were fetched recently
    (ladder), else from the prices call. The text says which case applied; the
    tooltip shows what you keep after the 3% shop / 5% trade fee and the profit."""
    advice = list_advice(price, ladder)
    value = advice.get("list_at")
    cell = number_item(value)
    case = CASE_WORDS.get(advice.get("case"), "")
    if value is not None and case:
        cell.setText(f"{value:,.0f} \u00b7 {case}")
    tip = advice["text"]
    if ladder:
        tip += "\nFrom live listings (mesos.watch)."
    else:
        tip += "\nFrom the prices call; open Listings for the fresh ladder."
    if item is not None and value is not None:
        tip += "\n\n" + fees_text(item, value)
    cell.setToolTip(tip)
    if ladder and advice.get("ladder", {}).get("outliers"):
        cell.setForeground(QBrush(QColor(theme.WARN)))
    return cell


def percent_item(value, tip="", good_up=True):
    """'+11%' cell (sorts by the number), green / red past +-10%."""
    cell = NumberCell("" if value is None else f"{value:+.0f}%")
    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    if value is not None:
        cell.setData(SORT_ROLE, float(value))
        cell.setToolTip(tip)
        colour = (theme.GOOD if (value >= 10) == good_up else theme.BAD) \
            if abs(value) >= 10 else theme.MUTED
        cell.setForeground(QBrush(QColor(colour)))
    return cell


def yesterday_item(price):
    """Ask yesterday: the last lowest ask logged yesterday (mesos.watch), with today's
    change in the tooltip."""
    before = (price or {}).get("ask_yesterday")
    now = (price or {}).get("cheapest")
    if before is None:
        return number_item(None, "No lowest ask was logged yesterday (prices are logged "
                                 "when MIMS updates them).")
    tip = (f"Lowest ask yesterday: {before:,.0f} (the last one logged that day, "
           "mesos.watch).")
    if now:
        tip += f"\nToday {now:,.0f}: {(now / before - 1) * 100:+.0f}% since yesterday."
    return number_item(before, tip)


def vs_worth_item(price):
    above = portfolio.vs_worth(price)
    worth, _ = portfolio.value_basis(price)
    tip = "" if above is None else (
        f"Lowest ask {price['cheapest']:,.0f} against worth {worth:,.0f} "
        f"({portfolio.value_label(price)}). +{portfolio.SELL_ABOVE_WORTH}% or more, rising and "
        "selling easily = Sell now.")
    return percent_item(above, tip)


def change1_item(price):
    change = (price or {}).get("cozy_change1")
    return percent_item(None if change is None else change * 100,
                        "Cozy Markets: usual price today against yesterday.")


def supply_item(price):
    hours = tracker.supply_hours(price)
    cell = NumberCell(tracker.supply_text(hours))
    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
    if hours is not None:
        cell.setData(SORT_ROLE, hours)
        cell.setToolTip(f"{price.get('listings')} listings now, {price.get('sales_30d'):,} sales "
                        "in 30 days: how long the current listings would take to sell.")
    return cell


def action_item(label, reason):
    """'● Sell now' in its colour; quiet labels (Hold, Keep) in grey."""
    cell = text_item(f"\u25cf {label}" if label else "")
    cell.setData(SORT_ROLE, label)
    if reason:
        cell.setToolTip(reason)
    colour = ACTION_COLOURS.get(label)
    cell.setForeground(QBrush(QColor(colour or theme.MUTED)))
    if colour:
        font = QFont()
        font.setBold(True)
        cell.setFont(font)
    return cell


def item_action(item, price, copies):
    """Rules v2 (portfolio.action). The own-log Sell / Buy zones no longer override
    it: Buy zone is for the watchlist (Dec 31 plan)."""
    return portfolio.action(item, price, copies)


def category_item(item_or_none, suggestion):
    if item_or_none:
        cell = text_item(portfolio.label(item_or_none))
    else:
        cell = text_item(f"suggest: {portfolio.label(suggestion)}" if suggestion else "")
        font = QFont()
        font.setItalic(True)
        cell.setFont(font)
        cell.setForeground(QBrush(QColor(theme.MUTED)))
        cell.setToolTip("No category yet. Select items and use Category, or "
                        "'Use suggestions'.")
    return cell


def trend_item(price):
    """Short '▲ 44%' / '▼ 20%' / '• 0%' (sorts by the number); the full
    wording ('+44% vs 30d rising') is in the tooltip."""
    t = portfolio.momentum(price)
    if t is None:
        cell = NumberCell("")
    else:
        arrow = "\u25b2" if t >= 3 else "\u25bc" if t <= -3 else "\u2022"
        cell = NumberCell(f"{arrow} {abs(t):.0f}%")
        cell.setData(SORT_ROLE, float(t))
        lines = [f"{t:+.0f}% in 7 days: " + ("Cozy Markets' change in its usual price"
                                              if price.get("cozy_change7") is not None
                                              else "MesoWatch's 7-day trend")]
        if price.get("premium") is not None:
            lines.append(f"(mesos.watch: cheapest listing {price['premium']:+.0f}% vs its 30-day "
                         "typical)")
        cell.setToolTip("\n".join(lines))
        cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
    if t is not None and t <= -10:
        cell.setForeground(QBrush(QColor(theme.BAD)))
    elif t is not None and t >= 10:
        cell.setForeground(QBrush(QColor(theme.GOOD)))
    else:
        cell.setForeground(QBrush(QColor(theme.MUTED)))
    return cell


SPARK_SIZE = (96, 26)
SPARK_COLOUR = charts.SERIES[0]


def sparkline_pixmap(values):
    """A small line of the prices (oldest left), with a dot on the latest. No axes:
    the exact numbers are in the cell's tooltip."""
    w, h = SPARK_SIZE
    ratio = 2.0                                           # drawn at 2x, sharp on high-DPI
    pixmap = QPixmap(int(w * ratio), int(h * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    low, high = min(values), max(values)
    pad = 4

    def point(i, v):
        x = pad + (w - 2 * pad) * (i / (len(values) - 1) if len(values) > 1 else 1)
        y = h / 2 if high == low else pad + (h - 2 * pad) * (high - v) / (high - low)
        return x, y

    if len(values) > 7:                                   # the last 7 days: what Value uses
        left = point(len(values) - 7, values[-7])[0]
        shade = QColor(SPARK_COLOUR)
        shade.setAlpha(40)
        painter.fillRect(QRectF(left, 1, w - left - 1, h - 2), shade)

    if len(values) > 1:
        path = QPainterPath()
        path.moveTo(*point(0, values[0]))
        for i, v in enumerate(values[1:], 1):
            path.lineTo(*point(i, v))
        pen = QPen(QColor(SPARK_COLOUR), 1.5)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(path)
    x, y = point(len(values) - 1, values[-1])
    painter.setPen(QPen(QColor(theme.PANEL), 1.5))   # ring in the table colour
    painter.setBrush(QColor(SPARK_COLOUR))
    painter.drawEllipse(x - 3, y - 3, 6, 6)
    painter.end()
    return pixmap


VALUE_SOURCE_COLOURS = {"Cozy": charts.SERIES[0], "mesos.watch": charts.SERIES[1]}


def value_source_item(price):
    """'Value from' cell: which source and window the Value comes from, in the
    source's colour, so values can be weighed against real sales."""
    label = portfolio.value_label(price)
    cell = text_item(label)
    if label:
        colour = next((c for name, c in VALUE_SOURCE_COLOURS.items() if label.startswith(name)),
                      theme.MUTED)
        cell.setForeground(QBrush(QColor(colour)))
        cell.setToolTip({"Cozy 7d": "Cozy Markets: median of its daily usual price over the "
                                    "last 7 days.",
                         "mesos.watch 7d": "mesos.watch: median of the daily lowest ask over "
                                           "the last 7 logged days."}.get(
            label, "30-day typical price: no 7-day figure for this item yet."))
    return cell


def cozy_item(row, cache):
    """Cozy column: Cozy Markets' usual price (double-click opens its page)."""
    cell = number_item((row or {}).get("usual"))
    if not row or row.get("usual") is None:
        cell.setToolTip("Not in Cozy Markets' prices (or no Cozy key saved).")
        return cell
    short = cozy.basis_text({"cozy_basis": row.get("basis"), "cozy_window": row.get("window")})
    if short:
        cell.setText(f"{row['usual']:,.0f} \u00b7 {short}")
    basis = "listed for" if row.get("basis") == "listed" else "sold for"
    window = {"day": "the last day", "3d": "the last 3 days", "week": "the last week"}.get(
        row.get("window"), row.get("window") or "?")
    lines = [f"{cozy.CREDIT}: usual {row['usual']:,.0f} (the middle of what it {basis} over "
             f"{window})", f"This week: {row.get('sales') or 0:,} sales, "
             f"{row.get('listings') or 0:,} listings"]
    entry = (cache.get("history") or {}).get(str(row.get("item_id"))) or {}
    if entry.get("change_7d") is not None:
        lines.append(f"{entry['change_7d'] * 100:+.0f}% in 7 days (low "
                     f"{entry.get('low_7d') or 0:,.0f}, high {entry.get('high_7d') or 0:,.0f})")
    status = cozy.status_text(cache)
    if status:
        lines.append(f"Cozy {status}")
    if row.get("url"):
        lines.append(f"Double-click to open {row['url']}")
        cell.setData(Qt.UserRole + 2, row["url"])
    cell.setToolTip("\n".join(lines))
    return cell


def item_series(state, name, cozy_row):
    """(series, source text) for the Chart column: Cozy's 30 days of usual prices
    when it has them, else the app's own daily log."""
    if cozy_row:
        points = cozy.series(state.get("cozy") or {}, cozy_row.get("item_id"))
        if len(points) >= 2:
            return points, "Cozy Markets usual price per day (its 30-day history)."
    return (state.get("series") or {}).get(name), ("Typical price per day from your own log "
                                                   "(mesos.watch preferred).")


def sparkline_item(series, source="Typical price per day from your own log (mesos.watch "
                                  "preferred)."):
    """The Chart cell: the item's price over the logged days (sorts by the change
    from the first day to the last). series: [(day, price)], oldest first."""
    cell = NumberCell("")
    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
    if not series:
        return cell
    values = [v for _, v in series]
    cell.setData(Qt.DecorationRole, sparkline_pixmap(values))
    first, last = values[0], values[-1]
    lines = [f"{len(values)} day(s) logged, {series[0][0]} to {series[-1][0]}",
             f"Now {last:,.0f}  (low {min(values):,.0f}, high {max(values):,.0f})"]
    if len(values) > 1 and first:
        change = (last / first - 1) * 100
        cell.setData(SORT_ROLE, change)
        lines.insert(1, f"{change:+.0f}% since {series[0][0]} ({first:,.0f})")
    else:
        lines.append("The line grows as prices are logged, one point a day.")
    lines.append(source)
    cell.setToolTip("\n".join(lines))
    return cell


def season_item(item):
    """Season column: a flag only (guessed from the name in italics, or typed in Tags).
    Nothing acts on it: holiday items are reused all year (Jason, Dec 31)."""
    season, how = portfolio.season_of(item)
    cell = text_item(season)
    tip = "A flag only: not used for Action or List at."
    if how == "guess":
        font = QFont()
        font.setItalic(True)
        cell.setFont(font)
        tip = ("Guessed from the name. Type the season (or 'no season') in Tags to set it.\n"
               + tip)
    if season:
        cell.setForeground(QBrush(QColor(theme.MUTED)))
        cell.setToolTip(tip)
    return cell


def flags_item(flags):
    cell = text_item(", ".join(flags))
    if flags:
        cell.setForeground(QBrush(QColor(theme.WARN)))
        cell.setToolTip("\n".join(flags))
    return cell


def filtered_items(state):
    """Items after the search box and the tab / category / value-at-risk filters,
    with each item's flags worked out (item["flags"])."""
    widgets, con = state["widgets"], state["con"]
    prices = state.get("prices", {})
    every = with_box_costs(state, db.list_items(con, widgets["show_removed"].isChecked()))
    copies = portfolio.copies_by_name(every)
    search = widgets["search"].text().strip().lower()
    tab = widgets["tab_filter"].currentText()
    category = widgets["category_filter"].currentText()
    risk_only = widgets["risk_only"].isChecked()
    items = []
    for i in every:
        text = " ".join([i["name"], i["notes"] or "", i["tags"] or ""]).lower()
        if search and search not in text:
            continue
        if tab != "All tabs" and i["tab"] != tab:
            continue
        if category == "No category" and i["category"]:
            continue
        if category not in ("All categories", "No category") and \
                portfolio.label(i["category"]) != category:
            continue
        i["flags"] = (portfolio.risk_flags(i, prices, copies.get(i["name"], 1))
                      if i["status"] == "owned" else [])
        if risk_only and not i["flags"]:
            continue
        items.append(i)
    return items


def refresh_items(state):
    widgets = state["widgets"]
    prices = state.get("prices", {})
    items = filtered_items(state)
    copies = portfolio.copies_by_name(db.list_items(state["con"]))
    state["series"] = tracker.recent_series(state["con"])
    cache = state.get("cozy") or {}
    cozy_rows = cozy.match(cache, {i["name"]: i["game_id"] for i in items})
    table = widgets["items"]
    state["loading"] = True
    table.setSortingEnabled(False)
    table.clearContents()
    if widgets["grouped"].isChecked():
        groups = {}
        for i in items:
            g = groups.setdefault((i["name"], i["icon"], i["tab"]),
                                  {"ids": [], "paid": 0.0, "picture": i["picture"],
                                   "mark": item_row_mark(state, i), "categories": set(),
                                   "flags": i["flags"], "first": i})
            g["ids"].append(i["id"])
            g["paid"] += i["price_paid"] or 0
            g["categories"].add(i["category"])
        table.setColumnCount(len(GROUP_COLUMNS))
        table.setHorizontalHeaderLabels(header_labels(GROUP_COLUMNS))
        align_headers(table, GROUP_COLUMNS)
        table.setRowCount(len(groups))
        for r, ((name, _, tab_name), g) in enumerate(sorted(groups.items())):
            icon = text_item("")
            icon.setData(Qt.DecorationRole, pixmap_from_png(g["picture"]))
            icon.setData(Qt.UserRole + 1, g["ids"])
            table.setItem(r, 0, icon)
            table.setItem(r, GCOL["Name"], text_item(name))
            table.setItem(r, GCOL["Tab"], text_item(tab_name))
            table.setItem(r, GCOL["Type"], text_item(portfolio.slot_type(g["first"]["game_id"])))
            cats = g["categories"]
            if len(cats) == 1:
                only = next(iter(cats))
                table.setItem(r, GCOL["Category"],
                              category_item(only, portfolio.suggest_category(g["first"])))
            else:
                table.setItem(r, GCOL["Category"], text_item("mixed"))
            table.setItem(r, GCOL["Count"], number_item(len(g["ids"])))
            price = prices.get(name)
            each = portfolio.value(g["first"], prices)
            table.setItem(r, GCOL["Value each"], price_item(price, each))
            table.setItem(r, GCOL["Value from"], value_source_item(price))
            table.setItem(r, GCOL["Total value"],
                          price_item(price, None if each is None else each * len(g["ids"])))
            table.setItem(r, GCOL["Lowest ask"], number_item((price or {}).get("cheapest")))
            table.setItem(r, GCOL["Yesterday"], yesterday_item(price))
            table.setItem(r, GCOL["vs worth"], vs_worth_item(price))
            table.setItem(r, GCOL["1d"], change1_item(price))
            table.setItem(r, GCOL["Trend"], trend_item(price))
            table.setItem(r, GCOL["Chart"], sparkline_item(*item_series(state, name,
                                                                        cozy_rows.get(name))))
            table.setItem(r, GCOL["Cozy"], cozy_item(cozy_rows.get(name), cache))
            table.setItem(r, GCOL["Action"], action_item(*item_action(
                g["first"], price, copies.get(name, 1))))
            table.setItem(r, GCOL["Season"], season_item(g["first"]))
            table.setItem(r, GCOL["From"], from_item(g["first"], state.get("box_summary") or {},
                                                     prices, state.get("names")))
            table.setItem(r, GCOL["Total paid"], number_item(g["paid"] or None))
            table.setItem(r, GCOL["Flags"], flags_item(g["flags"]))
            table.setItem(r, GCOL["In list"], mark_item(g["mark"]))
    else:
        table.setColumnCount(len(ITEM_COLUMNS))
        table.setHorizontalHeaderLabels(header_labels(ITEM_COLUMNS))
        align_headers(table, ITEM_COLUMNS)
        table.setRowCount(len(items))
        for r, i in enumerate(items):
            icon = text_item("")
            icon.setData(Qt.DecorationRole, pixmap_from_png(i["picture"]))
            icon.setData(Qt.UserRole, i["id"])
            icon.setData(Qt.UserRole + 1, [i["id"]])
            table.setItem(r, 0, icon)
            price = prices.get(i["name"])
            ladder = fresh_ladder(state, i["name"])
            list_at = (list_advice(price, ladder).get("list_at")
                       if i["status"] == "owned" else None)
            i["list_at"] = list_at
            amount, kind = portfolio.paid_profit(i, prices, sale=list_at)
            cells = {
                "Name": text_item(i["name"]),
                "Tab": text_item(i["tab"]),
                "Type": text_item(portfolio.slot_type(i["game_id"])),
                "Lowest ask": number_item((price or {}).get("cheapest")),
                "Yesterday": yesterday_item(price),
                "List at": (list_at_item(price, ladder, i)
                            if i["status"] == "owned" else text_item("")),
                "vs worth": vs_worth_item(price),
                "1d": change1_item(price),
                "From": from_item(i, state.get("box_summary") or {}, prices, state.get("names")),
                "Supply": supply_item(price),
                "Action": action_item(*item_action(i, price, copies.get(i["name"], 1))),
                "Category": category_item(i["category"], portfolio.suggest_category(i)),
                "Value": price_item(price, portfolio.value(i, prices)),
                "Value from": value_source_item(price),
                "Trend": trend_item(price),
                "Chart": sparkline_item(*item_series(state, i["name"],
                                                     cozy_rows.get(i["name"]))),
                "Cozy": cozy_item(cozy_rows.get(i["name"]), cache),
                "Profit": number_item(amount, profit_tip(i, kind)),
                "Price paid": editable_number(number_item(i["price_paid"])),
                "Days held": number_item(portfolio.days_held(i)),
                "Season": season_item(i),
                "Flags": flags_item(i["flags"]),
                "Status": text_item(i["status"]),
                "Date acquired": text_item(i["acquired"], editable=True),
                "Source": text_item(i["source"], editable=True),
                "Tags": text_item(i["tags"], editable=True),
                "Notes": text_item(i["notes"], editable=True),
                "First seen": text_item(i["first_seen"]),
                "Last seen": text_item(i["last_seen"]),
                "In list": mark_item(item_row_mark(state, i)),
            }
            if amount is not None:
                cells["Profit"].setForeground(QBrush(QColor(theme.GOOD if amount >= 0
                                                            else theme.BAD)))
            colour = STATUS_COLOURS.get(i["status"])
            if colour:
                cells["Status"].setForeground(QBrush(QColor(colour)))
            for name, cell in cells.items():
                table.setItem(r, COL[name], cell)
    table.setSortingEnabled(True)
    grouped = widgets["grouped"].isChecked()
    apply_hidden_columns(state, GROUP_COLUMNS if grouped else ITEM_COLUMNS,
                         "groups" if grouped else "items")
    table.resizeColumnsToContents()
    for c in range(table.columnCount()):
        table.setColumnWidth(c, min(table.columnWidth(c) + 12, 280))
    table.setColumnWidth(0, 52)
    state["loading"] = False
    names = len({i["name"] for i in items})
    widgets["counts"].setText(f"{len(items)} items, {names} different names. "
                              f"Saved automatically in {db.DB_FILE.name}; kept between runs.")
    widgets["totals"].setText(totals_text(state))
    update_chips(state)
    update_price_times(state)


def update_price_times(state):
    """'Prices updated 3 min ago' by the Update prices button, each source in the tooltip."""
    label = state["widgets"].get("price_times")
    if label is None:
        return
    now = datetime.now()
    times = market.last_checked(state["con"])
    lines = []
    for source, name in ((market.MESOS, "mesos.watch"), (market.MESOWATCH, "MesoWatch")):
        if source in times:
            lines.append(f"{name}: checked {times[source]:%b %d %H:%M} "
                         f"({cozy.ago(now - times[source])})")
    cache = state.get("cozy") or {}
    fetched = cozy.parse_time((cache.get("usual") or {}).get("fetched_at"))
    if fetched:
        lines.append(f"Cozy Markets: checked {fetched.astimezone():%b %d %H:%M} "
                     f"({cozy.ago(cozy.utc_now() - fetched)}); {cozy.status_text(cache)}")
    if not times and not fetched:
        label.setText("Prices not updated yet")
        label.setToolTip("Press Update prices, or wait for the automatic refresh.")
        return
    newest = max(list(times.values()) + ([fetched.astimezone().replace(tzinfo=None)]
                                         if fetched else []))
    label.setText(f"Prices updated {cozy.ago(now - newest)}")
    label.setToolTip("\n".join(lines) + "\nmesos.watch is asked at most every "
                     f"{market.MESOS_CACHE_MINUTES} min; Cozy makes new prices every 6 hours.")


def with_box_costs(state, items):
    """Give items that came out of a box their share of what the boxes cost
    (item["box_cost"], item["box_name"]; tracker.box_costs). Keeps the per-box
    summary in state["box_summary"]."""
    con = state["con"]
    boxes = tracker.box_list(con)
    if not boxes:
        state["box_summary"] = {}
        return items
    costs, summary = tracker.box_costs(boxes, db.list_items(con, show_removed=True),
                                       state.get("prices", {}),
                                       state["settings"].get("stamp_value"))
    names = {b["id"]: b["name"] for b in boxes}
    for box_id, info in summary.items():
        info["name"] = names[box_id]
    state["box_summary"] = summary
    for i in items:
        if i.get("box_id") in names:
            i["box_name"] = names[i["box_id"]]
            i["box_cost"] = costs.get(i["id"])
    return items


def from_item(item, summary, prices, names):
    """From column: where the item came from when no price paid is entered: its box
    (NX), "Drop" (non-NX), or "Bought". The tooltip shows profit against one box price."""
    label, kind = portfolio.origin(item, names)
    cell = text_item(label.replace("Mystery Fashion Crate", "MFC"))   # Nexon's own short name
    colour = {"box": theme.TEXT, "paid": theme.GOOD, "nx": theme.WARN}.get(kind, theme.MUTED)
    cell.setForeground(QBrush(QColor(colour)))
    lines = []
    if kind == "box":
        info = summary.get(item.get("box_id")) or {}
        lines.append(f"From {label}: one box each at "
                     f"{portfolio.short_mesos(info.get('price')) or '?'} "
                     f"({info.get('from') or 'no price'})"
                     + (f", plus {info['extra']} extra box(es) shared by worth"
                        if info.get("extra") else ""))
        if item.get("box_cost") is not None:
            amount, how = portfolio.profit(item, prices, paid=item["box_cost"],
                                           sale=item.get("list_at"))
            if amount is not None:
                sale = ("the List at price" if item.get("list_at") is not None
                        and item.get("status") == "owned" else "sale")
                lines.append(f"{how.capitalize()} profit vs the box: {amount:+,.0f} "
                             f"({sale} less the 3% shop fee, less {item['box_cost']:,.0f})")
                if item.get("status") == "owned" and item.get("list_at") is not None:
                    lines.append(fees_text(item, item["list_at"]))
        else:
            lines.append("No box price yet: type a cost or stamps in the Boxes tab.")
    elif kind == "nx":
        lines.append("An NX item not linked to a box: use More > Came from box..., or type a "
                     "price paid if you bought it.")
    elif kind == "drop":
        lines.append("Not an NX item and no price paid: counted as a drop (cost 0).")
    else:
        lines.append("A price paid is entered: see Profit.")
    cell.setToolTip("\n".join(lines))
    return cell


def profit_tip(item, kind):
    if not kind:
        return ("Only with a price paid (type it in Price paid). Box items: hover From for "
                "profit vs the box.")
    if kind == "realised":
        via = item.get("sold_via") or "shop"
        return (f"Realised profit: sold for {item['sold_price']:,.0f} less the "
                f"{portfolio.fee_text(via)}, less the price paid {item['price_paid']:,.0f}.")
    if item.get("list_at") is not None:
        return ("Profit if it sells at the List at price in the shop (3% fee), less the "
                f"price paid {item['price_paid']:,.0f}.\n" + fees_text(item, item["list_at"]))
    return (f"Unrealised profit: Value less the 3% shop fee, less the price paid "
            f"{item['price_paid']:,.0f} (no List at price yet).")


def list_prices(state, items):
    """{item id: List at price} for owned items: the selling playbook from fresh live
    listings (outliers and stale asks skipped) when fetched, else from the prices call."""
    prices = state.get("prices", {})
    out = {}
    for i in items:
        if i.get("status") == "owned":
            price = prices.get(i["name"])
            if price:
                out[i["id"]] = list_advice(price, fresh_ladder(state, i["name"])).get("list_at")
    return out


def totals_text(state):
    """One line per category: count, cost, value at the List at price, profit; then the
    whole inventory."""
    items = with_box_costs(state, db.list_items(state["con"], show_removed=True))
    prices = state.get("prices", {})
    sale = list_prices(state, items)
    totals = portfolio.category_totals(items, prices, sale)
    owned = [i for i in items if i.get("status") == "owned"]
    listed = sum(t["value"] for t in totals.values())
    worth = sum(portfolio.value(i, prices) or 0 for i in owned)
    parts = []
    if listed:
        parts.append(f"<b>Inventory at List at {portfolio.short_mesos(listed)}</b> (you keep "
                     f"{portfolio.short_mesos(portfolio.net(listed))} after the 3% shop fee; "
                     f"worth {portfolio.short_mesos(worth)})")
    for key in list(portfolio.CATEGORIES) + [""]:
        t = totals.get(key)
        if not t or not (t["count"] or t["realised"]):
            continue
        name = portfolio.label(key) or "No category"
        bits = [f"<b>{name}</b> {t['count']}"]
        if t["cost"]:
            bits.append(f"cost {portfolio.short_mesos(t['cost'])}")
        if t["priced"]:
            bits.append(f"at List at {portfolio.short_mesos(t['value'])}")
        if t["unrealised"] and key != "keep":
            colour = theme.GOOD if t["unrealised"] >= 0 else theme.BAD
            bits.append(f"<span style='color:{colour}'>{portfolio.short_mesos(t['unrealised'])}"
                        " if sold</span>")
        if t["realised"]:
            colour = theme.GOOD if t["realised"] >= 0 else theme.BAD
            bits.append(f"<span style='color:{colour}'>{portfolio.short_mesos(t['realised'])}"
                        " made</span>")
        parts.append(" \u00b7 ".join(bits))
    return " &nbsp;&nbsp;|&nbsp;&nbsp; ".join(parts) or "No items yet."


def selected_any_ids(state):
    """Item ids of the selected rows, in either view (a group row = all its items)."""
    table = state["widgets"]["items"]
    ids = []
    for r in sorted({index.row() for index in table.selectedIndexes()}):
        cell = table.item(r, 0)
        if cell and cell.data(Qt.UserRole + 1):
            ids.extend(cell.data(Qt.UserRole + 1))
    return ids


def set_selected_category(state, category):
    ids = selected_any_ids(state)
    if not ids:
        QMessageBox.information(state["window"], "Nothing selected", "Select items first.")
        return
    changed = db.set_category(state["con"], ids, category)
    set_status_text(state, f"Category set on {changed} item(s)." if category else
                    f"Category cleared on {changed} item(s).")
    refresh_items(state)
    refresh_history(state)


def apply_suggestions(state):
    """Give each selected item (or, with none selected, every item without a
    category) its suggested category, after a Yes/No."""
    items = {i["id"]: i for i in db.list_items(state["con"], show_removed=True)}
    ids = selected_any_ids(state) or [i for i, item in items.items() if not item["category"]]
    plan = {}
    for item_id in ids:
        item = items.get(item_id)
        if item and not item["category"]:
            suggestion = portfolio.suggest_category(item)
            if suggestion:
                plan.setdefault(suggestion, []).append(item_id)
    if not plan:
        QMessageBox.information(state["window"], "No suggestions",
                                "No suggestions for these items. Suggestions come from the "
                                "Source and Price paid columns (e.g. source 'crate' -> Held: "
                                "pure, a price paid -> Flip).")
        return
    lines = "\n".join(f"{portfolio.label(k)}: {len(v)} item(s)" for k, v in plan.items())
    answer = QMessageBox.question(state["window"], "Use suggestions",
                                  f"Set these categories?\n\n{lines}",
                                  QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
    if answer != QMessageBox.Yes:
        return
    for category, item_ids in plan.items():
        db.set_category(state["con"], item_ids, category)
    set_status_text(state, f"Suggested categories set on {sum(map(len, plan.values()))} item(s).")
    refresh_items(state)
    refresh_history(state)


def open_price_page(state, row, column):
    cell = state["widgets"]["items"].item(row, column)
    url = cell.data(Qt.UserRole + 2) if cell else None
    if url:
        QDesktopServices.openUrl(QUrl(url))


# ---------- Market prices (mesos.watch with a token, plus meso.watch; see market.py) ----------
def wanted_items(state):
    """{name: game id or None} to price: owned items, the watchlist and box contents."""
    con = state["con"]
    wanted = {}
    for i in db.list_items(con):
        if i["status"] == "owned":
            wanted[i["name"]] = wanted.get(i["name"]) or i["game_id"]
    for row in tracker.watch_list(con):
        wanted[row["name"]] = wanted.get(row["name"]) or row["game_id"]
    for box in tracker.box_list(con):
        if (box.get("note") or "").startswith(tracker.CRATE_NOTE):
            pass            # crate contents (hundreds of items): priced from Cozy's file only
        else:
            for row in tracker.box_items(con, box["id"]):
                wanted[row["name"]] = wanted.get(row["name"]) or row["game_id"]
        if box.get("market_name"):                  # the box itself, for its cost basis
            gid, _ = tracker.game_id_for_name(state.get("names"), box["market_name"])
            wanted[box["market_name"]] = wanted.get(box["market_name"]) or gid
    return wanted


def start_prices_refresh(state, by_hand=False):
    """Look up owned items in the background: one batched mesos.watch call (if a
    token is saved and the last call is 15+ min old), and meso.watch for items not
    looked up there in 4 hours (7-day trend, link; or the price when mesos.watch
    can't give one)."""
    settings = state["settings"]
    if not settings.get("market_on", True):
        if by_hand:
            set_status_text(state, "Market prices are turned off (Scan & settings).")
        return
    if state.get("prices_thread") and state["prices_thread"].is_alive():
        return
    wanted = wanted_items(state)
    names = sorted(wanted)
    token = state.get("token")
    ids = {}
    if token:
        due = set(market.due(state["con"], names, source=market.MESOS))
        ids = {n: gid for n, gid in wanted.items() if gid and n in due}
    use_free = settings.get("mesowatch_on", True) or not token
    free = market.due(state["con"], names) if use_free else []
    cozy_key, cache = state.get("cozy_key"), state.get("cozy") or {}
    cozy_wanted = cozy_work(cache, wanted) if cozy_key else None
    ladder_ids = sell_now_ladders_due(state) if token else {}
    crate_cache = state.get("crates") or {}
    crates_wanted = crates_due(crate_cache)
    known = crate_names(state) if crates_wanted else set()
    if not ids and not free and not cozy_wanted and not ladder_ids and not crates_wanted:
        if by_hand:
            set_status_text(state, "Prices are up to date (mesos.watch at most every "
                                   f"{market.MESOS_CACHE_MINUTES} min, MesoWatch every "
                                   f"{market.CACHE_HOURS} h per item).")
        return
    set_status_text(state, "Looking up prices" + (f": {len(ids)} on mesos.watch" if ids else "")
                    + (f"{',' if ids else ':'} {len(free)} on MesoWatch" if free else "") + "...")

    def work():
        report = {}
        if ids:
            report["mesos"] = market.fetch_mesos(ids, token, stop=lambda: state.get("closing"))
        if free:
            report["free"] = market.fetch(free, stop=lambda: state.get("closing"))
        if ladder_ids:
            report["ladders"] = {}
            for name, game_id in ladder_ids.items():
                if state.get("closing"):
                    break
                try:
                    report["ladders"][name] = market.listings(game_id, token)
                except Exception as error:
                    report["ladders"][name] = {"error": str(error)}
        if crates_wanted:
            crate_copy = json.loads(json.dumps(crate_cache))
            report["crates"] = (crate_copy, crates.refresh(crate_copy, known,
                                                           stop=lambda: state.get("closing")))
        if cozy_wanted:
            copy = json.loads(json.dumps(cache))           # the UI keeps reading the old one
            report["cozy"] = (copy, cozy.refresh(cozy_key, copy, wanted,
                                                 stop=lambda: state.get("closing")))
        state["prices_report"] = report

    state["prices_thread"] = threading.Thread(target=work, daemon=True)
    state["prices_thread"].start()


def crates_due(cache):
    """True when Nexon's news index is a day old (or never read)."""
    last = cache.get("index_at")
    return not last or crates.utc_now() - datetime.fromisoformat(last) >= crates.INDEX_EVERY


def crate_names(state):
    """Equipment names a crate can give: the item-name list plus Cozy's items."""
    rows = ((state.get("cozy") or {}).get("usual") or {}).get("rows") or []
    return crates.known_equips(state.get("names"), rows)


def sync_crates(state):
    """Boxes from the crate lists, and items linked to their crate. Returns
    (crates found, items newly linked)."""
    lists = crates.crate_lists(state.get("crates") or {}, crate_names(state))
    if not lists:
        return 0, 0
    ids = tracker.box_sync(state["con"], lists, state.get("names"))
    return len(lists), tracker.auto_link_boxes(state["con"], lists, ids)


def sell_now_ladders_due(state):
    """{name: game id} of owned Sell now items whose live listings are older than
    SELL_NOW_LISTINGS_MINUTES (at most LISTINGS_PER_REFRESH, and only while more than
    LISTINGS_RESERVE mesos.watch calls are left today). One call each."""
    left = state.get("mesos_left")
    if left is not None and left <= LISTINGS_RESERVE:
        return {}
    prices = state.get("prices") or {}
    items = with_box_costs(state, db.list_items(state["con"]))
    copies = portfolio.copies_by_name(items)
    due = {}
    for i in items:
        if i["status"] != "owned" or not i["game_id"] or i["name"] in due:
            continue
        if portfolio.action(i, prices.get(i["name"]), copies.get(i["name"], 1))[0] != "Sell now":
            continue
        at, _ = (state.get("ladders") or {}).get(i["name"], (0, None))
        if time.time() - at >= SELL_NOW_LISTINGS_MINUTES * 60:
            due[i["name"]] = i["game_id"]
        if len(due) >= LISTINGS_PER_REFRESH:
            break
    return due


def scammer_check(state):
    cache = state.get("cozy") or {}
    return lambda owner: cozy.scammer(cache, owner)


def keep_ladder(state, name, rows):
    """Work out the playbook for fetched listings, keep it for List at, and save the
    compact ladder summary (no sellers) for the model."""
    result = tracker.playbook(rows, state.get("prices", {}).get(name), scammer=scammer_check(state))
    state.setdefault("ladders", {})[name] = (time.time(), result)
    try:
        tracker.save_ladder(state["con"], name, result["summary"])
    except Exception as error:
        log_error(f"ladder: could not save for {name}: {error}")
    return result


def load_prices(state):
    """market.latest plus Cozy's figures (cozy7 for Value, cozy_usual, cozy_url)."""
    return cozy.merge(market.latest(state["con"]), state.get("cozy") or {}, wanted_items(state))


def cozy_work(cache, wanted):
    """True if Cozy has something due: a new usual-prices or scammer file, or the
    daily history of an owned item."""
    if cozy.due(cache.get("usual")) or cozy.due(cache.get("scammers")):
        return True
    return any(cozy.history_due(cache, row.get("item_id"))
               for row in cozy.match(cache, wanted).values() if row.get("item_id"))


def finish_prices_refresh(state):
    report, state["prices_report"] = state["prices_report"], None
    parts, failed = [], []
    if "cozy" in report:
        cache, result = report["cozy"]
        state["cozy"] = cache
        try:
            cozy.save_cache(cache)
        except OSError as error:
            log_error(f"cozy: could not save the local copy: {error}")
        words = {"new": "new prices", "same": "no change", "skipped": "up to date"}
        parts.append(f"Cozy {words.get(result['usual'], 'not reached')}"
                     + (f", {result['histories']} histories" if result["histories"] else ""))
        failed += result["errors"]
    if "crates" in report:
        crate_cache, crate_result = report["crates"]
        state["crates"] = crate_cache
        try:
            crates.save_cache(crate_cache)
        except OSError as error:
            log_error(f"crates: could not save the local copy: {error}")
        found_crates, newly = sync_crates(state)
        parts.append(f"Nexon news: {found_crates} crate list(s)"
                     + (f", {newly} item(s) linked to their crate" if newly else ""))
        failed += crate_result["errors"]
        refresh_boxes(state, keep=True)
    if "mesos" in report:
        found, left = report["mesos"]
        have, missing, errors = market.save(state["con"], found, source=market.MESOS)
        # Where the cheapest listing is: kept in memory for the watchlist, never stored.
        state["where"] = {n: r.get("where") or {} for n, r in found.items()
                          if isinstance(r, dict) and "error" not in r}
        state["mesos_left"] = left if left is not None else state.get("mesos_left")
        parts.append(f"mesos.watch {have} found" + (f", {missing} without data" if missing else "")
                     + (f", {errors} failed" if errors else "")
                     + (f" ({left} calls left today)" if left is not None else ""))
        failed += [r["error"] for r in found.values() if isinstance(r, dict) and "error" in r]
    if "free" in report:
        found = report["free"]
        have, missing, errors = market.save(state["con"], found)
        parts.append(f"MesoWatch {have} found" + (f", {missing} not listed" if missing else "")
                     + (f", {errors} failed" if errors else ""))
        failed += [r["error"] for r in found.values() if isinstance(r, dict) and "error" in r]
    if failed:
        log_error(f"prices: {len(failed)} lookup(s) failed, e.g. {failed[0]}")
    state["prices"] = load_prices(state)
    if state.get("cozy"):             # the file we hold, new or not (stored once per file)
        try:
            stored = cozy.save_snapshot(state["con"], state["cozy"])
            if stored:
                parts.append(f"{stored:,} Cozy prices kept for the model")
        except Exception as error:
            log_error(f"cozy: could not keep the snapshot: {error}")
    for name, rows in (report.get("ladders") or {}).items():
        if isinstance(rows, dict):
            failed.append(rows["error"])
        else:
            keep_ladder(state, name, rows)
    if report.get("ladders"):
        parts.append(f"live listings for {len(report['ladders'])} Sell now item(s)")
    owned = with_box_costs(state, db.list_items(state["con"]))
    tracker.record_value(state["con"], owned, state["prices"], sale=list_prices(state, owned))
    copies = portfolio.copies_by_name(owned)
    actions = {i["name"]: portfolio.action(i, state["prices"].get(i["name"]),
                                           copies.get(i["name"], 1))[0]
               for i in owned if i["status"] == "owned"}
    tracker.record_checks(state["con"], list(actions), state["prices"], actions=actions)
    text = "Prices: " + "; ".join(parts)
    add_event(state, text)
    set_status_text(state, text + ("." if not failed else f". Failed: {failed[0][:80]}"))
    if state["widgets"].get("cozy_status") is not None:
        state["widgets"]["cozy_status"].setText(cozy_status_text(state))
    refresh_items(state)
    refresh_market_tabs(state)
    announce_deals(state)


def delete_market_data(state):
    answer = QMessageBox.question(
        state["window"], "Delete stored prices",
        "Delete every stored market price from mesos.watch and MesoWatch (the running log "
        "too)? Your own data (price paid, sale prices) is kept.",
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    if answer != QMessageBox.Yes:
        return
    removed = market.delete_all(state["con"])
    state["prices"] = {}
    set_status_text(state, f"Deleted {removed} stored price row(s).")
    refresh_items(state)


def name_completer(state, parent):
    names = state.get("names")
    words = (names["cash"] + item_names.names_for_tab(names, "Equip")) if names else []
    completer = QCompleter(sorted(set(words)), parent)
    completer.setCaseSensitivity(Qt.CaseInsensitive)
    completer.setFilterMode(Qt.MatchContains)
    return completer


def refresh_market_tabs(state):
    refresh_watch(state)
    refresh_boxes(state)
    refresh_value(state)
    refresh_market(state)
    refresh_news(state)


# ---------- Market tab: the busiest items, owned or not ----------
MARKET_COLUMNS = ["Item", "Usual", "Sales", "Mesos / week", "Listings", "3d", "7d", "14d",
                  "Forecast 3d", "Forecast 7d", "Forecast 14d", "Crate", "News", "Owned", "Why"]
MARKET_REFRESH_MS = 10 * 60 * 1000      # the collector writes in the background


def build_market_tab(state):
    w = state["widgets"]
    page = QWidget()
    layout = QVBoxLayout(page)
    bar = QHBoxLayout()
    w["market_search"] = QLineEdit()
    w["market_search"].setPlaceholderText("Search items")
    w["market_swing"] = QCheckBox("Swing candidates only")
    w["market_swing"].setToolTip(f"Named in patch notes or event news in the last "
                                 f"{screener.NEWS_FRESH_DAYS} days, or forecast to move "
                                 f"{screener.SWING_FORECAST:.0f}%+ over 3, 7 or 14 days (only "
                                 "once that forecast has passed its backtest). 1-day moves "
                                 "don't count.")
    w["market_not_owned"] = QCheckBox("Not owned only")
    w["market_nx"] = QCheckBox("NX only")
    watch = QPushButton("Watch selected")
    watch.setToolTip("Add the selected items to the Watchlist (Buy zone alerts).")
    for widget in (w["market_search"], w["market_swing"], w["market_nx"], w["market_not_owned"]):
        bar.addWidget(widget)
    bar.addStretch(1)
    bar.addWidget(watch)
    layout.addLayout(bar)
    w["market_model"] = QLabel()
    w["market_model"].setObjectName("muted")
    w["market_model"].setWordWrap(True)
    layout.addWidget(w["market_model"])
    table = QTableWidget(0, len(MARKET_COLUMNS))
    table.setHorizontalHeaderLabels(MARKET_COLUMNS)
    align_headers(table, MARKET_COLUMNS)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.horizontalHeader().setStretchLastSection(True)
    w["market"] = table
    layout.addWidget(table)
    credit = QLabel(f"<a href='{cozy.SITE}' style='color:{theme.MUTED}'>{cozy.CREDIT}</a>"
                    " &nbsp;·&nbsp; the top 500 by mesos traded this week plus every NX item selling 10+ "
                    "a week; updated by the "
                    "background collector every hour, even with MIMS closed.")
    credit.setObjectName("muted")
    credit.setOpenExternalLinks(True)
    layout.addWidget(credit)
    w["market_search"].textChanged.connect(lambda _: refresh_market(state))
    w["market_swing"].toggled.connect(lambda _: refresh_market(state))
    w["market_not_owned"].toggled.connect(lambda _: refresh_market(state))
    w["market_nx"].toggled.connect(lambda _: refresh_market(state))
    watch.clicked.connect(lambda: watch_from_market(state))
    timer = QTimer(page)
    timer.timeout.connect(lambda: refresh_market_tabs_quiet(state))
    timer.start(MARKET_REFRESH_MS)
    return page


def refresh_market_tabs_quiet(state):
    refresh_market(state)
    refresh_news(state)


def refresh_market(state):
    w = state["widgets"]
    if "market" not in w:
        return
    owned = {i["name"] for i in db.list_items(state["con"]) if i["status"] == "owned"}
    try:
        names = state.get("names") or {}
        rows = screener.rows(state["con"], owned, cash=set(names.get("cash") or []) or None)
    except Exception as error:
        log_error(f"market tab: {error}")
        rows = []
    text = w["market_search"].text().strip().lower()
    rows = [r for r in rows if (not text or text in (r["name"] or "").lower())
            and (not w["market_swing"].isChecked() or r["swing"])
            and (not w["market_not_owned"].isChecked() or not r["owned"])
            and (not w["market_nx"].isChecked() or r["nx"])]
    table = w["market"]
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        name = text_item(row["name"])
        if row["swing"]:
            name.setForeground(QBrush(QColor(theme.GOLD)))
            name.setToolTip("Swing candidate" + (f": in {row['swing_news']}"
                                                 if row["swing_news"] else ": forecast"))
        cells = [name, number_item(row["usual"], "Cozy usual price (" +
                                   ("from sales" if row["sold"] else "from listings") + ")"),
                 number_item(row["sales"]),
                 number_item(row["turnover"], "Usual price x sales this week: how much "
                             "money moves through this item"),
                 number_item(row["listings"]),
                 percent_item(row["ch3"]), percent_item(row["ch7"]), percent_item(row["ch14"]),
                 percent_item(row["f3"], row["why"]), percent_item(row["f7"], row["why"]),
                 percent_item(row["f14"], row["why"]),
                 text_item(row["crate"]), text_item(row["news"]),
                 text_item("yes" if row["owned"] else ""), text_item(row["why"])]
        for c, cell in enumerate(cells):
            table.setItem(r, c, cell)
    table.setSortingEnabled(True)
    if not state.get("market_sorted"):             # busiest first; later the user's sort stays
        table.sortItems(MARKET_COLUMNS.index("Mesos / week"), Qt.DescendingOrder)
        state["market_sorted"] = True
    table.resizeColumnsToContents()
    for c in range(table.columnCount()):
        table.setColumnWidth(c, min(table.columnWidth(c) + 12, 320))
    w["market_model"].setText(screener.model_status())


def watch_from_market(state):
    table = state["widgets"]["market"]
    names = [table.item(r, 0).text() for r in sorted({i.row() for i in table.selectedIndexes()})
             if table.item(r, 0)]
    for name in names:
        game_id, name = tracker.game_id_for_name(state.get("names"), name)
        tracker.watch_add(state["con"], name, game_id, None)
    if names:
        set_status_text(state, f"Watching {len(names)} item(s): see the Watchlist tab.")
        refresh_watch(state)
        start_prices_refresh(state)


# ---------- News tab: Nexon's Classic World posts ----------
NEWS_COLUMNS = ["Date (UTC)", "Kind", "Title", "Items named"]


def build_news_tab(state):
    w = state["widgets"]
    page = QWidget()
    layout = QVBoxLayout(page)
    table = QTableWidget(0, len(NEWS_COLUMNS))
    table.setHorizontalHeaderLabels(NEWS_COLUMNS)
    align_headers(table, NEWS_COLUMNS)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.horizontalHeader().setStretchLastSection(True)
    w["news"] = table
    layout.addWidget(table)
    note = QLabel("From Nexon's MapleStory Classic World news (checked hourly by the "
                  "background collector). Double-click a post to open it. Patch notes and "
                  "events feed the model; crate sale dates drive the crate columns.")
    note.setObjectName("muted")
    note.setWordWrap(True)
    layout.addWidget(note)
    table.cellDoubleClicked.connect(lambda r, c: open_news(state, r))
    return page


def refresh_news(state):
    w = state["widgets"]
    if "news" not in w:
        return
    rows = news.recent(state["con"], days=120)
    table = w["news"]
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        title = text_item(row["title"])
        title.setToolTip(row.get("summary") or "")
        title.setData(Qt.UserRole, row.get("url"))
        kind = text_item(row.get("category") or "")
        if row.get("category") in ("update", "events"):
            kind.setForeground(QBrush(QColor(theme.GOLD)))
        items = ", ".join(row["items"][:8]) + (f" +{len(row['items']) - 8}"
                                               if len(row["items"]) > 8 else "")
        for c, cell in enumerate([text_item(row["at"]), kind, title, text_item(items)]):
            table.setItem(r, c, cell)
    table.resizeColumnsToContents()
    for c in range(table.columnCount()):
        table.setColumnWidth(c, min(table.columnWidth(c) + 12, 520))


def open_news(state, row):
    cell = state["widgets"]["news"].item(row, 2)
    url = cell.data(Qt.UserRole) if cell else None
    if url:
        QDesktopServices.openUrl(QUrl(url))


def announce_deals(state):
    """Status, scan log and a chime for watchlist deals that weren't deals before."""
    found = tracker.deals(state["con"], state.get("prices", {}))
    now = {row["name"] for row, _ in found}
    new = [(row, why) for row, why in found if row["name"] not in state.get("known_deals", set())]
    state["known_deals"] = now
    if not new:
        return
    for row, why in new:
        add_event(state, f"Deal: {row['name']}: {why}")
    set_status_text(state, f"Watchlist deal: {new[0][0]['name']}: {new[0][1]}"
                    + (f" (+{len(new) - 1} more)" if len(new) > 1 else ""))
    if state["settings"].get("beeps", True):
        sounds.play("deal", state["settings"].get("volume", 70))


# ----- Watchlist tab -----
WATCH_COLUMNS = ["Name", "Type", "Target", "Worth", "Lowest ask", "vs worth", "Sales 30d",
                 "Supply", "Cheapest at", "Deal", "Updated"]


def build_watch_tab(state):
    w = state["widgets"]
    page = QWidget()
    layout = QVBoxLayout(page)
    bar = QHBoxLayout()
    w["watch_name"] = QLineEdit()
    w["watch_name"].setPlaceholderText("Item name to watch (any item, owned or not)")
    w["watch_name"].setCompleter(name_completer(state, w["watch_name"]))
    w["watch_name"].setMinimumWidth(280)
    w["watch_target"] = QLineEdit()
    w["watch_target"].setPlaceholderText("Target price (optional, e.g. 1.5m)")
    add = QPushButton("Add")
    add.setObjectName("primary")
    remove = QPushButton("Remove selected")
    listings = QPushButton("Listings")
    for widget in (w["watch_name"], w["watch_target"], add):
        bar.addWidget(widget)
    bar.addStretch(1)
    bar.addWidget(listings)
    bar.addWidget(remove)
    layout.addLayout(bar)
    w["watch"] = QTableWidget(0, len(WATCH_COLUMNS))
    w["watch"].setHorizontalHeaderLabels(WATCH_COLUMNS)
    align_headers(w["watch"])
    w["watch"].verticalHeader().setVisible(False)
    w["watch"].setSelectionBehavior(QAbstractItemView.SelectRows)
    w["watch"].setAlternatingRowColors(True)
    w["watch"].setShowGrid(False)
    w["watch"].horizontalHeader().setStretchLastSection(True)
    layout.addWidget(w["watch"])
    w["watch_status"] = QLabel()
    w["watch_status"].setObjectName("muted")
    layout.addWidget(w["watch_status"])
    add.clicked.connect(lambda: watch_add(state))
    w["watch_name"].returnPressed.connect(lambda: watch_add(state))
    w["watch_target"].returnPressed.connect(lambda: watch_add(state))
    remove.clicked.connect(lambda: watch_remove(state))
    listings.clicked.connect(lambda: show_listings_for(state, selected_watch_names(state)))
    w["watch"].itemChanged.connect(lambda item: watch_target_edited(state, item))
    return page


def watch_add(state):
    w = state["widgets"]
    name = w["watch_name"].text().strip()
    if not name:
        return
    try:
        target = portfolio.parse_mesos(w["watch_target"].text())
    except ValueError:
        QMessageBox.warning(state["window"], "Not a price", "Target: a number like 1500000 or 1.5m.")
        return
    game_id, name = tracker.game_id_for_name(state.get("names"), name)
    tracker.watch_add(state["con"], name, game_id, target)
    w["watch_name"].clear()
    w["watch_target"].clear()
    set_status_text(state, f"Watching {name}." + ("" if game_id else
                    " (Not in the item list, so only MesoWatch can price it, by name.)"))
    refresh_watch(state)
    start_prices_refresh(state)


def selected_watch_names(state):
    table = state["widgets"]["watch"]
    return [table.item(r, 0).text() for r in sorted({i.row() for i in table.selectedIndexes()})
            if table.item(r, 0)]


def watch_remove(state):
    names = selected_watch_names(state)
    if names:
        tracker.watch_remove(state["con"], names)
        refresh_watch(state)


def watch_target_edited(state, item):
    if state.get("watch_loading") or item.column() != WATCH_COLUMNS.index("Target"):
        return
    name = state["widgets"]["watch"].item(item.row(), 0).text()
    try:
        tracker.watch_set_target(state["con"], name, portfolio.parse_mesos(item.text()))
    except ValueError:
        QMessageBox.warning(state["window"], "Not a price", "Target: a number like 1500000 or 1.5m.")
    refresh_watch(state)


def refresh_watch(state):
    w = state["widgets"]
    if "watch" not in w:
        return
    prices = state.get("prices", {})
    rows = tracker.watch_list(state["con"])
    table = w["watch"]
    state["watch_loading"] = True
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    deals = 0
    for r, row in enumerate(rows):
        price = prices.get(row["name"]) or {}
        is_deal, why = tracker.deal(row, price)
        deals += is_deal
        where = state.get("where", {}).get(row["name"]) or {}
        vs = portfolio.vs_worth(price)
        vs_cell = number_item(vs)
        if vs is not None:
            vs_cell.setText(f"{vs:+.0f}%")
        target = editable_number(number_item(row["target"]))
        cells = [text_item(row["name"]), text_item(portfolio.slot_type(row["game_id"])), target,
                 price_item(price or None, portfolio.value_basis(price)[0]),
                 number_item(price.get("cheapest")),
                 vs_cell, number_item(price.get("sales_30d")), supply_item(price or None),
                 text_item(f"ch {where['channel']}, room {where['room']}"
                           if where.get("channel") else ""),
                 text_item("DEAL" if is_deal else ""),
                 text_item((price.get("at") or "")[5:16])]
        if is_deal:
            cells[9].setToolTip(why)
            cells[9].setForeground(QBrush(QColor(theme.GOOD)))
            cells[0].setForeground(QBrush(QColor(theme.GOOD)))
        if vs is not None and vs <= -tracker.DEAL_SHARE * 100:
            vs_cell.setForeground(QBrush(QColor(theme.GOOD)))
        for c, cell in enumerate(cells):
            table.setItem(r, c, cell)
    table.setSortingEnabled(True)
    table.resizeColumnsToContents()
    state["watch_loading"] = False
    note = "" if state.get("token") else " Add a mesos.watch token for lowest asks and deals."
    w["watch_status"].setText(f"{len(rows)} watched, {deals} deal(s) now. A deal = cheapest "
                              f"ask at or under your target, or {tracker.DEAL_SHARE * 100:.0f}% "
                              "under worth and not falling (Buy zone). Prices update with the "
                              "inventory "
                              f"(same call).{note}")


# ----- Boxes tab -----
BOX_COLUMNS = ["Item", "Type", "Chance", "Typical", "Lowest ask", "Adds to value"]


def build_boxes_tab(state):
    w = state["widgets"]
    page = QWidget()
    layout = QVBoxLayout(page)
    top = QHBoxLayout()
    w["box_pick"] = QComboBox()
    w["box_pick"].setMinimumWidth(240)
    new_box = QPushButton("New box...")
    delete_box = QPushButton("Delete box")
    delete_box.setObjectName("danger")
    w["box_cost"] = QLineEdit()
    w["box_cost"].setPlaceholderText("Box cost in mesos (optional)")
    top.addWidget(QLabel("Box"))
    top.addWidget(w["box_pick"])
    top.addWidget(new_box)
    top.addWidget(delete_box)
    top.addSpacing(16)
    w["box_market"] = QLineEdit()
    w["box_market"].setPlaceholderText("Sold in the market as (for its price)")
    w["box_market"].setCompleter(name_completer(state, w["box_market"]))
    w["box_market"].setMinimumWidth(240)
    w["box_market"].setToolTip("The box's own item name on the market, e.g. a discontinued "
                               "holiday case. Its price (Cozy 7-day first) becomes the cost of "
                               "each box; the typed cost is the fallback.")
    w["box_opened"] = QLineEdit()
    w["box_opened"].setPlaceholderText("1 per item")
    w["box_opened"].setMaximumWidth(120)
    w["box_opened"].setToolTip("How many of these boxes you opened, if more than the items "
                               "linked to it (some turned into stamps or thrown away). Blank = "
                               "one box per linked item. Extra boxes' cost is shared by worth.")
    top.addWidget(QLabel("Cost"))
    top.addWidget(w["box_cost"])
    w["box_stamps"] = QLineEdit()
    w["box_stamps"].setPlaceholderText("stamps")
    w["box_stamps"].setMaximumWidth(80)
    w["box_stamps"].setToolTip("Cost in Aurora Stamps (the Aurora crate is 20). Stamps x your stamp "
                               "value is the box price, unless a mesos cost is typed.")
    top.addWidget(QLabel("or"))
    top.addWidget(w["box_stamps"])
    top.addWidget(QLabel("stamps"))
    top.addWidget(QLabel("Sold as"))
    top.addWidget(w["box_market"])
    top.addWidget(QLabel("Opened"))
    top.addWidget(w["box_opened"])
    top.addStretch(1)
    layout.addLayout(top)
    add_row = QHBoxLayout()
    w["box_item"] = QLineEdit()
    w["box_item"].setPlaceholderText("Item the box can give")
    w["box_item"].setCompleter(name_completer(state, w["box_item"]))
    w["box_item"].setMinimumWidth(280)
    w["box_chance"] = QLineEdit()
    w["box_chance"].setPlaceholderText("Chance % (blank = equal share)")
    add = QPushButton("Add item")
    add.setObjectName("primary")
    remove = QPushButton("Remove selected")
    for widget in (w["box_item"], w["box_chance"], add):
        add_row.addWidget(widget)
    add_row.addStretch(1)
    w["stamp_value"] = QLineEdit()
    w["stamp_value"].setPlaceholderText("mesos per stamp")
    w["stamp_value"].setMaximumWidth(140)
    w["stamp_value"].setToolTip("What one Aurora Stamp is worth in mesos now (the going trash-NX "
                                "rate). Used for every box with a stamp cost; update it as the "
                                "rate moves.")
    add_row.addWidget(QLabel("Stamp value"))
    add_row.addWidget(w["stamp_value"])
    add_row.addSpacing(16)
    add_row.addWidget(remove)
    layout.addLayout(add_row)
    w["box_summary"] = QLabel()
    w["box_summary"].setTextFormat(Qt.RichText)
    w["box_summary"].setWordWrap(True)
    layout.addWidget(w["box_summary"])
    w["box_table"] = QTableWidget(0, len(BOX_COLUMNS))
    w["box_table"].setHorizontalHeaderLabels(BOX_COLUMNS)
    align_headers(w["box_table"])
    w["box_table"].verticalHeader().setVisible(False)
    w["box_table"].setSelectionBehavior(QAbstractItemView.SelectRows)
    w["box_table"].setEditTriggers(QAbstractItemView.NoEditTriggers)
    w["box_table"].setAlternatingRowColors(True)
    w["box_table"].setShowGrid(False)
    w["box_table"].horizontalHeader().setStretchLastSection(True)
    layout.addWidget(w["box_table"])
    new_box.clicked.connect(lambda: box_new(state))
    delete_box.clicked.connect(lambda: box_delete(state))
    w["box_pick"].currentIndexChanged.connect(lambda _: refresh_boxes(state, keep=True))
    w["box_cost"].editingFinished.connect(lambda: box_cost_edited(state))
    w["box_market"].editingFinished.connect(lambda: box_details_edited(state))
    w["box_stamps"].editingFinished.connect(lambda: box_stamps_edited(state))
    w["stamp_value"].editingFinished.connect(lambda: stamp_value_edited(state))
    w["box_opened"].editingFinished.connect(lambda: box_details_edited(state))
    add.clicked.connect(lambda: box_add_item(state))
    w["box_item"].returnPressed.connect(lambda: box_add_item(state))
    w["box_chance"].returnPressed.connect(lambda: box_add_item(state))
    remove.clicked.connect(lambda: box_remove_items(state))
    return page


def current_box(state):
    return state["widgets"]["box_pick"].currentData()


def box_new(state):
    name, ok = QInputDialog.getText(state["window"], "New box", "Box name (e.g. Winter Box):")
    if ok and name.strip():
        box_id = tracker.box_save(state["con"], name)
        refresh_boxes(state, select=box_id)


def box_delete(state):
    box_id = current_box(state)
    if box_id is None:
        return
    answer = QMessageBox.question(state["window"], "Delete box",
                                  f"Delete the box '{state['widgets']['box_pick'].currentText()}' "
                                  "and its item list?", QMessageBox.Yes | QMessageBox.No,
                                  QMessageBox.No)
    if answer == QMessageBox.Yes:
        tracker.box_delete(state["con"], box_id)
        refresh_boxes(state)


def box_cost_edited(state):
    box_id = current_box(state)
    if box_id is None or state.get("box_loading"):
        return
    try:
        cost = portfolio.parse_mesos(state["widgets"]["box_cost"].text())
    except ValueError:
        QMessageBox.warning(state["window"], "Not a price", "Cost: a number like 2000000 or 2m.")
        return
    box = next(b for b in tracker.box_list(state["con"]) if b["id"] == box_id)
    tracker.box_save(state["con"], box["name"], cost, box["note"])
    refresh_boxes(state, keep=True)


def box_stamps_edited(state):
    """Save the box's cost in stamps (blank = none, stored as 0 so it stays blank)."""
    box_id = current_box(state)
    if box_id is None or state.get("box_loading"):
        return
    text = state["widgets"]["box_stamps"].text().strip()
    try:
        stamps = float(text) if text else 0.0
    except ValueError:
        QMessageBox.warning(state["window"], "Not a number", "Stamps: a number like 20.")
        return
    tracker.box_set_stamps(state["con"], box_id, stamps)
    refresh_boxes(state, keep=True)
    refresh_items(state)


def stamp_value_edited(state):
    """Save the stamp value (mesos per Aurora Stamp, the going trash-NX rate)."""
    if state.get("box_loading"):
        return
    try:
        value = portfolio.parse_mesos(state["widgets"]["stamp_value"].text())
    except ValueError:
        QMessageBox.warning(state["window"], "Not a price", "Stamp value: mesos, like 15000 or 15k.")
        return
    if value == state["settings"].get("stamp_value"):
        return
    state["settings"]["stamp_value"] = value
    overlay.save_settings(state["settings"])
    refresh_boxes(state, keep=True)
    refresh_items(state)


def box_details_edited(state):
    """Save the box's market name and opened count (cost basis for its items)."""
    w = state["widgets"]
    box_id = current_box(state)
    if box_id is None or state.get("box_loading"):
        return
    text = w["box_opened"].text().strip().replace(",", "")
    if text and not text.isdigit():
        QMessageBox.warning(state["window"], "Not a count", "Boxes opened: a whole number.")
        return
    market_name = w["box_market"].text().strip()
    if market_name:
        _, market_name = tracker.game_id_for_name(state.get("names"), market_name)
    box = next(b for b in tracker.box_list(state["con"]) if b["id"] == box_id)
    new = (market_name or None, int(text) if text else None)
    if new == (box.get("market_name"), box.get("opened")):
        return
    tracker.box_set(state["con"], box_id, *new)
    refresh_boxes(state, keep=True)
    refresh_items(state)
    if market_name:
        start_prices_refresh(state)


def box_add_item(state):
    w = state["widgets"]
    box_id = current_box(state)
    if box_id is None:
        box_new(state)
        box_id = current_box(state)
        if box_id is None:
            return
    name = w["box_item"].text().strip()
    if not name:
        return
    text = w["box_chance"].text().strip().rstrip("%")
    try:
        chance = float(text) if text else None
        if chance is not None and not 0 < chance <= 100:
            raise ValueError
    except ValueError:
        QMessageBox.warning(state["window"], "Not a chance", "Chance: a % between 0 and 100, "
                                                             "or blank for an equal share.")
        return
    game_id, name = tracker.game_id_for_name(state.get("names"), name)
    tracker.box_add_item(state["con"], box_id, name, game_id, chance)
    w["box_item"].clear()
    w["box_chance"].clear()
    refresh_boxes(state, keep=True)
    start_prices_refresh(state)


def box_remove_items(state):
    box_id = current_box(state)
    table = state["widgets"]["box_table"]
    names = [table.item(r, 0).text() for r in {i.row() for i in table.selectedIndexes()}]
    for name in names:
        tracker.box_remove_item(state["con"], box_id, name)
    refresh_boxes(state, keep=True)


def box_basis_text(state, box):
    """One line on the box as a cost basis: price used, opened, spent, items linked."""
    with_box_costs(state, [])
    info = (state.get("box_summary") or {}).get(box["id"]) or {}
    if not info.get("price"):
        return ("Cost basis: no box price yet (give its market name or a cost).")
    if not info["items"]:
        return (f"Cost basis: {portfolio.short_mesos(info['price'])} a box ({info['from']}); no "
                "items linked yet (they link themselves from Nexon's crate lists, or use More > "
                "Came from box...).")
    line = (f"Cost basis: {portfolio.short_mesos(info['price'])} a box ({info['from']}), one box "
            f"per item: {info['items']} item(s)")
    if info.get("extra"):
        line += f" + {info['extra']} extra box(es) opened, shared by worth"
    return line + f" = <b>{portfolio.short_mesos(info['spent'])}</b>"


def refresh_boxes(state, keep=False, select=None):
    w = state["widgets"]
    if "box_pick" not in w or state.get("box_loading"):
        return
    state["box_loading"] = True
    pick = w["box_pick"]
    chosen = select if select is not None else (pick.currentData() if keep or pick.count() else None)
    boxes = tracker.box_list(state["con"])
    pick.clear()
    for box in boxes:
        pick.addItem(box["name"], box["id"])
    if chosen is not None:
        index = pick.findData(chosen)
        if index >= 0:
            pick.setCurrentIndex(index)
    box_id = pick.currentData()
    box = next((b for b in boxes if b["id"] == box_id), None)
    w["box_cost"].setText(money(box["cost"]) if box and box["cost"] else "")
    w["box_market"].setText((box or {}).get("market_name") or "")
    w["box_stamps"].setText(f"{box['stamps']:g}" if box and box.get("stamps") else "")
    value = state["settings"].get("stamp_value")
    w["stamp_value"].setText(money(value) if value else "")
    w["box_opened"].setText(str(box["opened"]) if box and box.get("opened") else "")
    rows = tracker.box_items(state["con"], box_id) if box else []
    prices = dict(state.get("prices", {}))
    cache = state.get("cozy") or {}
    for name, row in cozy.match(cache, {r["name"]: r["game_id"] for r in rows
                                        if r["name"] not in prices}).items():
        if row.get("usual"):            # from Cozy's file we already have: no extra calls
            prices[name] = {"typical": row["usual"], "source": "cozy"}
    result = tracker.box_value(rows, prices, box["cost"] if box else None)
    table = w["box_table"]
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for r, (row, chance, typical) in enumerate(result["rows"]):
        price = prices.get(row["name"]) or {}
        chance_cell = number_item(chance * 100)
        chance_cell.setText(f"{chance * 100:.1f}%" + ("" if row["chance"] is not None else " (eq)"))
        cells = [text_item(row["name"]), text_item(portfolio.slot_type(row["game_id"])),
                 chance_cell, price_item(price or None, typical),
                 number_item(price.get("cheapest")),
                 number_item(None if typical is None else chance * typical)]
        for c, cell in enumerate(cells):
            table.setItem(r, c, cell)
    table.setSortingEnabled(True)
    table.resizeColumnsToContents()
    if not box:
        w["box_summary"].setText("Make a box with <b>New box...</b>, then add what it can give. "
                                 "Chances are optional; items without one share the rest "
                                 "equally. Value = sum of chance x 30-day typical price.")
    elif result["ev"] is None:
        w["box_summary"].setText(("No prices yet for this box's items (they're looked up after "
                                  "you add them)." if rows else "Add what the box can give to "
                                  "see its expected value.") + "<br>" + box_basis_text(state, box))
    else:
        bits = [f"<b>Expected value per box: {result['ev']:,.0f}</b> "
                f"({portfolio.short_mesos(result['ev'])})",
                f"range {portfolio.short_mesos(result['low'])} - "
                f"{portfolio.short_mesos(result['high'])}"]
        if box["cost"]:
            gain = result["ev"] - box["cost"]
            colour = theme.GOOD if gain >= 0 else theme.BAD
            bits.append(f"<span style='color:{colour}'>{portfolio.short_mesos(gain)} vs the cost "
                        "on average</span>")
            if result["profit_chance"] is not None:
                bits.append(f"{result['profit_chance'] * 100:.0f}% chance one box is worth more "
                            "than it costs")
        text = " &nbsp;&middot;&nbsp; ".join(bits)
        text += "<br>" + box_basis_text(state, box)
        if result["note"]:
            text += f"<br><span style='color:{theme.WARN}'>{result['note']}</span>"
        w["box_summary"].setText(text)
    state["box_loading"] = False


# ----- Value tab -----
def build_value_tab(state):
    w = state["widgets"]
    page = QWidget()
    layout = QVBoxLayout(page)
    w["value_head"] = QLabel()
    w["value_head"].setTextFormat(Qt.RichText)
    layout.addWidget(w["value_head"])
    upper = QHBoxLayout()
    state["value_chart"] = charts.build()
    upper.addWidget(state["value_chart"]["view"], 3)
    w["value_table"] = QTableWidget(0, 5)
    w["value_table"].setHorizontalHeaderLabels(["Day", "Market value", "Change", "Items",
                                                "Priced"])
    align_headers(w["value_table"])
    w["value_table"].verticalHeader().setVisible(False)
    w["value_table"].setEditTriggers(QAbstractItemView.NoEditTriggers)
    w["value_table"].setShowGrid(False)
    upper.addWidget(w["value_table"], 2)
    layout.addLayout(upper, 1)
    pick_row = QHBoxLayout()
    pick_row.addWidget(QLabel("Item price over time"))
    w["value_item"] = QComboBox()
    w["value_item"].setMinimumWidth(260)
    pick_row.addWidget(w["value_item"])
    pick_row.addStretch(1)
    layout.addLayout(pick_row)
    lower = QHBoxLayout()
    state["item_chart"] = charts.build()
    lower.addWidget(state["item_chart"]["view"], 3)
    w["item_table"] = QTableWidget(0, 3)
    w["item_table"].setHorizontalHeaderLabels(["Day", "Typical", "Lowest ask"])
    align_headers(w["item_table"])
    w["item_table"].verticalHeader().setVisible(False)
    w["item_table"].setEditTriggers(QAbstractItemView.NoEditTriggers)
    w["item_table"].setShowGrid(False)
    lower.addWidget(w["item_table"], 2)
    layout.addLayout(lower, 1)
    w["value_item"].currentTextChanged.connect(lambda _: refresh_item_chart(state))
    return page


def refresh_value(state):
    w = state["widgets"]
    if "value_table" not in w:
        return
    series = tracker.value_series(state["con"])
    points = [(datetime.strptime(r["day"], "%Y-%m-%d"), r["value"]) for r in series]
    charts.show(state["value_chart"], [("Value at List at", points)], "mesos",
                "No value history yet: it starts with the first price update.")
    table = w["value_table"]
    table.setRowCount(len(series))
    previous = None
    for r, row in enumerate(reversed(series)):
        older = series[len(series) - r - 2]["value"] if len(series) - r - 2 >= 0 else None
        change = None if older is None else row["value"] - older
        change_cell = number_item(change)
        if change is not None:
            change_cell.setText(f"{change:+,.0f}")
            change_cell.setForeground(QBrush(QColor(theme.GOOD if change >= 0 else theme.BAD)))
        cells = [text_item(row["day"]), number_item(row["value"]), change_cell,
                 number_item(row["items"]), number_item(row["priced"])]
        for c, cell in enumerate(cells):
            table.setItem(r, c, cell)
    table.resizeColumnsToContents()
    if series:
        last = series[-1]
        first = series[0]
        same = [r for r in series if r.get("worth") is not None]   # List at basis (Dec 31 on)
        first = same[0] if same and last.get("worth") is not None else first
        change = last["value"] - first["value"]
        colour = theme.GOOD if change >= 0 else theme.BAD
        w["value_head"].setText(
            f"<span style='font-size:14pt; font-weight:700'>{last['value']:,.0f}</span> mesos "
            f"at the List at price ({last['priced']} of {last['items']} items priced"
            + (f"; worth {last['worth']:,.0f}" if last.get("worth") is not None else "")
            + ") &nbsp; "
            + (f"<span style='color:{colour}'>{change:+,.0f} since {first['day']}</span>"
               if first is not last else "") +
            "<br><span style='color:%s'>One point per day, saved after each price update. Each "
            "item counts at its List at price (the non-outlier lowest ask playbook), or worth "
            "without one; days before Dec 31 counted worth only.</span>" % theme.MUTED)
    else:
        w["value_head"].setText("Inventory value over time.")
    pick = w["value_item"]
    current = pick.currentText()
    names = sorted(wanted_items(state))
    if [pick.itemText(i) for i in range(pick.count())] != names:
        pick.blockSignals(True)
        pick.clear()
        pick.addItems(names)
        if current in names:
            pick.setCurrentText(current)
        pick.blockSignals(False)
    refresh_item_chart(state)


def refresh_item_chart(state):
    w = state["widgets"]
    name = w["value_item"].currentText()
    rows = tracker.item_series(state["con"], name) if name else []
    days = [(datetime.strptime(d, "%Y-%m-%d"), t, c) for d, t, c in rows]
    lines = [("Typical", [(d, t) for d, t, _ in days])]
    if any(c for _, _, c in days):
        lines.append(("Lowest ask", [(d, c) for d, _, c in days]))
    charts.show(state["item_chart"], lines, "mesos", "Pick an item: its daily prices appear "
                "here as the log builds up.")
    table = w["item_table"]
    table.setRowCount(len(rows))
    for r, (day, typical, cheapest) in enumerate(reversed(rows)):
        for c, cell in enumerate([text_item(day), number_item(typical), number_item(cheapest)]):
            table.setItem(r, c, cell)
    table.resizeColumnsToContents()


def show_listings_for(state, names):
    """Listings window for a watchlist name (same window as the inventory's)."""
    if not names:
        QMessageBox.information(state["window"], "Listings", "Select an item first.")
        return
    row = next((r for r in tracker.watch_list(state["con"]) if r["name"] == names[0]), None)
    if row is None:
        return
    show_listings(state, {"name": row["name"], "game_id": row["game_id"]})


def token_status_text(state):
    if not state.get("token"):
        return "mesos.watch: no token saved (using the free MesoWatch API only)."
    left = state.get("mesos_left")
    return ("mesos.watch: token saved (encrypted)" +
            (f", {left} market calls left today." if left is not None else "."))


def save_token(state):
    w = state["widgets"]
    token = w["token"].text().strip()
    if not token:
        return
    ok, info = market.check_token(token)
    if not ok:
        QMessageBox.warning(state["window"], "Token not accepted",
                            f"mesos.watch didn't accept this token: {info}")
        return
    secret_store.save_token(token)
    state["token"], state["mesos_left"] = token, info
    w["token"].clear()
    w["token_status"].setText(token_status_text(state))
    set_status_text(state, "mesos.watch token saved (encrypted). Looking up prices...")
    start_prices_refresh(state, by_hand=True)


def cozy_status_text(state):
    link = f"<a href='{cozy.SITE}' style='color:{theme.MUTED}'>{cozy.CREDIT}</a>"
    if not state.get("cozy_key"):
        return f"{link}: no key saved."
    status = cozy.status_text(state.get("cozy") or {})
    return f"{link}: key saved (encrypted)" + (f", {status}." if status else ".")


def save_cozy_key(state):
    w = state["widgets"]
    key = w["cozy_key"].text().strip()
    if not key:
        return
    ok, info = cozy.check_key(key)
    if not ok:
        QMessageBox.warning(state["window"], "Key not accepted", f"Cozy Markets: {info}")
        return
    secret_store.save_token(key, secret_store.COZY_FILE)
    state["cozy_key"] = key
    w["cozy_key"].clear()
    w["cozy_status"].setText(cozy_status_text(state))
    set_status_text(state, "Cozy Markets key saved (encrypted). Looking up prices...")
    start_prices_refresh(state, by_hand=True)


def remove_cozy_key(state):
    answer = QMessageBox.question(state["window"], "Remove key",
                                  "Remove the saved Cozy Markets key from this PC? (The local "
                                  "copy of its prices is deleted too.)",
                                  QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    if answer != QMessageBox.Yes:
        return
    secret_store.forget_token(secret_store.COZY_FILE)
    cozy.CACHE_FILE.unlink(missing_ok=True)
    state["cozy_key"], state["cozy"] = None, {}
    state["widgets"]["cozy_status"].setText(cozy_status_text(state))
    refresh_items(state)


def remove_token(state):
    answer = QMessageBox.question(state["window"], "Remove token",
                                  "Remove the saved mesos.watch token from this PC?",
                                  QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    if answer != QMessageBox.Yes:
        return
    secret_store.forget_token()
    state["token"] = None
    state["widgets"]["token_status"].setText(token_status_text(state))


def age_item(minutes):
    """'5 min ago' / '2 h ago', sorting by the minutes."""
    cell = NumberCell("" if minutes is None else f"{minutes / 60:.0f} h ago" if minutes >= 60
                      else f"{minutes:.0f} min ago")
    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
    if minutes is not None:
        cell.setData(SORT_ROLE, float(minutes))
    return cell


def show_listings(state, item=None):
    """Current Free Market listings for the selected item (mesos.watch, one call;
    shown only, never stored)."""
    if item is None:
        ids = selected_any_ids(state)
        items = {i["id"]: i for i in db.list_items(state["con"], show_removed=True)}
        item = items.get(ids[0]) if ids else None
    if item is None:
        QMessageBox.information(state["window"], "Listings", "Select an item first.")
        return
    if not state.get("token"):
        QMessageBox.information(state["window"], "Listings",
                                "Listings need a mesos.watch token (Scan & settings).")
        return
    if not item["game_id"]:
        QMessageBox.information(state["window"], "Listings",
                                f"{item['name']} has no game id (not in the item list), so "
                                "mesos.watch can't be asked for it.")
        return
    try:
        rows = market.listings(item["game_id"], state["token"])
    except Exception as error:
        QMessageBox.warning(state["window"], "Listings", f"mesos.watch: {error}")
        return
    fields = ", ".join(sorted(market.LISTING_FIELDS))
    if fields and fields != state.get("listing_fields"):
        state["listing_fields"] = fields              # names only: what freshness data exists
        log_error(f"mesos.watch listing fields: {fields}")
    dialog = QDialog(state["window"])
    dialog.setWindowTitle(f"Listings: {item['name']}")
    dialog.resize(720, 460)
    layout = QVBoxLayout(dialog)
    price = state.get("prices", {}).get(item["name"]) or {}
    worth, _ = portfolio.value_basis(price)
    play = keep_ladder(state, item["name"], rows)
    refresh_items(state)
    layout.addWidget(QLabel(
        f"<b>{item['name']}</b> &nbsp; {len(rows)} listing(s) now, cheapest first. "
        f"Worth {portfolio.short_mesos(worth) or '?'} ({portfolio.value_label(price) or 'no price'})"
        + (f", {price['sales_30d']:,} sales in 30 days" if price.get("sales_30d") else "")
        + ". Live from mesos.watch; only a price summary is kept, no sellers."))
    kept = ""
    if play.get("list_at") is not None:
        costed = with_box_costs(state, [dict(item)])[0]
        kept = " " + fees_text(costed, play["list_at"]).replace("\n", " ")
    advice = QLabel(play["text"] + kept)
    advice.setWordWrap(True)
    advice.setStyleSheet(f"color: {theme.WARN if play['ladder']['outliers'] else theme.ACCENT};")
    layout.addWidget(advice)
    skipped = {i: f"Outlier: {g:.0f}% under the next asks, skipped" for i, _, g in
               play["ladder"]["outliers"]}
    used = {i for i, _, _ in play["ladder"]["asks"]}
    table = QTableWidget(len(rows), 6)
    table.setHorizontalHeaderLabels(["Price", "Ch", "Room", "Shop", "Seller",
                                     "Seen" if any(r.get("seen_at") for r in rows) else "Listed"])
    align_headers(table)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    for r, row in enumerate(rows):
        age = tracker.age_minutes(row)
        values = [number_item(row["price"]), number_item(row["channel"]), number_item(row["room"]),
                  text_item(row["title"]), text_item(row["owner"]),
                  age_item(age)]
        flagged = cozy.scammer(state.get("cozy") or {}, row.get("owner"))
        if flagged:
            colour = theme.BAD if flagged.get("level") == "scam" else theme.WARN
            values[4].setText(f"\u26a0 {row['owner']}")
            values[4].setToolTip(
                f"On Cozy Markets' scammer list ({flagged.get('level')}): "
                f"{flagged.get('evidence') or 'misleading listings'}. Caught "
                + ("on a shop their scanners read in game" if flagged.get("source") == "scan"
                   else "on listings typed in by hand (the name may not be the real seller)")
                + f"; {flagged.get('reports') or 0} report(s) in 30 days.")
            values[4].setForeground(QBrush(QColor(colour)))
        for c, cell in enumerate(values):
            table.setItem(r, c, cell)
            if r == play.get("under"):
                cell.setToolTip(f"List at ({play['case']}) goes just under this listing.")
                cell.setForeground(QBrush(QColor(theme.ACCENT)))
            elif r in skipped:
                cell.setToolTip(skipped[r])
                cell.setForeground(QBrush(QColor(theme.WARN)))
            elif r not in used and not flagged:
                cell.setToolTip(f"Not seen in the last {tracker.FRESH_MINUTES} min: probably "
                                "sold, so it doesn't set the price.")
                cell.setForeground(QBrush(QColor(theme.MUTED)))
    table.setSortingEnabled(True)          # click a header to sort; filled first, so rows stay put
    table.sortItems(0, Qt.AscendingOrder)
    table.resizeColumnsToContents()
    for c in range(table.columnCount()):          # room for the sort arrow
        table.setColumnWidth(c, table.columnWidth(c) + 18)
    layout.addWidget(table)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec()


def on_item_edited(state, item):
    if state["loading"] or state["widgets"]["grouped"].isChecked():
        return
    field = EDIT_FIELDS.get(item.column())
    if not field:
        return
    table = state["widgets"]["items"]
    item_id = table.item(item.row(), 0).data(Qt.UserRole)
    try:
        db.update_item(state["con"], item_id, field, item.text().strip() or None)
    except ValueError:
        QMessageBox.warning(state["window"], "Not saved",
                            "Price paid must be a number (e.g. 2500000, 2.5m or 95k).")
    refresh_items(state)
    refresh_history(state)


def selected_item_ids(state):
    table = state["widgets"]["items"]
    rows = {index.row() for index in table.selectedIndexes()}
    return [table.item(r, 0).data(Qt.UserRole) for r in rows
            if table.item(r, 0) and table.item(r, 0).data(Qt.UserRole)]


def mark_selected(state, status):
    ids = selected_item_ids(state)
    if not ids:
        QMessageBox.information(state["window"], "Nothing selected",
                                "Select items in the list first (not in grouped view).")
        return
    price = None
    if status == "sold":
        while True:
            text, ok = QInputDialog.getText(
                state["window"], "Mark sold",
                f"Mark {len(ids)} item(s) as sold.\n\nSale price per item in mesos, before the "
                "fee (optional, e.g. 2.5m or 95k). Used for profit made:")
            if not ok:
                return
            try:
                price = portfolio.parse_mesos(text)
                break
            except ValueError:
                QMessageBox.warning(state["window"], "Not a price",
                                    "Type a number like 2500000, 2.5m or 95k (or leave it empty).")
    rung = None
    via = "shop"
    if status == "sold":
        ways = ["Shop (3% fee)", "Trade to a player (5% fee)"]
        choice, ok = QInputDialog.getItem(state["window"], "Mark sold", "How was it sold?",
                                          ways, 0, False)
        if not ok:
            return
        via = "trade" if choice == ways[1] else "shop"
        rungs = ["Don't remember", "Lowest", "Top 3", "Top 5", "Other"]
        choice, ok = QInputDialog.getItem(
            state["window"], "Mark sold", "Where was it listed? (helps learn which pricing "
            "sells fastest and for most)", rungs, 0, False)
        if not ok:
            return
        rung = None if choice == rungs[0] else choice.lower()
    reason, ok = QInputDialog.getText(state["window"], f"Mark {status}",
                                      f"Mark {len(ids)} item(s) as {status}. Note (optional):")
    if not ok:
        return
    for item_id in ids:
        if status == "sold":
            db.mark_sold(state["con"], item_id, price, reason or status, rung, via)
        else:
            db.set_status(state["con"], item_id, status, reason or status)
    refresh_items(state)
    refresh_history(state)


def set_selected_box(state):
    """Link the selected items to the box (case) they came out of, so its cost
    counts against their profit."""
    ids = selected_any_ids(state)
    if not ids:
        QMessageBox.information(state["window"], "Came from box", "Select items first.")
        return
    boxes = tracker.box_list(state["con"])
    if not boxes:
        QMessageBox.information(state["window"], "Came from box",
                                "Make the box first in the Boxes tab (New box...).")
        return
    names = ["(not from a box)"] + [b["name"] for b in boxes]
    choice, ok = QInputDialog.getItem(state["window"], "Came from box",
                                      f"Which box did these {len(ids)} item(s) come out of?",
                                      names, 1, False)
    if not ok:
        return
    box_id = next((b["id"] for b in boxes if b["name"] == choice), 0)   # 0: not from a box
    db.set_box(state["con"], ids, box_id)
    refresh_items(state)


def delete_selected(state):
    ids = selected_item_ids(state)
    if not ids:
        QMessageBox.information(state["window"], "Nothing selected",
                                "Select items in the list first (not in grouped view).")
        return
    table = state["widgets"]["items"]
    rows = {index.row() for index in table.selectedIndexes()}
    col = COL["Name"]
    names = sorted({table.item(r, col).text() for r in rows if table.item(r, col)})
    shown = ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")
    answer = QMessageBox.question(
        state["window"], "Delete items",
        f"Delete {len(ids)} item(s) for good?\n\n{shown}\n\n"
        "Use this for mistaken hovers or test data. (To keep a record, use Mark sold instead.)",
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    if answer != QMessageBox.Yes:
        return
    deleted = db.delete_items(state["con"], ids)
    set_status_text(state, f"Deleted {deleted} item(s).")
    refresh_items(state)
    refresh_history(state)


def clear_all_items(state):
    count = len(db.list_items(state["con"], show_removed=True))
    if not count:
        QMessageBox.information(state["window"], "Clear all", "There are no items to clear.")
        return
    box = QMessageBox(QMessageBox.Warning, "Clear all items",
                      f"Are you sure? This deletes all {count} items, every scan and the whole "
                      "history.\n\nA backup copy of the database is saved first.",
                      QMessageBox.Yes | QMessageBox.No, state["window"])
    box.setDefaultButton(QMessageBox.No)
    forget = QCheckBox("Also forget learned item pictures (picture -> name links)")
    box.setCheckBox(forget)
    if box.exec() != QMessageBox.Yes:
        set_status_text(state, "Clear all cancelled: nothing was deleted.")
        return
    path = db.clear_all(state["con"], forget.isChecked())
    set_status_text(state, f"All items cleared. Backup saved as {path.name}.")
    refresh_items(state)
    refresh_history(state)


def refresh_history(state):
    rows = db.list_history(state["con"])
    table = state["widgets"]["history"]
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, key in enumerate(("at", "event", "name", "tab", "detail")):
            table.setItem(r, c, text_item(row[key]))
    table.resizeColumnsToContents()


# ---------- Scan summary ----------
CHANGE_COLOURS = {"New": theme.GOOD, "Untradeable": theme.UNTRADABLE,
                  "Now untradeable": theme.UNTRADABLE, "Remove": theme.BAD,
                  "Already owned": theme.MUTED}
CHANGE_TIPS = {"New": "Added to the inventory when you approve",
               "Untradeable": "A badge or 'Untradable' in the tooltip: saved, but kept out of "
                              "the inventory list",
               "Now untradeable": "An owned copy is now untradeable (equipped or coloured): "
                                  "switched over, details kept",
               "Remove": "Not seen in the tab: marked removed when you approve",
               "Already owned": "Seen and already in the inventory: no change"}


def plan_rows(plans):
    """Every item of the scan as one row: (tab, name, icon key, count, change),
    changes first (new, untradeable, remove), then the unchanged ones."""
    rows = []
    for tab, plan in plans.items():
        added = {}
        for name, key, n in plan["add"]:
            rows.append((tab, name, key, n, "New"))
            added[(name, key)] = added.get((name, key), 0) + n
        for name, key, n in plan.get("add_untradeable", []):
            rows.append((tab, name, key, n, "Untradeable"))
            added[(name, key)] = added.get((name, key), 0) + n
        for name, key, ids in plan.get("convert", []):
            rows.append((tab, name, key, len(ids), "Now untradeable"))
            added[(name, key)] = added.get((name, key), 0) + len(ids)
        if plan["whole_tab"] and not plan["removal_blocked"]:
            rows += [(tab, name, key, len(ids), "Remove") for name, key, ids in plan["remove"]]
        unchanged = {}
        for name, key, n in plan.get("seen", []):
            unchanged[(name, key)] = unchanged.get((name, key), 0) + n
        for (name, key), n in sorted(unchanged.items()):
            left = n - added.get((name, key), 0)
            if left > 0:
                rows.append((tab, name, key, left, "Already owned"))
    return rows


def plan_notes(plans, summary):
    """Short notes under the table: why nothing is removed, what still needs a name."""
    notes = []
    for tab, plan in plans.items():
        if plan["whole_tab"] and plan["removal_blocked"]:
            notes.append(f"<b>{tab}:</b> {plan['removal_blocked']}")
        elif not plan["whole_tab"]:
            notes.append(f"<b>{tab}:</b> partial scan, so nothing is marked removed. Tick "
                         f"<i>Whole {tab} tab</i> below if you went through every row.")
        if plan["unnamed"]:
            notes.append(f"<b>{tab}:</b> {plan['unnamed']} slot(s) not identified: type the "
                         "names above, or hover them next time.")
    return notes


def picture_for(state, summary, key):
    picture = summary["pictures"].get(key)
    if picture is not None:
        return pixmap_from_rgb(picture)
    row = state["con"].execute("SELECT picture FROM icons WHERE key = ?", (key,)).fetchone()
    return pixmap_from_png(row["picture"]) if row and row["picture"] else None


def fill_plan_table(state, table, summary, plans):
    """The approve dialog's item table; returns the totals for the cards."""
    names, prices = state.get("names"), state.get("prices", {})
    rows = plan_rows(plans)
    several = len(plans) > 1
    headers = ["", "Item", "Qty", "Change", "Value", "List"] + (["Tab"] if several else [])
    table.setSortingEnabled(False)
    table.clear()
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    align_headers(table)
    table.setRowCount(len(rows))
    totals = {"New": 0, "Untradeable": 0, "Remove": 0, "new_value": 0.0, "priced": 0,
              "unlisted": 0}
    for r, (tab, name, key, n, change) in enumerate(rows):
        icon = text_item("")
        pixmap = picture_for(state, summary, key)
        if pixmap is not None:
            icon.setData(Qt.DecorationRole, pixmap)
        table.setItem(r, 0, icon)
        quiet = change == "Already owned"
        cells = [text_item(name), number_item(n)]
        badge = text_item(f"\u25cf {change}")
        badge.setForeground(QBrush(QColor(CHANGE_COLOURS[change])))
        badge.setToolTip(CHANGE_TIPS[change])
        typical = (prices.get(name) or {}).get("typical")
        value = number_item(None if typical is None else typical * n)
        mark = mark_item(list_mark(names, name, tab))
        cells += [badge, value, mark] + ([text_item(tab)] if several else [])
        if quiet:
            for cell in cells[:2] + [value]:
                cell.setForeground(QBrush(QColor(theme.MUTED)))
        else:
            font = QFont()
            font.setBold(True)
            badge.setFont(font)
        for c, cell in enumerate(cells, start=1):
            table.setItem(r, c, cell)
        if change == "New":
            totals["New"] += n
            if typical is not None:
                totals["new_value"] += typical * n
                totals["priced"] += 1
        elif change in ("Untradeable", "Now untradeable"):
            totals["Untradeable"] += n
        elif change == "Remove":
            totals["Remove"] += n
        totals["unlisted"] += mark.text() == UNLISTED_MARK
    table.resizeColumnsToContents()
    table.setColumnWidth(0, 48)
    table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
    return totals


def typing_row(state, summary, key):
    """Widgets for typing one unread name: (field, mark label, hint label)."""
    names = state.get("names")
    tab = summary["unread_tab"].get(key)
    suggestions = summary.get("suggestions", {}).get(key, [])
    field = QLineEdit()
    field.setPlaceholderText("Item name")
    if names is not None:
        completer = QCompleter(item_names.names_for_tab(names, tab), field)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        field.setCompleter(completer)
    hint = QLabel()
    if len(suggestions) == 1:
        field.setText(suggestions[0])
        hint.setText("Filled in: the only listed name that fits the picture. Check it.")
    elif suggestions:
        hint.setText("Fits the picture: " + ", ".join(suggestions))
    hint.setWordWrap(True)
    mark = QLabel()

    def update_mark():
        text = field.text().strip()
        mark.setText(list_mark(names, text, tab) if text else "")
        mark.setToolTip(UNLISTED_TIP if mark.text() == UNLISTED_MARK else "")

    field.textChanged.connect(update_mark)
    update_mark()
    return field, mark, hint


def show_summary(state, session):
    summary = scanner.finish(session, db.known_icons(state["con"]), state["model"],
                             state.get("names"))
    if not any(info["slots"] for info in summary["tabs"].values()):
        QMessageBox.information(state["window"], "Scan finished",
                                "No items were hovered, so there is nothing to save.\n\n"
                                + "\n".join(summary["log"][-10:]))
        return
    dialog = QDialog(state["window"])
    dialog.setWindowTitle("Approve scan")
    dialog.resize(760, 820)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(12)

    title = QLabel("Scan finished")
    title.setObjectName("title")
    seen_bits = []
    for tab, info in summary["tabs"].items():
        how = {}
        for slot in info["slots"]:
            how[slot["how"]] = how.get(slot["how"], 0) + 1
        bit = (f"{tab} tab \u00b7 {len(info['slots'])} hovered ("
               + ", ".join(f"{n} {k}" for k, n in sorted(how.items())) + ")")
        if info.get("unhovered"):
            bit += f" \u00b7 {info['unhovered']} not hovered (not saved)"
        seen_bits.append(bit)
    subtitle = QLabel("   |   ".join(seen_bits))
    subtitle.setObjectName("subtitle")
    subtitle.setWordWrap(True)
    layout.addWidget(title)
    layout.addWidget(subtitle)

    cards = QHBoxLayout()
    cards.setSpacing(10)
    card_values, card_notes = {}, {}
    for key, label, colour in (("New", "New items", theme.GOOD),
                               ("Untradeable", "Untradeable", theme.UNTRADABLE),
                               ("Remove", "Marked removed", theme.BAD),
                               ("unnamed", "Need a name", theme.WARN)):
        card, card_values[key], card_notes[key] = stat_card(label, colour)
        cards.addWidget(card, 1)
    layout.addLayout(cards)

    typed_fields = {}
    if summary["unread"]:
        heading = QLabel("TYPE THESE NAMES  \u2014  exactly as in the game")
        heading.setObjectName("section")
        layout.addWidget(heading)
        group = QFrame()
        group.setObjectName("card")
        grid = QGridLayout(group)
        grid.setContentsMargins(12, 10, 12, 10)
        for r, (key, band) in enumerate(summary["unread"].items()):
            icon = QLabel()
            picture = summary["pictures"].get(key)
            if picture is not None:
                icon.setPixmap(pixmap_from_rgb(picture))
            band_label = QLabel()
            band_label.setPixmap(pixmap_from_band(tr.lines_to_band(item_names.as_lines(band))))
            field, mark, hint = typing_row(state, summary, key)
            hint.setObjectName("muted")
            typed_fields[key] = field
            grid.addWidget(icon, 2 * r, 0)
            grid.addWidget(band_label, 2 * r, 1)
            grid.addWidget(field, 2 * r, 2)
            grid.addWidget(mark, 2 * r, 3)
            grid.addWidget(hint, 2 * r + 1, 1, 1, 3)
        grid.setRowStretch(2 * len(summary["unread"]), 1)   # keep the rows packed at the top
        scroll = QScrollArea()
        scroll.setWidget(group)
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(200)
        layout.addWidget(scroll)

    heading = QLabel("ITEMS IN THIS SCAN")
    heading.setObjectName("section")
    layout.addWidget(heading)
    table = QTableWidget()
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(40)
    table.setIconSize(QSize(32, 32))
    table.setShowGrid(False)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.NoSelection)
    table.setFocusPolicy(Qt.NoFocus)
    layout.addWidget(table, 1)
    notes = QLabel()
    notes.setObjectName("note")
    notes.setWordWrap(True)
    notes.setTextFormat(Qt.RichText)
    layout.addWidget(notes)

    log_view = QListWidget()
    log_view.addItems(summary["log"][-200:])
    log_view.setMaximumHeight(140)
    log_view.hide()

    bottom = QHBoxLayout()
    bottom.setSpacing(10)
    whole = {}
    for tab in summary["tabs"]:
        whole[tab] = QCheckBox(f"Whole {tab} tab")
        whole[tab].setToolTip("Tick only if you hovered every item in the tab: then items "
                              "not seen are marked removed (sold, dropped, stamped).")
        bottom.addWidget(whole[tab])
    log_button = QPushButton("Show scan log")
    log_button.setObjectName("ghost")
    log_button.setCheckable(True)
    log_button.toggled.connect(lambda on: (log_view.setVisible(on),
                                           log_button.setText("Hide scan log" if on
                                                              else "Show scan log")))
    bottom.addWidget(log_button)
    bottom.addStretch(1)
    discard = QPushButton("Discard scan")
    approve = QPushButton("Approve and save")
    approve.setObjectName("primary")
    bottom.addWidget(discard)
    bottom.addWidget(approve)
    layout.addWidget(log_view)
    layout.addLayout(bottom)

    def current_plan():
        typed = {k: f.text().strip() for k, f in typed_fields.items() if f.text().strip()}
        for info in summary["tabs"].values():      # reset typed names, then apply current
            for slot in info["slots"]:
                if slot["how"] == "typed":
                    slot["name"], slot["how"] = None, ("unreadable" if slot["key"] in
                                                       summary["unread"] else "unknown")
        scanner.apply_typed_names(summary, typed)
        tabs = {t for t, c in whole.items() if c.isChecked()}
        return typed, db.plan_changes(state["con"], summary, tabs)

    def update_preview():
        _, plans = current_plan()
        totals = fill_plan_table(state, table, summary, plans)
        unnamed = sum(p["unnamed"] for p in plans.values())
        set_stat(card_values["New"], f"+{totals['New']}", theme.GOOD, totals["New"])
        card_notes["New"].setText(f"\u2248 {portfolio.short_mesos(totals['new_value'])} market "
                                  "value" if totals["priced"] else "no prices yet")
        set_stat(card_values["Untradeable"], str(totals["Untradeable"]), theme.UNTRADABLE,
                 totals["Untradeable"])
        card_notes["Untradeable"].setText("kept out of the list")
        set_stat(card_values["Remove"], f"\u2212{totals['Remove']}" if totals["Remove"] else "0",
                 theme.BAD, totals["Remove"])
        partial = [t for t, p in plans.items() if not p["whole_tab"] or p["removal_blocked"]]
        card_notes["Remove"].setText("not this scan (see note)" if partial else
                                     "not seen in the tab")
        set_stat(card_values["unnamed"], str(unnamed), theme.WARN, unnamed)
        card_notes["unnamed"].setText("type them above" if unnamed else "all identified")
        lines = plan_notes(plans, summary)
        if totals["unlisted"]:
            lines.append(f"{UNLISTED_MARK} in the List column = not in the item list: a new "
                         "item the list doesn't have yet, or a misread. Check those names.")
        notes.setText("<br>".join(lines))
        notes.setVisible(bool(lines))

    for check in whole.values():
        check.toggled.connect(update_preview)
    for field in typed_fields.values():
        field.textChanged.connect(update_preview)
    approve.clicked.connect(dialog.accept)
    discard.clicked.connect(dialog.reject)
    approve.setDefault(True)
    update_preview()
    if dialog.exec() != QDialog.Accepted:
        set_status_text(state, "Scan discarded.")
        return
    typed, plans = current_plan()
    db.apply_changes(state["con"], summary, plans, state.get("names"))
    if typed:
        for key, name in typed.items():
            if not item_names.save_typed_title(summary["unread"][key], name, state["model"]):
                log_error(f"typed name not kept for learning (wrapped title didn't split): {name}")
        set_status_text(state, "Saved. Learning the new letters...")
        QApplication.processEvents()
        state["model"], report = tr.relearn_and_save()
        for line in report:
            log_error("learning: " + line)
    added = sum(n for p in plans.values() for *_, n in p["add"] + p.get("add_untradeable", []))
    removed = sum(len(ids) for p in plans.values() for *_, ids in p["remove"])
    set_status_text(state, f"Scan saved: {added} added, {removed} marked removed.")
    refresh_items(state)
    refresh_history(state)


# ---------- Scanning ----------
def set_status_text(state, text):
    state["widgets"]["status"].setText(text)


def add_event(state, text):
    events = state["widgets"]["events"]
    events.insertItem(0, f"{datetime.now():%H:%M:%S}  {text}")
    while events.count() > 200:
        events.takeItem(events.count() - 1)


def names_status_text(state):
    names = state.get("names")
    if names is None:
        return "Item list: not downloaded yet (names can't be checked)."
    return (f"Item list: {len(names['cash'])} Cash Shop + {len(names['items'])} item names, "
            f"data from {(names['updated'] or '?')[:10]}.")


def start_names_refresh(state):
    """Update the item list in the background; on_tick picks up the result."""
    if state.get("names_thread") and state["names_thread"].is_alive():
        return
    state["widgets"]["names_status"].setText("Item list: checking for updates...")

    def work():
        try:
            state["names_report"] = item_names.refresh()
        except Exception:
            state["names_report"] = ["name list: " + traceback.format_exc()]

    state["names_thread"] = threading.Thread(target=work, daemon=True)
    state["names_thread"].start()


def finish_names_refresh(state):
    report, state["names_report"] = state["names_report"], None
    for line in report:
        log_error(line)
    state["names"] = item_names.load_names()
    newly, still = db.recheck_names(state["con"], state["names"])
    text = names_status_text(state)
    if any("failed" in line for line in report):
        text += " Update check failed (offline?): using the saved copy."
    if newly:
        add_event(state, "Now in the item list: " + ", ".join(newly))
    if still:
        text += f" {len(still)} saved name(s) still not in the list ({UNLISTED_MARK})."
    state["widgets"]["names_status"].setText(text)
    refresh_items(state)
    refresh_history(state)


def on_tick(state):
    if state["busy"]:
        return
    if state.get("names_report") is not None and not state["live"]["scanning"]:
        finish_names_refresh(state)
    if state.get("prices_report") is not None and not state["live"]["scanning"]:
        finish_prices_refresh(state)
    try:
        events = scanner.tick(state["live"], state["user32"], state["screen"], state["model"],
                              state.get("names"))
    except Exception:
        log_error(traceback.format_exc())
        state["live"]["scanning"] = False
        set_status_text(state, f"Scan stopped by an error (details in {LOG_FILE.name}).")
        return
    ov, marks = state["overlay"], state["marker"]
    for event in events:
        kind = event[0]
        if kind == "marks":
            marker.set_marks(marks, event[1])
            continue
        if kind in ("moved", "scrolled"):
            add_event(state, event[1])
            set_status_text(state, event[1])
            overlay.message(ov, event[1], theme.WARN)
            continue
        if kind == "started":
            state["hover_counts"] = {}
            overlay.scan_started(ov, event[2] if len(event) > 2 else None)
        if kind in ("started", "status", "error"):
            add_event(state, event[1])
            if kind != "status":
                set_status_text(state, event[1])
            if kind == "error":
                overlay.message(ov, event[1])
        elif kind == "hover":
            status, text = event[1], event[2]
            info = event[3] if len(event) > 3 else {}
            add_event(state, text)
            counts = state["hover_counts"]
            counts[status] = counts.get(status, 0) + 1
            set_status_text(state, "Scanning: " + ", ".join(
                f"{n} {k}" for k, n in sorted(counts.items())) + ". Press F8 in the game to finish.")
            mark = list_mark(state.get("names"), info.get("name"), info.get("tab")) \
                if info.get("name") else ""
            overlay.hover(ov, status, text, info, mark, counts)
            if info.get("box"):
                marker.flash(marks, info["box"], "untradable" if info.get("untradable")
                             else status)
        elif kind == "finished":
            overlay.scan_finished(ov, state["hover_counts"])
            marker.scan_finished(marks)
            state["hover_counts"] = {}
            state["busy"] = True
            try:
                state["window"].raise_()
                state["window"].activateWindow()
                show_summary(state, event[1])
            finally:
                state["busy"] = False


def preview_sounds(state):
    """Play start, read, unread and finish one after another."""
    volume = state["widgets"]["volume"].value()
    for i, name in enumerate(("start", "read", "unread", "finish")):
        QTimer.singleShot(i * 700, lambda name=name: sounds.play(name, volume))


def apply_options(state):
    """Save the overlay/sound options and apply them right away."""
    w, settings = state["widgets"], state["settings"]
    settings["overlay_on"] = w["overlay_on"].isChecked()
    settings["overlay_always"] = w["overlay_always"].isChecked()
    settings["beeps"] = w["beeps"].isChecked()
    settings["volume"] = w["volume"].value()
    settings["marks_on"] = w["marks_on"].isChecked()
    settings["marks_dots"] = w["marks_dots"].isChecked()
    settings["market_on"] = w["market_on"].isChecked()
    settings["mesowatch_on"] = w["mesowatch_on"].isChecked()
    w["volume"].setEnabled(settings["beeps"])
    w["marks_dots"].setEnabled(settings["marks_on"])
    state["live"]["beeps"] = settings["beeps"]
    state["live"]["volume"] = settings["volume"]
    overlay.save_settings(settings)
    if not settings["marks_on"]:
        marker.hide(state["marker"])
    ov = state["overlay"]
    if settings["overlay_on"] and (settings["overlay_always"] or ov.get("scanning")):
        overlay.show(ov)
    elif not ov.get("scanning") or not settings["overlay_on"]:
        overlay.remember_position(ov)
        ov["window"].hide()


# ---------- Window ----------
def build_window(state):
    window = QMainWindow()
    window.setWindowTitle(f"{theme.APP_NAME} \u2014 {theme.APP_FULL_NAME}")
    window.resize(1240, 780)
    central = QWidget()
    central.setObjectName("page")
    layout = QVBoxLayout(central)
    layout.setContentsMargins(20, 16, 20, 14)
    layout.setSpacing(12)
    w = state["widgets"]

    top = QHBoxLayout()
    top.addWidget(picture_label(theme.LOGO_SMALL, 64))
    names = QVBoxLayout()
    names.setSpacing(0)
    title = QLabel(theme.APP_NAME)
    title.setObjectName("title")
    subtitle = QLabel(theme.APP_FULL_NAME)
    subtitle.setObjectName("subtitle")
    names.addWidget(title)
    names.addWidget(subtitle)
    top.addLayout(names)
    top.addSpacing(18)
    w["status"] = QLabel("Ready. In the game: open the inventory tab and press F8 to scan.")
    w["status"].setObjectName("status")
    top.addWidget(w["status"], 0, Qt.AlignVCenter)
    top.addStretch(1)
    layout.addLayout(top)

    cards = QHBoxLayout()
    cards.setSpacing(10)
    w["chips"], w["chip_notes"] = {}, {}
    for key, label, colour, icon in (("value", "Market value", theme.ACCENT, theme.CHEST),
                                     ("owned", "Items owned", None, theme.BAG),
                                     ("risk", "Value at risk", theme.WARN, None),
                                     ("paid", "Mesos paid", None, None),
                                     ("untradeable", "Untradeable", theme.UNTRADABLE, None),
                                     ("unlisted", "Not in item list", None, None)):
        card, w["chips"][key], w["chip_notes"][key] = stat_card(label, colour, icon)
        cards.addWidget(card, 1)
        if key == "risk":
            card.setCursor(Qt.PointingHandCursor)
            card.setToolTip("Click to show only the items at risk (click again for all)")
            card.mousePressEvent = lambda event: w["risk_only"].toggle()
    layout.addLayout(cards)
    tabs = QTabWidget()
    tabs.setDocumentMode(True)
    layout.addWidget(tabs, 1)

    inventory = QWidget()
    inv_layout = QVBoxLayout(inventory)
    inv_layout.setContentsMargins(0, 8, 0, 0)
    inv_layout.setSpacing(10)
    bar = QHBoxLayout()
    bar.setSpacing(8)
    w["search"] = QLineEdit()
    w["search"].setPlaceholderText("\U0001F50D  Search names, notes and tags")
    w["search"].setClearButtonEnabled(True)
    w["tab_filter"] = QComboBox()
    w["tab_filter"].addItems(["All tabs", "Deco", "Cash", "Equip", "Use", "Set Up", "Etc"])
    w["category_filter"] = QComboBox()
    w["category_filter"].addItems(CATEGORY_FILTERS)

    def toggle(text, tip):
        button = QPushButton(text)
        button.setObjectName("toggle")
        button.setCheckable(True)
        button.setToolTip(tip)
        return button

    w["risk_only"] = toggle("\u26a0 At risk", "Owned items that may be losing value: "
                            "falling prices, no market price, no category, price paid "
                            "missing, held a long time. The Flags column says why.")
    w["grouped"] = toggle("Group by name", "One row per item name, with counts and totals")
    w["show_removed"] = toggle("Show removed", "Also show removed, sold, stamped and "
                               "untradeable items")
    columns = QPushButton("Columns \u25be")
    columns.setObjectName("ghost")
    columns_menu = QMenu(columns)
    columns_menu.aboutToShow.connect(lambda: fill_columns_menu(state, columns_menu))
    columns.setMenu(columns_menu)
    columns.setToolTip("Choose which columns to show (saved)")
    category = QPushButton("Category \u25be")
    category_menu = QMenu(category)
    for key, name in portfolio.CATEGORIES.items():
        category_menu.addAction(name, lambda key=key: set_selected_category(state, key))
    category_menu.addSeparator()
    category_menu.addAction("Use suggestions", lambda: apply_suggestions(state))
    category_menu.addAction("Clear category", lambda: set_selected_category(state, None))
    category.setMenu(category_menu)
    category.setToolTip("Set the category of the selected items (works in grouped view too)")
    listings_button = QPushButton("Listings")
    listings_button.setToolTip("Current Free Market listings for the selected item (mesos.watch)")
    prices_button = QPushButton("\u21bb Update prices")
    prices_button.setObjectName("primary")
    prices_button.setToolTip("Look up owned items: mesos.watch (live, at most every "
                             f"{market.MESOS_CACHE_MINUTES} min) and MesoWatch (each item at most "
                             f"every {market.CACHE_HOURS} h)")
    sold = QPushButton("Mark sold")
    more = QPushButton("More \u25be")
    more.setObjectName("ghost")
    more_menu = QMenu(more)
    stamped = more_menu.addAction("Mark stamped")
    from_box = more_menu.addAction("Came from box...")
    from_box.setToolTip("Link the selected items to the box they came out of (cost basis)")
    more_menu.addSeparator()
    delete = more_menu.addAction("Delete selected\tDel")
    delete.setToolTip("Delete the selected items for good (mistaken hovers, test data)")
    clear = more_menu.addAction("Clear all items...")
    more.setMenu(more_menu)
    w["search"].setMinimumWidth(260)
    bar.addWidget(w["search"], 2)
    for widget in (w["tab_filter"], w["category_filter"], w["risk_only"], w["grouped"],
                   w["show_removed"]):
        bar.addWidget(widget)
    bar.addStretch(1)
    bar.addWidget(columns)
    actions = QHBoxLayout()
    actions.setSpacing(8)
    w["totals"] = QLabel()
    w["totals"].setObjectName("muted")
    w["totals"].setTextFormat(Qt.RichText)
    w["totals"].setWordWrap(True)
    actions.addWidget(w["totals"], 1)
    w["price_times"] = QLabel("Prices not updated yet")
    w["price_times"].setObjectName("muted")
    for widget in (category, listings_button, sold, more, w["price_times"], prices_button):
        actions.addWidget(widget)
    inv_layout.addLayout(bar)
    inv_layout.addLayout(actions)
    w["items"] = QTableWidget()
    w["items"].setSelectionBehavior(QAbstractItemView.SelectRows)
    w["items"].verticalHeader().setVisible(False)
    w["items"].verticalHeader().setDefaultSectionSize(44)
    w["items"].setIconSize(QSize(32, 32))
    w["items"].setAlternatingRowColors(True)
    w["items"].setShowGrid(False)
    w["items"].horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    w["items"].horizontalHeader().setHighlightSections(False)
    w["items"].horizontalHeader().setStretchLastSection(True)
    inv_layout.addWidget(w["items"])
    w["counts"] = QLabel()
    w["counts"].setObjectName("muted")
    credit = QLabel(f"<a href='https://meso.watch' style='color:{theme.MUTED}'>"
                    f"{market.CREDIT}</a>")
    credit.setOpenExternalLinks(True)
    credit.setObjectName("muted")
    cozy_credit = QLabel(f"<a href='{cozy.SITE}' style='color:{theme.MUTED}'>{cozy.CREDIT}</a>")
    cozy_credit.setOpenExternalLinks(True)
    cozy_credit.setObjectName("muted")
    footer = QHBoxLayout()
    footer.addWidget(w["counts"], 1)
    footer.addWidget(cozy_credit)
    footer.addWidget(credit)
    inv_layout.addLayout(footer)
    tabs.addTab(inventory, "Inventory")

    w["history"] = QTableWidget(0, 5)
    w["history"].setHorizontalHeaderLabels(["When", "Event", "Item", "Tab", "Detail"])
    align_headers(w["history"])
    w["history"].verticalHeader().setVisible(False)
    w["history"].setEditTriggers(QAbstractItemView.NoEditTriggers)
    w["history"].setAlternatingRowColors(True)
    w["history"].setShowGrid(False)
    tabs.addTab(w["history"], "History")

    w["events"] = QListWidget()
    tabs.addTab(w["events"], "Scan log")

    help_text = QLabel(
        "<p><b>Scanning</b></p><ol>"
        "<li>In the game, open the inventory on the tab to scan (Deco). Keep the inventory away "
        "from the right and bottom edges so tooltips aren't flipped.</li>"
        "<li>Press <b>F8</b>. Rising chime: scan started; the overlay appears over the game.</li>"
        "<li>Rest the cursor on each item. The overlay shows its icon and name, and a ring "
        "flashes on the slot. Soft pop / green: read. Low double tap / amber: needs its name "
        "typed at the end. Orange: untradeable. No sound: not counted (the overlay says why). "
        "A dot stays on each read slot.</li>"
        "<li>If you sort or move items during a scan, the app notices, keeps the names read so "
        "far and restarts the layout: scroll through the tab again. Nothing is marked removed "
        "after such a scan.</li>"
        "<li>After scrolling or switching tabs, move the cursor off the slots once (e.g. onto the "
        "scrollbar) so the app sees the new rows.</li>"
        "<li>Only items you hover are saved: hover every copy you want tracked, even "
        "identical ones.</li>"
        "<li>Press <b>F8</b> again, then approve the summary here. Tick 'whole tab' only if you "
        "hovered every item; only then are missing items marked removed.</li></ol>"
        "<p>Screen pixels only: the app never touches the game or sends it input, and it only "
        "captures between your two F8 presses while the game is in front.</p>"
        f"<p><b>Item list</b>: names are checked against a list of Classic World items. "
        f"{LISTED_MARK} = listed, {UNLISTED_MARK} = not listed (a new item the list doesn't "
        "have yet, or a misread). Unlisted names are still saved and are re-checked whenever "
        "the list updates (at start-up, or with 'Update item list').</p>"
        "<p><b>Categories and value</b>: each item can be <b>Flip</b> (bought with mesos to "
        "resell: profit = sale - price paid), <b>Held: pure</b> (drops, opened NX boxes: no "
        "mesos paid, or the boxes' cost when linked: More > Came from box...), <b>Investment</b> (held for a later peak) or "
        "<b>Keep</b> (not for sale). Select items and use <b>Category</b>; 'Use suggestions' "
        "fills them in from Source and Price paid. Prices accept 2.5m / 95k.</p>"
        "<p><b>Market prices</b>: with a mesos.watch token (below), live prices for all owned "
        "items in one call (30-day typical, sales, listings, cheapest ask), at most every 15 "
        "min. MesoWatch's free API adds the 7-day trend and item links (each item at most every "
        "4 h). Only items you own; one snapshot a day is kept on this PC as your own price log "
        "(never shared). Columns are grouped: <b>Worth</b> (Value, Cozy 7-day first), "
        "<b>Trend (Cozy)</b> (7d / 1d change, chart with the last 7 days shaded), <b>Market "
        "now</b> (lowest ask, vs worth, List at). <b>Action</b> (rules v2): <i>Sell now</i> "
        "(it sells easily, the lowest ask is 10%+ over worth and the 7d trend is up), "
        "<i>Watch</i> (7d trend -10% or worse), else <i>Hold</i>. Hover a cell for the reasons. "
        "<b>Listings</b> shows the live listings for one item and the List at playbook: "
        "listings not seen in 15 min and outliers (10%+ under the next asks) are skipped; quick "
        "sale under the lowest, top 3 / top 5 overnight while rising, near worth for slow "
        "items. "
        "<b>Season</b> is a flag only (guessed from the name in italics; type a season or "
        "'no season' in Tags): nothing acts on it.</p>"
        f"<p><small>{item_names.CREDIT}. Prices from mesos.watch (your plan) and MesoWatch "
        "(<a href='https://meso.watch'>meso.watch</a>), used under their terms. Item names are "
        "&copy; Nexon. This app is unofficial "
        "and not affiliated with Nexon or OSMS.</small></p>")
    help_text.setWordWrap(True)
    help_text.setOpenExternalLinks(True)
    help_text.setAlignment(Qt.AlignTop)
    help_page = QWidget()
    help_layout = QVBoxLayout(help_page)
    brand = QHBoxLayout()
    brand.addWidget(picture_label(theme.LOGO, 150))
    brand_text = QLabel(f"<span style='font-family:{theme.TITLE_FONT}; font-size:22pt; "
                        f"color:{theme.GOLD}; font-weight:700'>{theme.APP_NAME}</span><br>"
                        f"<span style='font-size:12pt'>{theme.APP_FULL_NAME}</span><br>"
                        f"<span style='color:{theme.MUTED}'>A fan-made tool for MapleStory "
                        "Classic. Not affiliated with Nexon.</span>")
    brand.addWidget(brand_text, 1)
    help_layout.addLayout(brand)
    help_layout.addWidget(help_text)
    names_bar = QHBoxLayout()
    w["names_status"] = QLabel(names_status_text(state))
    update_names = QPushButton("Update item list")
    names_bar.addWidget(w["names_status"], 1)
    names_bar.addWidget(update_names)
    help_layout.addLayout(names_bar)
    options = QGroupBox("Overlay, slot marks and sound")
    options_layout = QGridLayout(options)
    settings = state["settings"]
    w["overlay_on"] = QCheckBox("Show the overlay during scans")
    w["overlay_always"] = QCheckBox("Keep the overlay visible all the time")
    w["marks_on"] = QCheckBox("Flash a ring on each slot read")
    w["marks_dots"] = QCheckBox("Keep a dot on read slots")
    w["beeps"] = QCheckBox("Sounds")
    w["overlay_on"].setChecked(settings.get("overlay_on", True))
    w["overlay_always"].setChecked(settings.get("overlay_always", False))
    w["marks_on"].setChecked(settings.get("marks_on", True))
    w["marks_dots"].setChecked(settings.get("marks_dots", True))
    w["marks_dots"].setEnabled(w["marks_on"].isChecked())
    w["beeps"].setChecked(settings.get("beeps", True))
    w["market_on"] = QCheckBox("Look up market prices")
    w["market_on"].setToolTip("Owned items only. mesos.watch (with your token): one batched call "
                              f"at most every {market.MESOS_CACHE_MINUTES} min. MesoWatch (free): "
                              f"each item at most every {market.CACHE_HOURS} h. Kept on this PC.")
    w["market_on"].setChecked(settings.get("market_on", True))
    boxes = (w["overlay_on"], w["overlay_always"], w["marks_on"], w["marks_dots"], w["beeps"])
    for i, box in enumerate(boxes):
        options_layout.addWidget(box, i // 2, i % 2)
        box.toggled.connect(lambda _: apply_options(state))
    w["volume"] = QSlider(Qt.Horizontal)
    w["volume"].setRange(0, 100)
    w["volume"].setValue(int(settings.get("volume", 70)))
    w["volume"].setEnabled(w["beeps"].isChecked())
    w["volume"].setToolTip("Volume")
    w["volume"].sliderReleased.connect(lambda: (apply_options(state),
                                                sounds.play("read", w["volume"].value())))
    preview = QPushButton("Play sounds")
    preview.setToolTip("Plays the scan sounds in order: start, read, needs typing, finish")
    preview.clicked.connect(lambda: preview_sounds(state))
    volume_row = QHBoxLayout()
    volume_row.addWidget(QLabel("Volume"))
    volume_row.addWidget(w["volume"], 1)
    volume_row.addWidget(preview)
    options_layout.addLayout(volume_row, 2, 1)
    options_layout.addWidget(w["market_on"], 3, 0)
    w["market_on"].toggled.connect(lambda _: apply_options(state))
    delete_prices = QPushButton("Delete stored prices...")
    delete_prices.setToolTip("Remove every price looked up from MesoWatch, including the log")
    delete_prices.clicked.connect(lambda: delete_market_data(state))
    options_layout.addWidget(delete_prices, 3, 1, Qt.AlignLeft)
    w["mesowatch_on"] = QCheckBox("Also use MesoWatch (free): 7-day trend and item links")
    w["mesowatch_on"].setChecked(settings.get("mesowatch_on", True))
    w["mesowatch_on"].toggled.connect(lambda _: apply_options(state))
    options_layout.addWidget(w["mesowatch_on"], 4, 0)
    token_row = QHBoxLayout()
    w["token"] = QLineEdit()
    w["token"].setEchoMode(QLineEdit.Password)
    w["token"].setPlaceholderText("mesos.watch API token (mw_...)")
    save_button = QPushButton("Save token")
    remove_button = QPushButton("Remove")
    token_row.addWidget(w["token"], 1)
    token_row.addWidget(save_button)
    token_row.addWidget(remove_button)
    options_layout.addLayout(token_row, 5, 0, 1, 2)
    w["token_status"] = QLabel(token_status_text(state))
    w["token_status"].setObjectName("muted")
    options_layout.addWidget(w["token_status"], 6, 0, 1, 2)
    save_button.clicked.connect(lambda: save_token(state))
    w["token"].returnPressed.connect(lambda: save_token(state))
    remove_button.clicked.connect(lambda: remove_token(state))
    cozy_row = QHBoxLayout()
    w["cozy_key"] = QLineEdit()
    w["cozy_key"].setEchoMode(QLineEdit.Password)
    w["cozy_key"].setPlaceholderText("Cozy Markets API key (cozy_...)")
    cozy_save = QPushButton("Save key")
    cozy_remove = QPushButton("Remove")
    cozy_row.addWidget(w["cozy_key"], 1)
    cozy_row.addWidget(cozy_save)
    cozy_row.addWidget(cozy_remove)
    options_layout.addLayout(cozy_row, 7, 0, 1, 2)
    w["cozy_status"] = QLabel(cozy_status_text(state))
    w["cozy_status"].setObjectName("muted")
    w["cozy_status"].setOpenExternalLinks(True)
    options_layout.addWidget(w["cozy_status"], 8, 0, 1, 2)
    cozy_save.clicked.connect(lambda: save_cozy_key(state))
    w["cozy_key"].returnPressed.connect(lambda: save_cozy_key(state))
    cozy_remove.clicked.connect(lambda: remove_cozy_key(state))
    help_layout.addWidget(options)
    help_layout.addStretch(1)
    help_page.setObjectName("page")
    help_scroll = QScrollArea()
    help_scroll.setWidget(help_page)
    help_scroll.setWidgetResizable(True)
    tabs.addTab(help_scroll, "Scan && settings")

    window.setCentralWidget(central)
    w["search"].textChanged.connect(lambda _: refresh_items(state))
    w["tab_filter"].currentTextChanged.connect(lambda _: refresh_items(state))
    w["grouped"].toggled.connect(lambda _: refresh_items(state))
    w["category_filter"].currentTextChanged.connect(lambda _: refresh_items(state))
    w["risk_only"].toggled.connect(lambda _: refresh_items(state))
    w["items"].cellDoubleClicked.connect(lambda r, c: open_price_page(state, r, c))
    prices_button.clicked.connect(lambda: start_prices_refresh(state, by_hand=True))
    listings_button.clicked.connect(lambda: show_listings(state))
    tabs.insertTab(1, build_watch_tab(state), "Watchlist")
    tabs.insertTab(2, build_boxes_tab(state), "Boxes")
    tabs.insertTab(3, build_value_tab(state), "Value")
    tabs.insertTab(4, build_market_tab(state), "Market")
    tabs.insertTab(5, build_news_tab(state), "News")
    w["show_removed"].toggled.connect(lambda _: refresh_items(state))
    w["items"].itemChanged.connect(lambda item: on_item_edited(state, item))
    sold.clicked.connect(lambda: mark_selected(state, "sold"))
    stamped.triggered.connect(lambda: mark_selected(state, "stamped"))
    from_box.triggered.connect(lambda: set_selected_box(state))
    update_names.clicked.connect(lambda: start_names_refresh(state))
    delete.triggered.connect(lambda: delete_selected(state))
    clear.triggered.connect(lambda: clear_all_items(state))
    delete_key = QShortcut(QKeySequence(QKeySequence.Delete), w["items"])
    delete_key.setContext(Qt.WidgetShortcut)
    delete_key.activated.connect(lambda: delete_selected(state))
    return window


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def relaunch_as_admin():
    params = f'"{Path(__file__).resolve()}"'
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, params, str(HERE), 1)
    return result > 32


def main():
    no_admin = "--no-admin" in sys.argv
    if not no_admin and not is_admin():
        if relaunch_as_admin():
            return
        print("Admin was declined: the app opens, but F8 won't work while the game is in front.")
    import mss
    try:                                          # own taskbar icon, not Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MIMS.Inventory")
    except (AttributeError, OSError):
        pass
    app = QApplication.instance() or QApplication(sys.argv)
    user32 = hr.load_user32()
    hr.use_real_pixels(user32)
    open_screen = getattr(mss, "MSS", None) or mss.mss
    theme.apply(app)
    settings = overlay.load_settings()
    state = {"con": db.connect(), "model": tr.load_glyphs(), "user32": user32,
             "screen": open_screen(), "live": scanner.new_live(), "widgets": {},
             "loading": False, "busy": False, "hover_counts": {},
             "names": item_names.load_names(), "names_report": None, "settings": settings,
             "prices_report": None, "token": secret_store.load_token(),
             "cozy_key": secret_store.load_token(secret_store.COZY_FILE),
             "cozy": cozy.load_cache(), "crates": crates.load_cache()}
    state["live"]["beeps"] = settings.get("beeps", True)
    state["live"]["volume"] = settings.get("volume", 70)
    state["overlay"] = overlay.build(settings)
    state["marker"] = marker.build(settings)
    state["prices"] = load_prices(state)
    state["window"] = build_window(state)
    if "--smoke-test" not in sys.argv:
        start_names_refresh(state)
        start_prices_refresh(state)
        prices_timer = QTimer()
        prices_timer.timeout.connect(lambda: start_prices_refresh(state))
        prices_timer.start(PRICE_REFRESH_MS)
        state["prices_timer"] = prices_timer
    clock = QTimer()                              # keeps "Prices updated N min ago" current
    clock.timeout.connect(lambda: update_price_times(state))
    clock.start(60_000)
    state["clock_timer"] = clock
    if not is_admin():
        set_status_text(state, "Not running as admin: F8 won't reach the app while the game "
                               "is in front. Restart with start_app.bat and approve.")
    switched = db.mark_badged_untradeable(state["con"])
    if switched:
        add_event(state, "Marked untradeable (A badge): " + ", ".join(switched))
        set_status_text(state, f"{len(switched)} item(s) with the A badge marked untradeable "
                               "(see 'Show removed / sold / untradeable').")
    refresh_items(state)
    refresh_history(state)
    refresh_market_tabs(state)
    state["known_deals"] = {row["name"] for row, _ in tracker.deals(state["con"], state["prices"])}
    timer = QTimer()
    timer.timeout.connect(lambda: on_tick(state))
    timer.start(TICK_MS)
    state["timer"] = timer
    state["window"].show()
    if settings.get("overlay_on", True) and settings.get("overlay_always"):
        overlay.idle(state["overlay"])
        overlay.show(state["overlay"])
    if not state["overlay"]["excluded"] and state["overlay"]["ready"]:
        log_error("overlay: capture exclusion not available")
    if "--smoke-test" in sys.argv:          # for automated checks: build, tick, quit
        QTimer.singleShot(1500, app.quit)
    app.exec()
    state["closing"] = True
    overlay.remember_position(state["overlay"])
    state["screen"].close()
    state["con"].close()


if __name__ == "__main__":
    main()
