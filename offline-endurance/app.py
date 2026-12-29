from __future__ import annotations

from datetime import datetime, timezone
import math
import re
from pathlib import Path
import sys

# Zależności mogą być zainstalowane lokalnie przez uruchom.bat lub w venv.
LOCAL_DEPS = Path(__file__).resolve().parent / ".deps"
if LOCAL_DEPS.exists():
    sys.path.insert(0, str(LOCAL_DEPS))

from PySide6.QtCore import Qt, QObject, Signal, QRunnable, QThreadPool, QRect
from PySide6.QtGui import QKeySequence, QPainter, QColor, QPen, QPalette
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QSpinBox, QSplitter, QStackedWidget, QTabWidget,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget, QListWidget,
    QListWidgetItem, QTreeWidget, QTreeWidgetItem, QMenu, QWidgetAction)

from analysis_core import __version__
from analysis_core.engine import assign_karts, classify, grouped
from analysis_core.anomalies import DETECTOR_VERSION
from analysis_core.ballast import BallastRule
from analysis_core.performance import MODEL_VERSION, analyze as analyze_performance, comparison_rows
from analysis_core.history import analyze_document
from analysis_core.diagnostics import import_summary, source_diagnostics
from analysis_core.selection import REVIEW_LABELS
from analysis_core.models import Settings, Source, Team, as_dict
from analysis_core.rotation import InputError, reconstruct
from racefacer_import.mht import parse_mht
from storage import load_event, save_event
from race_dashboard import EventDashboard, LapPanel, ReferencePicker, scroll
from race_charts import EffectPlot, signed
from race_review import QualityPage
from race_ballast import BallastPage


STYLE = """
QWidget { color: #eaf0f6; font-family: "Segoe UI"; font-size: 13px; }
QMainWindow, QWidget#root, QWidget#mainArea { background: #101318; }
QWidget#workspace { background: #171b22; border: 1px solid #2e3540; border-radius: 9px; }
QWidget#resultsWorkspace { background: #101318; }
QWidget#sidebarContainer { background: #191d23; border-right: 1px solid #2d343e; }
QLabel { background: transparent; }
QLabel#brand { font-size: 31px; font-weight: 800; color: #f3f5fa; }
QLabel#brandDetail, QLabel#sidebarTitle, QLabel#metricTitle { color: #9eacbd; font-size: 11px; font-weight: 700; }
QLabel#title { font-size: 26px; font-weight: 700; }
QLabel#step { color: #e59798; font-size: 11px; font-weight: 700; }
QLabel#pageTitle, QLabel#cardTitle { font-size: 18px; font-weight: 700; color: #f1f3f7; }
QLabel#subtitle, QLabel#muted { color: #abb7c7; }
QLabel#smallNote { color: #a4b2c4; font-size: 11px; }
QLabel#metricNumber { color: #f4f6fb; font-size: 26px; font-weight: 700; }
QLabel#qualityLine { color: #d7dfe9; font-size: 12px; }
QFrame#panel, QPushButton#metric { background: #1c212a; border: 1px solid #333b48; border-radius: 10px; }
QPushButton#metric:hover { background: #232a34; border-color: #687485; }
QPushButton { background: #262d37; border: 1px solid #414a58; border-radius: 6px; padding: 6px 10px; font-weight: 600; }
QPushButton:hover { background: #333c49; border-color: #657185; }
QPushButton:focus, QComboBox:focus, QTableView:focus, QLineEdit:focus, QTextEdit:focus, QListWidget:focus { border: 1px solid #6dbafa; }
QPushButton#primary, QPushButton#navButton:checked { background: #a72c38; border: 1px solid #b23946; color: white; }
QPushButton#primary:hover { background: #b63342; }
QPushButton#navButton { text-align: left; background: transparent; border: 1px solid transparent; padding: 8px 10px; }
QPushButton#navButton:hover { background: #303741; }
QPushButton#qualitySource, QPushButton#linkButton { color: #b8dafa; font-size: 12px; }
QPushButton#qualitySource { text-align: left; background: transparent; border: 0; padding: 3px 0; }
QPushButton:disabled, QComboBox:disabled { color: #8290a1; background: #232832; }
QLineEdit, QSpinBox, QComboBox, QTextEdit, QTableView, QListWidget { background: #191f27; color: #e6ecf5; border: 1px solid #3c4654; border-radius: 5px; padding: 4px; selection-background-color: #663543; selection-color: white; }
QComboBox, QSpinBox { min-height: 20px; }
QComboBox QAbstractItemView, QMenu, QWidget#filterPopup { background: #262c36; color: #ecf1f7; selection-background-color: #663543; }
QMenu::item:selected, QListWidget::item:selected { background: #663543; }
QHeaderView::section { background: #252c35; color: #dbe3ee; padding: 5px 13px 5px 6px; border: 0; border-right: 1px solid #38404c; border-bottom: 1px solid #38404c; }
QTableView { gridline-color: #2b333e; alternate-background-color: #1e242d; }
QTableCornerButton::section { background: #252c35; border: 0; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { width: 10px; background: #171b22; }
QScrollBar:horizontal { height: 10px; background: #171b22; }
QScrollBar::handle { background: #4a5565; min-height: 22px; min-width: 22px; border-radius: 4px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QTabWidget::pane { border: 1px solid #37404c; background: #171b22; }
QTabBar::tab { background: #232a33; padding: 7px 10px; color: #acb6c4; }
QTabBar::tab:selected { background: #2a313d; color: white; border-bottom: 2px solid #e0777e; }
QTreeWidget#resultSidebar { background: #191d23; border: 0; outline: none; }
QTreeWidget#resultSidebar::item { padding: 5px 0; }
QTreeWidget#resultSidebar::item:hover { background: #28303b; }
QTreeWidget#resultSidebar::item:selected { background: #73313c; color: white; }
QToolTip { color: #f1f4f8; background: #2a323e; border: 1px solid #556273; padding: 4px; }
"""


def button(text, fn, primary=False):
    b = QPushButton(text)
    if primary: b.setObjectName("primary")
    b.clicked.connect(fn)
    return b


class SortableItem(QTableWidgetItem):
    def __lt__(self, other):
        def key(text):
            text = text.strip()
            if text in {"", "—"}: return (2, "")
            if re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?(?:\s*s)?", text):
                return (0, float(text.removesuffix("s").strip().replace(",", ".")))
            return (1, text.casefold())
        return key(self.text()) < key(other.text())


def item(value, editable=False):
    it = SortableItem("" if value is None else str(value))
    if not editable: it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return it


def seconds(value):
    if value is None: return "—"
    return f"{value / 1000:.3f} s"


class FilterHeader(QHeaderView):
    filterRequested = Signal(int, object)

    def paintSection(self, painter, rect, index):
        super().paintSection(painter, rect, index)
        if not rect.isValid(): return
        painter.save()
        painter.setPen(QColor("#ff9da7" if index in self.parent().column_filters else "#a5b2c0"))
        painter.drawText(QRect(rect.right()-20, rect.top(), 18, rect.height()), Qt.AlignmentFlag.AlignCenter, "▾")
        painter.restore()

    def mousePressEvent(self, event):
        index = self.logicalIndexAt(event.position().toPoint())
        if index >= 0 and event.position().x() >= self.sectionViewportPosition(index) + self.sectionSize(index) - 23:
            self.filterRequested.emit(index, self.mapToGlobal(event.position().toPoint()))
            return
        super().mousePressEvent(event)


class PasteTable(QTableWidget):
    sortedByUser = Signal()
    filtersChanged = Signal()

    def enable_filters(self):
        self.column_filters = {}
        self.filter_query = ""
        header = FilterHeader(Qt.Orientation.Horizontal, self)
        self.setHorizontalHeader(header)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(65)
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self.sort_header)
        header.filterRequested.connect(self.show_column_filter)

    def show_column_filter(self, column, point):
        menu = QMenu(self)
        widget = QWidget(); widget.setObjectName("filterPopup"); layout = QVBoxLayout(widget); layout.setContentsMargins(10, 10, 10, 10)
        search = QLineEdit(); search.setPlaceholderText("Szukaj wartości…"); layout.addWidget(search)
        values = QListWidget(); values.setMinimumWidth(220); values.setMaximumHeight(220)
        current = self.column_filters.get(column, {})
        selected = current.get("values")
        for val in sorted({value(self, row, column) for row in range(self.rowCount())}, key=str.casefold):
            entry = QListWidgetItem(val or "(puste)"); entry.setData(Qt.ItemDataRole.UserRole, val)
            entry.setFlags(entry.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            entry.setCheckState(Qt.CheckState.Checked if selected is None or val in selected else Qt.CheckState.Unchecked)
            values.addItem(entry)
        search.textChanged.connect(lambda text: [values.item(i).setHidden(text.casefold() not in values.item(i).text().casefold()) for i in range(values.count())])
        layout.addWidget(values)
        all_row = QHBoxLayout()
        def mark(checked):
            for i in range(values.count()):
                entry = values.item(i)
                if not entry.isHidden(): entry.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        all_row.addWidget(button("Zaznacz widoczne", lambda: mark(True)))
        all_row.addWidget(button("Odznacz widoczne", lambda: mark(False))); layout.addLayout(all_row)
        bounds = QHBoxLayout(); lower = QLineEdit(); upper = QLineEdit()
        lower.setPlaceholderText("Od (liczba)"); upper.setPlaceholderText("Do (liczba)")
        lower.setText(current.get("lower_text", "")); upper.setText(current.get("upper_text", ""))
        bounds.addWidget(lower); bounds.addWidget(upper); layout.addLayout(bounds)
        actions = QHBoxLayout()
        def apply():
            try:
                lo = float(lower.text().replace(",", ".")) if lower.text().strip() else None
                hi = float(upper.text().replace(",", ".")) if upper.text().strip() else None
                if any(v is not None and not math.isfinite(v) for v in (lo, hi)) or (lo is not None and hi is not None and lo > hi): raise ValueError()
            except ValueError:
                QMessageBox.warning(self, "Filtr", "Podaj poprawny zakres liczbowy."); return
            picked = {values.item(i).data(Qt.ItemDataRole.UserRole) for i in range(values.count()) if values.item(i).checkState() == Qt.CheckState.Checked}
            if len(picked) == values.count() and lo is None and hi is None: self.column_filters.pop(column, None)
            else: self.column_filters[column] = {"values": None if len(picked) == values.count() else picked, "low": lo, "high": hi, "lower_text": lower.text(), "upper_text": upper.text()}
            self.apply_filters(); menu.close()
        def clear():
            self.column_filters.pop(column, None); self.apply_filters(); menu.close()
        actions.addWidget(button("Wyczyść", clear)); actions.addWidget(button("Zastosuj", apply, True)); layout.addLayout(actions)
        action = QWidgetAction(menu); action.setDefaultWidget(widget); menu.addAction(action); menu.exec(point)

    def apply_filters(self, query=None):
        if query is not None: self.filter_query = query.strip().casefold()
        for row in range(self.rowCount()):
            texts = [value(self, row, col) for col in range(self.columnCount())]
            visible = not self.filter_query or self.filter_query in " ".join(texts).casefold()
            for col, rule in self.column_filters.items():
                text = texts[col]
                if rule["values"] is not None and text not in rule["values"]: visible = False; break
                if rule["low"] is not None or rule["high"] is not None:
                    match = re.fullmatch(r"\s*([+-]?\d+(?:[.,]\d+)?)\s*(?:s)?\s*", text)
                    number = float(match.group(1).replace(",", ".")) if match else None
                    if number is None or (rule["low"] is not None and number < rule["low"]) or (rule["high"] is not None and number > rule["high"]): visible = False; break
            self.setRowHidden(row, not visible)
        self.horizontalHeader().viewport().update()
        self.filtersChanged.emit()

    def clear_filters(self):
        self.column_filters.clear(); self.apply_filters()

    def configure_sorting(self):
        self.sort_column = None
        self.sort_order = Qt.SortOrder.AscendingOrder
        header = self.horizontalHeader()
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(False)
        header.sectionClicked.connect(self.sort_header)

    def sort_header(self, column):
        if self.sort_column == column:
            self.sort_order = (Qt.SortOrder.DescendingOrder if self.sort_order == Qt.SortOrder.AscendingOrder
                               else Qt.SortOrder.AscendingOrder)
        else:
            self.sort_column = column
            self.sort_order = Qt.SortOrder.AscendingOrder
        self.apply_sort()
        self.sortedByUser.emit()

    def apply_sort(self):
        if getattr(self, "sort_column", None) is not None and self.sort_column < self.columnCount():
            self.sortItems(self.sort_column, self.sort_order)
            self.horizontalHeader().setSortIndicator(self.sort_column, self.sort_order)
            self.horizontalHeader().setSortIndicatorShown(True)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Paste) and self.editTriggers() != QTableWidget.EditTrigger.NoEditTriggers:
            text = QApplication.clipboard().text().rstrip("\r\n")
            if not text: return
            start_row = max(self.currentRow(), 0)
            start_col = max(self.currentColumn(), 0)
            for ri, row in enumerate(text.splitlines()):
                target = start_row + ri
                if target >= self.rowCount(): self.insertRow(target)
                for ci, value in enumerate(row.split("\t")):
                    col = start_col + ci
                    cell = self.item(target, col) if col < self.columnCount() else None
                    if col < self.columnCount() and (cell is None or cell.flags() & Qt.ItemFlag.ItemIsEditable):
                        self.setItem(target, col, item(value.strip(), True))
            return
        super().keyPressEvent(event)


def make_table(headers, editable=False, sortable=True):
    table = PasteTable(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    table.horizontalHeader().setStretchLastSection(True)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectItems)
    if sortable: table.configure_sorting()
    if not editable:
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    return table


def fill(table, rows, editable=False):
    table.blockSignals(True)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            table.setItem(r, c, item(value, editable))
    table.apply_sort()
    table.resizeColumnsToContents()
    table.blockSignals(False)


def value(table, row, col):
    it = table.item(row, col)
    return it.text().strip() if it else ""


class DropArea(QLabel):
    filesDropped = Signal(list)
    def __init__(self):
        super().__init__("Przeciągnij tutaj pliki MHT / MHTML\nlub kliknij ‘Wybierz pliki’ poniżej")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(115)
        self.setAcceptDrops(True)
        self.setStyleSheet("border: 2px dashed #81505a; border-radius: 8px; color: #e6b3b8; font-size: 15px; background: #221e24;")
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls(): event.acceptProposedAction()
    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths: self.filesDropped.emit(paths)
        event.acceptProposedAction()


class WorkerSignals(QObject):
    done = Signal(object, object)


class ImportWorker(QRunnable):
    def __init__(self, paths):
        super().__init__()
        self.paths = paths
        self.signals = WorkerSignals()
    def run(self):
        imported, errors = [], []
        for path in self.paths:
            try:
                p = Path(path)
                if p.suffix.lower() not in {".mht", ".mhtml"}:
                    raise ValueError("Dozwolone są pliki .mht i .mhtml.")
                if p.stat().st_size > 30 * 1024 * 1024:
                    raise ValueError("Plik przekracza 30 MB.")
                imported.append(parse_mht(p.name, p.read_bytes()))
            except Exception as exc:
                errors.append(f"{Path(path).name}: {exc}")
        self.signals.done.emit(imported, errors)


class AnalysisWorker(QRunnable):
    def __init__(self, team_laps, options):
        super().__init__()
        self.team_laps, self.options = team_laps, options
        self.signals = WorkerSignals()

    def run(self):
        try:
            self.signals.done.emit(analyze_performance(self.team_laps, **self.options), None)
        except Exception as exc:
            self.signals.done.emit(None, str(exc))


class HistoryWorker(QRunnable):
    def __init__(self, paths):
        super().__init__(); self.paths = paths; self.signals = WorkerSignals()

    def run(self):
        results, errors = [], []
        for path in self.paths:
            try:
                document = load_event(path)
                results.append((Path(path).name, document.get("event_name") or Path(path).stem, analyze_document(document)))
            except Exception as exc:
                errors.append(f"{Path(path).name}: {exc}")
        self.signals.done.emit(results, errors)


class WeatherWorker(QRunnable):
    def __init__(self, path, temp, humidity):
        super().__init__()
        self.path, self.temp, self.humidity = path, temp, humidity
        self.signals = WorkerSignals()

    def run(self):
        try:
            from top1_history.pipeline import dashboard
            result = dashboard(self.path, temp_c=self.temp, rh_pct=self.humidity)
        except Exception as exc:
            self.signals.done.emit(None, str(exc))
        else:
            self.signals.done.emit(result, None)


class WeatherDialog(QDialog):
    """Read-only history view available without opening an offline event."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("TOP1 · Prognozy i pogoda")
        self.resize(1020, 640)
        self.worker = None
        root = QVBoxLayout(self)
        title = QLabel("Prognozy z historii przejazdów")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        self.controls = QWidget()
        controls = QVBoxLayout(self.controls)
        controls.setContentsMargins(0, 0, 0, 0)
        db = QHBoxLayout()
        self.path = QLineEdit(str(Path(__file__).resolve().parent / "private" / "top1.sqlite"))
        self.path.setReadOnly(True)
        db.addWidget(QLabel("Baza SQLite"))
        db.addWidget(self.path, 1)
        db.addWidget(button("Wybierz bazę", self.choose))
        controls.addLayout(db)
        scenario = QHBoxLayout()
        self.temp, self.humidity = QLineEdit(), QLineEdit()
        for label, field in (("Temperatura (°C)", self.temp), ("Wilgotność (%)", self.humidity)):
            field.setPlaceholderText("Z bazy")
            field.setMaximumWidth(110)
            field.textEdited.connect(self.invalidate)
            scenario.addWidget(QLabel(label))
            scenario.addWidget(field)
        scenario.addStretch()
        scenario.addWidget(button("Użyj danych z bazy", self.reset_scenario))
        recalculate = button("Przelicz", self.reload, True)
        recalculate.setDefault(True)
        scenario.addWidget(recalculate)
        controls.addLayout(scenario)
        root.addWidget(self.controls)
        note = QLabel("Wpisz obie wartości, aby sprawdzić scenariusz bez zmiany historii. "
                      "Pogoda na zewnątrz jest jedynie przybliżeniem warunków w hali.")
        note.setWordWrap(True)
        note.setObjectName("subtitle")
        root.addWidget(note)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.tabs = QTabWidget()
        self.predictions = make_table(["Kierowca", "Gokart", "Tempo (s/okr.)", "Korekta (s/okr.)",
                                       "Tryb", "Stinty", "Data", "Etap", "MAE (s)",
                                       "Efekt kierowcy (s)", "Efekt gokarta (s)",
                                       "Pogoda · tor (s)", "Pogoda · kierowca (s)", "Pogoda · gokart (s)"])
        self.predictions.setToolTip("Ujemny efekt oznacza szybsze tempo w grupie porównawczej. "
                                    "Efekt indywidualny wymaga co najmniej dwóch różnych par. "
                                    "Korekta pogodowa jest już wliczona w tempo.")
        self.predictions.enable_filters()
        self.predictions.sortedByUser.connect(self.predictions.apply_filters)
        self.summary = make_table(["Sesja", "Okrążenia", "Z pogodą", "Czyste", "Osobno"])
        self.hourly = make_table(["Godzina", "Temperatura (°C)", "Wilgotność (%)", "Źródło"])
        self.validation = make_table(["Wskaźnik", "Wartość"], sortable=False)
        for table in (self.predictions, self.summary, self.validation):
            table.horizontalHeader().setStretchLastSection(False)
            table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        searchbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filtruj prognozy po kierowcy, gokarcie, dacie lub etapie")
        self.search.textChanged.connect(self.predictions.apply_filters)
        searchbar.addWidget(self.search)
        searchbar.addWidget(button("Wyczyść filtry", self.clear_search))
        root.addLayout(searchbar)
        self.tabs.addTab(self.predictions, "Kierowcy i gokarty")
        self.tabs.addTab(self.summary, "Sesje")
        self.tabs.addTab(self.hourly, "Pogoda godzinowa")
        self.tabs.addTab(self.validation, "Trafność prognoz")
        root.addWidget(self.tabs, 1)
        root.addWidget(button("Zamknij", self.close), 0, Qt.AlignmentFlag.AlignRight)

    def clear_search(self):
        self.search.clear()
        self.predictions.clear_filters()

    def invalidate(self):
        for table in (self.predictions, self.summary, self.hourly, self.validation):
            table.setRowCount(0)
        self.status.setText("Po zmianie warunków kliknij „Przelicz”.")

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Wybierz bazę historii", self.path.text(),
                                              "Historia TOP1 (*.sqlite *.sqlite3 *.db)")
        if path:
            self.clear_search()
            self.path.setText(path)
            self.reload()

    def reset_scenario(self):
        self.temp.clear()
        self.humidity.clear()
        self.reload()

    def reload(self):
        if self.worker:
            return
        self.invalidate()
        path = Path(self.path.text())
        if not path.is_file():
            self.status.setText("Brak pliku historii. Wybierz istniejącą bazę SQLite.")
            return
        t, h = self.temp.text().strip(), self.humidity.text().strip()
        temp = humidity = None
        if t or h:
            try:
                temp, humidity = float(t.replace(",", ".")), float(h.replace(",", "."))
                if not math.isfinite(temp) or not 0 <= humidity <= 100:
                    raise ValueError
            except ValueError:
                self.status.setText("Podaj temperaturę i wilgotność od 0 do 100% albo wyczyść oba pola.")
                return
        self.controls.setEnabled(False)
        self.status.setText("Przeliczam prognozy i sprawdzam trafność na kolejnych rundach…")
        self.worker = WeatherWorker(path, temp, humidity)
        self.worker.signals.done.connect(self.loaded)
        QThreadPool.globalInstance().start(self.worker)

    def loaded(self, data, error):
        self.worker = None
        self.controls.setEnabled(True)
        if error is not None:
            self.status.setText(f"Nie udało się odczytać historii. {error}")
            return
        labels = {"race": "Wyścig", "practice": "Trening", "qualifying": "Kwalifikacje",
                  "baseline": "Bazowy", "weather": "Pogoda"}
        predictions = [dict(row, etap=labels.get(row.get("etap"), row.get("etap")),
                            tryb=labels.get(row.get("tryb"), row.get("tryb"))) for row in data["predictions"]]
        for table, rows, keys in (
            (self.predictions, predictions, ("kierowca", "gokart", "tempo_s", "korekta_s", "tryb",
                                             "stinty", "data", "etap", "MAE_s", "efekt_kierowcy_s",
                                             "efekt_gokarta_s", "tor_s", "kierowca_s", "gokart_s")),
            (self.summary, data["summary"], ("sesja", "okrążenia", "pogoda", "czyste", "osobno")),
            (self.hourly, data["hourly"], ("godzina", "temp_c", "rh_pct", "źródło")),
        ):
            fill(table, [[row.get(k) if row.get(k) is not None else "—" for k in keys] for row in rows])
        self.predictions.apply_filters()
        report = data["validation"]
        metrics = [["Rundy w historii modelu", report.get("rounds", 0)],
                   ["Stinty z pogodą", report.get("weather_stints", 0)],
                   ["Rundy ocenione bez danych z przyszłości", report.get("tested_rounds", 0)],
                   ["Rundy odtworzone po zawodach", report.get("retrospective", {}).get("tested_rounds", 0)]]
        for key, label in (("baseline_mae_ms", "Błąd bazowy"), ("weather_mae_ms", "Błąd wariantu z pogodą"),
                           ("gain_ms", "Poprawa względem wariantu bazowego"),
                           ("gain_se_ms", "Błąd standardowy poprawy")):
            metrics.append([label, seconds(report.get(key)) if report.get(key) is not None else "Brak porównań"])
        for key, label in (("driver", "Kierowcy"), ("kart", "Gokarty")):
            accuracy = report.get(key+"_accuracy")
            metrics.append([f"{label} · trafność kolejności par",
                            f"{accuracy:.1%} ({report[key+'_pairs']} par)" if accuracy is not None else "Brak porównań"])
        fill(self.validation, metrics)
        self.status.setText(data["mode"])
        if not self.predictions.rowCount():
            self.status.setText(f"{data['mode']}  •  Brak prognoz dla par kierowca–gokart.")
            self.tabs.setCurrentWidget(self.summary if self.summary.rowCount() else self.hourly)
        else:
            self.tabs.setCurrentWidget(self.predictions)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("TOP1 • Analiza offline endurance")
        self.resize(1240, 800)
        self.sources = []
        self.source_teams = []
        self.overrides = {}
        self.kart_overrides = {}
        self.ballast_overrides = {}
        self.analyzed = {}
        self.excluded_teams = set()
        self.excluded_drivers = set()
        self.references = {"driver": None, "kart": None}
        self.rotation = None
        self.save_path = None
        self.settings = Settings()
        self.reference_groups = set()
        self.reference_pickers = {}
        self.effect_views = {}
        self.effect_rows = {}
        self.lap_reviews = {}
        self.audit = []
        self.saved_engine = __version__
        self.advanced_result = None
        self.analysis_workers = {}
        self.analysis_revision = 0
        self.saved_offsets = {}
        self.history_paths = []
        self.history_worker = None
        self.history_revision = 0
        self.thread_pool = QThreadPool.globalInstance()
        self.worker = None
        self.import_revision = 0
        self._building = False
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        shell = QHBoxLayout(root); shell.setContentsMargins(0, 0, 0, 0); shell.setSpacing(0)
        self.sidebar_container = QWidget(); self.sidebar_container.setObjectName("sidebarContainer")
        self.sidebar_container.setFixedWidth(208); shell.addWidget(self.sidebar_container)
        self.sidebar_layout = QVBoxLayout(self.sidebar_container); self.sidebar_layout.setContentsMargins(12, 24, 12, 18)
        wordmark = QLabel("TOP1"); wordmark.setObjectName("brand"); self.sidebar_layout.addWidget(wordmark)
        wordmark_note = QLabel("KART ANALYTICS"); wordmark_note.setObjectName("brandDetail"); self.sidebar_layout.addWidget(wordmark_note)
        self.sidebar_layout.addSpacing(18)
        sidebar_title = QLabel("WYNIKI"); sidebar_title.setObjectName("sidebarTitle"); self.sidebar_layout.addWidget(sidebar_title)
        main_area = QWidget(); main_area.setObjectName("mainArea"); shell.addWidget(main_area, 1)
        outer = QVBoxLayout(main_area); outer.setContentsMargins(30, 22, 30, 24); outer.setSpacing(12)
        head = QHBoxLayout()
        headings = QVBoxLayout()
        self.title = QLabel("TOP1  /  Analiza offline"); self.title.setObjectName("title")
        self.caption = QLabel(); self.caption.setObjectName("subtitle"); self.caption.setWordWrap(True)
        headings.addWidget(self.title); headings.addWidget(self.caption)
        head.addLayout(headings, 1)
        self.weather_dialog = None
        head.addWidget(button("Prognozy i pogoda", self.open_weather))
        head.addWidget(button("Otwórz wydarzenie", self.open_event))
        head.addWidget(button("Zapisz", self.save_event))
        outer.addLayout(head)
        self.workspace = QWidget(); self.workspace.setObjectName("workspace"); outer.addWidget(self.workspace, 1)
        content = QVBoxLayout(self.workspace); content.setContentsMargins(15, 11, 15, 12); content.setSpacing(8)
        self.step_label = QLabel(); self.step_label.setObjectName("step"); content.addWidget(self.step_label)
        self.stack = QStackedWidget(); content.addWidget(self.stack, 1)
        self.make_start(); self.make_teams(); self.make_sequence(); self.make_import(); self.make_review(); self.make_results()
        nav = QHBoxLayout(); self.back_btn = button("← Wstecz", self.back); nav.addWidget(self.back_btn)
        nav.addStretch(); self.next_btn = button("Dalej →", self.forward, True); nav.addWidget(self.next_btn); content.addLayout(nav)
        self.show_page(0)

    def open_weather(self):
        if self.weather_dialog is None:
            self.weather_dialog = WeatherDialog(self)
        self.weather_dialog.show()
        self.weather_dialog.raise_()
        self.weather_dialog.reload()

    def page(self, title, description):
        w = QWidget(); layout = QVBoxLayout(w); layout.setContentsMargins(0, 6, 0, 0); layout.setSpacing(10)
        label = QLabel(title); label.setObjectName("pageTitle"); layout.addWidget(label)
        desc = QLabel(description); desc.setObjectName("subtitle"); desc.setWordWrap(True); layout.addWidget(desc)
        self.stack.addWidget(w)
        return layout

    def make_start(self):
        box = self.page("Nowe wydarzenie", "Analiza lokalna, bez połączenia z internetem. Dane wydarzenia możesz zapisać do pliku.")
        form = QFormLayout(); self.event_name = QLineEdit(); self.event_name.setPlaceholderText("np. Endurance Series — runda 1")
        self.endurance = QCheckBox("Endurance"); self.endurance.setChecked(True)
        form.addRow("Nazwa wydarzenia", self.event_name); form.addRow("Tryb", self.endurance); box.addLayout(form)
        box.addStretch()

    def make_teams(self):
        box = self.page("Zespoły", "Wpisz dane lub wklej kilka wierszy z arkusza. Numer zespołu określa kolejność zmian.")
        self.teams_table = make_table(["Nazwa zespołu", "Nr zespołu", "Gokart w ostatnim stincie"], True)
        self.teams_table.setRowCount(5); box.addWidget(self.teams_table)
        row = QHBoxLayout(); row.addWidget(button("+ Dodaj wiersz", lambda: self.teams_table.insertRow(self.teams_table.rowCount())))
        row.addWidget(button("Usuń wybrany wiersz", lambda: self.remove_row(self.teams_table))); row.addStretch(); box.addLayout(row)

    def make_sequence(self):
        box = self.page("Gokarty jednego zespołu", "Wpisz numery kolejno od pierwszego do ostatniego stintu. Zespół zostanie wykryty po ostatnim numerze.")
        self.sequence_table = make_table(["Numer gokarta"], True, sortable=False); self.sequence_table.setRowCount(8); box.addWidget(self.sequence_table)
        row = QHBoxLayout(); row.addWidget(button("+ Dodaj stint", lambda: self.sequence_table.insertRow(self.sequence_table.rowCount())))
        row.addWidget(button("Usuń wybrany stint", lambda: self.remove_row(self.sequence_table))); row.addStretch(); box.addLayout(row)
        self.ref_label = QLabel(""); self.ref_label.setObjectName("subtitle"); box.addWidget(self.ref_label)

    def make_import(self):
        box = self.page("Pliki z przebiegiem wyścigu", "Dodaj po jednym pliku MHT dla każdego zespołu. Brakujące pliki pozwalają na analizę częściową.")
        self.drop = DropArea(); self.drop.filesDropped.connect(self.import_paths); box.addWidget(self.drop)
        row = QHBoxLayout(); self.select_button = button("Wybierz pliki", self.choose_files, True); row.addWidget(self.select_button)
        row.addWidget(button("Usuń wybrany plik", self.remove_source)); row.addStretch(); box.addLayout(row)
        self.import_status = QLabel(""); self.import_status.setObjectName("subtitle"); box.addWidget(self.import_status)
        self.import_table = make_table(["Plik", "Rozpoznany zespół", "Przypisanie", "Okrążenia", "Do sprawdzenia"])
        box.addWidget(self.import_table)

    def make_review(self):
        box = self.page("Sprawdź dane i przypisania", "Przed analizą sprawdź ostrzeżenia. W tabeli gokartów możesz poprawić dowolny stint; puste pole oznacza nieznany gokart.")
        controls = QHBoxLayout(); controls.addWidget(QLabel("Pit od (s)")); self.pit_min = self.spin(1, 120, 10); controls.addWidget(self.pit_min)
        controls.addWidget(QLabel("do (s)")); self.pit_max = self.spin(1, 120, 25); controls.addWidget(self.pit_max)
        controls.addWidget(QLabel("Zmiana od (s)")); self.change_min = self.spin(1, 180, 25); controls.addWidget(self.change_min)
        controls.addWidget(QLabel("do (s)")); self.change_max = self.spin(1, 180, 45); controls.addWidget(self.change_max)
        controls.addWidget(button("Przelicz", self.refresh_review)); controls.addStretch(); box.addLayout(controls)
        self.review_tabs = QTabWidget(); box.addWidget(self.review_tabs, 1)
        self.rotation_table = make_table([], True); self.rotation_table.itemChanged.connect(self.rotation_changed)
        rotation_page = QWidget(); rotation_layout = QVBoxLayout(rotation_page)
        rotation_layout.addWidget(self.rotation_table)
        rotation_layout.addWidget(button("Przywróć wybrane przypisanie automatyczne", self.clear_kart_override))
        self.review_tabs.addTab(rotation_page, "Gokarty × stint")
        self.warning_text = QTextEdit(); self.warning_text.setReadOnly(True); self.review_tabs.addTab(self.warning_text, "Kontrola i informacje")
        detail = QWidget(); dl = QVBoxLayout(detail)
        top = QHBoxLayout(); top.addWidget(QLabel("Zespół:")); self.team_filter = QComboBox(); self.team_filter.currentIndexChanged.connect(self.fill_laps); top.addWidget(self.team_filter); top.addStretch(); dl.addLayout(top)
        note = QLabel("Dwuklik pozwala poprawić typ, kierowcę, stint lub gokart. Typy: normal, start, pit, change, suspicious."); note.setObjectName("subtitle"); dl.addWidget(note)
        self.lap_table = make_table(["Okr.", "Kierowca", "Czas", "S1", "S2", "Typ", "Ocena reguły", "Stint", "Gokart", "Δ tempo"], True)
        self.lap_table.itemChanged.connect(self.lap_changed); dl.addWidget(self.lap_table)
        self.correction_note = QLineEdit(); self.correction_note.setPlaceholderText("Powód następnej korekty (opcjonalnie)")
        dl.addWidget(self.correction_note)
        dl.addWidget(button("Usuń korekty wybranego okrążenia", self.clear_lap_override))
        self.review_tabs.addTab(detail, "Okrążenia i korekty")
        context = QWidget(); context_layout = QVBoxLayout(context)
        context_note = QLabel("Oś czasu = suma okrążeń od wspólnego startu. Korekta przesuwa zespół o podaną liczbę sekund. Jeśli dane są niepełne, wspólne tempo może być niedostępne.")
        context_note.setWordWrap(True); context_note.setObjectName("subtitle"); context_layout.addWidget(context_note)
        options_row = QHBoxLayout(); options_row.addWidget(QLabel("Okno porównania (min):"))
        self.window_minutes = self.spin(1, 60, 5); options_row.addWidget(self.window_minutes)
        self.exclude_after = QCheckBox("Pomiń pierwsze okrążenie po zmianie"); options_row.addWidget(self.exclude_after); options_row.addStretch(); context_layout.addLayout(options_row)
        context_layout.addWidget(QLabel("Korekta czasu startu zespołów (sekundy; 0 = wspólny start):"))
        self.offset_table = make_table(["Zespół", "Korekta (s)"], True); self.offset_table.setMaximumHeight(160); context_layout.addWidget(self.offset_table)
        context_layout.addWidget(QLabel("Zdarzenia w czasie wyścigu (minuty od startu):"))
        self.events_table = make_table(["Od (min)", "Do (min)", "Opis: flaga, pogoda, incydent…", "Wyłącz? tak/nie"], True)
        context_layout.addWidget(self.events_table)
        event_buttons = QHBoxLayout(); event_buttons.addWidget(button("+ Dodaj zdarzenie", lambda: self.events_table.insertRow(self.events_table.rowCount())))
        event_buttons.addWidget(button("Usuń zaznaczone zdarzenie", lambda: self.remove_row(self.events_table))); event_buttons.addStretch(); context_layout.addLayout(event_buttons)
        self.review_tabs.addTab(context, "Warunki i synchronizacja")
        sensitivity_page = QWidget(); sensitivity_layout = QVBoxLayout(sensitivity_page)
        sensitivity_note = QLabel("Opcjonalnie wyłącz wybrane stinty z modelu i porównań, aby sprawdzić wrażliwość wyników. Zespół musi mieć dokładnie taką nazwę jak w tabeli zespołów.")
        self.all_stints = QCheckBox("Pełne przeliczenie stintów i przedziały jackknife")
        self.all_stints.setChecked(True)
        self.all_stints.setToolTip("Wyłączenie uruchamia szybszy wariant z orientacyjnymi przedziałami i próbą do sześciu stintów.")
        sensitivity_layout.addWidget(self.all_stints)
        sensitivity_note.setWordWrap(True); sensitivity_note.setObjectName("subtitle"); sensitivity_layout.addWidget(sensitivity_note)
        self.excluded_stints_table = make_table(["Zespół", "Numer stintu"], True); sensitivity_layout.addWidget(self.excluded_stints_table)
        sensitivity_buttons = QHBoxLayout(); sensitivity_buttons.addWidget(button("+ Wyłącz stint", lambda: self.excluded_stints_table.insertRow(self.excluded_stints_table.rowCount())))
        sensitivity_buttons.addWidget(button("Usuń wykluczenie", lambda: self.remove_row(self.excluded_stints_table))); sensitivity_buttons.addStretch(); sensitivity_layout.addLayout(sensitivity_buttons)
        self.review_tabs.addTab(sensitivity_page, "Wykluczenia stintów")

    def make_results(self):
        page = QWidget(); box = QVBoxLayout(page); box.setContentsMargins(0, 0, 0, 0); box.setSpacing(10)
        self.stack.addWidget(page)
        self.result_searchbar = QWidget(); search = QHBoxLayout(self.result_searchbar); search.setContentsMargins(0, 0, 0, 0)
        search.addWidget(QLabel("Filtr wyników:")); self.result_filter = QLineEdit()
        self.result_filter.setPlaceholderText("Wpisz zespół, kierowcę, stint lub gokart"); self.result_filter.textChanged.connect(self.apply_result_filter)
        search.addWidget(self.result_filter); search.addWidget(button("Wyczyść filtry tabeli", self.clear_current_filters)); box.addWidget(self.result_searchbar)
        self.calculation_status = QLabel(); self.calculation_status.setObjectName("subtitle"); self.calculation_status.hide()
        box.addWidget(self.calculation_status)
        self.result_tabs = QTabWidget()
        self.driver_table = make_table(["Kierowca", "Stinty", "Gokarty", "Okr.", "W tempie", "Najlepszy", "Mediana", "Średnia", "IQR", "Próba"])
        self.stint_table = make_table(["Zespół", "Stint", "Kierowca", "Gokart", "Zakres okr.", "Okr.", "W tempie", "Najlepszy", "Mediana", "Średnia", "IQR", "Próba"])
        self.kart_table = make_table(["Gokart", "Stinty", "Kierowcy", "Okr.", "W tempie", "Najlepszy", "Mediana", "Średnia", "IQR", "Próba"])
        self.result_tabs.addTab(self.driver_table, "Kierowcy · event"); self.result_tabs.addTab(self.stint_table, "Kierowcy · stint"); self.result_tabs.addTab(self.kart_table, "Gokarty")
        self.result_tabs.addTab(self.make_comparison_tab(), "Porównanie kierowcy")
        for table in (self.driver_table, self.stint_table, self.kart_table, self.compare_table):
            table.sortedByUser.connect(lambda: self.apply_result_filter(self.result_filter.text()))
        self.lap_panel = LapPanel()
        self.lap_panel.activated.connect(self.focus_quality_lap)
        self.result_tabs.addTab(self.lap_panel, "Tempo na okrążeniach")
        self.adjusted_driver_table = make_table(["Kierowca", "Efekt s/okr.", "Od (orient.)", "Do (orient.)", "Czułość", "Stinty", "Gokarty", "Okr.", "Ocena danych", "Zakres okien (min)"])
        self.adjusted_kart_table = make_table(["Gokart", "Efekt s/okr.", "Od (orient.)", "Do (orient.)", "Czułość", "Stinty", "Kierowcy", "Okr.", "Ocena danych", "Zakres okien (min)"])
        self.adjusted_stint_table = make_table(["Zespół", "Stint", "Kierowca", "Gokart", "Okno od–do", "Okr.", "Surowy", "Wpływ czasu", "Wpływ gokarta", "Tempo skorygowane", "Klasa masy", "Wpływ balastu"])
        self.match_table = make_table(["Kierowca", "Gokart", "Zespół", "Stint", "Okr.", "Zakres", "Czas od–do", "Surowa mediana", "Koniec − początek", "3 okr. w tempie od", "Klasa masy"])
        self.sector_table = make_table(["Kierowca", "Gokart", "Zespół", "Stint", "Poprawne sektory", "Mediana S1", "Mediana S2"])
        self.result_tabs.addTab(self.adjusted_driver_table, "Kierowcy · skorygowane")
        self.result_tabs.addTab(self.adjusted_kart_table, "Gokarty · skorygowane")
        self.result_tabs.addTab(self.adjusted_stint_table, "Stinty · skorygowane")
        self.result_tabs.addTab(self.match_table, "Porównania stintów")
        self.result_tabs.addTab(self.sector_table, "Sektory · surowe")
        for table in (self.adjusted_driver_table, self.adjusted_kart_table, self.adjusted_stint_table, self.match_table, self.sector_table):
            table.sortedByUser.connect(lambda: self.apply_result_filter(self.result_filter.text()))
        trend_page = QWidget(); trend_layout = QVBoxLayout(trend_page)
        trend_note = QLabel("Szacowane wspólne tempo w kolejnych oknach; nie określa przyczyny zmian. Zdarzenia zaznaczono przerywanymi liniami; ich opisy znajdują się w Jakości modelu.")
        trend_note.setWordWrap(True); trend_note.setObjectName("subtitle"); trend_layout.addWidget(trend_note)
        self.trend_chart = QChartView(); self.trend_chart.setRenderHint(QPainter.RenderHint.Antialiasing); trend_layout.addWidget(self.trend_chart)
        self.result_tabs.addTab(trend_page, "Wspólne tempo")
        self.model_info = QTextEdit(); self.model_info.setReadOnly(True); self.result_tabs.addTab(self.model_info, "Jakość modelu")
        history = QWidget(); history_layout = QVBoxLayout(history)
        history_note = QLabel("Historia przelicza każdy zapisany event osobno. Wyniki są względne dla danego wydarzenia; ten sam numer gokarta lub nazwisko nie potwierdza tożsamości między eventami.")
        history_note.setWordWrap(True); history_note.setObjectName("subtitle"); history_layout.addWidget(history_note)
        history_actions = QHBoxLayout(); history_actions.addWidget(button("Dodaj wydarzenia .top1db", self.choose_history))
        history_actions.addWidget(button("Przelicz historię", self.start_history)); history_actions.addWidget(button("Wyczyść listę", self.clear_history)); history_actions.addStretch(); history_layout.addLayout(history_actions)
        self.history_status = QLabel("Nie dodano wydarzeń historycznych."); self.history_status.setWordWrap(True); self.history_status.setObjectName("subtitle"); history_layout.addWidget(self.history_status)
        self.history_table = make_table(["Wydarzenie", "Typ", "Kierowca / gokart", "Punkt odniesienia", "Efekt s/okr.", "Od (orient.)", "Do (orient.)", "Stinty", "Ocena danych", "Plik"])
        self.history_table.sortedByUser.connect(lambda: self.apply_result_filter(self.result_filter.text())); history_layout.addWidget(self.history_table)
        self.result_tabs.addTab(history, "Historia wydarzeń")
        self.build_result_sidebar(box)

    def build_result_sidebar(self, box):
        descriptions = [
            "Surowe czasy każdego kierowcy w całym wydarzeniu. W tempie obejmuje okrążenia oznaczone jako normalne.",
            "Surowe czasy kierowców w poszczególnych stintach, zespołach i gokartach.",
            "Surowe czasy pogrupowane według gokarta. Różnice mogą wynikać także z kierowców i warunków.",
            "Porównanie surowego tempa tego samego kierowcy w zespołach i gokartach.",
            "Wybierz zakres pomiarów i kliknij punkt, aby otworzyć źródło, sąsiednie okrążenia i ocenę.",
            "Różnice między kierowcami po uwzględnieniu gokarta, fazy wyścigu i dostępnej korekty balastu. Prawy przycisk na wierszu zmienia punkt odniesienia.",
            "Różnice między gokartami po uwzględnieniu kierowcy, fazy wyścigu i dostępnej korekty balastu. Prawy przycisk na wierszu zmienia punkt odniesienia.",
            "Kolejne kolumny pokazują, o ile faza wyścigu, gokart i klasa masy zmieniły oszacowanie tempa stintu.",
            "Surowe porównanie stintów, w tym różnica końca i początku oraz opisowy wskaźnik dojścia do tempa.",
            "Surowe mediany sektorów dla okrążeń z poprawnymi oboma sektorami; bez korekty warunków.",
            "Szacowane wspólne zmiany tempa w czasie. Zdarzenia zaznaczono liniami; nie wskazują przyczyn zmian.",
            "Założenia i diagnostyka modelu, źródła niepewności oraz lista pominiętych danych.",
            "Każde zapisane wydarzenie jest przeliczane osobno z jego ustawieniami; wyniki nie tworzą wspólnego rankingu.",
        ]
        categories = ["Kierowcy", "Kierowcy", "Gokarty", "Kierowcy", "Inne", "Kierowcy", "Gokarty", "Inne", "Inne", "Inne", "Inne", "Inne", "Inne"]
        categories[7] = categories[8] = "Stinty"
        categories[12] = "Historia"
        self.overview_btn = button("Przegląd", lambda: self.go_result("overview"))
        self.quality_btn = button("Jakość danych", lambda: self.go_result("quality"))
        for nav_button in (self.overview_btn, self.quality_btn):
            nav_button.setObjectName("navButton"); nav_button.setCheckable(True)
            self.sidebar_layout.addWidget(nav_button)
        self.result_sidebar = QTreeWidget(); self.result_sidebar.setObjectName("resultSidebar"); self.result_sidebar.setHeaderHidden(True)
        self.sidebar_layout.addWidget(self.result_sidebar, 1)
        self.result_pages = QStackedWidget(); box.addWidget(self.result_pages, 1)
        self.overview = EventDashboard()
        self.overview.navigate.connect(self.go_result)
        self.overview.focusLap.connect(self.focus_quality_lap)
        self.overview.referenceChanged.connect(self.choose_reference)
        self.overview.categoryChanged.connect(self.refresh_overview_effects)
        self.result_pages.addWidget(self.overview)
        self.quality = QualityPage()
        self.quality.reviewRequested.connect(self.review_lap)
        self.quality.correctionRequested.connect(self.edit_source_lap)
        self.result_pages.addWidget(self.quality)
        self.result_items = {}
        groups = {}
        for name in ("Kierowcy", "Gokarty", "Stinty", "Inne", "Historia"):
            group = QTreeWidgetItem([name]); self.result_sidebar.addTopLevelItem(group); groups[name] = group
        definitions = {
            "Stinty": "Liczba stintów z danymi danej osoby lub gokarta.",
            "Gokarty": "Gokarty używane przez kierowcę lub ich liczba w analizie skorygowanej.",
            "Kierowcy": "Liczba kierowców przypisanych do gokarta.",
            "Okr.": "Liczba okrążeń uwzględnionych w danym wierszu.",
            "W tempie": "Liczba okrążeń oznaczonych jako normalne, użytych do statystyk tempa.",
            "Najlepszy": "Najszybsze okrążenie spośród okrążeń w tempie.",
            "Mediana": "Środkowy czas okrążenia w tempie po uporządkowaniu wyników.",
            "Średnia": "Średnia arytmetyczna czasów okrążeń w tempie.",
            "IQR": "Różnica 75. i 25. percentyla: rozrzut środkowej połowy czasów. Mniej oznacza bardziej wyrównaną próbę.",
            "Próba": "Ocena, czy liczba okrążeń w tempie osiąga ustawiony próg minimalny.",
            "Efekt s/okr.": "Szacowana różnica sekund na okrążenie względem wybranego punktu odniesienia.",
            "Od (orient.)": "Dolna granica orientacyjnego przedziału różnicy względem punktu odniesienia.",
            "Do (orient.)": "Górna granica orientacyjnego przedziału różnicy względem punktu odniesienia.",
            "Czułość": "Największa zmiana po opuszczeniu jednego ze sprawdzonych stintów. Liczbę udanych przeliczeń podaje Jakość modelu.",
            "Ocena danych": "Informacja, czy liczba stintów i porównań pozwala pokazać oszacowanie.",
            "Surowy": "Mediana czasu stintów w oknach analizy przed korektą.",
            "Wpływ czasu": "Szacowany wpływ wspólnego tempa wyścigu na czas stintu.",
            "Wpływ gokarta": "Oszacowany wpływ przypisanego gokarta według modelu.",
            "Tempo skorygowane": "Mediana po odjęciu wpływu fazy wyścigu, gokarta i dostępnej korekty balastu.",
            "Klasa masy": "Wskazanie ręczne przypisuje 100 kg jednemu stintowi zespołu i 90 kg pozostałym. Znak zapytania oznacza hipotezę z tempa.",
            "Wpływ balastu": "Szacowana strata w sekundach na okrążenie. W trybie automatycznym model rozdziela korektę między możliwe stinty. Kreska oznacza brak oszacowania.",
            "Surowa mediana": "Mediana uwzględnionych okrążeń stintu, bez korekty warunków.",
            "Koniec − początek": "Mediana ostatniej jednej trzeciej minus mediana pierwszej jednej trzeciej uwzględnionych okrążeń; dodatni wynik oznacza wolniejszy koniec.",
            "3 okr. w tempie od": "Pozycja pierwszego z trzech kolejnych okrążeń nie wolniejszych niż mediana stintu + 0,30 s, liczona od pierwszego uwzględnionego okrążenia.",
            "Poprawne sektory": "Liczba okrążeń, w których oba sektory są poprawne i ich suma odpowiada czasowi okrążenia.",
            "Mediana S1": "Mediana surowych czasów pierwszego sektora dla poprawnych okrążeń.",
            "Mediana S2": "Mediana surowych czasów drugiego sektora dla poprawnych okrążeń.",
        }
        def add_page(category, name, content, description):
            wrapper = QWidget(); layout = QVBoxLayout(wrapper); layout.setContentsMargins(8, 0, 0, 0)
            heading = QLabel(name); heading.setObjectName("pageTitle"); layout.addWidget(heading)
            note = QLabel(description); note.setWordWrap(True); note.setObjectName("subtitle"); layout.addWidget(note)
            display_widget = content
            if content in (self.adjusted_driver_table, self.adjusted_kart_table):
                kind = "driver" if content is self.adjusted_driver_table else "kart"
                picker = ReferencePicker()
                picker.picked.connect(lambda group, ref, k=kind: self.choose_reference(k, group, ref))
                self.reference_pickers[kind] = picker
                reference_line = QHBoxLayout(); reference_line.addWidget(QLabel("Odniesienie")); reference_line.addWidget(picker)
                reference_line.addStretch(); layout.addLayout(reference_line)
                plot = EffectPlot()
                self.effect_views[kind] = plot
                display_widget = QTabWidget()
                display_widget.addTab(content, "Tabela")
                display_widget.addTab(scroll(plot), "Wykres z przedziałami")
                content.filtersChanged.connect(lambda k=kind: self.update_detail_effects(k))
                reference_note = QLabel("Punkt odniesienia: oczekiwanie na dane"); reference_note.setWordWrap(True); layout.addWidget(reference_note)
                if content is self.adjusted_driver_table: self.driver_reference_note = reference_note
                else: self.kart_reference_note = reference_note
            table = content if isinstance(content, PasteTable) else content.findChild(PasteTable)
            if table:
                relevant = [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())
                            if table.horizontalHeaderItem(i) and table.horizontalHeaderItem(i).text() in definitions]
                if relevant:
                    terms = QLabel("\n".join(f"{header}: {definitions[header]}" for header in relevant))
                    terms.setWordWrap(True); terms.setObjectName("subtitle"); terms.hide()
                    info = button("Wyjaśnij wskaźniki", lambda: None)
                    info.clicked.connect(lambda: terms.setVisible(not terms.isVisible()))
                    layout.addWidget(info, 0, Qt.AlignmentFlag.AlignLeft); layout.addWidget(terms)
            layout.addWidget(display_widget, 1)
            # QTabWidget.removeTab() ukrywa stronę; po przeniesieniu trzeba ją jawnie pokazać.
            content.show()
            entry = QTreeWidgetItem([name]); entry.setData(0, Qt.ItemDataRole.UserRole, self.result_pages.addWidget(wrapper)); groups[category].addChild(entry)
            self.result_items[name] = entry
        for index in range(len(descriptions)):
            name = self.result_tabs.tabText(0); content = self.result_tabs.widget(0); self.result_tabs.removeTab(0)
            add_page(categories[index], name, content, descriptions[index])
        self.ballast_page = BallastPage()
        self.ballast_page.selected.connect(self.set_heavy_stint)
        self.ballast_page.apply_correction.clicked.connect(self.change_ballast_mode)
        add_page("Stinty", "Balast 100 kg", self.ballast_page,
                 "Każdy zespół jedzie jeden stint w klasie 100 kg, o 10 kg cięższej od klasy 90 kg obowiązującej w pozostałych stintach.")
        network = QWidget()
        network_layout = QVBoxLayout(network)
        self.network_note = QLabel(); self.network_note.setWordWrap(True); network_layout.addWidget(self.network_note)
        self.network_table = make_table(["Kierowca"])
        network_layout.addWidget(self.network_table)
        add_page("Inne", "Sieć porównań", network, "Komórka podaje liczbę różnych stintów danej pary w oknach z co najmniej dwoma zespołami. Puste pole oznacza brak takiej pary.")
        options = QWidget(); options_layout = QVBoxLayout(options)
        note = QLabel("Zaznacz pozycje do wykluczenia. Ta sama nazwa kierowcy oznacza wszystkie jej wystąpienia, także w innych zespołach. Oryginalne dane pozostają bez zmian.")
        note.setWordWrap(True); options_layout.addWidget(note)
        lists = QHBoxLayout()
        for title, attr in (("Zespoły", "excluded_team_list"), ("Kierowcy", "excluded_driver_list")):
            column = QVBoxLayout(); column.addWidget(QLabel(title)); listing = QListWidget(); setattr(self, attr, listing); column.addWidget(listing); lists.addLayout(column)
        options_layout.addLayout(lists, 1); options_layout.addWidget(button("Zastosuj i przelicz", self.apply_exclusions, True))
        add_page("Inne", "Opcje analizy", options, "Wykluczenia dotyczą obliczeń tego wydarzenia i zapisują się wraz z nim.")
        self.result_sidebar.collapseAll()
        self.result_sidebar.currentItemChanged.connect(self.tree_result)
        self.result_pages.setCurrentWidget(self.overview)
        self.result_searchbar.hide()
        self.overview_btn.setChecked(True)
        self.sidebar_layout.addWidget(QLabel("Analiza offline"))
        self.result_tables = (self.driver_table, self.stint_table, self.kart_table, self.compare_table, self.adjusted_driver_table, self.adjusted_kart_table, self.adjusted_stint_table, self.match_table, self.sector_table, self.history_table, self.network_table)
        for table in self.result_tables:
            table.enable_filters()
            for col in range(table.columnCount()):
                cell = table.horizontalHeaderItem(col)
                if cell and cell.text() in definitions: cell.setToolTip(definitions[cell.text()])
        for category, table in (("driver", self.adjusted_driver_table), ("kart", self.adjusted_kart_table)):
            table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            table.customContextMenuRequested.connect(lambda pos, kind=category, target=table: self.reference_menu(kind, target, pos))

    def tree_result(self, entry, previous=None):
        if entry and entry.data(0, Qt.ItemDataRole.UserRole) is not None:
            self.result_pages.setCurrentIndex(entry.data(0, Qt.ItemDataRole.UserRole))
            self.overview_btn.setChecked(False)
            self.quality_btn.setChecked(False)
            self.result_searchbar.setVisible(self.result_pages.currentWidget().findChild(PasteTable) is not None)
            self.set_results_title()

    def set_results_title(self):
        if self.stack.currentIndex() == 5:
            current = self.result_pages.currentWidget()
            self.title.setText("Przegląd wydarzenia" if current is self.overview else
                               "Jakość danych" if current is self.quality else "Wyniki wydarzenia")

    def go_result(self, target):
        if target == "source":
            self.show_page(4)
            self.review_tabs.setCurrentIndex(1)
        elif target == "import":
            self.show_page(3)
        elif target in {"overview", "quality", "pending"}:
            if target == "pending":
                self.quality.mode.setCurrentIndex(self.quality.mode.findData("pending"))
                self.quality.search.clear()
            self.result_sidebar.setCurrentItem(None)
            self.overview_btn.setChecked(target == "overview")
            self.quality_btn.setChecked(target != "overview")
            self.result_searchbar.hide()
            self.result_pages.setCurrentWidget(self.overview if target == "overview" else self.quality)
            self.set_results_title()
        elif target in self.result_items:
            entry = self.result_items[target]
            entry.parent().setExpanded(True)
            self.result_sidebar.setCurrentItem(entry)
            self.tree_result(entry)

    def focus_quality_lap(self, team, number):
        self.go_result("quality")
        self.quality.focus_lap(team, number)

    def edit_source_lap(self, team, number):
        self.show_page(4)
        self.review_tabs.setCurrentIndex(2)
        self.team_filter.setCurrentText(team)
        for row in range(self.lap_table.rowCount()):
            if value(self.lap_table, row, 0) == str(number):
                self.lap_table.setCurrentCell(row, 5)
                self.lap_table.scrollToItem(self.lap_table.item(row, 5))
                self.lap_table.setFocus()
                break

    def update_exclusion_lists(self):
        for listing, names, selected in ((self.excluded_team_list, sorted(self.analyzed), self.excluded_teams),
                (self.excluded_driver_list, sorted({lap.driver for laps in self.analyzed.values() for lap in laps if lap.driver}), self.excluded_drivers)):
            listing.clear()
            for name in sorted(set(names) | selected):
                entry = QListWidgetItem(name); entry.setFlags(entry.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                entry.setCheckState(Qt.CheckState.Checked if name in selected else Qt.CheckState.Unchecked); listing.addItem(entry)

    def apply_exclusions(self):
        def checked(listing):
            return {listing.item(i).text() for i in range(listing.count()) if listing.item(i).checkState() == Qt.CheckState.Checked}
        previous = self.excluded_teams, self.excluded_drivers
        self.excluded_teams = checked(self.excluded_team_list); self.excluded_drivers = checked(self.excluded_driver_list)
        try:
            options = self.read_advanced_options()
            self.analysis_revision += 1
            self.refresh_results(); self.start_advanced_analysis(options)
        except (ValueError, InputError) as exc:
            self.excluded_teams, self.excluded_drivers = previous
            QMessageBox.warning(self, "Sprawdź dane", str(exc))

    def reference_menu(self, category, table, pos):
        row = table.rowAt(pos.y())
        if row < 0 or self.advanced_result is None: return
        name = value(table, row, 0)
        records = self.advanced_result.drivers if category == "driver" else self.advanced_result.karts
        record = next((r for r in records if str(r["name"]) == name), None)
        menu = QMenu(table)
        choose = menu.addAction("Ustaw jako punkt odniesienia")
        choose.setEnabled(bool(record and record["enough"]))
        group = menu.addAction("Względem średniej grupy")
        automatic = menu.addAction("Automatycznie: najlepszy wynik")
        action = menu.exec(table.viewport().mapToGlobal(pos))
        if action == choose and record and record["enough"]:
            self.choose_reference(category, False, record["name"])
        elif action == automatic or action == group:
            self.choose_reference(category, action == group, None)

    def choose_reference(self, category, group, reference):
        if group:
            self.reference_groups.add(category)
        else:
            self.reference_groups.discard(category)
        self.references[category] = reference
        self.populate_relative(category)
        self.apply_result_filter(self.result_filter.text())

    def update_detail_effects(self, category):
        if category not in self.effect_rows:
            return
        table = self.adjusted_driver_table if category == "driver" else self.adjusted_kart_table
        visible = {value(table, i, 0) for i in range(table.rowCount()) if not table.isRowHidden(i)}
        rows = [r for r in self.effect_rows[category] if str(r["name"]) in visible]
        empty = "Brak wyników w tym filtrze." if self.effect_rows[category] else "Za mało wspólnych porównań do rankingu."
        self.effect_views[category].set_rows(rows, category, empty)

    def refresh_overview_effects(self):
        kind = self.overview.category
        rows = self.effect_rows.get(kind, [])
        self.overview.effects.set_rows(rows, kind, "Za mało wspólnych porównań do rankingu.")
        self.overview.reference.set_choices(rows, kind in self.reference_groups, self.references.get(kind))

    def populate_relative(self, category):
        result = self.advanced_result
        if result is None:
            return
        group = category in self.reference_groups
        chosen = self.references.get(category)
        reference, rows = comparison_rows(result, category, chosen, group)
        invalid = chosen is not None and not group and reference != chosen
        if invalid:
            self.references[category] = None
        self.effect_rows[category] = rows
        self.reference_pickers[category].set_choices(rows, group, self.references[category])
        table = self.adjusted_driver_table if category == "driver" else self.adjusted_kart_table
        note = self.driver_reference_note if category == "driver" else self.kart_reference_note
        if not any(r["enough"] for r in rows):
            text = "Za mało wspólnych porównań do rankingu."
        elif group:
            text = "Zero = średni efekt w grupie tego wydarzenia. Każdy oceniany uczestnik ma równą wagę w definicji zera."
        else:
            mode = "wybrany" if self.references[category] is not None else "najlepszy dostępny wynik"
            text = f"Zero = {reference} ({mode})."
        if invalid:
            text = "Poprzednie odniesienie jest niedostępne. " + text
        if result.ballast:
            if result.ballast.status == "fitted":
                text += f" Korekta klasy 100 kg wynosi {result.ballast.seconds:.3f} s/okr."
            elif result.ballast.status == "disabled":
                text += " Korekta balastu wyłączona dla tego wyścigu."
            else:
                text += " Dla tego porównania brak dodatniej korekty balastu."
        note.setText(text)
        minutes = result.diagnostics["window_minutes"]
        fill(table, [[r["name"], signed(r["effect"]), signed(r["low"]), signed(r["high"]), signed(r["sensitivity"]),
                      r["stints"], r["counterparts"], r["laps"], "Punkt odniesienia" if r["is_reference"] else
                      "Brak przedziału" if r["enough"] and r["low"] is None else "Dostępna" if r["enough"] else "Mało porównań",
                      f"{r['first_window']*minutes}–{(r['last_window']+1)*minutes}"] for r in rows])
        self.update_detail_effects(category)
        if category == self.overview.category:
            self.refresh_overview_effects()

    def make_comparison_tab(self):
        w = QWidget(); layout = QVBoxLayout(w)
        text = QLabel("Tempo tego samego kierowcy w poszczególnych zespołach i gokartach. Warunki toru oraz moment wyścigu mogą wpływać na wynik.")
        text.setWordWrap(True); text.setObjectName("subtitle"); layout.addWidget(text)
        self.compare_table = make_table(["Kierowca", "Zespół", "Stint", "Gokart", "Okr.", "W tempie", "Mediana", "IQR", "Próba"]); layout.addWidget(self.compare_table)
        return w

    @staticmethod
    def spin(a, b, v):
        s = QSpinBox(); s.setRange(a, b); s.setValue(v); return s
    @staticmethod
    def remove_row(table):
        if table.currentRow() >= 0: table.removeRow(table.currentRow())

    def show_page(self, index):
        self.stack.setCurrentIndex(index)
        labels = ["START", "01 / ZESPOŁY", "02 / GOKARTY", "03 / PLIKI MHT", "04 / KONTROLA", "05 / WYNIKI"]
        self.step_label.setText(labels[index]); self.back_btn.setEnabled(index > 0)
        self.step_label.setVisible(index != 5)
        self.sidebar_container.setVisible(index == 5)
        self.workspace.setObjectName("resultsWorkspace" if index == 5 else "workspace")
        self.workspace.style().unpolish(self.workspace); self.workspace.style().polish(self.workspace)
        self.workspace.layout().setContentsMargins(*( (0, 0, 0, 0) if index == 5 else (15, 11, 15, 12) ))
        self.back_btn.setText("← Dane i korekty" if index == 5 else "← Wstecz")
        if index == 5:
            self.set_results_title()
        else:
            self.title.setText("TOP1  /  Analiza offline")
            self.caption.setText("Wprowadź dane wyścigu i przeanalizuj tempo po zakończeniu zawodów.")
        self.next_btn.setVisible(index < 5); self.next_btn.setText("Zobacz wyniki →" if index == 4 else "Dalej →")

    def back(self): self.show_page(max(0, self.stack.currentIndex()-1))

    def forward(self):
        index = self.stack.currentIndex()
        try:
            if index == 0 and not self.endurance.isChecked(): raise InputError("Tryb klasycznych wyścigów jest jeszcze niedostępny. Włącz Endurance.")
            if index == 1: self.read_teams()
            if index == 2:
                self.rotation = reconstruct(self.read_teams(), self.read_sequence())
                self.ref_label.setText(f"Rozpoznano zespół: {self.rotation.reference.name}")
                self.refresh_import_table()
            if index == 3:
                if self.worker: raise InputError("Poczekaj na zakończenie importu.")
                if not self.sources: raise InputError("Dodaj przynajmniej jeden plik MHT.")
                valid = [x for x in self.source_teams if x]
                if len(valid) != len(self.sources): raise InputError("Przypisz każdy plik do zespołu.")
                if len(valid) != len(set(valid)): raise InputError("Każdy zespół może mieć tylko jeden plik MHT.")
                if not self.refresh_review(): return
            if index == 4:
                if not self.refresh_review(): return
                options = self.read_advanced_options(); self.update_exclusion_lists()
                self.refresh_results()
                self.start_advanced_analysis(options)
            self.show_page(index+1)
        except (ValueError, InputError) as exc: QMessageBox.warning(self, "Sprawdź dane", str(exc))

    def read_teams(self):
        teams = []
        for r in range(self.teams_table.rowCount()):
            vals = [value(self.teams_table, r, c) for c in range(3)]
            if not any(vals): continue
            try: teams.append(Team(vals[0], int(vals[1]), int(vals[2])))
            except ValueError: raise InputError(f"Wiersz {r+1}: uzupełnij nazwę i numery całkowite.")
        # Walidacja niezależna od sekwencji.
        if not teams: raise InputError("Dodaj przynajmniej jeden zespół.")
        if any(not t.name or t.number <= 0 or t.last_kart <= 0 for t in teams): raise InputError("Wszystkie pola zespołów są wymagane i numery muszą być dodatnie.")
        for vals, label in (([t.number for t in teams], "Numery zespołów"), ([t.last_kart for t in teams], "Gokarty końcowe"), ([t.name.casefold() for t in teams], "Nazwy zespołów")):
            if len(vals) != len(set(vals)): raise InputError(f"{label} muszą być unikalne.")
        return teams

    def read_sequence(self):
        vals = [value(self.sequence_table, r, 0) for r in range(self.sequence_table.rowCount())]
        nonempty = [i for i, v in enumerate(vals) if v]
        if nonempty and any(not vals[i] for i in range(nonempty[-1] + 1)):
            raise InputError("Lista gokartów ma pusty wiersz między stintami. Uzupełnij go lub usuń.")
        vals = [v for v in vals if v]
        try: return [int(v) for v in vals]
        except ValueError: raise InputError("Numery gokartów muszą być liczbami całkowitymi.")

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Wybierz pliki", "", "Archiwa MHT (*.mht *.mhtml)")
        if paths: self.import_paths(paths)

    def import_paths(self, paths):
        if self.worker: return
        self.import_status.setText(f"Odczytywanie plików: {len(paths)}…")
        self.select_button.setEnabled(False); self.drop.setEnabled(False)
        self.back_btn.setEnabled(False); self.next_btn.setEnabled(False)
        self.import_revision += 1
        revision = self.import_revision
        self.worker = ImportWorker(paths)
        self.worker.signals.done.connect(lambda sources, errors: self.import_done(sources, errors, revision))
        self.thread_pool.start(self.worker)

    def import_done(self, imported, errors, revision=None):
        if revision is not None and revision != self.import_revision:
            return
        teams = self.read_teams()
        for src in imported:
            match = next((t.name for t in teams if t.name.casefold() == src.team_name.casefold()), "")
            self.sources.append(src); self.source_teams.append(match)
        self.worker = None; self.select_button.setEnabled(True); self.drop.setEnabled(True)
        self.back_btn.setEnabled(True); self.next_btn.setEnabled(True)
        self.import_status.setText(f"Wczytano plików: {len(self.sources)}. W razie potrzeby wybierz zespół w tabeli.")
        self.refresh_import_table()
        if errors: QMessageBox.warning(self, "Niektóre pliki nie zostały wczytane", "\n".join(errors))

    def remove_source(self):
        r = self.import_table.currentRow()
        if r >= 0:
            source_index = self.import_table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            self.sources.pop(source_index); self.source_teams.pop(source_index); self.refresh_import_table()

    def refresh_import_table(self):
        teams = self.read_teams()
        self.import_table.setRowCount(len(self.sources))
        for r, src in enumerate(self.sources):
            for c, v in ((0, src.name), (1, src.team_name or "Nie rozpoznano"), (3, len(src.laps)), (4, len(source_diagnostics(src)[0]))):
                cell = item(v)
                if c == 0: cell.setData(Qt.ItemDataRole.UserRole, r)
                self.import_table.setItem(r, c, cell)
            combo = QComboBox(); combo.addItem("— wybierz —", "")
            for team in teams: combo.addItem(team.name, team.name)
            selected = combo.findData(self.source_teams[r]); combo.setCurrentIndex(max(0, selected))
            self.import_table.setItem(r, 2, item(combo.currentText()))
            combo.currentIndexChanged.connect(lambda _, source=src, box=combo: self.set_source_team(source, box))
            self.import_table.setCellWidget(r, 2, combo)
        self.import_table.apply_sort()

    def set_source_team(self, source, combo):
        index = next((i for i, current in enumerate(self.sources) if current is source), None)
        if index is None: return
        self.source_teams[index] = combo.currentData()
        for row in range(self.import_table.rowCount()):
            if self.import_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == index:
                self.import_table.item(row, 2).setText(combo.currentText())
                break

    def refresh_review(self):
        if self.pit_min.value() >= self.pit_max.value() or self.change_min.value() >= self.change_max.value() or self.pit_max.value() > self.change_min.value():
            QMessageBox.warning(self, "Progi", "Sprawdź kolejność i brak nakładania zakresów pit stopu i zmiany."); return False
        self.settings.pit_min_ms = self.pit_min.value()*1000; self.settings.pit_max_ms = self.pit_max.value()*1000
        self.settings.change_min_ms = self.change_min.value()*1000; self.settings.change_max_ms = self.change_max.value()*1000
        self.rotation = reconstruct(self.read_teams(), self.read_sequence())
        self.analysis_revision += 1
        team_names = {t.name for t in self.rotation.teams}
        warnings = list(self.rotation.warnings)
        information = []
        missing = team_names - set(self.source_teams)
        if missing: warnings.append("Brak MHT: " + ", ".join(sorted(missing)) + ". Wyniki są częściowe.")
        self.analyzed = {}
        for src, name in zip(self.sources, self.source_teams):
            team = next((t for t in self.rotation.teams if t.name == name), None)
            if not team: continue
            per_lap = self.overrides.get(str(team.number), {})
            laps, issues = classify(src.laps, self.settings, per_lap)
            karts = list(self.rotation.rows[team.number])
            for i, kart in self.kart_overrides.get(str(team.number), {}).items():
                if 0 <= int(i)-1 < len(karts): karts[int(i)-1] = kart
            issues += assign_karts(laps, karts, per_lap)
            self.analyzed[name] = laps
            source_warnings, source_information = source_diagnostics(src)
            warnings += [f"{name} / {x}" for x in source_warnings + issues]
            information += [f"{name} / {x}" for x in source_information]
        self._building = True
        self.rotation_table.setColumnCount(self.rotation.stints+1)
        self.rotation_table.setHorizontalHeaderLabels(["Zespół"] + [f"Stint {i+1}" for i in range(self.rotation.stints)])
        rows = []
        for team in self.rotation.teams:
            row = [team.name]
            for i, kart in enumerate(self.rotation.rows[team.number], 1):
                row.append(self.kart_overrides.get(str(team.number), {}).get(str(i), kart))
            rows.append(row)
        fill(self.rotation_table, rows, True)
        for r in range(len(rows)): self.rotation_table.item(r, 0).setFlags(self.rotation_table.item(r, 0).flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.update_offset_table()
        previous = self.team_filter.currentText(); self.team_filter.clear(); self.team_filter.addItems(list(self.analyzed))
        if previous in self.analyzed: self.team_filter.setCurrentText(previous)
        self._building = False
        warning_section = "\n\n".join("• " + x for x in warnings) if warnings else "Brak uwag wymagających sprawdzenia."
        info_section = "\n\n".join("• " + x for x in information) if information else "Brak dodatkowych informacji."
        self.warning_text.setPlainText(f"DO SPRAWDZENIA ({len(warnings)})\n\n{warning_section}\n\nINFORMACJE — NIEKRYTYCZNE ({len(information)})\n\n{info_section}")
        self.fill_laps()
        return True

    def update_offset_table(self):
        previous = dict(self.saved_offsets)
        for r in range(self.offset_table.rowCount()):
            previous[value(self.offset_table, r, 0)] = value(self.offset_table, r, 1)
        fill(self.offset_table, [[t.name, previous.get(t.name, "0")] for t in self.rotation.teams], True)
        for r in range(self.offset_table.rowCount()):
            cell = self.offset_table.item(r, 0); cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)

    def read_advanced_options(self):
        offsets = {}
        for r in range(self.offset_table.rowCount()):
            name, raw = value(self.offset_table, r, 0), value(self.offset_table, r, 1)
            try: number = float(raw.replace(",", ".") or "0")
            except ValueError: raise InputError(f"Nieprawidłowa korekta czasu zespołu {name}.")
            if not math.isfinite(number): raise InputError(f"Nieprawidłowa korekta czasu zespołu {name}.")
            offsets[name] = number
        events = []
        for r in range(self.events_table.rowCount()):
            vals = [value(self.events_table, r, c) for c in range(4)]
            if not any(vals): continue
            try: start, end = float(vals[0].replace(",", ".")), float(vals[1].replace(",", "."))
            except ValueError: raise InputError(f"Zdarzenie {r+1}: podaj początek i koniec w minutach.")
            if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
                raise InputError(f"Zdarzenie {r+1}: podaj poprawny dodatni przedział czasu.")
            yesno = vals[3].strip().casefold()
            if yesno not in ("", "tak", "nie", "1", "0"):
                raise InputError(f"Zdarzenie {r+1}: w kolumnie wykluczenia wpisz tak lub nie.")
            events.append({"start_minutes": start, "end_minutes": end, "label": vals[2], "exclude": yesno in ("tak", "1")})
        excluded_stints = []
        valid_teams = {t.name for t in self.read_teams()}
        for r in range(self.excluded_stints_table.rowCount()):
            name, number = value(self.excluded_stints_table, r, 0), value(self.excluded_stints_table, r, 1)
            if not name and not number: continue
            try: stint = int(number)
            except ValueError: raise InputError(f"Wykluczenie {r+1}: podaj dodatni numer stintu.")
            if name not in valid_teams or stint <= 0 or (self.rotation and stint > self.rotation.stints):
                raise InputError(f"Wykluczenie {r+1}: podaj istniejący zespół i numer stintu.")
            excluded_stints.append({"team": name, "stint": stint})
        return {"window_minutes": self.window_minutes.value(), "offsets": offsets, "events": events,
                "exclude_first_after_change": self.exclude_after.isChecked(), "excluded_stints": excluded_stints,
                "excluded_teams": sorted(self.excluded_teams), "excluded_drivers": sorted(self.excluded_drivers),
                "all_stints": self.all_stints.isChecked(), "apply_ballast": self.ballast_page.apply_correction.isChecked()}

    def rotation_changed(self, cell):
        if self._building or not self.rotation or cell.column() == 0: return
        team = next((t for t in self.rotation.teams if t.name == value(self.rotation_table, cell.row(), 0)), None)
        if team is None: return
        try:
            val = int(cell.text()) if cell.text().strip() else None
            if val is not None and val <= 0: raise ValueError()
        except ValueError:
            QMessageBox.warning(self, "Gokart", "Wpisz dodatni numer lub pozostaw puste pole."); self.refresh_review(); return
        stint = cell.column()
        before = self.kart_overrides.get(str(team.number), {}).get(str(stint), self.rotation.rows[team.number][stint-1])
        self.audit_change(team.name, "Gokart stintu", before, val, stint=stint)
        self.kart_overrides.setdefault(str(team.number), {})[str(stint)] = val
        self.refresh_review()

    def clear_kart_override(self):
        row, col = self.rotation_table.currentRow(), self.rotation_table.currentColumn()
        if self.rotation and 0 <= row < len(self.rotation.teams) and col > 0:
            team = next((t for t in self.rotation.teams if t.name == value(self.rotation_table, row, 0)), None)
            if team is None: return
            changes = self.kart_overrides.get(str(team.number), {})
            if str(col) in changes:
                self.audit_change(team.name, "Przywrócenie rotacji", changes[str(col)], self.rotation.rows[team.number][col-1], stint=col)
                changes.pop(str(col))
            self.refresh_review()

    def fill_laps(self):
        if self._building: return
        rows = []
        for lap in self.analyzed.get(self.team_filter.currentText(), []):
            delta = None if lap.baseline_ms is None else f"{(lap.time_ms-lap.baseline_ms)/1000:+.3f} s"
            rows.append([lap.number, lap.driver, seconds(lap.time_ms), seconds(lap.sector1_ms), seconds(lap.sector2_ms), lap.kind, lap.confidence, lap.stint, lap.kart, delta])
        fill(self.lap_table, rows, True)
        for r in range(self.lap_table.rowCount()):
            for c in (0, 2, 3, 4, 6, 9):
                it = self.lap_table.item(r, c); it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)

    def lap_changed(self, cell):
        if self._building or cell.column() not in (1, 5, 7, 8): return
        name = self.team_filter.currentText(); team = next((t for t in self.rotation.teams if t.name == name), None)
        if not team: return
        lap_number = value(self.lap_table, cell.row(), 0); raw = cell.text().strip()
        keys = {1: "driver", 5: "kind", 7: "stint", 8: "kart"}; key = keys[cell.column()]
        try:
            if key == "kind" and raw not in {"normal", "start", "pit", "change", "suspicious"}: raise ValueError("Nieznany typ okrążenia.")
            if key == "driver" and not raw: raise ValueError("Kierowca nie może być pusty.")
            if key in {"stint", "kart"}:
                raw = int(raw) if raw else None
                if key == "stint" and raw is None: raise ValueError("Stint musi być dodatnią liczbą.")
                if raw is not None and raw <= 0: raise ValueError("Wpisz dodatnią liczbę.")
            original = next(l for l in self.analyzed[name] if l.number == int(lap_number))
            self.audit_change(name, {"driver": "Kierowca", "kind": "Typ", "stint": "Stint", "kart": "Gokart"}[key],
                              getattr(original, key), raw, lap=int(lap_number), note=self.correction_note.text().strip())
            self.correction_note.clear()
            self.overrides.setdefault(str(team.number), {}).setdefault(lap_number, {})[key] = raw
            self.refresh_review()
        except ValueError as exc:
            QMessageBox.warning(self, "Korekta", str(exc)); self.fill_laps()

    def clear_lap_override(self):
        row = self.lap_table.currentRow()
        if row < 0: return
        team = next((t for t in self.rotation.teams if t.name == self.team_filter.currentText()), None)
        if team:
            number = value(self.lap_table, row, 0)
            previous = self.overrides.get(str(team.number), {}).pop(number, None)
            if previous:
                self.audit_change(team.name, "Usunięcie korekt", previous, "automatycznie", lap=int(number),
                                  note=self.correction_note.text().strip())
                self.correction_note.clear()
            self.refresh_review()

    def source_for(self, team):
        return next((src for src, name in zip(self.sources, self.source_teams) if name == team), None)

    def audit_change(self, team, field, before, after, *, lap=None, stint=None, note=""):
        source = self.source_for(team)
        entry = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "team": team, "field": field,
                 "before": before, "after": after, "note": note}
        if source:
            entry.update(source=source.name, source_id=source.fingerprint)
        if lap is not None:
            entry["lap"] = lap
        if stint is not None:
            entry["stint"] = stint
        self.audit.append(entry)
        return entry["at"]

    def review_lap(self, team, number, status, note):
        source = self.source_for(team)
        if self.advanced_result is None or source is None or status not in {"", *REVIEW_LABELS}:
            return
        try:
            options = self.read_advanced_options()
        except ValueError as exc:
            QMessageBox.warning(self, "Ocena okrążenia", str(exc))
            return
        records = self.lap_reviews.setdefault(source.fingerprint, {})
        key = str(number)
        previous = records.get(key, {})
        if previous.get("status", "") == status and previous.get("note", "") == note:
            return
        at = self.audit_change(team, "Ocena okrążenia", REVIEW_LABELS.get(previous.get("status"), "brak"),
                               REVIEW_LABELS.get(status, "brak"), lap=number, note=note)
        decision = next(d for d in self.advanced_result.decisions if d.key == (team, number))
        evidence = {"detector": DETECTOR_VERSION, "signals": decision.signals, "source_time_ms": decision.lap.time_ms,
                    "local_median_ms": decision.local_median_ms, "neighbours": decision.neighbours,
                    "view": self.quality.mode.currentData(), "in_control_sample": decision.key in self.quality.sample,
                    "in_model": decision.in_model, "window_minutes": options["window_minutes"]}
        self.audit[-1]["evidence"] = evidence
        if status:
            records[key] = {"status": status, "at": at, "note": note, "evidence": evidence}
        else:
            records.pop(key, None)
        self.start_advanced_analysis(options)

    def change_ballast_mode(self, enabled):
        try:
            options = self.read_advanced_options()
        except ValueError as exc:
            self.ballast_page.apply_correction.setChecked(not enabled)
            QMessageBox.warning(self, "Korekta balastu", str(exc))
            return
        self.start_advanced_analysis(options)

    def set_heavy_stint(self, name, number):
        if self.advanced_result is None or self.rotation is None:
            return
        team = next((t for t in self.rotation.teams if t.name == name), None)
        if team is None or (number is not None and not 1 <= number <= self.rotation.stints):
            return
        key = str(team.number)
        previous = self.ballast_overrides.get(key)
        if previous == number:
            return
        try:
            options = self.read_advanced_options()
        except ValueError as exc:
            self.ballast_page.set_result(self.advanced_result.ballast)
            QMessageBox.warning(self, "Stint 100 kg", str(exc))
            return
        if number is None:
            self.ballast_overrides.pop(key, None)
        else:
            self.ballast_overrides[key] = number
        self.audit_change(name, "Stint 100 kg", previous or "Automatycznie", number or "Automatycznie")
        self.start_advanced_analysis(options)

    @staticmethod
    def metric_values(m):
        return [m["laps"], m["valid"], seconds(m["best"]), seconds(m["median"]), seconds(m["mean"]), seconds(m["iqr"]), "OK" if m["enough"] else "Mała próba"]

    def refresh_results(self):
        active = {team: [lap for lap in laps if lap.driver not in self.excluded_drivers]
                  for team, laps in self.analyzed.items() if team not in self.excluded_teams}
        rows = []
        for key, m in grouped(active, "driver", self.settings.min_laps): rows.append([*key, m["stints"], ", ".join(map(str, m["karts"])) or "—", *self.metric_values(m)])
        fill(self.driver_table, rows)
        rows = []; comp = []
        for key, m in grouped(active, "stint", self.settings.min_laps):
            team, stint, driver, kart = key
            rows.append([team, stint, driver, kart, f"{m['first']}–{m['last']}", *self.metric_values(m)])
            comp.append([driver, team, stint, kart, m["laps"], m["valid"], seconds(m["median"]), seconds(m["iqr"]), "OK" if m["enough"] else "Mała próba"])
        fill(self.stint_table, rows); fill(self.compare_table, comp)
        rows = []
        for key, m in grouped(active, "kart", self.settings.min_laps): rows.append([key[0] if key[0] is not None else "Nieznany", m["stints"], m["drivers"], *self.metric_values(m)])
        fill(self.kart_table, rows)
        missing = len(self.rotation.teams)-len(self.analyzed)
        self.caption.setText(f"Analiza po wyścigu   /   Endurance   /   {self.event_name.text() or 'Wydarzenie'}")
        self.caption.setToolTip(f"Brakujące pliki: {missing}.")
        self.apply_result_filter(self.result_filter.text())

    def start_advanced_analysis(self, options):
        self.analysis_revision += 1
        revision = self.analysis_revision
        self.advanced_result = None
        self.effect_rows.clear()
        self.network_table.setRowCount(0)
        self.network_note.clear()
        for table in (self.adjusted_driver_table, self.adjusted_kart_table, self.adjusted_stint_table, self.match_table, self.sector_table):
            fill(table, [])
        self.model_info.setPlainText("Trwa obliczanie analizy skorygowanej…")
        self.calculation_status.setText("Obliczanie tempa i sprawdzanie okrążeń…")
        self.calculation_status.show()
        self.result_pages.hide()
        for panel in (self.overview, self.quality, self.lap_panel):
            panel.setEnabled(False)
        context = dict(zip(self.source_teams, self.sources))
        worker_options = {**options, "sources": {name: src.name for name, src in context.items()},
                          "reviews": {name: dict(self.lap_reviews.get(src.fingerprint, {})) for name, src in context.items()}}
        if self.endurance.isChecked() and getattr(self.rotation, "stints", 0):
            worker_options["ballast_rule"] = BallastRule.from_rotation(self.rotation, self.ballast_overrides)
        worker = AnalysisWorker(self.analyzed, worker_options)
        self.analysis_workers[revision] = worker
        worker.signals.done.connect(lambda result, error, rev=revision, opts=options: self.advanced_done(rev, opts, result, error))
        self.thread_pool.start(worker)

    def advanced_done(self, revision, options, result, error):
        self.analysis_workers.pop(revision, None)
        if revision != self.analysis_revision: return
        self.result_pages.show()
        if error:
            self.calculation_status.setText("Błąd obliczeń: " + error)
            self.ballast_page.set_result(None)
            self.overview.ballast_link.hide()
            self.overview.effects.set_rows([], "kart", "Brak wyniku obliczeń.")
            self.overview.laps.set_data([])
            self.lap_panel.set_data([])
            self.quality.set_result([], [], {})
            self.overview.set_import_note("")
            for tile in self.overview.metrics:
                tile.set_value("—")
            for msg in self.overview.quality_labels:
                msg.hide()
            for kind, view in self.effect_views.items():
                view.set_rows([], kind, "Brak wyniku obliczeń.")
            self.draw_trend([], options.get("window_minutes", 5))
            self.model_info.setPlainText("Nie udało się obliczyć modelu: " + error)
            self.driver_reference_note.setText("Nie udało się obliczyć modelu. Szczegóły: Jakość modelu.")
            self.kart_reference_note.setText("Nie udało się obliczyć modelu. Szczegóły: Jakość modelu.")
            return
        self.calculation_status.hide()
        for panel in (self.overview, self.quality, self.lap_panel):
            panel.setEnabled(True)
        self.advanced_result = result
        self.ballast_page.set_result(result.ballast)
        ids = {team: src.fingerprint for team, src in zip(self.source_teams, self.sources)}
        self.quality.set_result(result.decisions, self.audit, ids)
        ref_team = getattr(getattr(self.rotation, "reference", None), "name", None)
        self.overview.set_result(result, len(self.rotation.teams) if self.rotation else len(self.analyzed),
                                 import_summary(self.sources), ref_team)
        self.lap_panel.set_data(result.decisions, ref_team)
        nfilters = (len(options.get("excluded_teams", [])) + len(options.get("excluded_drivers", [])) +
                    len(options.get("excluded_stints", [])) + sum(e.get("exclude", False) for e in options.get("events", [])) +
                    int(bool(options.get("exclude_first_after_change"))) +
                    sum(d.review.get("status") == "excluded" for d in result.decisions))
        caption = f"Analiza po wyścigu   /   Endurance   /   {self.event_name.text() or 'Wydarzenie'}   ·   {MODEL_VERSION}"
        self.caption.setText(caption + (f"   ·   Aktywne wyłączenia: {nfilters}" if nfilters else ""))
        self.populate_relative("driver"); self.populate_relative("kart")
        fill(self.adjusted_stint_table, [[r["team"], r["stint"], r["driver"], r["kart"], f"{r['start_min']}–{r['end_min']} min", r["laps"],
              f"{r['raw']:.3f} s", signed(r["conditions"]), signed(r["kart_effect"]), f"{r['adjusted']:.3f} s",
              r["mass_class"] or "—", signed(r["mass_effect"])] for r in result.stints])
        fill(self.match_table, [[r["driver"], r["kart"], r["team"], r["stint"], r["laps"], f"{r['first_lap']}–{r['last_lap']}",
              f"{r['first_window']*options['window_minutes']}–{(r['last_window']+1)*options['window_minutes']} min", f"{r['median']:.3f} s", signed(r['drift']), r['warmup'],
              result.ballast.teams[r["team"]].class_label(r["stint"]) if result.ballast else "—"] for r in result.comparisons])
        fill(self.sector_table, [[r['driver'], r['kart'], r['team'], r['stint'], r['laps'], f"{r['s1']:.3f} s", f"{r['s2']:.3f} s"] for r in result.sectors])
        d = result.diagnostics
        self.show_network(result)
        explanation = ["ANALIZA SKORYGOWANA — INTERPRETACJA", "Tabele kierowców i gokartów pokazują różnice względem wybranego punktu odniesienia. Ujemna wartość oznacza szybsze tempo.",
            "Model szacuje jednocześnie wpływ kierowcy, gokarta i wspólnego tempa w oknach czasu. Zdarzenia, ruch i warunki mogą nadal zaburzać wyniki; nie jest to dowód przyczyny.",
            "Punkt zero efektu kierowców i gokartów jest wyznaczony przez równe wycentrowanie uczestników danego wydarzenia; nie jest uniwersalnym punktem porównania między wydarzeniami.",
            "Przedziały są orientacyjne: zależą od modelu, regularyzacji i przybliżonej osi czasu. Okrążenia jednego stintu są grupowane przy szacowaniu błędu; przedziały nie obejmują wszystkich nieznanych czynników.",
            "Czułość to największa zmiana wyniku po pominięciu jednego ze sprawdzonych stintów. Koniec − początek porównuje mediany ostatniej i pierwszej jednej trzeciej okrążeń stintu.",
            "3 okr. w tempie od: numer liczony od pierwszego uwzględnionego okrążenia, od którego zaczynają się trzy kolejne okrążenia nie wolniejsze niż mediana stintu + 0,30 s. To wskaźnik opisowy; pominięte okrążenia i ruch wpływają na wynik.",
            "Tabela sektorów obejmuje tylko okrążenia użyte do analizy z oboma sektorami, których suma zgadza się z czasem okrążenia z dokładnością 0,25 s. Wyniki sektorowe są surowe, bez korekty kierowcy lub gokarta.",
            "Tempo skorygowane stintu to mediana komórek stint/okno po odjęciu wpływu fazy wyścigu, gokarta i dostępnej korekty balastu.",
            f"Dane: {d['teams']} zespołów, {d['drivers']} kierowców, {d['karts']} gokartów, {d['stints']} stintów, {d['windows']} wspólnych okien, {d['observations']} obserwacji stint/okno; połączone grupy: {d['components']}."]
        if result.ballast:
            explanation.append(result.ballast.description())
        if self.saved_engine != __version__:
            explanation.append(f"Plik zapisano silnikiem {self.saved_engine}. Wyniki przeliczono wersją {__version__}.")
        explanation.append(f"Do statystyk stintów: {sum(d.eligible for d in result.decisions)} okr. · w dopasowanym modelu: {sum(d.in_model for d in result.decisions)} okr. · oryginalne: {len(result.decisions)} okr.")
        if result.model_available:
            interval_description = {
                "jackknife": "Przedział orientacyjny: efekt ±1,96 błędu jackknife. Każdy stint jest raz usuwany, a model wraz z wagami dopasowywany od nowa.",
                "sandwich": "Szybkie przybliżenie: błąd grupowany po stintach przy ustalonych końcowych wagach. W symulacji dawało zbyt wąskie przedziały.",
                "ballast_full_required": "Aby otrzymać przedziały z ponownym wykryciem balastu, zaznacz pełne przeliczenie stintów.",
                "unavailable": "Brak przedziałów: co najmniej jedno pominięcie stintu uniemożliwiło ponowne dopasowanie."
            }
            explanation.append(interval_description[d["interval_method"]])
            explanation.append(f"Model: {d['method']}; rząd macierzy {d['rank']}/{d['parameters']}; bazowy czas {d['baseline']:.3f} s.")
            if d.get("cv_stints"):
                explanation.append(f"Sprawdzian na {d['cv_stints']} pominiętych stintach (próby: {d['cv_attempted']}): średni błąd modelu {d['cv_model_mae']:.3f} s, prostego punktu odniesienia {d['cv_reference_mae']:.3f} s. To tylko test w ramach tego wydarzenia.")
            else:
                explanation.append("Nie udało się przeprowadzić testu na pominiętych stintach bez utraty identyfikowalności.")
        else:
            explanation.append("Model skorygowany niedostępny: wyniki surowe i porównania stintów pozostają dostępne.")
        explanation.append("Wyłączone ze statystyk stintów (pierwszy powód każdego okrążenia): " + (", ".join(f"{key}: {val}" for key, val in sorted(result.exclusions.items())) or "brak"))
        if options["events"]:
            explanation.append("Zdarzenia użytkownika: " + "; ".join(f"{e['start_minutes']:g}–{e['end_minutes']:g} min: {e['label'] or 'bez opisu'} ({'wyłączone' if e['exclude'] else 'tylko opis'})" for e in options["events"]))
        if options["excluded_stints"]:
            explanation.append("Wykluczone stinty: " + ", ".join(f"{e['team']} / {e['stint']}" for e in options["excluded_stints"]))
        labels = [d.review for d in result.decisions if d.review.get("status") in {"typical", "confirmed"}]
        marked = [r for r in labels if r.get("evidence", {}).get("signals")]
        sampled = [r for r in labels if r.get("evidence", {}).get("in_control_sample")
                   and r["evidence"].get("view") == "sample" and not r["evidence"].get("signals")]
        explanation.append(f"Oceny ręczne: {len(marked)} oznaczonych pomiarów oceniono, "
                           f"{sum(r['status'] == 'confirmed' for r in marked)} potwierdzono. "
                           f"W próbie kontrolnej oceniono {len(sampled)} pomiarów bez sygnału, "
                           f"{sum(r['status'] == 'confirmed' for r in sampled)} wskazano jako nietypowe. "
                           "Bilans obejmuje ostatnią ocenę danego pomiaru.")
        explanation.extend("• " + warning for warning in result.warnings)
        self.model_info.setPlainText("\n\n".join(explanation))
        self.draw_trend(result.trend, options["window_minutes"], options["events"])
        self.apply_result_filter(self.result_filter.text())

    def show_network(self, result):
        data = result.diagnostics
        karts = sorted({o.kart for o in result.observations})
        drivers = sorted({o.driver for o in result.observations})
        table = self.network_table
        labels = ["Kierowca", *[f"#{k}" for k in karts]]
        existing = [value.text() for i in range(table.columnCount()) if (value := table.horizontalHeaderItem(i))]
        if existing != labels:
            table.column_filters.clear()
            table.sort_column = None
        table.setColumnCount(len(labels))
        table.setHorizontalHeaderLabels(labels)
        fill(table, [[name, *[data["pair_stints"].get((name, k), "") for k in karts]] for name in drivers])
        bridges = ", ".join(f"{driver} / #{kart}" for driver, kart in data["bridges"])
        self.network_note.setText(f"Połączone grupy: {data['components']}. Pary, których usunięcie rozdziela grupę: {bridges or 'brak'}.")
    
    def choose_history(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Dodaj zapisane wydarzenia", "", "Wydarzenie TOP1 (*.top1db)")
        for path in paths:
            if path not in self.history_paths: self.history_paths.append(path)
        if paths: self.start_history()

    def start_history(self):
        if self.history_worker or not self.history_paths: return
        self.history_status.setText(f"Przeliczanie historii: {len(self.history_paths)} plików…")
        self.history_worker = HistoryWorker(list(self.history_paths))
        revision = self.history_revision
        self.history_worker.signals.done.connect(lambda results, errors, rev=revision: self.history_done(rev, results, errors))
        self.thread_pool.start(self.history_worker)

    def history_done(self, revision, results, errors):
        self.history_worker = None
        if revision != self.history_revision: return
        rows = []
        unavailable = []
        for filename, event, result in results:
            if not result.model_available:
                unavailable.append(event); continue
            for kind, category, values in (("Kierowca", "driver", result.drivers), ("Gokart", "kart", result.karts)):
                available = [r for r in values if r["enough"]]
                reference = min(available, key=lambda r: (r["effect"], str(r["name"])))["name"] if available else None
                for r in values:
                    rel = result.relative.get(category, {}).get((r["name"], reference)) if r["enough"] and reference is not None else None
                    is_ref = rel is not None and r["name"] == reference
                    rows.append([event, kind, r["name"], reference if reference is not None else "—", f"{rel['effect']:+.3f} s" if rel else "—", signed(rel["low"]) if rel and not is_ref else "—", signed(rel["high"]) if rel and not is_ref else "—", r["stints"],
                                 "Punkt odniesienia" if is_ref else "Dostępna" if r["enough"] else "Mało porównań", filename])
        fill(self.history_table, rows)
        status = f"Pliki: {len(results)}; wyniki każdego wydarzenia obliczono osobno."
        if unavailable: status += " Brak modelu: " + ", ".join(unavailable) + "."
        if errors: status += " Błędy: " + "; ".join(errors)
        self.history_status.setText(status)
        self.apply_result_filter(self.result_filter.text())

    def clear_history(self):
        if self.history_worker: return
        self.history_revision += 1
        self.history_paths = []; fill(self.history_table, []); self.history_status.setText("Nie dodano wydarzeń historycznych.")

    def draw_trend(self, trend, window_minutes, events=None):
        chart = QChart(); chart.setTitle("Wspólne tempo — odchylenie od średniej wydarzenia")
        chart.setTheme(QChart.ChartTheme.ChartThemeDark); chart.legend().hide()
        chart.setBackgroundBrush(QColor("#1c212a"))
        if trend:
            series_list = []; series = None; previous = None
            for point in trend:
                if previous is None or point["minutes"]-previous > window_minutes*1.1:
                    series = QLineSeries(); chart.addSeries(series); series.setPen(QPen(QColor("#61d9c0"), 2)); series_list.append(series)
                series.append(point["minutes"], point["effect"]); previous = point["minutes"]
            axis_x = QValueAxis(); axis_x.setTitleText("Przybliżony czas od startu (min)")
            max_x = max(window_minutes, trend[-1]["minutes"]+window_minutes/2)
            axis_x.setRange(0, max_x)
            axis_y = QValueAxis(); axis_y.setTitleText("Odchylenie wspólnego tempa (s/okr.)")
            low = min(p["effect"] for p in trend); high = max(p["effect"] for p in trend)
            min_y, max_y = min(-.1, low-.1), max(.1, high+.1)
            axis_y.setRange(min_y, max_y)
            chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom); chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
            for series in series_list: series.attachAxis(axis_x); series.attachAxis(axis_y)
            for event in events or []:
                for boundary in (event["start_minutes"], event["end_minutes"]):
                    if not 0 <= boundary <= max_x: continue
                    marker = QLineSeries(); marker.append(boundary, min_y); marker.append(boundary, max_y)
                    pen = QPen(QColor("#777777")); pen.setStyle(Qt.PenStyle.DashLine); marker.setPen(pen)
                    chart.addSeries(marker); marker.attachAxis(axis_x); marker.attachAxis(axis_y)
        old_chart = self.trend_chart.chart()
        self.trend_chart.setChart(chart)
        if old_chart is not None:
            old_chart.deleteLater()

    def apply_result_filter(self, query):
        for table in getattr(self, "result_tables", ()):
            table.apply_filters(query)

    def clear_current_filters(self):
        page = self.result_pages.currentWidget()
        table = page.findChild(PasteTable) if page else None
        if table: table.clear_filters()

    def document(self):
        return {"engine_version": __version__, "event_name": self.event_name.text(), "endurance": self.endurance.isChecked(),
                "teams": [as_dict(t) for t in self.read_teams()], "sequence": self.read_sequence(),
                "sources": [as_dict(s) for s in self.sources], "source_teams": self.source_teams,
                "overrides": self.overrides, "kart_overrides": self.kart_overrides, "ballast_overrides": dict(self.ballast_overrides), "settings": as_dict(self.settings),
                "analysis_options": self.read_advanced_options(), "history_paths": self.history_paths,
                "lap_reviews": self.lap_reviews, "corrections": self.audit,
                "view_options": {"references": self.references, "group_reference": sorted(self.reference_groups)}}

    def save_event(self):
        try:
            doc = self.document(); reconstruct(self.read_teams(), self.read_sequence())
            path = self.save_path
            if not path: path, _ = QFileDialog.getSaveFileName(self, "Zapisz wydarzenie", "wydarzenie.top1db", "Wydarzenie TOP1 (*.top1db)")
            if not path: return
            save_event(path, doc); self.save_path = path; self.statusBar().showMessage("Zapisano wydarzenie lokalnie.", 5000)
        except Exception as exc: QMessageBox.warning(self, "Nie można zapisać", str(exc))

    def open_event(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Otwórz wydarzenie", "", "Wydarzenie TOP1 (*.top1db)")
        if not path: return
        try:
            doc = load_event(path)
            teams = [Team(**t) for t in doc["teams"]]
            rotation = reconstruct(teams, doc["sequence"])
            ballast_overrides = doc.get("ballast_overrides", {})
            BallastRule.from_rotation(rotation, ballast_overrides)
            sources = [Source.from_dict(s) for s in doc["sources"]]
            settings = Settings(**doc.get("settings", {}))
            if len(sources) != len(doc["source_teams"]):
                raise InputError("Liczba przypisań plików nie zgadza się z liczbą źródeł.")
            self.import_revision += 1
            self.worker = None
            self.select_button.setEnabled(True); self.drop.setEnabled(True)
            self.next_btn.setEnabled(True)
            self.import_status.setText(f"Źródła w zapisanym wydarzeniu: {len(sources)}")
            self.analysis_revision += 1
            self.history_revision += 1
            self.advanced_result = None
            self.event_name.setText(doc.get("event_name", "")); self.endurance.setChecked(doc.get("endurance", True))
            fill(self.teams_table, [[t["name"], t["number"], t["last_kart"]] for t in doc["teams"]], True)
            fill(self.sequence_table, [[x] for x in doc["sequence"]], True)
            self.sources = sources
            self.source_teams = doc["source_teams"]; self.overrides = doc.get("overrides", {}); self.kart_overrides = doc.get("kart_overrides", {})
            self.ballast_overrides = dict(ballast_overrides)
            self.settings = settings
            options = doc.get("analysis_options", {})
            self.excluded_teams = set(options.get("excluded_teams", [])); self.excluded_drivers = set(options.get("excluded_drivers", []))
            view = doc.get("view_options", {})
            self.references = {"driver": None, "kart": None, **view.get("references", {})}
            self.reference_groups = set(view.get("group_reference", []))
            self.all_stints.setChecked(bool(options.get("all_stints", True)))
            self.ballast_page.apply_correction.setChecked(options.get("apply_ballast", True))
            self.lap_reviews = doc.get("lap_reviews", {})
            self.audit = doc.get("corrections", [])
            self.saved_engine = doc.get("engine_version", "wcześniejszą")
            self.quality.anchor = None
            self.quality.search.clear()
            self.quality.mode.setCurrentIndex(0)
            self.go_result("overview")
            self.saved_offsets = options.get("offsets", {})
            self.offset_table.setRowCount(0)
            self.history_paths = doc.get("history_paths", [])
            fill(self.history_table, [])
            self.history_status.setText(f"Zapisane ścieżki historii: {len(self.history_paths)}. Kliknij ‘Przelicz historię’." if self.history_paths else "Nie dodano wydarzeń historycznych.")
            self.window_minutes.setValue(options.get("window_minutes", 5))
            self.exclude_after.setChecked(options.get("exclude_first_after_change", False))
            fill(self.events_table, [[e["start_minutes"], e["end_minutes"], e.get("label", ""), "tak" if e.get("exclude") else "nie"] for e in options.get("events", [])], True)
            fill(self.excluded_stints_table, [[e["team"], e["stint"]] for e in options.get("excluded_stints", [])], True)
            self.pit_min.setValue(self.settings.pit_min_ms//1000); self.pit_max.setValue(self.settings.pit_max_ms//1000)
            self.change_min.setValue(self.settings.change_min_ms//1000); self.change_max.setValue(self.settings.change_max_ms//1000)
            self.rotation = rotation; self.update_offset_table(); self.refresh_import_table(); self.save_path = path
            self.show_page(3)
        except Exception as exc: QMessageBox.warning(self, "Nie można otworzyć", str(exc))


def main():
    app = QApplication(sys.argv); app.setStyle("Fusion")
    palette = QPalette(app.palette())
    for role, color in ((QPalette.ColorRole.Window, "#101318"), (QPalette.ColorRole.WindowText, "#ecf1f7"),
                        (QPalette.ColorRole.Base, "#1c212a"), (QPalette.ColorRole.AlternateBase, "#202630"),
                        (QPalette.ColorRole.Text, "#ecf1f7"), (QPalette.ColorRole.Button, "#262d37"),
                        (QPalette.ColorRole.ButtonText, "#f1f4f8"), (QPalette.ColorRole.Highlight, "#73313c"),
                        (QPalette.ColorRole.HighlightedText, "#ffffff"), (QPalette.ColorRole.PlaceholderText, "#a2afbf")):
        palette.setColor(role, QColor(color))
    app.setPalette(palette); app.setStyleSheet(STYLE)
    window = Window(); window.show()
    if len(sys.argv) == 2 and Path(sys.argv[1]).suffix.lower() == ".top1db":
        window.open_event(sys.argv[1])
        if window.save_path and window.sources and window.stack.currentIndex() == 3:
            window.forward()
            if window.stack.currentIndex() == 4:
                window.forward()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
