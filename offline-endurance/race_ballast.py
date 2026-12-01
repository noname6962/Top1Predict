"""Stinty klasy 100 kg — hipotezy z tempa i ręczne wskazania zespołów."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHeaderView, QLabel,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)


class BallastPage(QWidget):
    selected = Signal(str, object)

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.apply_correction = QCheckBox("Uwzględniaj balast 100 kg w analizie tego wyścigu")
        self.apply_correction.setChecked(True)
        layout.addWidget(self.apply_correction)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setObjectName("cardTitle")
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Zespół", "Wybór 100 kg", "Kandydat", "Alternatywa",
                                             "Przewaga", "Porównano", "Sygnał z tempa"])
        self.table.setAccessibleName("Wybór jednego stintu 100 kg dla każdego zespołu")
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(35)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeaderItem(4).setToolTip("O ile bardziej zwolnił kandydat od drugiego stintu po korekcie kierowcy, gokarta i czasu wyścigu.")
        self.table.horizontalHeaderItem(5).setToolTip("Stinty z dostatecznymi pomiarami / stinty w rotacji.")
        layout.addWidget(self.table, 1)
        note = QLabel("Kandydat i alternatywa wynikają z tempa. Wybierz stint z rozpiski zespołu, aby ustawić "
                      "mu 100 kg, a pozostałym 90 kg. Kliknij Zapisz, aby zachować wskazania i ustawienie korekty.")
        note.setObjectName("subtitle")
        note.setWordWrap(True)
        layout.addWidget(note)

    def set_result(self, mass):
        self.table.setRowCount(0)
        self.apply_correction.setEnabled(mass is not None)
        if mass is None:
            self.summary.setText("Do porównania potrzebna jest rotacja wydarzenia endurance.")
            return
        self.summary.setText(mass.description())
        self.table.setRowCount(len(mass.teams))
        for i, (team, record) in enumerate(sorted(mass.teams.items())):
            count = len(record.probabilities)
            picker = QComboBox()
            picker.setAccessibleName(f"Stint 100 kg · {team}")
            picker.addItem("Automatycznie", None)
            for stint in range(1, count+1):
                picker.addItem(f"Stint {stint}", stint)
            if record.manual is not None:
                pos = picker.findData(record.manual)
                if pos < 0:
                    picker.addItem(f"Poza rotacją ({record.manual})", record.manual)
                    pos = picker.count()-1
                picker.setCurrentIndex(pos)
            picker.currentIndexChanged.connect(lambda index, t=team, w=picker: self.selected.emit(t, w.itemData(index)))
            self.table.setCellWidget(i, 1, picker)
            self.table.setItem(i, 0, QTableWidgetItem(team))
            gap = f"{record.gap_seconds:.3f} s" if record.gap_seconds is not None else "—"
            for col, value in enumerate((record.candidate or "—", record.alternative or "—", gap,
                                         f"{record.comparable} / {count}", record.evidence), start=2):
                cell = QTableWidgetItem(str(value))
                if col < 6:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(i, col, cell)
