"""
MapleStory inventory manager (v1): scan by hover, view and manage items.

  py app.py            (asks for admin: the game hides F8 from normal programs)
  py app.py --no-admin (UI only; F8 won't work while the game is in front)

Scan: in the game, open the inventory tab, press F8, rest the cursor on items
(soft pop = read, low double tap = needs typing; a ring flashes on the slot),
press F8 again, then approve the summary here. Nothing is saved before you approve.

Screen pixels only; captures only during a scan and only while the game is in
front. Functions only (Qt widgets are used as-is, no subclasses).
"""

import ctypes
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QListWidget, QMainWindow, QMessageBox, QPushButton, QScrollArea, QSlider, QTableWidget,
    QTableWidgetItem, QTabWidget, QTextEdit, QVBoxLayout, QWidget)

import hover_recorder as hr
import inventory_db as db
import item_names
import marker
import overlay
import scanner
import sounds
import theme
import tooltip_reader as tr

HERE = Path(__file__).resolve().parent
LOG_FILE = HERE / "app.log"
ITEM_COLUMNS = ["", "Name", "Tab", "Status", "Date acquired", "Price paid", "Source", "Notes",
                "First seen", "Last seen", "In list"]
EDIT_FIELDS = {4: "acquired", 5: "price_paid", 6: "source", 7: "notes"}
GROUP_COLUMNS = ["", "Name", "Tab", "Count", "Total paid", "In list"]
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
    chips = state["widgets"]["chips"]
    chips["owned"].setText(f"<b>{len(owned)}</b> owned")
    chips["untradeable"].setText(f"<b style='color:{theme.UNTRADABLE}'>{untradeable}</b> untradeable")
    chips["unlisted"].setText(f"<b style='color:{theme.WARN}'>{unlisted}</b> not in list")
    chips["paid"].setText(f"<b>{money(paid) or 0}</b> paid")


# ---------- Inventory and history views ----------
def item_row_mark(state, item):
    if item.get("game_id") is not None:
        return LISTED_MARK
    return list_mark(state.get("names"), item["name"], item["tab"])


def refresh_items(state):
    widgets, con = state["widgets"], state["con"]
    items = db.list_items(con, widgets["show_removed"].isChecked())
    search = widgets["search"].text().strip().lower()
    tab = widgets["tab_filter"].currentText()
    items = [i for i in items if (not search or search in i["name"].lower()
                                  or search in (i["notes"] or "").lower())
             and (tab == "All tabs" or i["tab"] == tab)]
    table = widgets["items"]
    state["loading"] = True
    table.setSortingEnabled(False)
    table.clearContents()
    if widgets["grouped"].isChecked():
        groups = {}
        for i in items:
            g = groups.setdefault((i["name"], i["icon"], i["tab"]),
                                  {"count": 0, "paid": 0.0, "picture": i["picture"],
                                   "mark": item_row_mark(state, i)})
            g["count"] += 1
            g["paid"] += i["price_paid"] or 0
        table.setColumnCount(len(GROUP_COLUMNS))
        table.setHorizontalHeaderLabels(GROUP_COLUMNS)
        table.setRowCount(len(groups))
        for r, ((name, _, tab_name), g) in enumerate(sorted(groups.items())):
            icon = text_item("")
            icon.setData(Qt.DecorationRole, pixmap_from_png(g["picture"]))
            table.setItem(r, 0, icon)
            table.setItem(r, 1, text_item(name))
            table.setItem(r, 2, text_item(tab_name))
            count = QTableWidgetItem()
            count.setData(Qt.DisplayRole, g["count"])
            count.setFlags(count.flags() & ~Qt.ItemIsEditable)
            table.setItem(r, 3, count)
            table.setItem(r, 4, text_item(money(g["paid"]) if g["paid"] else ""))
            table.setItem(r, 5, mark_item(g["mark"]))
    else:
        table.setColumnCount(len(ITEM_COLUMNS))
        table.setHorizontalHeaderLabels(ITEM_COLUMNS)
        table.setRowCount(len(items))
        for r, i in enumerate(items):
            icon = text_item("")
            icon.setData(Qt.DecorationRole, pixmap_from_png(i["picture"]))
            icon.setData(Qt.UserRole, i["id"])
            table.setItem(r, 0, icon)
            values = [i["name"], i["tab"], i["status"], i["acquired"], money(i["price_paid"]),
                      i["source"], i["notes"], i["first_seen"], i["last_seen"]]
            for c, value in enumerate(values, start=1):
                table.setItem(r, c, text_item(value, editable=c in EDIT_FIELDS))
            table.setItem(r, len(values) + 1, mark_item(item_row_mark(state, i)))
            colour = STATUS_COLOURS.get(i["status"])
            if colour:
                table.item(r, 3).setForeground(QBrush(QColor(colour)))
    table.setSortingEnabled(True)
    table.resizeColumnsToContents()
    state["loading"] = False
    names = len({i["name"] for i in items})
    widgets["counts"].setText(f"{len(items)} items, {names} different names. "
                              f"Saved automatically in {db.DB_FILE.name}; kept between runs.")
    update_chips(state)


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
        QMessageBox.warning(state["window"], "Not saved", "Price paid must be a number.")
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
    reason, ok = QInputDialog.getText(state["window"], f"Mark {status}",
                                      f"Mark {len(ids)} item(s) as {status}. Note (optional):")
    if not ok:
        return
    for item_id in ids:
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
    for key in ("owned", "untradeable", "unlisted", "paid"):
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
    w["search"].setPlaceholderText("Search names and notes")
    w["tab_filter"] = QComboBox()
    w["tab_filter"].addItems(["All tabs", "Deco", "Cash", "Equip", "Use", "Set Up", "Etc"])
    w["grouped"] = QCheckBox("Group by name")
    w["show_removed"] = QCheckBox("Show removed / sold / untradeable")
    sold = QPushButton("Mark sold")
    stamped = QPushButton("Mark stamped")
    delete = QPushButton("Delete selected")
    delete.setToolTip("Delete the selected items for good (mistaken hovers, test data). Key: Delete")
    clear = QPushButton("Clear all items...")
    delete.setObjectName("danger")
    clear.setObjectName("danger")
    w["search"].setMinimumWidth(240)
    for widget in (w["search"], w["tab_filter"], w["grouped"], w["show_removed"]):
        bar.addWidget(widget)
    bar.addStretch(1)
    for widget in (sold, stamped, delete, clear):
        bar.addWidget(widget)
    inv_layout.addLayout(bar)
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
    inv_layout.addWidget(w["counts"])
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
        f"<p><small>{item_names.CREDIT}. Item names are &copy; Nexon. This app is unofficial "
        "and not affiliated with Nexon or OSMS.</small></p>")
    help_text.setWordWrap(True)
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
    help_layout.addWidget(options)
    help_layout.addStretch(1)
    help_page.setObjectName("page")
    tabs.addTab(help_page, "Scan && settings")

    window.setCentralWidget(central)
    w["search"].textChanged.connect(lambda _: refresh_items(state))
    w["tab_filter"].currentTextChanged.connect(lambda _: refresh_items(state))
    w["grouped"].toggled.connect(lambda _: refresh_items(state))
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
             "names": item_names.load_names(), "names_report": None, "settings": settings}
    state["live"]["beeps"] = settings.get("beeps", True)
    state["live"]["volume"] = settings.get("volume", 70)
    state["overlay"] = overlay.build(settings)
    state["marker"] = marker.build(settings)
    state["window"] = build_window(state)
    if "--smoke-test" not in sys.argv:
        start_names_refresh(state)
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
    overlay.remember_position(state["overlay"])
    state["screen"].close()
    state["con"].close()


if __name__ == "__main__":
    main()
