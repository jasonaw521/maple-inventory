"""
Line charts for the Value tab (QtCharts), styled for the dark theme:
one y-axis, 2px lines, 8px markers, hairline grid, secondary-ink axes, a legend
plus an end label per line when there are 2+ lines (none for one), and a hover
tooltip on every point. The tables next to the charts are the table view.

Series colours (validated with the dataviz palette checker against the panel
#1c1f27, Dec 30, and again on the MIMS wood panel #261a11, Dec 31: all checks
pass): blue #338ced, orange #e76624. Functions only.
"""

from datetime import datetime

from PySide6.QtCharts import (QChart, QChartView, QDateTimeAxis, QLineSeries, QScatterSeries,
                              QValueAxis)
from PySide6.QtCore import QDateTime, QMargins, QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QGraphicsSimpleTextItem, QToolTip

import portfolio
import theme

SERIES = ("#338ced", "#e76624")          # fixed order: slot 1, slot 2
GRID = "#3a2a1c"                         # wood hairline (theme)
AXIS = "#5c4128"                         # theme.BORDER


def build():
    """An empty chart view. Returns its state dict."""
    chart = QChart()
    chart.setBackgroundBrush(QBrush(QColor(theme.PANEL)))
    chart.setPlotAreaBackgroundVisible(False)
    chart.setMargins(QMargins(6, 6, 6, 6))
    chart.legend().setLabelColor(QColor(theme.MUTED))
    chart.legend().setAlignment(Qt.AlignTop)
    chart.setBackgroundRoundness(0)
    view = QChartView(chart)
    view.setRenderHint(QPainter.Antialiasing)
    view.setBackgroundBrush(QBrush(QColor(theme.PANEL)))
    view.setStyleSheet(f"background: {theme.PANEL}; border: none;")
    view.setMinimumHeight(220)
    c = {"view": view, "chart": chart, "labels": []}
    chart.plotAreaChanged.connect(lambda _: place_end_labels(c))
    return c


def axis_style(axis, title):
    axis.setLabelsColor(QColor(theme.MUTED))
    axis.setTitleText(title)
    axis.setTitleBrush(QBrush(QColor(theme.MUTED)))
    axis.setGridLineColor(QColor(GRID))
    axis.setLinePen(QPen(QColor(AXIS), 1))
    font = QFont(theme.FONT, 8)
    axis.setLabelsFont(font)


def show(c, lines, y_title, empty_text="No data yet."):
    """lines: [(label, [(datetime, value)])] in fixed order (max 2)."""
    chart = c["chart"]
    chart.removeAllSeries()
    for axis in chart.axes():
        chart.removeAxis(axis)
    for label in c["labels"]:
        chart.scene().removeItem(label["item"])
    c["labels"] = []
    points = [p for _, pts in lines for p in pts if p[1] is not None]
    chart.setTitle("" if points else empty_text)
    chart.setTitleBrush(QBrush(QColor(theme.MUTED)))
    if not points:
        return
    x_axis, y_axis = QDateTimeAxis(), QValueAxis()
    x_axis.setFormat("MMM d")
    axis_style(x_axis, "")
    axis_style(y_axis, y_title)
    y_axis.setLabelFormat("%.0f")
    chart.addAxis(x_axis, Qt.AlignBottom)
    chart.addAxis(y_axis, Qt.AlignLeft)
    days = sorted({p[0] for p in points})
    first, last = days[0], days[-1]
    if first == last:                                # one day: give the axis some width
        first = datetime.fromtimestamp(first.timestamp() - 86400)
        last = datetime.fromtimestamp(last.timestamp() + 86400)
    x_axis.setRange(QDateTime(first), QDateTime(last))
    x_axis.setTickCount(len(days) if 1 < len(days) <= 8 else 6 if len(days) > 8 else 3)
    low, high = min(p[1] for p in points), max(p[1] for p in points)
    unit, fmt = (1e6, "%.2fm") if high >= 1e6 else (1e3, "%.0fk") if high >= 1e4 else (1, "%.0f")
    if unit == 1e6 and high - low >= 2e6:
        fmt = "%.1fm"
    pad = (high - low) * 0.12 or high * 0.1 or 1
    y_axis.setRange(max(low - pad, 0) / unit, (high + pad) / unit)
    y_axis.applyNiceNumbers()
    y_axis.setLabelFormat(fmt)
    c["unit"] = unit
    many = len(lines) > 1
    chart.legend().setVisible(many)
    for index, (label, pts) in enumerate(lines[:len(SERIES)]):
        colour = QColor(SERIES[index])
        line, dots = QLineSeries(), QScatterSeries()
        line.setName(label)
        line.setPen(QPen(colour, 2))
        dots.setMarkerSize(8)
        dots.setColor(colour)
        dots.setBorderColor(QColor(theme.PANEL))            # 2px surface ring
        dots.setPen(QPen(QColor(theme.PANEL), 2))
        kept = [(d, v) for d, v in pts if v is not None]
        for day, value in kept:
            point = QPointF(QDateTime(day).toMSecsSinceEpoch(), value / unit)
            line.append(point)
            dots.append(point)
        for series in (line, dots):
            chart.addSeries(series)
            series.attachAxis(x_axis)
            series.attachAxis(y_axis)
        dots.hovered.connect(lambda point, state, label=label: hover(point, state, label, unit))
        line.hovered.connect(lambda point, state, label=label: hover(point, state, label, unit))
        for marker in chart.legend().markers(dots):
            marker.setVisible(False)                         # one legend entry per line
        if many and kept:
            text = QGraphicsSimpleTextItem(label, chart)
            text.setBrush(QBrush(QColor(theme.TEXT)))        # text ink, not series colour
            text.setFont(QFont(theme.FONT, 8))
            c["labels"].append({"item": text, "series": line, "point": line.points()[-1]})
    place_end_labels(c)


def place_end_labels(c):
    """Direct labels just right of each line's last point; nudged apart if close."""
    placed = []
    for label in c["labels"]:
        pos = c["chart"].mapToPosition(label["point"], label["series"])
        x, y = pos.x() + 6, pos.y() - 8
        for other in placed:
            if abs(other - y) < 14:
                y = other + 14
        placed.append(y)
        width = label["item"].boundingRect().width()
        area = c["chart"].plotArea()
        if x + width > area.right() + c["chart"].margins().right():
            x = pos.x() - width - 6
        label["item"].setPos(x, y)


def hover(point, state, label, unit=1):
    if not state:
        QToolTip.hideText()
        return
    day = QDateTime.fromMSecsSinceEpoch(int(point.x())).toString("ddd MMM d")
    value = point.y() * unit
    from PySide6.QtGui import QCursor
    QToolTip.showText(QCursor.pos(), f"{label}\n{day}: {value:,.0f} mesos "
                                     f"({portfolio.short_mesos(value)})")
