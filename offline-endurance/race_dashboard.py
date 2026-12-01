"""Przegląd wydarzenia i wspólne kontrolki szczegółowych wykresów."""
from __future__ import annotations

from collections import Counter, defaultdict
from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QBoxLayout, QComboBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from race_charts import EffectPlot, LapPlot, MARKS, marker


def label(text, style="muted"):
    w = QLabel(text)
    w.setObjectName(style)
    w.setWordWrap(True)
    w.setTextFormat(Qt.TextFormat.PlainText)
    return w


def scroll(content):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(content)
    return area


def combo(name):
    w = QComboBox()
    w.setAccessibleName(name)
    w.setToolTip(name)
    w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumContentsLength(4)
    w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return w


class ReferencePicker(QComboBox):
    picked = Signal(bool, object)

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Punkt odniesienia")
        self.setToolTip("Punkt odniesienia porównania")
        self.currentIndexChanged.connect(self._pick)

    def set_choices(self, rows, group, chosen):
        self.blockSignals(True)
        self.clear()
        self.addItem("Średnia grupy")
        self.addItem("Najszybszy w grupie")
        index = 0 if group else 1
        for r in rows:
            if r["enough"]:
                self.addItem(str(r["name"]), r["name"])
                if not group and chosen == r["name"]:
                    index = self.count()-1
        self.setCurrentIndex(index)
        self.setEnabled(any(r["enough"] for r in rows))
        self.blockSignals(False)

    def _pick(self, index):
        if index >= 0:
            self.picked.emit(index == 0, self.itemData(index) if index >= 2 else None)


class LapPanel(QFrame):
    activated = Signal(str, int)

    def __init__(self, compact=False):
        super().__init__()
        self.setObjectName("panel")
        self.compact = compact
        self.by_team = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(15, 13, 15, 10)
        box.setSpacing(7)
        box.addWidget(label("Tempo na okrążeniach", "cardTitle"))
        row = QHBoxLayout()
        self.team = combo("Zespół")
        self.stint = combo("Stint")
        row.addWidget(self.team, 3)
        row.addWidget(self.stint, 2)
        box.addLayout(row)
        modes = QHBoxLayout()
        self.mode = combo("Zakres wykresu")
        for text, key in (("Tempo stintu", "eligible"), ("Wszystkie", "all"), ("W modelu", "model"),
                          ("Poza modelem / sygnały", "other")):
            self.mode.addItem(text, key)
        modes.addWidget(self.mode, 3)
        self.count = label("", "smallNote")
        modes.addWidget(self.count, 2)
        box.addLayout(modes)
        self.plot = LapPlot()
        self.plot.activated.connect(self.activated)
        box.addWidget(self.plot, 1)
        self.legend = QLabel()
        self.legend.setWordWrap(True)
        self.legend.setObjectName("smallNote")
        box.addWidget(self.legend)
        self.team.currentIndexChanged.connect(self._set_stints)
        self.stint.currentIndexChanged.connect(self.refresh)
        self.mode.currentIndexChanged.connect(self.refresh)

    def set_data(self, decisions, preferred_team=None):
        self.by_team = defaultdict(list)
        for d in decisions:
            self.by_team[d.team].append(d)
        previous = self.team.currentText() or preferred_team
        self.team.blockSignals(True)
        self.team.clear()
        self.team.addItems(sorted(self.by_team))
        if previous in self.by_team:
            self.team.setCurrentText(previous)
        self.team.blockSignals(False)
        self._set_stints()

    def _set_stints(self):
        previous = self.stint.currentData()
        was_empty = self.stint.count() == 0
        self.stint.blockSignals(True)
        self.stint.clear()
        self.stint.addItem("Cały wyścig", None)
        available = sorted({d.lap.stint for d in self.by_team.get(self.team.currentText(), []) if d.lap.stint})
        for n in available:
            self.stint.addItem(f"Stint {n}", n)
        if previous in available:
            self.stint.setCurrentIndex(self.stint.findData(previous))
        elif self.compact and available and (was_empty or not getattr(self, "_had_data", False)):
            self.stint.setCurrentIndex(1)
        self._had_data = bool(available)
        self.stint.blockSignals(False)
        self.refresh()

    def refresh(self):
        stint, mode = self.stint.currentData(), self.mode.currentData()
        scope = [d for d in self.by_team.get(self.team.currentText(), []) if stint is None or d.lap.stint == stint]
        rows = [d for d in scope if mode == "all" or (mode == "eligible" and d.eligible)
                or (mode == "model" and d.in_model)
                or (mode == "other" and (not d.in_model or d.pending or d.review.get("status") == "confirmed"))]
        self.plot.set_rows(rows)
        self.count.setText(f"{len(rows)} / {len(scope)} okr.")
        types = {marker(d) for d in rows}
        symbols = {"circle": "●", "diamond": "◆", "triangle": "▲", "square": "■", "cross": "×"}
        self.legend.setText("&nbsp;&nbsp; ".join(f'<span style="color:{color}">{symbols[shape]}</span> {escape(name)}'
                                     for key, (name, color, shape) in MARKS.items() if key in types)
                            + (" &nbsp;·&nbsp; " if rows else "") + "X: okrążenie &nbsp; Y: sekundy")


class MetricButton(QPushButton):
    def __init__(self, title, caption):
        super().__init__()
        self.setObjectName("metric")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 9, 12, 9)
        box.setSpacing(2)
        self.heading = label(title, "metricTitle")
        self.number = label("—", "metricNumber")
        self.caption = label(caption, "smallNote")
        for part in (self.heading, self.number, self.caption):
            part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            box.addWidget(part)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumHeight(83)
        self.setAccessibleName(title)

    def set_value(self, value):
        self.number.setText(str(value))
        self.setAccessibleName(f"{self.heading.text()} · {value}")


class EventDashboard(QWidget):
    navigate = Signal(str)
    focusLap = Signal(str, int)
    referenceChanged = Signal(str, bool, object)
    categoryChanged = Signal()

    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        outer.addWidget(scroll(content))
        box = QVBoxLayout(content)
        box.setContentsMargins(1, 0, 5, 2)
        box.setSpacing(10)
        self.metrics = []
        metrics = QGridLayout()
        metrics.setSpacing(9)
        for i, (heading, caption, target) in enumerate((
                ("ZESPOŁY Z DANYMI", "pliki źródłowe", "import"),
                ("GOKARTY W MODELU", "w tym wydarzeniu", "Gokarty · skorygowane"),
                ("STINTY W MODELU", "we wspólnych oknach", "Stinty · skorygowane"),
                ("DO SPRAWDZENIA", "oznaczone okrążenia", "pending"))):
            card = MetricButton(heading, caption)
            card.clicked.connect(lambda checked=False, t=target: self.navigate.emit(t))
            self.metrics.append(card)
            metrics.addWidget(card, 0, i)
            metrics.setColumnStretch(i, 1)
        box.addLayout(metrics)
        self.ballast_link = QPushButton("Balast 100 kg")
        self.ballast_link.setObjectName("linkButton")
        self.ballast_link.clicked.connect(lambda: self.navigate.emit("Balast 100 kg"))
        box.addWidget(self.ballast_link, 0, Qt.AlignmentFlag.AlignLeft)
        self.ballast_link.hide()
        self.plots = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.plots.setSpacing(10)
        panel = QFrame()
        panel.setObjectName("panel")
        comparison = QVBoxLayout(panel)
        comparison.setContentsMargins(15, 13, 15, 10)
        comparison.setSpacing(7)
        heading = QHBoxLayout()
        heading.addWidget(label("Porównanie tempa", "cardTitle"), 1)
        table = QPushButton("Tabela →")
        table.setObjectName("linkButton")
        table.clicked.connect(lambda: self.navigate.emit("Gokarty · skorygowane" if self.category == "kart" else "Kierowcy · skorygowane"))
        heading.addWidget(table)
        comparison.addLayout(heading)
        controls = QHBoxLayout()
        self.entity = combo("Rodzaj porównania")
        self.entity.addItem("Gokarty", "kart")
        self.entity.addItem("Kierowcy", "driver")
        self.reference = ReferencePicker()
        controls.addWidget(self.entity, 2)
        controls.addWidget(self.reference, 3)
        comparison.addLayout(controls)
        self.interval_note = label("Różnica w s/okr.   ·   przedział orientacyjny", "smallNote")
        comparison.addWidget(self.interval_note)
        self.effects = EffectPlot()
        self.effect_area = scroll(self.effects)
        self.effect_area.setMinimumHeight(152)
        comparison.addWidget(self.effect_area, 1)
        comparison.addWidget(label("← Szybciej     •     0 = odniesienie     •     Wolniej →     × liczba stintów", "smallNote"))
        self.laps = LapPanel(compact=True)
        self.laps.activated.connect(self.focusLap)
        self.plots.addWidget(panel, 1)
        self.plots.addWidget(self.laps, 1)
        box.addLayout(self.plots, 1)
        quality = QFrame()
        quality.setObjectName("panel")
        quality_box = QVBoxLayout(quality)
        quality_box.setContentsMargins(15, 9, 15, 10)
        title = QHBoxLayout()
        title.addWidget(label("Jakość danych i sygnały", "cardTitle"), 1)
        inspect = QPushButton("Otwórz kolejkę →")
        inspect.setObjectName("linkButton")
        inspect.clicked.connect(lambda: self.navigate.emit("pending"))
        title.addWidget(inspect)
        quality_box.addLayout(title)
        self.quality_labels = []
        for _ in range(3):
            entry = label("", "qualityLine")
            quality_box.addWidget(entry)
            self.quality_labels.append(entry)
        self.import_note = QPushButton()
        self.import_note.setObjectName("qualitySource")
        self.import_note.clicked.connect(lambda: self.navigate.emit("source"))
        quality_box.addWidget(self.import_note)
        box.addWidget(quality)
        self.entity.currentIndexChanged.connect(self.categoryChanged)
        self.reference.picked.connect(lambda group, ref: self.referenceChanged.emit(self.category, group, ref))

    @property
    def category(self):
        return self.entity.currentData()

    def resizeEvent(self, event):
        self.plots.setDirection(QBoxLayout.Direction.TopToBottom if self.width() < 710 else QBoxLayout.Direction.LeftToRight)
        super().resizeEvent(event)

    def set_result(self, result, team_count, import_note, preferred_team=None):
        rows = result.decisions
        method = result.diagnostics.get("interval_method")
        note = {"jackknife": "przedział z pomijania całych stintów",
                "sandwich": "szybki przedział orientacyjny",
                "ballast_full_required": "przedziały dostępne po pełnym przeliczeniu balastu",
                "unavailable": "brak przedziału po pominięciu stintu"}.get(method, "brak modelu")
        self.interval_note.setText(f"Różnica w s/okr.   ·   {note}")
        mass = result.ballast
        self.ballast_link.setVisible(mass is not None)
        if mass:
            estimate = f"+{mass.seconds:.3f} s/okr." if mass.status == "fitted" else "bez dodatniej korekty"
            if mass.status == "disabled":
                estimate = "korekta wyłączona"
            self.ballast_link.setText(f"Balast 100 kg  ·  {estimate}  ·  Sprawdź stinty zespołów →")
            self.ballast_link.setToolTip(mass.description())
        totals = (f"{len({d.team for d in rows})} / {team_count}",
                  len(result.karts) if result.model_available else "—",
                  result.diagnostics["stints"] if result.model_available else "—", sum(d.pending for d in rows))
        for tile, n in zip(self.metrics, totals):
            tile.set_value(n)
        issues = Counter(signal.split(" · liczba zespołów:")[0] for d in rows if d.pending for signal in d.signals)
        common = issues.most_common(3)
        for i, widget in enumerate(self.quality_labels):
            if i < len(common):
                issue, n = common[i]
                widget.setText(f"{n} okr.    ·    {issue}")
            else:
                widget.setText("Brak sygnałów oczekujących na przegląd." if i == 0 else "")
            widget.setVisible(bool(widget.text()))
        self.set_import_note(import_note)
        self.laps.set_data(rows, preferred_team)

    def set_import_note(self, text):
        self.import_note.setText(text)
        self.import_note.setToolTip(text)
        self.import_note.setVisible(bool(text))
