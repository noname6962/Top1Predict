import pytest
from email.message import EmailMessage
from PySide6.QtCore import Qt
from app import Window, fill, make_table
from analysis_core.rotation import InputError
from analysis_core.models import Lap, Source


def test_weather_view_independent_of_event_and_handles_scenarios(qtbot, tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from PySide6.QtWidgets import QPushButton
    import app

    calls = []

    def dashboard(path, *, temp_c, rh_pct):
        calls.append((path, temp_c, rh_pct))
        if path.name == "broken.db":
            raise ValueError("Invalid SQLite file")
        return dict(summary=[{"sesja": "3H", "okrążenia": 32, "pogoda": 30, "czyste": 28}],
                    hourly=[{"godzina": "16:00", "temp_c": 7.8, "rh_pct": 87.6, "źródło": "IMGW"}],
                    predictions=[dict(kierowca="A", gokart="22", tempo_s=38.13, korekta_s=-0.11,
                                      tryb="pogoda", stinty=20)],
                    validation=dict(rounds=9, weather_mae_ms=57, driver_accuracy=.8, driver_pairs=10),
                    mode="Wariant testowy")

    monkeypatch.setitem(sys.modules, "top1_history.pipeline", SimpleNamespace(dashboard=dashboard))
    monkeypatch.setattr(app, "__file__", str(tmp_path / "app.py"))
    window = Window()
    qtbot.addWidget(window)
    window.event_name.setText("Test")
    next(b for b in window.findChildren(QPushButton) if b.text() == "Prognozy i pogoda").click()
    w = window.weather_dialog
    assert w.path.text() == str(tmp_path / "private" / "top1.sqlite")
    assert not calls and "Brak pliku" in w.status.text()
    db = tmp_path / "other.sqlite"
    db.touch()
    monkeypatch.setattr(app.QFileDialog, "getOpenFileName", lambda *args: (str(db), ""))
    w.choose()
    qtbot.waitUntil(lambda: w.worker is None)
    assert calls == [(db, None, None)]
    assert w.summary.item(0, 1).text() == "32"
    assert w.hourly.item(0, 3).text() == "IMGW"
    assert w.predictions.item(0, 3).text() == "-0.11"
    assert w.validation.item(5, 1).text() == "0.057 s"
    qtbot.keyClicks(w.temp, "9,5")
    assert w.predictions.rowCount() == 0
    w.humidity.setText("105")
    w.reload()
    assert len(calls) == 1 and "100%" in w.status.text()
    w.humidity.setText("81")
    w.reload()
    qtbot.waitUntil(lambda: w.worker is None)
    assert calls[-1] == (db, 9.5, 81.)
    w.reset_scenario()
    qtbot.waitUntil(lambda: w.worker is None)
    assert calls[-1] == (db, None, None)
    db = tmp_path / "broken.db"
    db.touch()
    w.choose()
    qtbot.waitUntil(lambda: w.worker is None)
    assert "Invalid SQLite file" in w.status.text() and w.predictions.rowCount() == 0
    assert w.controls.isEnabled()
    w.close()
    assert window.stack.currentIndex() == 0 and window.event_name.text() == "Test"


def test_weather_view_reads_real_sqlite_without_writes(qtbot, tmp_path):
    from app import WeatherDialog
    from top1_history.store import import_day
    start = "2024-12-28T11:00:00+00:00"
    seen = "2024-12-28T11:10:00+00:00"
    laps = [dict(run_id="r", team="A", lap_number=n, duration_ms=42000,
                 driver="Jan", kart="8", stint=1, observed_at=seen,
                 weather_hour=start, kind="normal", pit=False) for n in (1, 2, 3)]
    race = dict(session_id="test", event_id="e-2024-12-28", started_at=start,
                ended_at=seen, stage="race", name="4H", laps=laps)
    sample = dict(station="W", valid_at=start, available_at=seen, temp_c=8.0,
                  rh_pct=80., source="test", kind="outdoor")
    db = tmp_path / "top1.sqlite"
    import_day(db, [race], [sample])
    before = db.read_bytes()
    view = WeatherDialog(None)
    qtbot.addWidget(view)
    view.path.setText(str(db))
    view.reload()
    qtbot.waitUntil(lambda: view.worker is None)
    assert db.read_bytes() == before
    assert view.predictions.rowCount() == 1
    assert view.predictions.item(0, 0).text() == "Jan"
    assert view.predictions.item(0, 4).text() == "Bazowy"
    assert view.predictions.item(0, 6).text() == "2024-12-28"
    assert view.summary.item(0, 2).text() == "3"
    assert view.hourly.rowCount() == 1
    view.search.setText("Trening")
    assert view.predictions.isRowHidden(0)
    view.clear_search()
    assert not view.predictions.isRowHidden(0)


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


def test_advanced_options_survive_event_save_and_open(qtbot, tmp_path, monkeypatch):
    w = Window(); qtbot.addWidget(w)
    fill(w.teams_table, [["A", 1, 10], ["B", 2, 20]], True)
    fill(w.sequence_table, [[30], [20]], True)
    w.rotation = __import__("analysis_core.rotation", fromlist=["reconstruct"]).reconstruct(w.read_teams(), w.read_sequence())
    w.update_offset_table(); w.offset_table.item(0, 1).setText("12.5")
    w.window_minutes.setValue(3); w.exclude_after.setChecked(True)
    fill(w.events_table, [[12, 14.5, "żółta flaga", "tak"]], True)
    fill(w.excluded_stints_table, [["A", 1]], True)
    w.history_paths = ["C:/zapisane/wydarzenie.top1db"]
    path = str(tmp_path / "event.top1db"); w.save_path = path; w.save_event()
    restored = Window(); qtbot.addWidget(restored)
    monkeypatch.setattr("app.QFileDialog.getOpenFileName", lambda *a, **k: (path, ""))
    restored.open_event(); options = restored.read_advanced_options()
    assert options["offsets"]["A"] == 12.5
    assert options["window_minutes"] == 3 and options["exclude_first_after_change"]
    assert options["events"][0]["exclude"] and options["events"][0]["label"] == "żółta flaga"
    assert options["excluded_stints"] == [{"team": "A", "stint": 1}]
    assert restored.history_paths == ["C:/zapisane/wydarzenie.top1db"]


def test_advanced_gui_displays_insufficient_data_and_raw_comparisons(qtbot):
    w = Window(); qtbot.addWidget(w)
    fill(w.teams_table, [["A", 1, 10], ["B", 2, 20]], True)
    fill(w.sequence_table, [[30], [20]], True)
    w.sources = [Source("a.mht", "A", [Lap(i, "Jan", 37000) for i in range(1, 12)])]
    w.source_teams = ["A"]; w.refresh_review(); w.refresh_results()
    w.start_advanced_analysis(w.read_advanced_options())
    qtbot.waitUntil(lambda: w.advanced_result is not None, timeout=5000)
    assert not w.advanced_result.model_available
    assert "Model skorygowany niedostępny" in w.model_info.toPlainText()
    assert w.match_table.rowCount() >= 1


def test_advanced_gui_populates_model_on_connected_event(qtbot):
    from test_performance import simulated_race
    w = Window(); qtbot.addWidget(w)
    w.analyzed = simulated_race()
    opts = {"window_minutes": 5, "offsets": {}, "events": [], "exclude_first_after_change": False, "excluded_stints": []}
    w.start_advanced_analysis(opts)
    qtbot.waitUntil(lambda: w.advanced_result is not None, timeout=10000)
    assert w.advanced_result.model_available
    assert w.adjusted_driver_table.rowCount() == 10
    assert w.adjusted_kart_table.rowCount() == 5
    assert w.adjusted_stint_table.rowCount() == 50
    assert "Sprawdzian na" in w.model_info.toPlainText()
    assert "Ujemna wartość oznacza szybsze tempo" in w.model_info.toPlainText()


def test_history_worker_handles_event_without_comparability(qtbot, tmp_path):
    from dataclasses import asdict
    from storage import save_event
    w = Window(); qtbot.addWidget(w)
    doc = {"event_name": "Test", "teams": [{"name": "T", "number": 1, "last_kart": 10}], "sequence": [10],
           "sources": [{"laps": [asdict(Lap(i, "A", 37000)) for i in range(1, 11)]}], "source_teams": ["T"]}
    path = tmp_path / "history.top1db"; save_event(path, doc)
    w.history_paths = [str(path)]; w.start_history()
    qtbot.waitUntil(lambda: w.history_worker is None, timeout=10000)
    assert "Brak modelu: Test" in w.history_status.text()
    assert w.history_table.rowCount() == 0


def test_result_column_filters_combine_with_search_and_sort(qtbot):
    w = Window(); qtbot.addWidget(w)
    table = w.driver_table
    fill(table, [["Ala", 2, "1", 10, 10, "37.000 s", "37.100 s", "37.200 s", "0.100 s", "OK"],
                 ["Basia", 3, "2", 12, 12, "38.000 s", "38.100 s", "38.200 s", "0.200 s", "OK"],
                 ["Adam", 4, "3", 14, 14, "39.000 s", "39.100 s", "39.200 s", "0.300 s", "OK"]])
    table.column_filters[1] = {"values": None, "low": 3, "high": 4}
    w.apply_result_filter("a")
    assert [table.isRowHidden(i) for i in range(3)] == [True, False, False]
    table.sort_header(1); table.sort_header(1)
    assert [table.item(i, 0).text() for i in range(3) if not table.isRowHidden(i)] == ["Adam", "Basia"]
    table.clear_filters(); w.apply_result_filter("adam")
    assert [table.item(i, 0).text() for i in range(3) if not table.isRowHidden(i)] == ["Adam"]


def test_each_result_page_shows_its_content_when_opened(qtbot):
    w = Window(); qtbot.addWidget(w)
    w.show(); w.show_page(5)
    for group_index in range(w.result_sidebar.topLevelItemCount()):
        group = w.result_sidebar.topLevelItem(group_index)
        for index in range(group.childCount()):
            entry = group.child(index)
            w.result_sidebar.setCurrentItem(entry)
            qtbot.waitUntil(lambda: w.result_pages.currentIndex() == entry.data(0, Qt.ItemDataRole.UserRole))
            page = w.result_pages.currentWidget()
            content = page.layout().itemAt(page.layout().count()-1).widget()
            assert content is not None and content.isVisible(), entry.text(0)
            assert content.height() > 0, entry.text(0)


def test_result_sidebar_is_app_level_and_help_matches_active_table(qtbot):
    from PySide6.QtWidgets import QLabel, QPushButton
    w = Window(); qtbot.addWidget(w); w.show()
    assert w.sidebar_container.isHidden()
    w.show_page(5)
    assert w.sidebar_container.isVisible() and not w.step_label.isVisible()
    assert not w.stack.isAncestorOf(w.result_sidebar)
    group = w.result_sidebar.topLevelItem(0)
    w.result_sidebar.setCurrentItem(group.child(0))
    page = w.result_pages.currentWidget()
    next(b for b in page.findChildren(QPushButton) if b.text() == "Wyjaśnij wskaźniki").click()
    text = " ".join(label.text() for label in page.findChildren(QLabel) if label.isVisible())
    assert "IQR:" in text and "Efekt s/okr.:" not in text and "Koniec − początek:" not in text
    w.result_sidebar.setCurrentItem(group.child(3))
    page = w.result_pages.currentWidget()
    next(b for b in page.findChildren(QPushButton) if b.text() == "Wyjaśnij wskaźniki").click()
    text = " ".join(label.text() for label in page.findChildren(QLabel) if label.isVisible())
    assert "Efekt s/okr.:" in text and "IQR:" not in text and "Koniec − początek:" not in text
    w.show_page(4)
    assert w.sidebar_container.isHidden() and w.step_label.isVisible()


def test_reference_selection_and_exclusion_settings_survive_save(qtbot, tmp_path, monkeypatch):
    from test_performance import simulated_race
    w = Window(); qtbot.addWidget(w)
    w.analyzed = simulated_race()
    w.start_advanced_analysis({"window_minutes": 5, "offsets": {}, "events": [], "exclude_first_after_change": False, "excluded_stints": []})
    qtbot.waitUntil(lambda: w.advanced_result is not None, timeout=10000)
    table = w.adjusted_driver_table
    available = [r for r in w.advanced_result.drivers if r["enough"]]
    best = min(available, key=lambda r: r["effect"])["name"]
    ref_row = next(i for i in range(table.rowCount()) if table.item(i, 0).text() == best)
    assert table.item(ref_row, 1).text() == "+0.000 s"
    selected = max(available, key=lambda r: r["effect"])["name"]
    w.references["driver"] = selected; w.populate_relative("driver")
    best_row = next(i for i in range(table.rowCount()) if table.item(i, 0).text() == best)
    assert table.item(best_row, 1).text().startswith("-")
    fill(w.teams_table, [["A", 1, 10]], True); fill(w.sequence_table, [[10]], True)
    w.sources = [Source("a.mht", "A", [Lap(i, "Jan", 37000) for i in range(1, 8)])]; w.source_teams = ["A"]
    w.excluded_teams = {"A"}; w.excluded_drivers = {"Jan"}
    path = str(tmp_path / "excluded.top1db"); w.save_path = path; w.save_event()
    restored = Window(); qtbot.addWidget(restored)
    monkeypatch.setattr("app.QFileDialog.getOpenFileName", lambda *a, **k: (path, ""))
    restored.open_event()
    assert restored.excluded_teams == {"A"} and restored.excluded_drivers == {"Jan"}


def test_exclusions_recalculate_raw_and_adjusted_without_removing_input(qtbot):
    from types import SimpleNamespace
    from test_performance import simulated_race
    w = Window(); qtbot.addWidget(w)
    w.analyzed = simulated_race()
    w.rotation = SimpleNamespace(teams=list(w.analyzed))
    fill(w.teams_table, [[f"T{i}", i+1, i+1] for i in range(5)], True)
    w.update_exclusion_lists()
    for listing, name in ((w.excluded_team_list, "T0"), (w.excluded_driver_list, "D2")):
        entry = next(listing.item(i) for i in range(listing.count()) if listing.item(i).text() == name)
        entry.setCheckState(Qt.CheckState.Checked)
    w.apply_exclusions()
    qtbot.waitUntil(lambda: w.advanced_result is not None, timeout=10000)
    assert "T0" in w.analyzed and any(lap.driver == "D2" for laps in w.analyzed.values() for lap in laps)
    assert all(o.team != "T0" and o.driver != "D2" for o in w.advanced_result.observations)
    assert all(w.driver_table.item(i, 0).text() != "D2" for i in range(w.driver_table.rowCount()))


def test_timeline_marks_user_events(qtbot):
    w = Window(); qtbot.addWidget(w)
    w.draw_trend([{"minutes": 2.5, "effect": 0}, {"minutes": 7.5, "effect": .1}], 5,
                 [{"start_minutes": 1, "end_minutes": 4, "label": "flaga", "exclude": True}])
    assert len(w.trend_chart.chart().series()) == 3
