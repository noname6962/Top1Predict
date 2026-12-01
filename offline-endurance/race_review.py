"""Kolejka z dostępem do wszystkich pomiarów, także do próby bez alertu."""
from __future__ import annotations

from random import Random

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout,
                               QLineEdit, QPushButton, QSplitter, QTableView, QTextEdit, QVBoxLayout, QWidget)

from analysis_core.selection import KIND_LABELS, REVIEW_LABELS, sector_quality
from race_dashboard import label


def seconds(ms):
    return "—" if ms is None else f"{ms/1000:.3f} s"


class LapTableModel(QAbstractTableModel):
    columns = ("Zespół", "Okr.", "Kierowca", "Gokart", "Czas", "Sygnał / typ", "Ocena")

    def __init__(self):
        super().__init__()
        self.rows = []

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section]

    def data(self, index, role):
        if not index.isValid():
            return None
        d = self.rows[index.row()]
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 6 and d.pending:
            return QColor("#ffba62")
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            signals = d.signals
            status = REVIEW_LABELS.get(d.review.get("status"), "Do sprawdzenia" if signals else "Bez sygnału")
            return (d.team, str(d.lap.number), d.lap.driver, str(d.lap.kart or "—"), seconds(d.lap.time_ms),
                    " · ".join(signals) or KIND_LABELS.get(d.lap.kind, d.lap.kind), status)[index.column()]


class QualityPage(QWidget):
    reviewRequested = Signal(str, int, str, str)
    correctionRequested = Signal(str, int)

    def __init__(self):
        super().__init__()
        self.decisions, self.index, self.sample, self.audit = [], {}, set(), []
        self.source_ids = {}
        self.anchor = None
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        controls = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.setAccessibleName("Zakres kolejki")
        for title, key in (("Do sprawdzenia", "pending"), ("Wszystkie okrążenia", "all"),
                           ("Poza modelem", "out"), ("Sprawdzone", "reviewed"), ("Próba bez sygnału", "sample")):
            self.mode.addItem(title, key)
        controls.addWidget(self.mode)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Szukaj zespołu, kierowcy lub sygnału…")
        controls.addWidget(self.search, 1)
        self.count = label("", "smallNote")
        controls.addWidget(self.count)
        box.addLayout(controls)
        split = QSplitter(Qt.Orientation.Vertical)
        box.addWidget(split, 1)
        self.table = QTableView()
        self.table.setAccessibleName("Okrążenia do przeglądu")
        self.model = LapTableModel()
        self.table.setModel(self.model)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(27)
        for i, width in enumerate((154, 48, 150, 65, 77, 215, 120)):
            self.table.setColumnWidth(i, width)
        self.table.horizontalHeader().setStretchLastSection(True)
        split.addWidget(self.table)
        bottom = QWidget()
        details = QVBoxLayout(bottom)
        details.setContentsMargins(0, 4, 0, 0)
        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName("Pomiar, sąsiednie okrążenia i pochodzenie")
        self.detail.setMinimumHeight(94)
        details.addWidget(self.detail, 1)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Uzasadnienie decyzji (opcjonalne)")
        details.addWidget(self.note)
        actions = QHBoxLayout()
        self.action_buttons = []
        for text, action in (("Typowe", "typical"), ("Potwierdź sygnał", "confirmed"),
                             ("Wyłącz z porównań", "excluded"), ("Cofnij ocenę", "")):
            btn = QPushButton(text)
            btn.setToolTip({"typical": "Odrzuć sygnał i zachowaj bieżącą klasyfikację.",
                            "confirmed": "Zapisz potwierdzenie. Zasady włączenia do modelu działają osobno.",
                            "excluded": "Pomiń pomiar w porównaniach stintów i modelu. Pełny czas pozostaje w zegarze.",
                            "": "Przywróć automatyczną ocenę i usuń ręczne wyłączenie tego pomiaru."}[action])
            btn.clicked.connect(lambda checked=False, a=action: self._review(a))
            actions.addWidget(btn)
            self.action_buttons.append(btn)
        correct = QPushButton("Popraw dane →")
        correct.clicked.connect(self._correct)
        actions.addWidget(correct)
        self.action_buttons.append(correct)
        actions.addStretch()
        details.addLayout(actions)
        split.addWidget(bottom)
        split.setSizes([280, 220])
        self.table.selectionModel().currentRowChanged.connect(self._show_detail)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.refresh()

    def set_result(self, decisions, audit, source_ids):
        self.decisions = sorted(decisions, key=lambda d: (d.priority, d.team, d.lap.number))
        self.index = {d.key: d for d in self.decisions}
        self.audit, self.source_ids = audit, source_ids
        pool = sorted(d.key for d in decisions if not d.signals and d.lap.kind == "normal")
        self.sample = set(Random(7401).sample(pool, min(30, len(pool))))
        self.refresh()

    def refresh(self):
        mode = self.mode.currentData()
        query = self.search.text().casefold().strip()
        shown = []
        for d in self.decisions:
            if mode == "pending" and not d.pending or mode == "out" and d.in_model:
                continue
            if mode == "reviewed" and not d.review or mode == "sample" and d.key not in self.sample:
                continue
            if query and query not in " ".join((d.team, d.lap.driver, str(d.lap.number), str(d.lap.kart),
                                               *d.signals, d.model_status)).casefold():
                continue
            shown.append(d)
        self.count.setText(f"{len(shown)} / {len(self.decisions)} okr.")
        anchor = self.anchor
        self.model.replace(shown)
        row = next((i for i, d in enumerate(shown) if d.key == anchor), 0)
        if shown:
            self.table.selectRow(row)
        else:
            self._show_detail()

    def focus_lap(self, team, number):
        self.anchor = team, number
        self.mode.blockSignals(True)
        self.search.blockSignals(True)
        self.mode.setCurrentIndex(self.mode.findData("all"))
        self.search.clear()
        self.mode.blockSignals(False)
        self.search.blockSignals(False)
        self.refresh()
        self.table.scrollTo(self.table.currentIndex(), QAbstractItemView.ScrollHint.PositionAtCenter)
        self.table.setFocus()

    def selected(self):
        current = self.table.currentIndex()
        if current.isValid() and current.row() < len(self.model.rows):
            return self.model.rows[current.row()]
        return None

    def _show_detail(self, *_):
        d = self.selected()
        for b in self.action_buttons:
            b.setEnabled(d is not None)
        self.note.setEnabled(d is not None)
        if d is None:
            self.detail.setPlainText("Brak pomiarów w tym wyborze.")
            self.note.clear()
            return
        self.anchor = d.key
        self.action_buttons[3].setEnabled(bool(d.review))
        lap = d.lap
        times = []
        for n in range(lap.number-1, lap.number+2):
            neighbour = self.index.get((d.team, n))
            if neighbour:
                times.append(f"#{n}  {seconds(neighbour.lap.time_ms)}")
        details = [
            f"{d.team}  /  okr. {lap.number}  ·  {lap.driver}  ·  gokart {lap.kart or '—'}  ·  stint {lap.stint or '—'}",
            "    |    ".join(times),
            f"S1 {seconds(lap.sector1_ms)}   /   S2 {seconds(lap.sector2_ms)}   ·   sektory {sector_quality(lap)}",
            f"Typ: {KIND_LABELS.get(lap.kind, lap.kind)}   ·   Statystyki stintu: {'tak' if d.eligible else 'pominięte'}   ·   Model: {d.model_status}"]
        if d.local_median_ms is not None:
            delta = (lap.time_ms-d.local_median_ms)/1000
            details.append(f"Lokalna mediana {seconds(d.local_median_ms)} · różnica {delta:+.3f} s · {d.neighbours} sąsiednich pomiarów.")
        elif d.stint_lap <= 2:
            details.append("Początek stintu · lokalny detektor ocenia tempo od trzeciego okrążenia.")
        else:
            details.append(f"Brak oceny lokalnej · porównywalne sąsiednie pomiary: {d.neighbours}.")
        details.extend(d.signals)
        if d.nearby_teams:
            details.append("Końce wolniejszych okrążeń w granicach ±25 s na szacowanych zegarach. Przyczyna wymaga sprawdzenia.")
        clock = "nieznany" if d.end_ms is None else f"{d.end_ms/60000:.2f} min od startu (szacunek)"
        details.append(f"Zegar: {clock}   ·   Źródło: {d.source or 'brak nazwy pliku'} / okr. {lap.number}")
        if d.review:
            details.append(f"{REVIEW_LABELS.get(d.review.get('status'), '')} · {d.review.get('at', '')} · {d.review.get('note', '')}")
        for entry in self.audit:
            if entry.get("source_id") == self.source_ids.get(d.team) and entry.get("lap") == lap.number:
                details.append(f"{entry['at']} · {entry['field']}: {entry.get('before')} → {entry.get('after')}  {entry.get('note', '')}")
            elif entry.get("team") == d.team and entry.get("stint") == lap.stint and "lap" not in entry:
                details.append(f"{entry['at']} · gokart stintu: {entry.get('before')} → {entry.get('after')}")
        self.detail.setPlainText("\n".join(details))
        self.note.setText(d.review.get("note", ""))

    def _review(self, action):
        if (d := self.selected()) is not None:
            self.reviewRequested.emit(*d.key, action, self.note.text().strip())

    def _correct(self):
        if (d := self.selected()) is not None:
            self.correctionRequested.emit(*d.key)
