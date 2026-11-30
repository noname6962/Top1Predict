import pytest
from email.message import EmailMessage
from PySide6.QtCore import Qt
from app import Window, fill, make_table
from analysis_core.rotation import InputError
from analysis_core.models import Lap, Source


def test_gui_endurance_flow_and_correction(qtbot):
    w = Window(); qtbot.addWidget(w)
    w.event_name.setText("Test")
    w.forward(); assert w.stack.currentIndex() == 1
    fill(w.teams_table, [["A", 1, 10], ["B", 2, 20]], True)
    w.forward(); assert w.stack.currentIndex() == 2
    fill(w.sequence_table, [[30], [20]], True)
    w.forward(); assert w.stack.currentIndex() == 3
    w.sources = [Source("a.mht", "A", [Lap(i, "Jan", 37000 if i != 5 else 67000) for i in range(1, 10)])]
    w.source_teams = ["A"]
    w.refresh_import_table(); w.forward(); assert w.stack.currentIndex() == 4
    assert w.rotation.reference.name == "B"
    assert "Brak MHT" in w.warning_text.toPlainText()
    w.rotation_table.item(0, 1).setText("55")
    assert w.kart_overrides["1"]["1"] == 55
    w.forward(); assert w.stack.currentIndex() == 5
    assert w.driver_table.rowCount() == 1


def test_gui_save_and_reopen_restores_overrides(qtbot, tmp_path, monkeypatch):
    path = str(tmp_path / "event.top1db")
    w = Window(); qtbot.addWidget(w)
    w.event_name.setText("Nocny wyścig")
    fill(w.teams_table, [["A", 1, 10], ["B", 2, 20]], True)
    fill(w.sequence_table, [[30], [20]], True)
    w.sources = [Source("a.mht", "A", [Lap(i, "Jan", 37000) for i in range(1, 8)], content_b64="ZGFuZQ==", information=["Informacja o sektorze"]) ]
    w.source_teams = ["A"]
    w.kart_overrides = {"1": {"1": 44}}
    w.overrides = {"1": {"3": {"kind": "pit"}}}
    w.save_path = path; w.save_event()
    restored = Window(); qtbot.addWidget(restored)
    monkeypatch.setattr("app.QFileDialog.getOpenFileName", lambda *a, **k: (path, ""))
    restored.open_event()
    assert restored.event_name.text() == "Nocny wyścig"
    assert restored.sources[0].content_b64 == "ZGFuZQ=="
    assert restored.sources[0].information == ["Informacja o sektorze"]
    restored.forward()
    assert restored.rotation_table.item(0, 1).text() == "44"
    assert restored.analyzed["A"][2].kind == "pit"
    assert "INFORMACJE — NIEKRYTYCZNE" in restored.warning_text.toPlainText()


def test_sequence_does_not_silently_remove_missing_stint(qtbot):
    w = Window(); qtbot.addWidget(w)
    fill(w.sequence_table, [[10], [""], [20]], True)
    with pytest.raises(InputError, match="pusty wiersz"):
        w.read_sequence()


def test_gui_imports_mht_in_background(qtbot, tmp_path):
    w = Window(); qtbot.addWidget(w)
    fill(w.teams_table, [["A", 1, 10]], True)
    msg = EmailMessage()
    msg.set_content("<div><div>Team:</div><div>A</div></div><table><tr><th>#</th><th>Driver</th><th>Lap Time</th></tr><tr><td>1</td><td>Jan</td><td>37.000</td></tr></table>", subtype="html")
    path = tmp_path / "race.mht"; path.write_bytes(msg.as_bytes())
    w.import_paths([str(path)])
    qtbot.waitUntil(lambda: w.worker is None, timeout=5000)
    assert len(w.sources) == 1 and w.source_teams == ["A"]
    assert w.sources[0].laps[0].time_ms == 37000


def test_header_sort_is_numeric_and_reversed_on_second_click(qtbot):
    table = make_table(["Kierowca", "Stinty", "Czas"]); qtbot.addWidget(table)
    fill(table, [["A", 10, "40.100 s"], ["B", 2, "9.300 s"], ["C", 3, "37.400 s"]])
    table.show()
    header = table.horizontalHeader()
    from PySide6.QtCore import QPoint
    qtbot.mouseClick(header.viewport(), Qt.MouseButton.LeftButton,
                     pos=QPoint(header.sectionViewportPosition(1) + header.sectionSize(1)//2, header.height()//2))
    assert [table.item(r, 1).text() for r in range(3)] == ["2", "3", "10"]
    table.horizontalHeader().sectionClicked.emit(1)
    assert [table.item(r, 1).text() for r in range(3)] == ["10", "3", "2"]
    table.horizontalHeader().sectionClicked.emit(2)
    assert [table.item(r, 2).text() for r in range(3)] == ["9.300 s", "37.400 s", "40.100 s"]
    fill(table, [["A", 10, "40.100 s"], ["B", 2, "9.300 s"]])
    assert table.item(0, 0).text() == "B"


def test_sorting_rotation_keeps_correction_on_selected_team(qtbot):
    w = Window(); qtbot.addWidget(w)
    fill(w.teams_table, [["A", 1, 10], ["B", 2, 20]], True)
    fill(w.sequence_table, [[30], [20]], True)
    w.source_teams = ["A"]
    w.sources = [Source("a.mht", "A", [Lap(i, "Jan", 37000) for i in range(1, 8)])]
    w.refresh_review()
    w.rotation_table.horizontalHeader().sectionClicked.emit(0)
    w.rotation_table.horizontalHeader().sectionClicked.emit(0)
    assert w.rotation_table.item(0, 0).text() == "B"
    w.rotation_table.item(0, 1).setText("55")
    assert w.kart_overrides["2"]["1"] == 55
    assert "1" not in w.kart_overrides


def test_sorting_import_preserves_team_selection_and_removal(qtbot):
    w = Window(); qtbot.addWidget(w)
    fill(w.teams_table, [["A", 1, 10], ["B", 2, 20]], True)
    w.sources = [Source("z.mht", "A", []), Source("a.mht", "B", [])]
    w.source_teams = ["A", "B"]
    w.refresh_import_table()
    w.import_table.horizontalHeader().sectionClicked.emit(0)
    assert w.import_table.item(0, 0).text() == "a.mht"
    combo = w.import_table.cellWidget(0, 2)
    combo.setCurrentIndex(combo.findData("A"))
    assert w.source_teams == ["A", "A"]
    w.import_table.setCurrentCell(0, 0)
    w.remove_source()
    assert [src.name for src in w.sources] == ["z.mht"]
    assert w.source_teams == ["A"]


def test_sorted_lap_correction_uses_lap_number(qtbot):
    w = Window(); qtbot.addWidget(w)
    fill(w.teams_table, [["A", 1, 10], ["B", 2, 20]], True)
    fill(w.sequence_table, [[30], [20]], True)
    w.sources = [Source("a.mht", "A", [Lap(i, "Jan", 37000) for i in range(1, 12)])]
    w.source_teams = ["A"]
    w.refresh_review()
    w.lap_table.horizontalHeader().sectionClicked.emit(0)
    w.lap_table.horizontalHeader().sectionClicked.emit(0)
    assert w.lap_table.item(0, 0).text() == "11"
    w.lap_table.item(0, 5).setText("pit")
    assert w.overrides["1"]["11"]["kind"] == "pit"
