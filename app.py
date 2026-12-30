"""
MapleStory inventory manager (v1): scan by hover, view and manage items.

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
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QFont, QImage, QKeySequence, QPixmap,
                           QShortcut)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QListWidget, QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSlider, QTableWidget,
    QTableWidgetItem, QTabWidget, QTextEdit, QVBoxLayout, QWidget)

import hover_recorder as hr
import inventory_db as db
import item_names
import market
import marker
import overlay
import portfolio
import charts
import secret_store
import tracker
import scanner
import sounds
import theme
import tooltip_reader as tr

HERE = Path(__file__).resolve().parent
LOG_FILE = HERE / "app.log"
ITEM_COLUMNS = ["", "Name", "Tab", "Type", "Category", "Value", "Lowest ask", "List at",
                "Supply", "Trend", "Action",
                "Profit", "Price paid", "Days held", "Season", "Flags", "Status", "Date acquired",
                "Source", "Tags", "Notes", "First seen", "Last seen", "In list"]
COL = {name: i for i, name in enumerate(ITEM_COLUMNS)}
EDIT_FIELDS = {COL["Price paid"]: "price_paid", COL["Date acquired"]: "acquired",
               COL["Source"]: "source", COL["Tags"]: "tags", COL["Notes"]: "notes"}
GROUP_COLUMNS = ["", "Name", "Tab", "Type", "Category", "Count", "Value each", "Total value",
                 "Lowest ask", "Trend", "Action", "Season", "Total paid", "Flags", "In list"]
GCOL = {name: i for i, name in enumerate(GROUP_COLUMNS)}
CATEGORY_FILTERS = ["All categories"] + list(portfolio.CATEGORIES.values()) + ["No category"]
PRICE_REFRESH_MS = 15 * 60 * 1000       # mesos.watch: one batched call per 15 min at most;
                                        # meso.watch: each item at most every 4 h
ACTION_COLOURS = {"Sell now": theme.GOOD, "Sell spare": theme.ACCENT, "Watch": theme.WARN,
                  "Sell zone": theme.GOOD, "Buy zone": theme.ACCENT}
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


STATUS_COLOURS = {"untradeable": theme.UNTRADABLE, "removed": theme.MUTED, "sold": theme.MUTED,
                  "stamped": theme.MUTED}


def update_chips(state):
    """Header numbers: owned, untradeable, not in the item list, total paid."""
    items = db.list_items(state["con"], show_removed=True)
    owned = [i for i in items if i["status"] == "owned"]
    untradeable = sum(i["status"] == "untradeable" for i in items)
    unlisted = sum(item_row_mark(state, i) == UNLISTED_MARK for i in owned)
    paid = sum(i["price_paid"] or 0 for i in owned)
    prices = state.get("prices", {})
    worth = sum(portfolio.value(i, prices) or 0 for i in owned)
    chips = state["widgets"]["chips"]
    chips["value"].setText(f"<b style='color:{theme.ACCENT}'>{portfolio.short_mesos(worth) or 0}"
                           "</b> market value")
    chips["owned"].setText(f"<b>{len(owned)}</b> owned")
    chips["untradeable"].setText(f"<b style='color:{theme.UNTRADABLE}'>{untradeable}</b> untradeable")
    chips["unlisted"].setText(f"<b style='color:{theme.WARN}'>{unlisted}</b> not in list")
    chips["paid"].setText(f"<b>{money(paid) or 0}</b> paid")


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
        lines = [f"Typical {portfolio.short_mesos(price.get('typical'))} "
                 f"(from {price.get('source')}, {price.get('at', '?')[:16]})"]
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


def list_at_item(price):
    advice = tracker.sell_advice(price)
    cell = number_item(advice.get("list_at"))
    cell.setToolTip(advice["text"])
    return cell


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
    cell = text_item(label)
    if reason:
        cell.setToolTip(reason)
    colour = ACTION_COLOURS.get(label)
    if colour:
        cell.setForeground(QBrush(QColor(colour)))
    return cell


def season_item(item):
    season, how = portfolio.season_of(item)
    cell = text_item(season)
    if how == "guess":
        font = QFont()
        font.setItalic(True)
        cell.setFont(font)
        cell.setToolTip("Guessed from the name. Type the season (or 'no season') in Tags to "
                        "set it.")
    days = portfolio.season_ending(season)
    if days is not None:
        cell.setForeground(QBrush(QColor(theme.WARN)))
        cell.setToolTip((cell.toolTip() + "\n" if cell.toolTip() else "") +
                        (f"Season items usually drop in {days} days." if days >= 0 else
                         f"Season ended {-days} days ago: prices usually drop."))
    return cell


def item_action(item, price, copies):
    """Zone from the own 7-day log if there is one, else today's action."""
    zone, why = market.signal(price) if item.get("status") == "owned" else ("", "")
    label, reason = portfolio.action(item, price, copies)
    if zone in ("Sell zone", "Buy zone"):
        return zone, why + ("; " + reason if reason else "")
    return label, reason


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
    cell = text_item(market.trend_text(price))
    t = market.momentum(price)
    if t is not None and t <= -10:
        cell.setForeground(QBrush(QColor(theme.BAD)))
    elif t is not None and t >= 10:
        cell.setForeground(QBrush(QColor(theme.GOOD)))
    return cell


def flags_item(flags):
    cell = text_item(", ".join(flags))
    if flags:
        cell.setForeground(QBrush(QColor(theme.WARN)))
    return cell


def filtered_items(state):
    """Items after the search box and the tab / category / value-at-risk filters,
    with each item's flags worked out (item["flags"])."""
    widgets, con = state["widgets"], state["con"]
    prices = state.get("prices", {})
    every = db.list_items(con, widgets["show_removed"].isChecked())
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
        table.setHorizontalHeaderLabels(GROUP_COLUMNS)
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
            table.setItem(r, GCOL["Total value"],
                          price_item(price, None if each is None else each * len(g["ids"])))
            table.setItem(r, GCOL["Lowest ask"], number_item((price or {}).get("cheapest")))
            table.setItem(r, GCOL["Trend"], trend_item(price))
            table.setItem(r, GCOL["Action"], action_item(*item_action(
                g["first"], price, copies.get(name, 1))))
            table.setItem(r, GCOL["Season"], season_item(g["first"]))
            table.setItem(r, GCOL["Total paid"], number_item(g["paid"] or None))
            table.setItem(r, GCOL["Flags"], flags_item(g["flags"]))
            table.setItem(r, GCOL["In list"], mark_item(g["mark"]))
    else:
        table.setColumnCount(len(ITEM_COLUMNS))
        table.setHorizontalHeaderLabels(ITEM_COLUMNS)
        table.setRowCount(len(items))
        for r, i in enumerate(items):
            icon = text_item("")
            icon.setData(Qt.DecorationRole, pixmap_from_png(i["picture"]))
            icon.setData(Qt.UserRole, i["id"])
            icon.setData(Qt.UserRole + 1, [i["id"]])
            table.setItem(r, 0, icon)
            price = prices.get(i["name"])
            amount, kind = portfolio.profit(i, prices)
            cells = {
                "Name": text_item(i["name"]),
                "Tab": text_item(i["tab"]),
                "Type": text_item(portfolio.slot_type(i["game_id"])),
                "Lowest ask": number_item((price or {}).get("cheapest")),
                "List at": list_at_item(price) if i["status"] == "owned" else text_item(""),
                "Supply": supply_item(price),
                "Action": action_item(*item_action(i, price, copies.get(i["name"], 1))),
                "Season": season_item(i),
                "Category": category_item(i["category"], portfolio.suggest_category(i)),
                "Value": price_item(price, portfolio.value(i, prices)),
                "Trend": trend_item(price),
                "Profit": number_item(amount, kind or None),
                "Price paid": editable_number(number_item(i["price_paid"])),
                "Days held": number_item(portfolio.days_held(i)),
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
    table.resizeColumnsToContents()
    for c in range(table.columnCount()):
        table.setColumnWidth(c, min(table.columnWidth(c), 320))
    state["loading"] = False
    names = len({i["name"] for i in items})
    widgets["counts"].setText(f"{len(items)} items, {names} different names. "
                              f"Saved automatically in {db.DB_FILE.name}; kept between runs.")
    widgets["totals"].setText(totals_text(state))
    update_chips(state)


def totals_text(state):
    """One line per category: count, cost, market value, profit."""
    items = db.list_items(state["con"], show_removed=True)
    totals = portfolio.category_totals(items, state.get("prices", {}))
    parts = []
    for key in list(portfolio.CATEGORIES) + [""]:
        t = totals.get(key)
        if not t or not (t["count"] or t["realised"]):
            continue
        name = portfolio.label(key) or "No category"
        bits = [f"<b>{name}</b> {t['count']}"]
        if t["cost"]:
            bits.append(f"cost {portfolio.short_mesos(t['cost'])}")
        if t["priced"]:
            bits.append(f"value {portfolio.short_mesos(t['value'])}")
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
        for row in tracker.box_items(con, box["id"]):
            wanted[row["name"]] = wanted.get(row["name"]) or row["game_id"]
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
    if not ids and not free:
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
        state["prices_report"] = report

    state["prices_thread"] = threading.Thread(target=work, daemon=True)
    state["prices_thread"].start()


def finish_prices_refresh(state):
    report, state["prices_report"] = state["prices_report"], None
    parts, failed = [], []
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
    state["prices"] = market.latest(state["con"])
    tracker.record_value(state["con"], db.list_items(state["con"]), state["prices"])
    text = "Prices: " + "; ".join(parts)
    add_event(state, text)
    set_status_text(state, text + ("." if not failed else f". Failed: {failed[0][:80]}"))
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
WATCH_COLUMNS = ["Name", "Type", "Target", "Typical", "Lowest ask", "vs typical", "Sales 30d",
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
        vs = None
        if price.get("cheapest") and price.get("typical"):
            vs = (price["cheapest"] / price["typical"] - 1) * 100
        vs_cell = number_item(vs)
        if vs is not None:
            vs_cell.setText(f"{vs:+.0f}%")
        target = editable_number(number_item(row["target"]))
        cells = [text_item(row["name"]), text_item(portfolio.slot_type(row["game_id"])), target,
                 price_item(price or None, price.get("typical")), number_item(price.get("cheapest")),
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
                              "under the 30-day typical. Prices update with the inventory "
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
    top.addWidget(w["box_cost"])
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
    add_row.addWidget(remove)
    layout.addLayout(add_row)
    w["box_summary"] = QLabel()
    w["box_summary"].setTextFormat(Qt.RichText)
    w["box_summary"].setWordWrap(True)
    layout.addWidget(w["box_summary"])
    w["box_table"] = QTableWidget(0, len(BOX_COLUMNS))
    w["box_table"].setHorizontalHeaderLabels(BOX_COLUMNS)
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
    rows = tracker.box_items(state["con"], box_id) if box else []
    prices = state.get("prices", {})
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
        w["box_summary"].setText("No prices yet for this box's items (they're looked up after "
                                 "you add them).")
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
    charts.show(state["value_chart"], [("Market value", points)], "mesos",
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
        change = last["value"] - first["value"]
        colour = theme.GOOD if change >= 0 else theme.BAD
        w["value_head"].setText(
            f"<span style='font-size:14pt; font-weight:700'>{last['value']:,.0f}</span> mesos "
            f"market value ({last['priced']} of {last['items']} items priced) &nbsp; "
            + (f"<span style='color:{colour}'>{change:+,.0f} since {first['day']}</span>"
               if len(series) > 1 else "") +
            "<br><span style='color:%s'>One point per day, saved after each price update."
            "</span>" % theme.MUTED)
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


def remove_token(state):
    answer = QMessageBox.question(state["window"], "Remove token",
                                  "Remove the saved mesos.watch token from this PC?",
                                  QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    if answer != QMessageBox.Yes:
        return
    secret_store.forget_token()
    state["token"] = None
    state["widgets"]["token_status"].setText(token_status_text(state))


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
    dialog = QDialog(state["window"])
    dialog.setWindowTitle(f"Listings: {item['name']}")
    dialog.resize(720, 460)
    layout = QVBoxLayout(dialog)
    price = state.get("prices", {}).get(item["name"]) or {}
    layout.addWidget(QLabel(
        f"<b>{item['name']}</b> &nbsp; {len(rows)} listing(s) now, cheapest first. "
        f"30-day typical {portfolio.short_mesos(price.get('typical')) or '?'}"
        + (f", {price['sales_30d']:,} sales in 30 days" if price.get("sales_30d") else "")
        + ". Live from mesos.watch; not saved."))
    advice = QLabel(tracker.sell_advice(price)["text"])
    advice.setWordWrap(True)
    layout.addWidget(advice)
    table = QTableWidget(len(rows), 6)
    table.setHorizontalHeaderLabels(["Price", "Ch", "Room", "Shop", "Seller", "Listed"])
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    now = datetime.now().timestamp()
    for r, row in enumerate(rows):
        hours = (now - row["listed_at"]) / 3600 if row.get("listed_at") else None
        values = [number_item(row["price"]), number_item(row["channel"]), number_item(row["room"]),
                  text_item(row["title"]), text_item(row["owner"]),
                  text_item("" if hours is None else f"{hours:.0f} h ago" if hours >= 1
                            else f"{hours * 60:.0f} min ago")]
        for c, cell in enumerate(values):
            table.setItem(r, c, cell)
    table.resizeColumnsToContents()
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
                f"Mark {len(ids)} item(s) as sold.\n\nSale price per item in mesos (optional, "
                "e.g. 2.5m or 95k). Used for profit made:")
            if not ok:
                return
            try:
                price = portfolio.parse_mesos(text)
                break
            except ValueError:
                QMessageBox.warning(state["window"], "Not a price",
                                    "Type a number like 2500000, 2.5m or 95k (or leave it empty).")
    reason, ok = QInputDialog.getText(state["window"], f"Mark {status}",
                                      f"Mark {len(ids)} item(s) as {status}. Note (optional):")
    if not ok:
        return
    for item_id in ids:
        if status == "sold":
            db.mark_sold(state["con"], item_id, price, reason or status)
        else:
            db.set_status(state["con"], item_id, status, reason or status)
    refresh_items(state)
    refresh_history(state)


def delete_selected(state):
    ids = selected_item_ids(state)
    if not ids:
        QMessageBox.information(state["window"], "Nothing selected",
                                "Select items in the list first (not in grouped view).")
        return
    table = state["widgets"]["items"]
    rows = {index.row() for index in table.selectedIndexes()}
    names = sorted({table.item(r, 1).text() for r in rows if table.item(r, 1)})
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
def plan_text(plans, summary, names=None):
    lines = []
    if names is not None:
        lines.append(f"<p><small>{LISTED_MARK} = in the item list, {UNLISTED_MARK} = not in it: "
                     "a new item the list doesn't have yet, or a misread. Check the "
                     f"{UNLISTED_MARK} names before approving.</small></p>")
    for tab, plan in plans.items():
        slots = summary["tabs"][tab]["slots"]
        how = {}
        for s in slots:
            how[s["how"]] = how.get(s["how"], 0) + 1
        lines.append(f"<h3>{tab} tab</h3>")
        lines.append(f"<p>{len(slots)} occupied slots seen: "
                     + ", ".join(f"{n} {k}" for k, n in sorted(how.items())) + ".</p>")
        if plan["add"]:
            lines.append("<p><b>New items to add:</b><br>" + "<br>".join(
                f"+ {list_mark(names, name, tab)} {name} &times;{n}"
                for name, _, n in plan["add"]) + "</p>")
        else:
            lines.append("<p>No new tradeable items.</p>")
        if plan.get("add_untradeable") or plan.get("convert"):
            rows = [f"+ {name} &times;{n} (new)" for name, _, n in plan.get("add_untradeable", [])]
            rows += [f"&rarr; {name} &times;{len(ids)} (owned copy now untradeable)"
                     for name, _, ids in plan.get("convert", [])]
            lines.append("<p><b>Untradeable</b> (A badge or 'Untradable' in the tooltip; kept "
                         "out of the inventory list):<br>" + "<br>".join(rows) + "</p>")
        if plan["whole_tab"]:
            if plan["removal_blocked"]:
                lines.append(f"<p><i>{plan['removal_blocked']}</i></p>")
            elif plan["remove"]:
                lines.append("<p><b>Not seen, will be marked removed:</b><br>" + "<br>".join(
                    f"&minus; {name} &times;{len(ids)}" for name, _, ids in plan["remove"]) + "</p>")
            else:
                lines.append("<p>Nothing missing.</p>")
        else:
            lines.append("<p>Partial scan: nothing will be marked removed.</p>")
        if plan["unnamed"]:
            lines.append(f"<p>{plan['unnamed']} slot(s) not identified (hover them next time, "
                         "or type the names below).</p>")
    return "\n".join(lines) or "<p>No slots were seen. Was the inventory open?</p>"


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
    if not summary["tabs"]:
        QMessageBox.information(state["window"], "Scan finished",
                                "No slots were seen, so there is nothing to save.\n\n"
                                + "\n".join(summary["log"][-10:]))
        return
    dialog = QDialog(state["window"])
    dialog.setWindowTitle("Approve scan")
    dialog.resize(640, 720)
    layout = QVBoxLayout(dialog)
    whole = {}
    box = QGroupBox("Did you go through the whole tab? Only then can missing items be removed.")
    box_layout = QHBoxLayout(box)
    for tab in summary["tabs"]:
        whole[tab] = QCheckBox(f"Whole {tab} tab")
        box_layout.addWidget(whole[tab])
    layout.addWidget(box)
    typed_fields = {}
    if summary["unread"]:
        group = QGroupBox("Names the reader can't read yet: type them (exactly as in the game)")
        grid = QGridLayout(group)
        for r, (key, band) in enumerate(summary["unread"].items()):
            icon = QLabel()
            picture = summary["pictures"].get(key)
            if picture is not None:
                icon.setPixmap(pixmap_from_rgb(picture))
            band_label = QLabel()
            band_label.setPixmap(pixmap_from_band(tr.lines_to_band(item_names.as_lines(band))))
            field, mark, hint = typing_row(state, summary, key)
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
        scroll.setMaximumHeight(220)
        layout.addWidget(scroll)
    preview = QTextEdit()
    preview.setReadOnly(True)
    layout.addWidget(preview)
    log_view = QListWidget()
    log_view.addItems(summary["log"][-200:])
    log_view.setMaximumHeight(110)
    layout.addWidget(QLabel("Scan log"))
    layout.addWidget(log_view)
    buttons = QDialogButtonBox()
    approve = buttons.addButton("Approve and save", QDialogButtonBox.AcceptRole)
    approve.setObjectName("primary")
    buttons.addButton("Discard scan", QDialogButtonBox.RejectRole)
    layout.addWidget(buttons)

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
        preview.setHtml(plan_text(plans, summary, state.get("names")))

    for check in whole.values():
        check.toggled.connect(update_preview)
    for field in typed_fields.values():
        field.textChanged.connect(update_preview)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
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
        if kind == "moved":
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
    window.setWindowTitle("Maple inventory")
    window.resize(1180, 740)
    central = QWidget()
    central.setObjectName("page")
    layout = QVBoxLayout(central)
    layout.setContentsMargins(16, 12, 16, 12)
    layout.setSpacing(10)
    w = state["widgets"]

    top = QHBoxLayout()
    title = QLabel(f"<span style='font-size:16pt; font-weight:700'>Maple inventory</span>")
    top.addWidget(title)
    top.addSpacing(16)
    w["chips"] = {}
    for key in ("owned", "value", "untradeable", "unlisted", "paid"):
        chip = QLabel()
        chip.setObjectName("chip")
        w["chips"][key] = chip
        top.addWidget(chip)
    top.addStretch(1)
    layout.addLayout(top)
    w["status"] = QLabel("Ready. In the game: open the inventory tab and press F8 to scan.")
    w["status"].setObjectName("status")
    layout.addWidget(w["status"])
    tabs = QTabWidget()
    layout.addWidget(tabs)

    inventory = QWidget()
    inv_layout = QVBoxLayout(inventory)
    bar = QHBoxLayout()
    w["search"] = QLineEdit()
    w["search"].setPlaceholderText("Search names, notes and tags")
    w["tab_filter"] = QComboBox()
    w["tab_filter"].addItems(["All tabs", "Deco", "Cash", "Equip", "Use", "Set Up", "Etc"])
    w["category_filter"] = QComboBox()
    w["category_filter"].addItems(CATEGORY_FILTERS)
    w["risk_only"] = QCheckBox("Value at risk only")
    w["risk_only"].setToolTip("Owned items that may be losing value: extra copies, falling "
                              "prices, no market price, no category, price paid missing, held "
                              "a long time. The Flags column says why.")
    w["grouped"] = QCheckBox("Group by name")
    w["show_removed"] = QCheckBox("Show removed / sold / untradeable")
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
    prices_button = QPushButton("Update prices")
    prices_button.setToolTip("Look up owned items: mesos.watch (live, at most every "
                             f"{market.MESOS_CACHE_MINUTES} min) and MesoWatch (each item at most "
                             f"every {market.CACHE_HOURS} h)")
    sold = QPushButton("Mark sold")
    stamped = QPushButton("Mark stamped")
    delete = QPushButton("Delete selected")
    delete.setToolTip("Delete the selected items for good (mistaken hovers, test data). Key: Delete")
    clear = QPushButton("Clear all items...")
    delete.setObjectName("danger")
    clear.setObjectName("danger")
    w["search"].setMinimumWidth(240)
    for widget in (w["search"], w["tab_filter"], w["category_filter"], w["risk_only"],
                   w["grouped"], w["show_removed"]):
        bar.addWidget(widget)
    bar.addStretch(1)
    actions = QHBoxLayout()
    w["totals"] = QLabel()
    w["totals"].setObjectName("muted")
    w["totals"].setTextFormat(Qt.RichText)
    actions.addWidget(w["totals"], 1)
    for widget in (category, listings_button, prices_button, sold, stamped, delete, clear):
        actions.addWidget(widget)
    inv_layout.addLayout(bar)
    inv_layout.addLayout(actions)
    w["items"] = QTableWidget()
    w["items"].setSelectionBehavior(QAbstractItemView.SelectRows)
    w["items"].verticalHeader().setVisible(False)
    w["items"].verticalHeader().setDefaultSectionSize(42)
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
    footer = QHBoxLayout()
    footer.addWidget(w["counts"], 1)
    footer.addWidget(credit)
    inv_layout.addLayout(footer)
    tabs.addTab(inventory, "Inventory")

    w["history"] = QTableWidget(0, 5)
    w["history"].setHorizontalHeaderLabels(["When", "Event", "Item", "Tab", "Detail"])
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
        "A dot stays on each read slot (grey ring: same picture as a read one, no hover "
        "needed).</li>"
        "<li>If you sort or move items during a scan, the app notices, keeps the names read so "
        "far and restarts the layout: scroll through the tab again. Nothing is marked removed "
        "after such a scan.</li>"
        "<li>After scrolling or switching tabs, move the cursor off the slots once (e.g. onto the "
        "scrollbar) so the app sees the new rows.</li>"
        "<li>Items with the exact same picture as a hovered one need no hover of their own.</li>"
        "<li>Press <b>F8</b> again, then approve the summary here. Tick 'whole tab' only if you "
        "went through every row; only then are missing items marked removed.</li></ol>"
        "<p>Screen pixels only: the app never touches the game or sends it input, and it only "
        "captures between your two F8 presses while the game is in front.</p>"
        f"<p><b>Item list</b>: names are checked against a list of Classic World items. "
        f"{LISTED_MARK} = listed, {UNLISTED_MARK} = not listed (a new item the list doesn't "
        "have yet, or a misread). Unlisted names are still saved and are re-checked whenever "
        "the list updates (at start-up, or with 'Update item list').</p>"
        "<p><b>Categories and value</b>: each item can be <b>Flip</b> (bought with mesos to "
        "resell: profit = sale - price paid), <b>Held: pure</b> (drops, opened NX boxes: no "
        "mesos paid, so the whole sale is profit), <b>Investment</b> (held for a later peak) or "
        "<b>Keep</b> (not for sale). Select items and use <b>Category</b>; 'Use suggestions' "
        "fills them in from Source and Price paid. Prices accept 2.5m / 95k.</p>"
        "<p><b>Market prices</b>: with a mesos.watch token (below), live prices for all owned "
        "items in one call (30-day typical, sales, listings, cheapest ask), at most every 15 "
        "min. MesoWatch's free API adds the 7-day trend and item links (each item at most every "
        "4 h). Only items you own; one snapshot a day is kept on this PC as your own price log "
        "(never shared). <b>Action</b>: <i>Sell now</i> (asking well above usual, or its season "
        "is ending, and it sells easily), <i>Sell spare</i> (extra copies), <i>Watch</i> "
        "(falling), <i>Hold</i>; after 7 logged days, <i>Sell / Buy zone</i>. Hover a cell for "
        "the reasons. <b>Listings</b> shows the current Free Market listings for one item. "
        "<b>Season</b> is guessed from the name (italic); type a season or 'no season' in Tags "
        "to set it.</p>"
        f"<p><small>{item_names.CREDIT}. Prices from mesos.watch (your plan) and MesoWatch "
        "(<a href='https://meso.watch'>meso.watch</a>), used under their terms. Item names are "
        "&copy; Nexon. This app is unofficial "
        "and not affiliated with Nexon or OSMS.</small></p>")
    help_text.setWordWrap(True)
    help_text.setOpenExternalLinks(True)
    help_text.setAlignment(Qt.AlignTop)
    help_page = QWidget()
    help_layout = QVBoxLayout(help_page)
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
    help_layout.addWidget(options)
    help_layout.addStretch(1)
    help_page.setObjectName("page")
    tabs.addTab(help_page, "Scan && settings")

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
    w["show_removed"].toggled.connect(lambda _: refresh_items(state))
    w["items"].itemChanged.connect(lambda item: on_item_edited(state, item))
    sold.clicked.connect(lambda: mark_selected(state, "sold"))
    stamped.clicked.connect(lambda: mark_selected(state, "stamped"))
    update_names.clicked.connect(lambda: start_names_refresh(state))
    delete.clicked.connect(lambda: delete_selected(state))
    clear.clicked.connect(lambda: clear_all_items(state))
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
             "prices_report": None, "token": secret_store.load_token()}
    state["live"]["beeps"] = settings.get("beeps", True)
    state["live"]["volume"] = settings.get("volume", 70)
    state["overlay"] = overlay.build(settings)
    state["marker"] = marker.build(settings)
    state["prices"] = market.latest(state["con"])
    state["window"] = build_window(state)
    if "--smoke-test" not in sys.argv:
        start_names_refresh(state)
        start_prices_refresh(state)
        prices_timer = QTimer()
        prices_timer.timeout.connect(lambda: start_prices_refresh(state))
        prices_timer.start(PRICE_REFRESH_MS)
        state["prices_timer"] = prices_timer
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
