"""Natywne wykresy Qt dla porównań tempa i kontroli źródłowych okrążeń."""
from __future__ import annotations

import math
from html import escape

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QToolTip, QWidget

from analysis_core.selection import KIND_LABELS


PANEL, GRID, INK, MUTED = "#1c212a", "#323b48", "#eef2f8", "#a9b5c5"
TEAL, BLUE, AMBER = "#61d9c0", "#6dbafa", "#ffba62"
ALIGN = Qt.AlignmentFlag


def draw_text(p, rect, text, color=INK, size=12, bold=False, align=ALIGN.AlignLeft):
    font = QFont(p.font())
    font.setPixelSize(size)
    font.setBold(bold)
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(rect, align | ALIGN.AlignVCenter, text)


def signed(value):
    return "—" if value is None else f"{value:+.3f} s"


class EffectPlot(QWidget):
    row_height = 30

    def __init__(self):
        super().__init__()
        self.rows = []
        self.category = "kart"
        self.empty_text = "Oczekiwanie na obliczenia…"
        self.setMouseTracking(True)
        self.setAccessibleName("Skorygowane różnice tempa z orientacyjnymi przedziałami")

    def set_rows(self, rows, category, empty_text):
        self.rows, self.category, self.empty_text = rows, category, empty_text
        self.setMinimumHeight(44 + self.row_height * len(rows) if rows else 88)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(PANEL))
        if not self.rows:
            draw_text(p, QRectF(self.rect()).adjusted(9, 0, -9, 0), self.empty_text,
                      MUTED, align=ALIGN.AlignCenter | Qt.TextFlag.TextWordWrap)
            return
        w = self.width()
        left = min(w * .31, 170) if self.category == "driver" else min(w * .14, 54)
        right = w - (112 if w >= 390 else 76)
        bounds = [abs(r[k]) for r in self.rows for k in ("low", "high", "effect") if r[k] is not None]
        peak = max(bounds + [.05])
        step = 10 ** math.floor(math.log10(peak))
        limit = math.ceil(peak / step * 2) * step / 2
        scale = lambda v: left + (v + limit) * (right - left) / (2 * limit)
        for value in (-limit, 0, limit):
            x = scale(value)
            pen = QPen(QColor("#748091" if value == 0 else GRID))
            if value == 0:
                pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(x, 28), QPointF(x, 35 + len(self.rows)*self.row_height))
            draw_text(p, QRectF(x-24, 1, 48, 23), f"{value:+.2f}", MUTED, 10, align=ALIGN.AlignCenter)
        for i, row in enumerate(self.rows):
            y = 38 + i*self.row_height
            name = str(row["name"])
            if self.category == "kart":
                name = f"#{name}"
            label = p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, max(10, int(left)-7))
            draw_text(p, QRectF(2, y-11, left-4, 22), label, size=12, bold=True)
            text = signed(row["effect"])
            if row["effect"] is not None:
                if row["low"] is not None:
                    a, b = scale(row["low"]), scale(row["high"])
                    p.setPen(QPen(QColor(TEAL), 2.4))
                    p.drawLine(QPointF(a, y), QPointF(b, y))
                    for x in (a, b):
                        p.drawLine(QPointF(x, y-4), QPointF(x, y+4))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(TEAL))
                p.drawEllipse(QPointF(scale(row["effect"]), y), 4.3, 4.3)
            else:
                draw_text(p, QRectF(left+4, y-10, right-left-8, 20), "Za mało porównań", MUTED, 10)
            draw_text(p, QRectF(right+5, y-10, 68, 20), text, size=11, bold=True, align=ALIGN.AlignRight)
            if w >= 390:
                draw_text(p, QRectF(w-33, y-10, 31, 20), f"×{row['stints']}", MUTED, 10, align=ALIGN.AlignRight)

    def mouseMoveEvent(self, event):
        i = int((event.position().y()-23)//self.row_height)
        if 0 <= i < len(self.rows):
            r = self.rows[i]
            label = "Punkt odniesienia" if r["is_reference"] else "Przedział niedostępny"
            if r["low"] is not None:
                label = f"Przedział: {signed(r['low'])} do {signed(r['high'])}"
            tip = (f"{r['name']} · {signed(r['effect'])}\n{label}\nStinty: {r['stints']} · "
                   f"Różni partnerzy: {r['counterparts']} · Okrążenia: {r['laps']}")
            QToolTip.showText(event.globalPosition().toPoint(), escape(tip).replace("\n", "<br>"), self)
        else:
            QToolTip.hideText()


MARKS = {"model": ("W modelu", BLUE, "circle"), "eligible": ("Do statystyk", TEAL, "circle"),
         "alert": ("Sygnał", AMBER, "diamond"), "pit": ("Pit", "#db98ed", "square"),
         "change": ("Zmiana", "#c5a6ff", "triangle"), "start": ("Start", "#bdccd9", "triangle"),
         "out": ("Poza analizą", "#96a0ae", "cross")}


def marker(d):
    if d.review.get("status") == "excluded":
        return "out"
    if d.lap.kind in {"pit", "change", "start"}:
        return d.lap.kind
    if d.pending or d.review.get("status") == "confirmed":
        return "alert"
    if d.in_model:
        return "model"
    return "eligible" if d.eligible else "out"


def lap_tip(d):
    lap = d.lap
    def sec(t):
        return "—" if t is None else f"{t/1000:.3f} s"
    parts = [f"{d.team} · okr. {lap.number} · {sec(lap.time_ms)}",
             f"{lap.driver} · gokart {lap.kart or '—'} · stint {lap.stint or '—'}",
             f"S1 {sec(lap.sector1_ms)}   /   S2 {sec(lap.sector2_ms)}",
             f"{KIND_LABELS.get(lap.kind, lap.kind)} · {d.model_status}"]
    parts.extend(d.signals)
    if d.source:
        parts.append(d.source)
    return "\n".join(parts)


class LapPlot(QWidget):
    activated = Signal(str, int)

    def __init__(self):
        super().__init__()
        self.rows, self.points, self.runs = [], [], []
        self.cursor_index = -1
        self.setMinimumHeight(140)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Czasy okrążeń. Strzałki wybierają pomiar, Enter otwiera szczegóły.")

    def set_rows(self, rows):
        self.rows, self.points, self.runs = rows, [], []
        self.cursor_index = -1
        for i, d in enumerate(rows):
            if i == 0 or d.lap.number != rows[i-1].lap.number + 1 or d.lap.stint != rows[i-1].lap.stint:
                self.runs.append([])
            self.runs[-1].append(i)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(PANEL))
        if not self.rows:
            draw_text(p, QRectF(self.rect()), "Brak okrążeń w tym wyborze", MUTED, align=ALIGN.AlignCenter)
            return
        left, right, top, bottom = 41, self.width()-18, 12, self.height()-31
        times = [d.lap.time_ms/1000 for d in self.rows]
        first, last = self.rows[0].lap.number, self.rows[-1].lap.number
        pad = max(.08, (max(times)-min(times))*.12)
        lo, hi = max(0, min(times)-pad), max(times)+pad
        for i in range(4):
            y = bottom-(bottom-top)*i/3
            p.setPen(QPen(QColor(GRID)))
            p.drawLine(QPointF(left, y), QPointF(right, y))
            draw_text(p, QRectF(0, y-10, left-5, 20), f"{lo+(hi-lo)*i/3:.1f}", MUTED, 10, align=ALIGN.AlignRight)
        def x(number):
            return (right+left)/2 if first == last else left+(number-first)*(right-left)/(last-first)
        for number in sorted({round(first+(last-first)*i/4) for i in range(5)}):
            draw_text(p, QRectF(x(number)-21, bottom+4, 42, 19), str(number), MUTED, 10, align=ALIGN.AlignCenter)
        self.points = [QPointF(x(d.lap.number), bottom-(v-lo)/(hi-lo)*(bottom-top)) for d, v in zip(self.rows, times)]
        p.setPen(QPen(QColor("#508cb7"), 1.45))
        for run in self.runs:
            if len(run) > 1:
                p.drawPolyline(QPolygonF([self.points[i] for i in run]))
        for i, (d, point) in enumerate(zip(self.rows, self.points)):
            _, color, shape = MARKS[marker(d)]
            r = 2 if len(self.rows) > 100 and shape == "circle" else 3.5
            a, b = point.x(), point.y()
            p.setPen(QPen(QColor(color), 1.5))
            p.setBrush(QColor(color))
            if shape == "circle":
                p.drawEllipse(point, r, r)
            elif shape == "diamond":
                p.drawPolygon(QPolygonF([QPointF(a, b-4.5), QPointF(a+4.5, b), QPointF(a, b+4.5), QPointF(a-4.5, b)]))
            elif shape == "triangle":
                p.drawPolygon(QPolygonF([QPointF(a, b-4), QPointF(a+4, b+3), QPointF(a-4, b+3)]))
            elif shape == "square":
                p.drawRect(QRectF(a-3, b-3, 6, 6))
            else:
                p.drawLine(QPointF(a-3, b-3), QPointF(a+3, b+3))
                p.drawLine(QPointF(a-3, b+3), QPointF(a+3, b-3))
            if i == self.cursor_index:
                p.setPen(QPen(QColor(INK), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(point, 6.5, 6.5)

    def _nearest(self, pos):
        if self.points:
            i = min(range(len(self.points)), key=lambda k: (self.points[k]-pos).manhattanLength())
            if (self.points[i]-pos).manhattanLength() <= 14:
                return i
        return -1

    def mouseMoveEvent(self, event):
        self.cursor_index = self._nearest(event.position())
        if self.cursor_index >= 0:
            tip = escape(lap_tip(self.rows[self.cursor_index])).replace("\n", "<br>")
            QToolTip.showText(event.globalPosition().toPoint(), tip, self)
        else:
            QToolTip.hideText()
        self.update()

    def mousePressEvent(self, event):
        i = self._nearest(event.position())
        if event.button() == Qt.MouseButton.LeftButton and i >= 0:
            self.activated.emit(*self.rows[i].key)
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if self.rows and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = 1 if event.key() == Qt.Key.Key_Right else -1
            self.cursor_index = max(0, min(len(self.rows)-1, self.cursor_index+step))
            self.setAccessibleDescription(lap_tip(self.rows[self.cursor_index]))
            if self.points:
                QToolTip.showText(self.mapToGlobal(self.points[self.cursor_index].toPoint()),
                                  escape(lap_tip(self.rows[self.cursor_index])).replace("\n", "<br>"), self)
            self.update()
        elif self.cursor_index >= 0 and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.activated.emit(*self.rows[self.cursor_index].key)
        else:
            super().keyPressEvent(event)
