from copy import deepcopy

from PySide6.QtCore import Qt

from analysis_core.history import analyze_document
from analysis_core.models import Lap, Source
from app import Window, fill
from storage import load_event
from test_performance import simulated_race


def small_event(qtbot):
    w = Window()
    qtbot.addWidget(w)
    fill(w.teams_table, [["Niebiescy", 1, 7]], True)
    fill(w.sequence_table, [[7]], True)
    laps = [Lap(i, "Ada", 39400 if i == 13 else 37000, 19000, 20400 if i == 13 else 18000)
            for i in range(1, 25)]
    w.sources = [Source("wyniki.mht", "Niebiescy", laps, content_b64="b3J5Z2luYWw=")]
    w.source_teams = ["Niebiescy"]
    w.refresh_review()
    w.show_page(4)
    w.forward()
    w.show()
    qtbot.waitUntil(lambda: w.advanced_result is not None)
    return w


def test_from_plotted_lap_to_review_exclusion_correction_and_reopen(qtbot, tmp_path):
    w = small_event(qtbot)
    assert w.result_pages.currentWidget() is w.overview
    panel = w.overview.laps
    qtbot.waitUntil(lambda: bool(panel.plot.points))
    i = next(i for i, d in enumerate(panel.plot.rows) if d.lap.number == 13)
    qtbot.mouseClick(panel.plot, Qt.MouseButton.LeftButton, pos=panel.plot.points[i].toPoint())
    assert w.result_pages.currentWidget() is w.quality
    assert w.quality.selected().key == ("Niebiescy", 13)
    details = w.quality.detail.toPlainText()
    assert "wyniki.mht" in details and "#12" in details and "#14" in details and "20.400 s" in details
    w.quality.note.setText("potwierdzone z nagrania")
    w.quality.action_buttons[2].click()
    qtbot.waitUntil(lambda: w.advanced_result is not None)
    assert w.quality.selected().review["status"] == "excluded"
    assert not w.quality.selected().eligible
    assert 13 not in {d.lap.number for d in panel.plot.rows}
    assert all(13 not in o.lap_numbers for o in w.advanced_result.observations)
    assert not any(min(run) < 13 < max(run) for run in
                   [[panel.plot.rows[i].lap.number for i in segment] for segment in panel.plot.runs])
    w.quality.action_buttons[-1].click()
    assert w.stack.currentIndex() == 4 and w.review_tabs.currentIndex() == 2
    assert w.lap_table.item(w.lap_table.currentRow(), 0).text() == "13"
    w.correction_note.setText("spisano z karty")
    w.lap_table.currentItem().setText("pit")
    path = str(tmp_path / "offline.top1db")
    w.save_path = path
    w.save_event()
    doc = load_event(path)
    assert doc["sources"][0]["content_b64"] == "b3J5Z2luYWw="
    assert doc["sources"][0]["laps"][12]["kind"] == "normal" and doc["sources"][0]["laps"][12]["time_ms"] == 39400
    assert [a["note"] for a in doc["corrections"]] == ["potwierdzone z nagrania", "spisano z karty"]
    evidence = doc["corrections"][0]["evidence"]
    assert evidence["detector"] == "MAD 1.0" and evidence["signals"] and evidence["source_time_ms"] == 39400
    restored = Window()
    qtbot.addWidget(restored)
    restored.open_event(path)
    restored.forward()
    restored.forward()
    qtbot.waitUntil(lambda: restored.advanced_result is not None)
    actual = restored.advanced_result.decisions[12]
    historical = analyze_document(doc).decisions[12]
    assert actual.reasons == historical.reasons and actual.review == historical.review
    assert {"wyłączone okrążenie", "pit", "typ ustawiony ręcznie"} == set(actual.reasons)
    restored.focus_quality_lap(*actual.key)
    restored.quality.action_buttons[3].click()
    qtbot.waitUntil(lambda: restored.advanced_result is not None)
    assert not restored.quality.selected().review and "pit" in restored.quality.selected().reasons
    changed_source = deepcopy(doc)
    changed_source["sources"][0]["content_b64"] = "bm93ZQ=="
    assert not analyze_document(changed_source).decisions[12].review


def test_same_numeric_effects_in_graph_table_and_pairwise_contrasts(qtbot, tmp_path):
    w = Window()
    qtbot.addWidget(w)
    w.analyzed = simulated_race()
    opts = dict(window_minutes=5, offsets={}, events=[], excluded_stints=[])
    w.start_advanced_analysis(opts)
    qtbot.waitUntil(lambda: w.advanced_result is not None)
    picker = w.overview.reference
    picker.setCurrentIndex(0)
    assert w.reference_groups == {"kart"}
    for row in w.overview.effects.rows:
        numeric = next(r for r in w.advanced_result.karts if r["name"] == row["name"])
        assert row["effect"] == numeric["effect"] and row["low"] == numeric["low"]
    picker.setCurrentIndex(picker.count()-1)
    reference = picker.currentData()
    assert w.references["kart"] == reference and not w.reference_groups
    table = w.adjusted_kart_table
    for i, row in enumerate(w.effect_views["kart"].rows):
        pair = w.advanced_result.relative["kart"][row["name"], reference]
        assert table.item(i, 0).text() == str(row["name"])
        assert table.item(i, 1).text() == f"{pair['effect']:+.3f} s"
        assert row["high"] == (None if row["is_reference"] else pair["high"])
    table.column_filters[0] = {"values": {str(reference)}, "low": None, "high": None}
    table.apply_filters()
    assert [r["name"] for r in w.effect_views["kart"].rows] == [reference]
    assert w.effect_views["kart"].rows[0]["low"] is None
    table.clear_filters()
    w.overview.laps.stint.setCurrentIndex(0)
    w.overview.laps.mode.setCurrentIndex(w.overview.laps.mode.findData("model"))
    assert {d.key for d in w.overview.laps.plot.rows} == {
        d.key for d in w.advanced_result.decisions if d.in_model and d.team == w.overview.laps.team.currentText()}
    # Preferencje widoku zapisują się nawet przy zmianie kategorii.
    fill(w.teams_table, [["T", 1, 1]], True)
    fill(w.sequence_table, [[1]], True)
    w.choose_reference("driver", True, None)
    w.save_path = str(tmp_path / "references.top1db")
    w.save_event()
    w.open_event(w.save_path)
    assert w.reference_groups == {"driver"} and w.references["kart"] == reference


def test_dashboard_pending_link_resets_filter_and_control_sample_is_repeatable(qtbot):
    w = small_event(qtbot)
    assert w.overview.metrics[1].number.text() == "—"
    assert w.overview.effects.rows == []
    w.focus_quality_lap("Niebiescy", 12)
    assert not w.quality.selected().signals
    w.quality.search.setText("nieobecny zespół")
    w.overview.metrics[3].click()
    assert w.quality.mode.currentData() == "pending" and w.quality.selected().key == ("Niebiescy", 13)
    pool = w.quality.sample.copy()
    w.quality.mode.setCurrentIndex(w.quality.mode.findData("sample"))
    assert all(not d.signals for d in w.quality.model.rows)
    assert len(pool) == len(w.quality.model.rows)
    w.start_advanced_analysis(w.read_advanced_options())
    qtbot.waitUntil(lambda: w.advanced_result is not None)
    assert w.quality.sample == pool
