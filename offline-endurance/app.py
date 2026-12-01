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

from PySide6.QtCore import Qt, QObject, Signal, QRunnable, QThreadPool
from PySide6.QtGui import QKeySequence, QPainter, QColor, QPen
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QSpinBox, QSplitter, QStackedWidget, QTabWidget,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget)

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
QMainWindow, QWidget#root { background: #f0f0f0; }
QWidget#workspace { background: #ffffff; border: 1px solid #dedede; border-radius: 8px; }
QLabel { background: transparent; }
QLabel#brand { color: #cc2b30; font-size: 17px; font-weight: 800; }
QLabel#brandDetail { color: #666666; font-size: 12px; font-weight: 600; }
QLabel#title { font-size: 27px; font-weight: 700; color: #222222; }
QLabel#subtitle { color: #666666; font-size: 13px; }
QLabel#step { color: #c92c31; font-weight: 700; }
QLabel#pageTitle { color: #c92c31; font-size: 19px; font-weight: 700; }
QPushButton { background: #ffffff; color: #333333; border: 1px solid #cccccc; border-radius: 5px; padding: 8px 14px; font-weight: 600; }
QPushButton:hover { background: #f5f5f5; border-color: #aaaaaa; }
QPushButton:pressed { background: #ebebeb; }
QPushButton#primary { background: #d32d32; color: #ffffff; border: 1px solid #d32d32; }
QPushButton#primary:hover { background: #b92328; border-color: #b92328; }
QPushButton#primary:pressed { background: #a71f24; }
QPushButton:disabled, QPushButton#primary:disabled { color: #999999; background: #eeeeee; border: 1px solid #dddddd; }
QLineEdit, QSpinBox, QComboBox, QTextEdit, QTableWidget { background: #ffffff; color: #242424; border: 1px solid #d1d1d1; border-radius: 5px; padding: 5px; selection-background-color: #d32d32; selection-color: #ffffff; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTextEdit:focus, QTableWidget:focus { border: 1px solid #d32d32; }
QComboBox QAbstractItemView { background: #ffffff; color: #242424; selection-background-color: #d32d32; selection-color: #ffffff; }
QHeaderView::section { background: #f2f2f2; color: #333333; padding: 7px; border: 0; border-right: 1px solid #dddddd; border-bottom: 1px solid #d1d1d1; font-weight: 600; }
QTableWidget { gridline-color: #e5e5e5; alternate-background-color: #f8f8f8; }
QTabWidget::pane { border: 1px solid #dedede; background: #ffffff; }
QTabBar::tab { background: #f0f0f0; border: 1px solid #dedede; padding: 8px 13px; color: #555555; }
QTabBar::tab:selected { background: #ffffff; color: #c92c31; border-bottom: 2px solid #d32d32; font-weight: 700; }
QTabBar::tab:hover:!selected { background: #e7e7e7; }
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


class PasteTable(QTableWidget):
    sortedByUser = Signal()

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
        outer = QVBoxLayout(root); outer.setContentsMargins(30, 22, 30, 24); outer.setSpacing(12)
        head = QHBoxLayout()
        brand = QLabel("TOP1 KARTING"); brand.setObjectName("brand")
        brand_detail = QLabel(" /  ANALIZA ENDURANCE"); brand_detail.setObjectName("brandDetail")
        head.addWidget(brand); head.addWidget(brand_detail); head.addStretch()
        head.addWidget(button("Otwórz wydarzenie", self.open_event))
        head.addWidget(button("Zapisz", self.save_event))
        outer.addLayout(head)
        self.title = QLabel("Analiza offline"); self.title.setObjectName("title"); outer.addWidget(self.title)
        self.caption = QLabel("Wprowadź dane wyścigu i przeanalizuj tempo po zakończeniu zawodów."); self.caption.setObjectName("subtitle"); outer.addWidget(self.caption)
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
        box = self.page("Wyniki analizy", "Czasy obejmują zwykłe okrążenia. Niewielka próba i nieznane przypisania są oznaczone.")
        self.result_summary = QLabel(); self.result_summary.setWordWrap(True); self.result_summary.setObjectName("subtitle"); box.addWidget(self.result_summary)
        self.advanced_status = QLabel("Analiza skorygowana: oczekiwanie na dane."); self.advanced_status.setWordWrap(True); self.advanced_status.setObjectName("subtitle"); box.addWidget(self.advanced_status)
        search = QHBoxLayout(); search.addWidget(QLabel("Filtr wyników:")); self.result_filter = QLineEdit()
        self.result_filter.setPlaceholderText("Wpisz zespół, kierowcę, stint lub gokart"); self.result_filter.textChanged.connect(self.apply_result_filter)
        search.addWidget(self.result_filter); box.addLayout(search)
        self.result_tabs = QTabWidget(); box.addWidget(self.result_tabs, 1)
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
        self.history_table = make_table(["Wydarzenie", "Typ", "Kierowca / gokart", "Efekt s/okr.", "Od (orient.)", "Do (orient.)", "Stinty", "Ocena danych", "Plik"])
        self.history_table.sortedByUser.connect(lambda: self.apply_result_filter(self.result_filter.text())); history_layout.addWidget(self.history_table)
        self.result_tabs.addTab(history, "Historia wydarzeń")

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
                options = self.read_advanced_options()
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
                "exclude_first_after_change": self.exclude_after.isChecked(), "excluded_stints": excluded_stints}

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
        rows = []
        for key, m in grouped(self.analyzed, "driver", self.settings.min_laps): rows.append([*key, m["stints"], ", ".join(map(str, m["karts"])) or "—", *self.metric_values(m)])
        fill(self.driver_table, rows)
        rows = []; comp = []
        for key, m in grouped(self.analyzed, "stint", self.settings.min_laps):
            team, stint, driver, kart = key
            rows.append([team, stint, driver, kart, f"{m['first']}–{m['last']}", *self.metric_values(m)])
            comp.append([driver, team, stint, kart, m["laps"], m["valid"], seconds(m["median"]), seconds(m["iqr"]), "OK" if m["enough"] else "Mała próba"])
        fill(self.stint_table, rows); fill(self.compare_table, comp)
        rows = []
        for key, m in grouped(self.analyzed, "kart", self.settings.min_laps): rows.append([key[0] if key[0] is not None else "Nieznany", m["stints"], m["drivers"], *self.metric_values(m)])
        fill(self.kart_table, rows)
        missing = len(self.rotation.teams)-len(self.analyzed)
        self.result_summary.setText(f"{self.event_name.text() or 'Wydarzenie'}  •  Zespoły z danymi: {len(self.analyzed)}/{len(self.rotation.teams)}  •  Brak plików: {missing}  •  Wyniki opisują tempo, nie dowodzą różnic technicznych między gokartami.")
        self.chart_team.blockSignals(True); self.chart_team.clear(); self.chart_team.addItems(list(self.analyzed)); self.chart_team.blockSignals(False)
        self.draw_chart(); self.apply_result_filter(self.result_filter.text())

    def start_advanced_analysis(self, options):
        self.advanced_result = None
        for table in (self.adjusted_driver_table, self.adjusted_kart_table, self.adjusted_stint_table, self.match_table, self.sector_table): fill(table, [])
        self.model_info.setPlainText("Trwa wyliczanie analizy skorygowanej…")
        self.advanced_status.setText("Analiza skorygowana: trwa obliczanie…")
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
            self.advanced_status.setText("Analiza skorygowana niedostępna — szczegóły w zakładce Jakość modelu.")
            return
        self.advanced_result = result
        self.advanced_status.setText("Analiza skorygowana: wartości ujemne oznaczają szybsze tempo; przedziały i oś czasu są orientacyjne. Szczegóły: Jakość modelu." if result.model_available else "Analiza skorygowana niedostępna z powodu danych; porównania surowe są dostępne. Szczegóły: Jakość modelu.")
        def signed(v): return f"{v:+.3f} s" if v is not None else "—"
        def rows_for(items):
            return [[r["name"], signed(r["effect"]) if r["enough"] else "—", signed(r["low"]) if r["enough"] else "—", signed(r["high"]) if r["enough"] else "—", signed(r["sensitivity"]) if r["enough"] else "—", r["stints"], r["counterparts"], r["laps"],
                     "Dostępna" if r["enough"] else "Mało porównań"] for r in items]
        fill(self.adjusted_driver_table, rows_for(result.drivers)); fill(self.adjusted_kart_table, rows_for(result.karts))
        fill(self.adjusted_stint_table, [[r["team"], r["stint"], r["driver"], r["kart"], f"{r['start_min']}–{r['end_min']} min", r["laps"],
              f"{r['raw']:.3f} s", signed(r["conditions"]), signed(r["kart_effect"]), f"{r['adjusted']:.3f} s"] for r in result.stints])
        fill(self.match_table, [[r["driver"], r["kart"], r["team"], r["stint"], r["laps"], f"{r['first_lap']}–{r['last_lap']}",
              f"{r['first_window']*options['window_minutes']}–{(r['last_window']+1)*options['window_minutes']} min", f"{r['median']:.3f} s", signed(r['drift']), r['warmup']] for r in result.comparisons])
        fill(self.sector_table, [[r['driver'], r['kart'], r['team'], r['stint'], r['laps'], f"{r['s1']:.3f} s", f"{r['s2']:.3f} s"] for r in result.sectors])
        d = result.diagnostics
        explanation = ["ANALIZA SKORYGOWANA — INTERPRETACJA", "Wartości w sekundach na okrążenie względem przeciętnego kierowcy lub gokarta w tym wydarzeniu. Ujemna wartość oznacza szybsze tempo.",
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
            for kind, values in (("Kierowca", result.drivers), ("Gokart", result.karts)):
                for r in values:
                    rows.append([event, kind, r["name"], f"{r['effect']:+.3f} s" if r['enough'] else "—", f"{r['low']:+.3f} s" if r['enough'] else "—", f"{r['high']:+.3f} s" if r['enough'] else "—", r["stints"],
                                 "Dostępna" if r["enough"] else "Mało porównań", filename])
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
        if trend:
            series_list = []; series = None; previous = None
            for point in trend:
                if previous is None or point["minutes"]-previous > window_minutes*1.1:
                    series = QLineSeries(); chart.addSeries(series); series_list.append(series)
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
                    pen = QPen(QColor("#e9b55f")); pen.setStyle(Qt.PenStyle.DashLine); marker.setPen(pen)
                    chart.addSeries(marker); marker.attachAxis(axis_x); marker.attachAxis(axis_y)
        self.trend_chart.setChart(chart)

    def apply_result_filter(self, query):
        text = query.strip().casefold()
        for table in (self.driver_table, self.stint_table, self.kart_table, self.compare_table,
                      self.adjusted_driver_table, self.adjusted_kart_table, self.adjusted_stint_table, self.match_table, self.sector_table, self.history_table):
            for row in range(table.rowCount()):
                content = " ".join(value(table, row, col) for col in range(table.columnCount())).casefold()
                table.setRowHidden(row, bool(text) and text not in content)

    def draw_chart(self):
        laps = [l for l in self.analyzed.get(self.chart_team.currentText(), []) if l.kind == "normal"]
        chart = QChart(); chart.setTitle("Tempo wyścigowe — czas okrążenia")
        chart.setTheme(QChart.ChartTheme.ChartThemeDark); chart.legend().hide()
        series = QLineSeries()
        for lap in laps: series.append(lap.number, lap.time_ms / 1000)
        chart.addSeries(series)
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
    app = QApplication(sys.argv); app.setStyle("Fusion"); app.setStyleSheet(STYLE)
    window = Window(); window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
