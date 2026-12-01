from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
import sys
import traceback

# Zależności mogą być zainstalowane lokalnie przez uruchom.bat lub w venv.
LOCAL_DEPS = Path(__file__).resolve().parent / ".deps"
if LOCAL_DEPS.exists():
    sys.path.insert(0, str(LOCAL_DEPS))

from PySide6.QtCore import Qt, QObject, Signal, QRunnable, QThreadPool, QRect
from PySide6.QtGui import QKeySequence, QPainter, QColor, QPen, QPalette
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QSpinBox, QSplitter, QStackedWidget, QTabWidget,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget, QListWidget,
    QListWidgetItem, QTreeWidget, QTreeWidgetItem, QMenu, QWidgetAction)

from analysis_core import __version__
from analysis_core.engine import assign_karts, classify, grouped
from analysis_core.performance import analyze as analyze_performance
from analysis_core.history import analyze_document
from analysis_core.diagnostics import source_diagnostics
from analysis_core.models import Lap, Settings, Source, Team, as_dict
from analysis_core.rotation import InputError, reconstruct
from racefacer_import.mht import parse_mht
from storage import load_event, save_event


STYLE = """
QWidget { color: #242424; font-family: Segoe UI; font-size: 13px; }
QMainWindow, QWidget#root { background: #292929; }
QWidget#workspace { background: #ffffff; border: 1px solid #dedede; border-radius: 8px; }
QLabel { background: transparent; }
QLabel#brand { color: #f0474d; font-size: 17px; font-weight: 800; }
QLabel#brandDetail { color: #d3d3d3; font-size: 12px; font-weight: 600; }
QLabel#title { font-size: 27px; font-weight: 700; color: #ffffff; }
QLabel#subtitle { color: #666666; font-size: 13px; }
QWidget#mainArea > QLabel#subtitle { color: #d0d0d0; }
QLabel#step { color: #c92c31; font-weight: 700; }
QLabel#pageTitle { color: #c92c31; font-size: 19px; font-weight: 700; }
QPushButton { background: #ffffff; color: #333333; border: 1px solid #cccccc; border-radius: 5px; padding: 8px 14px; font-weight: 600; }
QPushButton:hover { background: #f5f5f5; border-color: #aaaaaa; }
QPushButton:pressed { background: #ebebeb; }
QPushButton#primary { background: #d32d32; color: #ffffff; border: 1px solid #d32d32; }
QPushButton#primary:hover { background: #b92328; border-color: #b92328; }
QPushButton#primary:pressed { background: #a71f24; }
QPushButton:disabled, QPushButton#primary:disabled { color: #999999; background: #eeeeee; border: 1px solid #dddddd; }
QLineEdit, QSpinBox, QComboBox, QTextEdit, QTableWidget, QListWidget { background: #ffffff; color: #242424; border: 1px solid #d1d1d1; border-radius: 5px; padding: 5px; selection-background-color: #d32d32; selection-color: #ffffff; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTextEdit:focus, QTableWidget:focus { border: 1px solid #d32d32; }
QComboBox QAbstractItemView { background: #ffffff; color: #242424; selection-background-color: #d32d32; selection-color: #ffffff; }
QListWidget::item { background: #ffffff; color: #242424; padding: 3px; }
QListWidget::item:selected { background: #d32d32; color: #ffffff; }
QMenu, QWidget#filterPopup { background: #ffffff; color: #242424; }
QMenu { border: 1px solid #d1d1d1; }
QMenu::item:selected { background: #d32d32; color: #ffffff; }
QHeaderView { background: #f2f2f2; }
QHeaderView::section { background: #f2f2f2; color: #333333; padding: 7px; padding-right: 24px; border: 0; border-right: 1px solid #dddddd; border-bottom: 1px solid #d1d1d1; font-weight: 600; }
QTableWidget { gridline-color: #e5e5e5; alternate-background-color: #f8f8f8; }
QTableCornerButton::section { background: #f2f2f2; border: 1px solid #d1d1d1; }
QScrollBar:vertical { background: #f4f4f4; width: 14px; margin: 0; }
QScrollBar:horizontal { background: #f4f4f4; height: 14px; margin: 0; }
QScrollBar::handle { background: #bdbdbd; border-radius: 5px; min-height: 22px; min-width: 22px; }
QScrollBar::handle:hover { background: #999999; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: #f4f4f4; }
QTabWidget::pane { border: 1px solid #dedede; background: #ffffff; }
QTabBar::tab { background: #f0f0f0; border: 1px solid #dedede; padding: 8px 13px; color: #555555; }
QTabBar::tab:selected { background: #ffffff; color: #c92c31; border-bottom: 2px solid #d32d32; font-weight: 700; }
QTabBar::tab:hover:!selected { background: #e7e7e7; }
QWidget#sidebarContainer { background: #202020; border-right: 1px solid #404040; }
QLabel#sidebarTitle { color: #f2f2f2; font-size: 15px; font-weight: 700; }
QTreeWidget#resultSidebar { background: #202020; color: #f2f2f2; border: 0; }
QTreeWidget#resultSidebar::item { color: #f2f2f2; padding: 7px; }
QTreeWidget#resultSidebar::item:hover { background: #383838; }
QTreeWidget#resultSidebar::item:selected { background: #d32d32; color: white; }
QToolTip { color: #242424; background: #ffffff; border: 1px solid #cccccc; }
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
        painter.setPen(QColor("#c92c31" if index in self.parent().column_filters else "#666666"))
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
        if event.matches(QKeySequence.StandardKey.Paste):
            text = QApplication.clipboard().text().rstrip("\r\n")
            if not text: return
            start_row = max(self.currentRow(), 0)
            start_col = max(self.currentColumn(), 0)
            for ri, row in enumerate(text.splitlines()):
                target = start_row + ri
                if target >= self.rowCount(): self.insertRow(target)
                for ci, value in enumerate(row.split("\t")):
                    col = start_col + ci
                    if col < self.columnCount(): self.setItem(target, col, item(value.strip(), True))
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
        self.setStyleSheet("border: 2px dashed #d36a6d; border-radius: 8px; color: #9f2429; font-size: 15px; background: #fff8f8;")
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


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("TOP1 • Analiza offline endurance")
        self.resize(1240, 800)
        self.sources = []
        self.source_teams = []
        self.overrides = {}
        self.kart_overrides = {}
        self.analyzed = {}
        self.excluded_teams = set()
        self.excluded_drivers = set()
        self.references = {"driver": None, "kart": None}
        self.rotation = None
        self.save_path = None
        self.settings = Settings()
        self.advanced_result = None
        self.analysis_workers = {}
        self.analysis_revision = 0
        self.saved_offsets = {}
        self.history_paths = []
        self.history_worker = None
        self.history_revision = 0
        self.thread_pool = QThreadPool.globalInstance()
        self.worker = None
        self._building = False
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        shell = QHBoxLayout(root); shell.setContentsMargins(0, 0, 0, 0); shell.setSpacing(0)
        self.sidebar_container = QWidget(); self.sidebar_container.setObjectName("sidebarContainer")
        self.sidebar_container.setFixedWidth(245); shell.addWidget(self.sidebar_container)
        self.sidebar_layout = QVBoxLayout(self.sidebar_container); self.sidebar_layout.setContentsMargins(12, 24, 12, 18)
        sidebar_title = QLabel("WYNIKI"); sidebar_title.setObjectName("sidebarTitle"); self.sidebar_layout.addWidget(sidebar_title)
        main_area = QWidget(); main_area.setObjectName("mainArea"); shell.addWidget(main_area, 1)
        outer = QVBoxLayout(main_area); outer.setContentsMargins(30, 22, 30, 24); outer.setSpacing(12)
        head = QHBoxLayout()
        brand = QLabel("TOP1 KARTING"); brand.setObjectName("brand")
        brand_detail = QLabel(" /  ANALIZA ENDURANCE"); brand_detail.setObjectName("brandDetail")
        head.addWidget(brand); head.addWidget(brand_detail); head.addStretch()
        head.addWidget(button("Otwórz wydarzenie", self.open_event))
        head.addWidget(button("Zapisz", self.save_event))
        outer.addLayout(head)
        self.title = QLabel("Analiza offline"); self.title.setObjectName("title"); outer.addWidget(self.title)
        self.caption = QLabel("Wprowadź dane wyścigu i przeanalizuj tempo po zakończeniu zawodów."); self.caption.setObjectName("subtitle"); self.caption.setWordWrap(True); outer.addWidget(self.caption)
        workspace = QWidget(); workspace.setObjectName("workspace"); outer.addWidget(workspace, 1)
        content = QVBoxLayout(workspace); content.setContentsMargins(22, 18, 22, 20); content.setSpacing(10)
        self.step_label = QLabel(); self.step_label.setObjectName("step"); content.addWidget(self.step_label)
        self.stack = QStackedWidget(); content.addWidget(self.stack, 1)
        self.make_start(); self.make_teams(); self.make_sequence(); self.make_import(); self.make_review(); self.make_results()
        nav = QHBoxLayout(); self.back_btn = button("← Wstecz", self.back); nav.addWidget(self.back_btn)
        nav.addStretch(); self.next_btn = button("Dalej →", self.forward, True); nav.addWidget(self.next_btn); content.addLayout(nav)
        self.show_page(0)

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
        note = QLabel("Analiza klasycznych wyścigów offline: TBC."); note.setObjectName("subtitle"); box.addWidget(note); box.addStretch()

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
        note = QLabel("Dwuklik w typ, kierowcę, stint lub gokart zapisuje korektę. Typ: normal / start / pit / change / suspicious."); note.setObjectName("subtitle"); dl.addWidget(note)
        self.lap_table = make_table(["Okr.", "Kierowca", "Czas", "S1", "S2", "Typ", "Pewność", "Stint", "Gokart", "Δ tempo"], True)
        self.lap_table.itemChanged.connect(self.lap_changed); dl.addWidget(self.lap_table)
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
        sensitivity_note.setWordWrap(True); sensitivity_note.setObjectName("subtitle"); sensitivity_layout.addWidget(sensitivity_note)
        self.excluded_stints_table = make_table(["Zespół", "Numer stintu"], True); sensitivity_layout.addWidget(self.excluded_stints_table)
        sensitivity_buttons = QHBoxLayout(); sensitivity_buttons.addWidget(button("+ Wyłącz stint", lambda: self.excluded_stints_table.insertRow(self.excluded_stints_table.rowCount())))
        sensitivity_buttons.addWidget(button("Usuń wykluczenie", lambda: self.remove_row(self.excluded_stints_table))); sensitivity_buttons.addStretch(); sensitivity_layout.addLayout(sensitivity_buttons)
        self.review_tabs.addTab(sensitivity_page, "Wykluczenia stintów")

    def make_results(self):
        page = QWidget(); box = QVBoxLayout(page); box.setContentsMargins(0, 0, 0, 0); box.setSpacing(10)
        self.stack.addWidget(page)
        search = QHBoxLayout(); search.addWidget(QLabel("Filtr wyników:")); self.result_filter = QLineEdit()
        self.result_filter.setPlaceholderText("Wpisz zespół, kierowcę, stint lub gokart"); self.result_filter.textChanged.connect(self.apply_result_filter)
        search.addWidget(self.result_filter); search.addWidget(button("Wyczyść filtry tabeli", self.clear_current_filters)); box.addLayout(search)
        self.result_tabs = QTabWidget()
        self.driver_table = make_table(["Kierowca", "Stinty", "Gokarty", "Okr.", "W tempie", "Najlepszy", "Mediana", "Średnia", "IQR", "Próba"])
        self.stint_table = make_table(["Zespół", "Stint", "Kierowca", "Gokart", "Zakres okr.", "Okr.", "W tempie", "Najlepszy", "Mediana", "Średnia", "IQR", "Próba"])
        self.kart_table = make_table(["Gokart", "Stinty", "Kierowcy", "Okr.", "W tempie", "Najlepszy", "Mediana", "Średnia", "IQR", "Próba"])
        self.result_tabs.addTab(self.driver_table, "Kierowcy · event"); self.result_tabs.addTab(self.stint_table, "Kierowcy · stint"); self.result_tabs.addTab(self.kart_table, "Gokarty")
        self.result_tabs.addTab(self.make_comparison_tab(), "Porównanie kierowcy")
        for table in (self.driver_table, self.stint_table, self.kart_table, self.compare_table):
            table.sortedByUser.connect(lambda: self.apply_result_filter(self.result_filter.text()))
        chart_page = QWidget(); chart_layout = QVBoxLayout(chart_page)
        chart_select = QHBoxLayout(); chart_select.addWidget(QLabel("Zespół:")); self.chart_team = QComboBox(); self.chart_team.currentIndexChanged.connect(self.draw_chart)
        chart_select.addWidget(self.chart_team); chart_select.addStretch(); chart_layout.addLayout(chart_select)
        chart_note = QLabel("Okrążenia startowe, postoje i wykryte anomalie są pominięte."); chart_note.setObjectName("subtitle"); chart_layout.addWidget(chart_note)
        self.chart_view = QChartView(); self.chart_view.setRenderHint(QPainter.RenderHint.Antialiasing); chart_layout.addWidget(self.chart_view)
        self.result_tabs.addTab(chart_page, "Tempo na okrążeniach")
        self.adjusted_driver_table = make_table(["Kierowca", "Efekt s/okr.", "Od (orient.)", "Do (orient.)", "Czułość", "Stinty", "Gokarty", "Okr.", "Ocena danych"])
        self.adjusted_kart_table = make_table(["Gokart", "Efekt s/okr.", "Od (orient.)", "Do (orient.)", "Czułość", "Stinty", "Kierowcy", "Okr.", "Ocena danych"])
        self.adjusted_stint_table = make_table(["Zespół", "Stint", "Kierowca", "Gokart", "Okno od–do", "Okr.", "Surowy", "Wpływ czasu", "Wpływ gokarta", "Tempo skorygowane"])
        self.match_table = make_table(["Kierowca", "Gokart", "Zespół", "Stint", "Okr.", "Zakres", "Czas od–do", "Surowa mediana", "Koniec − początek", "3 okr. w tempie od"])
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
            "Czasy normalnych okrążeń wybranego zespołu; starty, postoje i anomalie są pominięte.",
            "Szacowane różnice kierowców po uwzględnieniu gokarta i wspólnego tempa. Prawy przycisk na wierszu zmienia punkt odniesienia.",
            "Szacowane różnice gokartów po uwzględnieniu kierowcy i wspólnego tempa. Prawy przycisk na wierszu zmienia punkt odniesienia.",
            "Mediana tempa stintu po odjęciu szacowanego wpływu czasu i gokarta; nadal może zależeć od innych czynników.",
            "Surowe porównanie stintów, w tym różnica końca i początku oraz opisowy wskaźnik dojścia do tempa.",
            "Surowe mediany sektorów dla okrążeń z poprawnymi oboma sektorami; bez korekty warunków.",
            "Szacowane wspólne zmiany tempa w czasie. Zdarzenia zaznaczono liniami; nie wskazują przyczyn zmian.",
            "Założenia i diagnostyka modelu, źródła niepewności oraz lista pominiętych danych.",
            "Każde zapisane wydarzenie jest przeliczane osobno z jego ustawieniami; wyniki nie tworzą wspólnego rankingu.",
        ]
        categories = ["Kierowcy", "Kierowcy", "Gokarty", "Kierowcy", "Inne", "Kierowcy", "Gokarty", "Inne", "Inne", "Inne", "Inne", "Inne", "Inne"]
        self.result_sidebar = QTreeWidget(); self.result_sidebar.setObjectName("resultSidebar"); self.result_sidebar.setHeaderHidden(True)
        self.sidebar_layout.addWidget(self.result_sidebar, 1)
        self.result_pages = QStackedWidget(); box.addWidget(self.result_pages, 1)
        groups = {}
        for name in ("Kierowcy", "Gokarty", "Inne"):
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
            "Czułość": "Największa zmiana różnicy po pominięciu jednego z maksymalnie sześciu testowanych stintów.",
            "Ocena danych": "Informacja, czy liczba stintów i porównań pozwala pokazać oszacowanie.",
            "Surowy": "Mediana czasu stintów w oknach analizy przed korektą.",
            "Wpływ czasu": "Szacowany wpływ wspólnego tempa wyścigu na czas stintu.",
            "Wpływ gokarta": "Oszacowany wpływ przypisanego gokarta według modelu.",
            "Tempo skorygowane": "Surowa mediana po odjęciu szacowanego wpływu czasu i gokarta.",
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
            if content in (self.adjusted_driver_table, self.adjusted_kart_table):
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
            layout.addWidget(content, 1)
            # QTabWidget.removeTab() ukrywa stronę; po przeniesieniu trzeba ją jawnie pokazać.
            content.show()
            entry = QTreeWidgetItem([name]); entry.setData(0, Qt.ItemDataRole.UserRole, self.result_pages.addWidget(wrapper)); groups[category].addChild(entry)
        for index in range(len(descriptions)):
            name = self.result_tabs.tabText(0); content = self.result_tabs.widget(0); self.result_tabs.removeTab(0)
            add_page(categories[index], name, content, descriptions[index])
        options = QWidget(); options_layout = QVBoxLayout(options)
        note = QLabel("Zaznacz pozycje do wykluczenia. Ta sama nazwa kierowcy oznacza wszystkie jej wystąpienia, także w innych zespołach. Oryginalne dane pozostają bez zmian.")
        note.setWordWrap(True); options_layout.addWidget(note)
        lists = QHBoxLayout()
        for title, attr in (("Zespoły", "excluded_team_list"), ("Kierowcy", "excluded_driver_list")):
            column = QVBoxLayout(); column.addWidget(QLabel(title)); listing = QListWidget(); setattr(self, attr, listing); column.addWidget(listing); lists.addLayout(column)
        options_layout.addLayout(lists, 1); options_layout.addWidget(button("Zastosuj i przelicz", self.apply_exclusions, True))
        add_page("Inne", "Opcje analizy", options, "Wykluczenia dotyczą obliczeń tego wydarzenia i zapisują się wraz z nim.")
        self.result_sidebar.expandAll()
        self.result_sidebar.currentItemChanged.connect(lambda current, previous: self.result_pages.setCurrentIndex(current.data(0, Qt.ItemDataRole.UserRole)) if current and current.data(0, Qt.ItemDataRole.UserRole) is not None else None)
        self.result_sidebar.setCurrentItem(groups["Kierowcy"].child(0))
        self.result_tables = (self.driver_table, self.stint_table, self.kart_table, self.compare_table, self.adjusted_driver_table, self.adjusted_kart_table, self.adjusted_stint_table, self.match_table, self.sector_table, self.history_table)
        for table in self.result_tables:
            table.enable_filters()
            for col in range(table.columnCount()):
                cell = table.horizontalHeaderItem(col)
                if cell and cell.text() in definitions: cell.setToolTip(definitions[cell.text()])
        for category, table in (("driver", self.adjusted_driver_table), ("kart", self.adjusted_kart_table)):
            table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            table.customContextMenuRequested.connect(lambda pos, kind=category, target=table: self.reference_menu(kind, target, pos))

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
        automatic = menu.addAction("Automatycznie: najlepszy wynik")
        action = menu.exec(table.viewport().mapToGlobal(pos))
        if action == choose and record and record["enough"]: self.references[category] = record["name"]
        elif action == automatic: self.references[category] = None
        else: return
        self.populate_relative(category); self.apply_result_filter(self.result_filter.text())

    def populate_relative(self, category):
        result = self.advanced_result
        if result is None: return
        records = result.drivers if category == "driver" else result.karts
        table = self.adjusted_driver_table if category == "driver" else self.adjusted_kart_table
        label = self.driver_reference_note if category == "driver" else self.kart_reference_note
        available = [record for record in records if record["enough"]]
        reference = self.references[category]
        invalid = reference is not None and not any(record["name"] == reference for record in available)
        if invalid: self.references[category] = reference = None
        if reference is None and available: reference = min(available, key=lambda record: (record["effect"], str(record["name"])))["name"]
        mode = "automatycznie: najlepszy" if self.references[category] is None else "wybrany ręcznie"
        label.setText(("Wybrany wcześniej punkt odniesienia jest niedostępny. " if invalid else "") +
                      (f"Punkt odniesienia: {reference} ({mode})." if reference is not None else "Brak dostępnego punktu odniesienia."))
        def signed(number): return f"{number:+.3f} s" if number is not None else "—"
        rows = []
        for record in records:
            name = record["name"]
            rel = result.relative.get(category, {}).get((name, reference)) if record["enough"] and reference is not None else None
            is_ref = rel is not None and name == reference
            rows.append([name, signed(rel["effect"]) if rel else "—",
                         signed(rel["low"]) if rel and not is_ref else "—", signed(rel["high"]) if rel and not is_ref else "—",
                         signed(rel["sensitivity"]) if rel and not is_ref else "—", record["stints"], record["counterparts"], record["laps"],
                         "Punkt odniesienia" if is_ref else "Dostępna" if record["enough"] else "Mało porównań"])
        fill(table, rows)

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
        if index != 5:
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
        self.worker = ImportWorker(paths); self.worker.signals.done.connect(self.import_done); self.thread_pool.start(self.worker)

    def import_done(self, imported, errors):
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
                "excluded_teams": sorted(self.excluded_teams), "excluded_drivers": sorted(self.excluded_drivers)}

    def rotation_changed(self, cell):
        if self._building or not self.rotation or cell.column() == 0: return
        team = next((t for t in self.rotation.teams if t.name == value(self.rotation_table, cell.row(), 0)), None)
        if team is None: return
        try:
            val = int(cell.text()) if cell.text().strip() else None
            if val is not None and val <= 0: raise ValueError()
        except ValueError:
            QMessageBox.warning(self, "Gokart", "Wpisz dodatni numer lub pozostaw puste pole."); self.refresh_review(); return
        self.kart_overrides.setdefault(str(team.number), {})[str(cell.column())] = val
        self.refresh_review()

    def clear_kart_override(self):
        row, col = self.rotation_table.currentRow(), self.rotation_table.currentColumn()
        if self.rotation and 0 <= row < len(self.rotation.teams) and col > 0:
            team = next((t for t in self.rotation.teams if t.name == value(self.rotation_table, row, 0)), None)
            if team is None: return
            self.kart_overrides.get(str(team.number), {}).pop(str(col), None)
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
            self.overrides.setdefault(str(team.number), {}).setdefault(lap_number, {})[key] = raw
            self.refresh_review()
        except ValueError as exc:
            QMessageBox.warning(self, "Korekta", str(exc)); self.fill_laps()

    def clear_lap_override(self):
        row = self.lap_table.currentRow()
        if row < 0: return
        team = next((t for t in self.rotation.teams if t.name == self.team_filter.currentText()), None)
        if team:
            self.overrides.get(str(team.number), {}).pop(value(self.lap_table, row, 0), None)
            self.refresh_review()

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
        self.caption.setText(f"{self.event_name.text() or 'Wydarzenie'}  •  Zespoły z danymi: {len(self.analyzed)}/{len(self.rotation.teams)}  •  Brak plików: {missing}  •  Wykluczone zespoły: {', '.join(sorted(self.excluded_teams)) or 'brak'}  •  Kierowcy: {', '.join(sorted(self.excluded_drivers)) or 'brak'}")
        self.chart_team.blockSignals(True); self.chart_team.clear(); self.chart_team.addItems(list(active)); self.chart_team.blockSignals(False)
        self.draw_chart(); self.apply_result_filter(self.result_filter.text())

    def start_advanced_analysis(self, options):
        self.advanced_result = None
        for table in (self.adjusted_driver_table, self.adjusted_kart_table, self.adjusted_stint_table, self.match_table, self.sector_table): fill(table, [])
        self.driver_reference_note.setText("Punkt odniesienia: oczekiwanie na dane"); self.kart_reference_note.setText("Punkt odniesienia: oczekiwanie na dane")
        self.model_info.setPlainText("Trwa wyliczanie analizy skorygowanej…")
        revision = self.analysis_revision
        worker = AnalysisWorker(self.analyzed, options)
        self.analysis_workers[revision] = worker
        worker.signals.done.connect(lambda result, error, rev=revision, opts=options: self.advanced_done(rev, opts, result, error))
        self.thread_pool.start(worker)

    def advanced_done(self, revision, options, result, error):
        self.analysis_workers.pop(revision, None)
        if revision != self.analysis_revision: return
        if error:
            self.model_info.setPlainText("Nie udało się obliczyć modelu: " + error)
            self.driver_reference_note.setText("Nie udało się obliczyć modelu. Szczegóły: Jakość modelu.")
            self.kart_reference_note.setText("Nie udało się obliczyć modelu. Szczegóły: Jakość modelu.")
            return
        self.advanced_result = result
        def signed(v): return f"{v:+.3f} s" if v is not None else "—"
        self.populate_relative("driver"); self.populate_relative("kart")
        fill(self.adjusted_stint_table, [[r["team"], r["stint"], r["driver"], r["kart"], f"{r['start_min']}–{r['end_min']} min", r["laps"],
              f"{r['raw']:.3f} s", signed(r["conditions"]), signed(r["kart_effect"]), f"{r['adjusted']:.3f} s"] for r in result.stints])
        fill(self.match_table, [[r["driver"], r["kart"], r["team"], r["stint"], r["laps"], f"{r['first_lap']}–{r['last_lap']}",
              f"{r['first_window']*options['window_minutes']}–{(r['last_window']+1)*options['window_minutes']} min", f"{r['median']:.3f} s", signed(r['drift']), r['warmup']] for r in result.comparisons])
        fill(self.sector_table, [[r['driver'], r['kart'], r['team'], r['stint'], r['laps'], f"{r['s1']:.3f} s", f"{r['s2']:.3f} s"] for r in result.sectors])
        d = result.diagnostics
        explanation = ["ANALIZA SKORYGOWANA — INTERPRETACJA", "Tabele kierowców i gokartów pokazują różnice względem wybranego punktu odniesienia. Ujemna wartość oznacza szybsze tempo.",
            "Model szacuje jednocześnie wpływ kierowcy, gokarta i wspólnego tempa w oknach czasu. Zdarzenia, ruch i warunki mogą nadal zaburzać wyniki; nie jest to dowód przyczyny.",
            "Punkt zero efektu kierowców i gokartów jest wyznaczony przez równe wycentrowanie uczestników danego wydarzenia; nie jest uniwersalnym punktem porównania między wydarzeniami.",
            "Przedziały są orientacyjne: zależą od modelu, regularyzacji i przybliżonej osi czasu. Okrążenia jednego stintu są grupowane przy szacowaniu błędu; przedziały nie obejmują wszystkich nieznanych czynników.",
            "Czułość to największa zmiana wyniku po pominięciu jednego z maksymalnie sześciu testowanych stintów; nie obejmuje wszystkich możliwych zakłóceń. Koniec − początek porównuje mediany ostatniej i pierwszej jednej trzeciej okrążeń stintu i nie dowodzi zmęczenia.",
            "3 okr. w tempie od: numer liczony od pierwszego uwzględnionego okrążenia, od którego zaczynają się trzy kolejne okrążenia nie wolniejsze niż mediana stintu + 0,30 s. To wskaźnik opisowy; pominięte okrążenia i ruch wpływają na wynik.",
            "Tabela sektorów obejmuje tylko okrążenia użyte do analizy z oboma sektorami, których suma zgadza się z czasem okrążenia z dokładnością 0,25 s. Wyniki sektorowe są surowe, bez korekty kierowcy lub gokarta.",
            "Tempo skorygowane stintu = mediana komórek stint/okno − wpływ czasu − wpływ gokarta. Wpływ gokarta i czasu jest szacunkiem, a nie osobnym pomiarem.",
            f"Dane: {d['teams']} zespołów, {d['drivers']} kierowców, {d['karts']} gokartów, {d['stints']} stintów, {d['windows']} wspólnych okien, {d['observations']} obserwacji stint/okno; połączone grupy: {d['components']}."]
        if result.model_available:
            explanation.append(f"Model: {d['method']}; rząd macierzy {d['rank']}/{d['parameters']}; bazowy czas {d['baseline']:.3f} s.")
            if d.get("cv_stints"):
                explanation.append(f"Sprawdzian na {d['cv_stints']} pominiętych stintach: średni błąd modelu {d['cv_model_mae']:.3f} s, prostego punktu odniesienia {d['cv_reference_mae']:.3f} s. To tylko test w ramach tego wydarzenia.")
            else:
                explanation.append("Nie udało się przeprowadzić testu na pominiętych stintach bez utraty identyfikowalności.")
        else:
            explanation.append("Model skorygowany niedostępny: wyniki surowe i porównania stintów pozostają dostępne.")
        explanation.append("Pominięte okrążenia: " + (", ".join(f"{key}: {val}" for key, val in sorted(result.exclusions.items())) or "brak"))
        if options["events"]:
            explanation.append("Zdarzenia użytkownika: " + "; ".join(f"{e['start_minutes']:g}–{e['end_minutes']:g} min: {e['label'] or 'bez opisu'} ({'wyłączone' if e['exclude'] else 'tylko opis'})" for e in options["events"]))
        if options["excluded_stints"]:
            explanation.append("Wykluczone stinty: " + ", ".join(f"{e['team']} / {e['stint']}" for e in options["excluded_stints"]))
        explanation.extend("• " + warning for warning in result.warnings)
        self.model_info.setPlainText("\n\n".join(explanation))
        self.draw_trend(result.trend, options["window_minutes"], options["events"])
        self.apply_result_filter(self.result_filter.text())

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
                    rows.append([event, kind, r["name"], reference if reference is not None else "—", f"{rel['effect']:+.3f} s" if rel else "—", f"{rel['low']:+.3f} s" if rel and not is_ref else "—", f"{rel['high']:+.3f} s" if rel and not is_ref else "—", r["stints"],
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
        chart.setTheme(QChart.ChartTheme.ChartThemeLight); chart.legend().hide()
        if trend:
            series_list = []; series = None; previous = None
            for point in trend:
                if previous is None or point["minutes"]-previous > window_minutes*1.1:
                    series = QLineSeries(); chart.addSeries(series); series.setPen(QPen(QColor("#d32d32"), 2)); series_list.append(series)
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
        self.trend_chart.setChart(chart)

    def apply_result_filter(self, query):
        for table in getattr(self, "result_tables", ()):
            table.apply_filters(query)

    def clear_current_filters(self):
        page = self.result_pages.currentWidget()
        table = page.findChild(PasteTable) if page else None
        if table: table.clear_filters()

    def draw_chart(self):
        laps = [l for l in self.analyzed.get(self.chart_team.currentText(), []) if l.kind == "normal" and l.driver not in self.excluded_drivers]
        chart = QChart(); chart.setTitle("Tempo wyścigowe — czas okrążenia")
        chart.setTheme(QChart.ChartTheme.ChartThemeLight); chart.legend().hide()
        series = QLineSeries()
        for lap in laps: series.append(lap.number, lap.time_ms / 1000)
        chart.addSeries(series); series.setPen(QPen(QColor("#d32d32"), 2))
        if laps:
            x = QValueAxis(); x.setTitleText("Numer okrążenia"); x.setLabelFormat("%d"); x.setRange(laps[0].number, max(laps[0].number+1, laps[-1].number))
            y = QValueAxis(); y.setTitleText("Czas (s)"); low = min(l.time_ms for l in laps)/1000; high = max(l.time_ms for l in laps)/1000; y.setRange(max(0, low-.5), max(low+.5, high+.5))
            chart.addAxis(x, Qt.AlignmentFlag.AlignBottom); chart.addAxis(y, Qt.AlignmentFlag.AlignLeft); series.attachAxis(x); series.attachAxis(y)
        self.chart_view.setChart(chart)

    def document(self):
        return {"engine_version": __version__, "event_name": self.event_name.text(), "endurance": self.endurance.isChecked(),
                "teams": [as_dict(t) for t in self.read_teams()], "sequence": self.read_sequence(),
                "sources": [as_dict(s) for s in self.sources], "source_teams": self.source_teams,
                "overrides": self.overrides, "kart_overrides": self.kart_overrides, "settings": as_dict(self.settings),
                "analysis_options": self.read_advanced_options(), "history_paths": self.history_paths}

    def save_event(self):
        try:
            doc = self.document(); reconstruct(self.read_teams(), self.read_sequence())
            path = self.save_path
            if not path: path, _ = QFileDialog.getSaveFileName(self, "Zapisz wydarzenie", "wydarzenie.top1db", "Wydarzenie TOP1 (*.top1db)")
            if not path: return
            save_event(path, doc); self.save_path = path; self.statusBar().showMessage("Zapisano wydarzenie lokalnie.", 5000)
        except Exception as exc: QMessageBox.warning(self, "Nie można zapisać", str(exc))

    def open_event(self):
        path, _ = QFileDialog.getOpenFileName(self, "Otwórz wydarzenie", "", "Wydarzenie TOP1 (*.top1db)")
        if not path: return
        try:
            doc = load_event(path)
            self.analysis_revision += 1
            self.history_revision += 1
            self.advanced_result = None
            self.event_name.setText(doc.get("event_name", "")); self.endurance.setChecked(doc.get("endurance", True))
            fill(self.teams_table, [[t["name"], t["number"], t["last_kart"]] for t in doc["teams"]], True)
            fill(self.sequence_table, [[x] for x in doc["sequence"]], True)
            self.sources = [Source(s["name"], s["team_name"], [Lap(**lap) for lap in s["laps"]], s.get("warnings", []), s.get("content_b64", ""), s.get("information", [])) for s in doc["sources"]]
            self.source_teams = doc["source_teams"]; self.overrides = doc.get("overrides", {}); self.kart_overrides = doc.get("kart_overrides", {})
            self.settings = Settings(**doc.get("settings", {}))
            options = doc.get("analysis_options", {})
            self.excluded_teams = set(options.get("excluded_teams", [])); self.excluded_drivers = set(options.get("excluded_drivers", []))
            self.references = {"driver": None, "kart": None}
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
            self.rotation = reconstruct(self.read_teams(), self.read_sequence()); self.update_offset_table(); self.refresh_import_table(); self.save_path = path
            self.show_page(3)
        except Exception as exc: QMessageBox.warning(self, "Nie można otworzyć", str(exc))


def main():
    app = QApplication(sys.argv); app.setStyle("Fusion")
    # Nie dziedzicz ciemnych kolorów pól z ustawień Windows: powierzchnie danych są jasne.
    palette = QPalette(app.palette())
    for role, color in ((QPalette.ColorRole.Window, "#ffffff"), (QPalette.ColorRole.WindowText, "#242424"),
                        (QPalette.ColorRole.Base, "#ffffff"), (QPalette.ColorRole.AlternateBase, "#f8f8f8"),
                        (QPalette.ColorRole.Text, "#242424"), (QPalette.ColorRole.Button, "#ffffff"),
                        (QPalette.ColorRole.ButtonText, "#242424"), (QPalette.ColorRole.Highlight, "#d32d32"),
                        (QPalette.ColorRole.HighlightedText, "#ffffff")):
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#999999"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#999999"))
    app.setPalette(palette); app.setStyleSheet(STYLE)
    window = Window(); window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
