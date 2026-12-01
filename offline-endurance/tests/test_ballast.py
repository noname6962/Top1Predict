from statistics import median

import numpy as np
import pytest

from analysis_core import performance
from analysis_core.ballast import BallastRule, infer_ballast
from analysis_core.history import analyze_document
from analysis_core.models import Lap, Source
from analysis_core.performance import Observation, analyze
from app import Window, fill
from storage import load_event
from test_performance import simulated_race


def race_with_ballast():
    laps = simulated_race()
    heavy = dict(zip(laps, [2, 5, 8, 3, 7]))
    for team, rows in laps.items():
        for lap in rows:
            if lap.stint == heavy[team]:
                lap.time_ms += 350
    return laps, heavy


def test_recovers_hidden_class_even_when_other_stints_are_slower():
    laps, heavy = race_with_ballast()
    base = analyze(laps, window_minutes=2, all_stints=False)
    model = analyze(laps, window_minutes=2, all_stints=False, ballast_rule=BallastRule(10, tuple(laps), {}))
    assert model.ballast.status == "fitted"
    assert model.ballast.seconds == pytest.approx(.35, abs=.035)
    assert model.diagnostics["interval_method"] == "ballast_full_required"
    assert model.observations == base.observations and model.comparisons == base.comparisons
    for team, record in model.ballast.teams.items():
        slowest = max(range(1, 11), key=lambda s: median(l.time_ms for l in laps[team] if l.stint == s))
        assert slowest != heavy[team] and record.candidate == heavy[team]
        assert record.alternative != record.candidate and record.comparable == 10
        assert sum(record.probabilities) == pytest.approx(1)
    for kind in ("drivers", "karts"):
        previous = {r["name"]: r["effect"] for r in getattr(base, kind)}
        assert any(abs(r["effect"] - previous[r["name"]]) > .001 for r in getattr(model, kind))
    for row in model.stints:
        assert row["mass_effect"] == pytest.approx(model.ballast.correction(row["team"], row["stint"]))
        assert row["adjusted"] == pytest.approx(row["raw"] - row["conditions"] - row["kart_effect"] - row["mass_effect"])


def test_manual_selection_overrides_speed_and_updates_both_rankings():
    laps, _ = race_with_ballast()
    auto = analyze(laps, window_minutes=2, all_stints=False, ballast_rule=BallastRule(10, tuple(laps), {}))
    fixed = analyze(laps, window_minutes=2, all_stints=False, ballast_rule=BallastRule(10, tuple(laps), {"T0": 1}))
    team = fixed.ballast.teams["T0"]
    assert team.candidate == 2 and team.manual == 1
    assert team.probabilities == (1.,) + (0.,)*9
    assert team.class_label(1) == "100 kg · ręcznie" and team.class_label(2) == "90 kg · ręcznie"
    assert fixed.ballast.correction("T0", 1) == fixed.ballast.seconds > 0
    assert fixed.ballast.correction("T0", 2) == 0
    for kind in ("kart", "driver"):
        assert any(abs(row["effect"] - auto.relative[kind][pair]["effect"]) > .001
                   for pair, row in fixed.relative[kind].items())
    assert fixed.observations == auto.observations


def test_each_validation_fold_redetects_the_class_without_target_laps(monkeypatch):
    laps, _ = race_with_ballast()
    roster = set((team, stint) for team in laps for stint in range(1, 11))
    calls = []

    def checked(rule, observations, residuals, invalid):
        assert len(observations) == len(residuals)
        fitted = infer_ballast(rule, observations, residuals, invalid)
        missing = roster - {(o.team, o.stint) for o in observations}
        if missing:
            assert len(missing) == 1
            team, stint = next(iter(missing))
            assert fitted.teams[team].candidate is None
            assert fitted.exposure(team, stint) > 0
        calls.append(missing)
        return fitted

    monkeypatch.setattr(performance, "infer_ballast", checked)
    r = analyze(laps, window_minutes=2, ballast_rule=BallastRule(10, tuple(laps), {}))
    assert calls[0] == set() and set.union(*calls[1:]) == roster
    assert r.diagnostics["cv_stints"] == 50 and r.diagnostics["interval_method"] == "jackknife"


def test_no_fitted_weight_when_indistinguishable_from_kart_or_lacking_signal():
    laps = simulated_race()
    opts = dict(window_minutes=2, all_stints=False)
    automatic = analyze(laps, **opts, ballast_rule=BallastRule(10, tuple(laps), {}))
    assert automatic.ballast.status == "weak" and automatic.ballast.seconds is None
    assert all(c["mass_effect"] is None for c in automatic.stints)
    heavy = dict.fromkeys(laps, 2)
    for rows in laps.values():
        for lap in rows:
            if lap.stint == 2:
                lap.kart = 99
                lap.time_ms += 400
    model = analyze(laps, **opts, ballast_rule=BallastRule(10, tuple(laps), heavy))
    assert model.model_available and model.ballast.status == "confounded"
    assert model.ballast.seconds is None
    assert all(model.ballast.teams[t].class_label(2) == "100 kg · ręcznie" for t in laps)
    assert model.relative == analyze(laps, **opts).relative


def test_ties_gaps_isolated_driver_and_out_of_rotation_do_not_nominate():
    roster = ("Remis", "Brak 3", "Obcy kierowca", "Błędna rotacja", "Wybór spoza rotacji", "Ręcznie")
    rule = BallastRule(3, roster, {"Wybór spoza rotacji": 4, "Ręcznie": 3})
    obs = []
    for t in roster:
        for s in range(1, 4):
            if s == 3 and t in ("Brak 3", "Ręcznie"):
                continue
            d = "jedyny występ" if t == "Obcy kierowca" and s == 3 else "D"
            for w in (0, 1):
                obs.append(Observation(t, s, d, 1, w, 37, 3, 1, 3))
    result = infer_ballast(rule, obs, np.zeros(len(obs)), {"Błędna rotacja"})
    assert all(row.candidate is None for row in result.teams.values())
    assert result.teams["Remis"].gap_seconds == 0
    for team in ("Brak 3", "Obcy kierowca"):
        assert result.teams[team].comparable == 2
        assert result.exposure(team, 3) == pytest.approx(1/3)
    assert result.teams["Błędna rotacja"].evidence == "Sprawdź granice stintów"
    assert result.teams["Wybór spoza rotacji"].class_label(3) == "Nieustalona"
    assert result.exposure("Ręcznie", 3) == 1 and result.exposure("Ręcznie", 2) == 0


@pytest.mark.parametrize("full", [False, True])
def test_disabled_ballast_matches_base_model_including_validation(full):
    laps, _ = race_with_ballast()
    options = dict(window_minutes=2, all_stints=full)
    rule = BallastRule(10, tuple(laps), {"T0": 1})
    base = analyze(laps, **options)
    disabled = analyze(laps, **options, ballast_rule=rule, apply_ballast=False)
    enabled = analyze(laps, **options, ballast_rule=rule)
    assert disabled.ballast.teams == enabled.ballast.teams
    assert disabled.ballast.status == "disabled" and disabled.ballast.seconds is None
    assert disabled.relative == base.relative and disabled.relative != enabled.relative
    assert disabled.diagnostics == base.diagnostics and disabled.trend == base.trend
    assert disabled.observations == base.observations
    assert [r["adjusted"] for r in disabled.stints] == [r["adjusted"] for r in base.stints]
    assert all(r["mass_effect"] is None for r in disabled.stints)


def test_ballast_picker_save_reopen_change_and_reset_on_partial_event(qtbot, tmp_path):
    w = Window()
    qtbot.addWidget(w)
    fill(w.teams_table, [["A", 1, 10], ["B", 2, 20]], True)
    fill(w.sequence_table, [[30], [20]], True)
    w.sources = [Source("a.mht", "A", [Lap(i, "Jan", 37000) for i in range(1, 9)])]
    w.source_teams = ["A"]
    w.refresh_review()
    w.show_page(4)
    w.forward()
    w.show()
    qtbot.waitUntil(lambda: w.advanced_result is not None)
    w.overview.ballast_link.click()
    assert w.result_sidebar.currentItem().text(0) == "Balast 100 kg"
    assert w.ballast_page.table.rowCount() == 2

    def pick(window, number):
        picker = window.ballast_page.table.cellWidget(0, 1)
        picker.setCurrentIndex(0 if number is None else picker.findData(number))
        qtbot.waitUntil(lambda: window.advanced_result is not None)

    pick(w, 2)
    w.ballast_page.apply_correction.click()
    qtbot.waitUntil(lambda: w.advanced_result is not None)
    assert w.advanced_result.ballast.status == "disabled"
    w.save_path = str(tmp_path / "balast.top1db")
    w.save_event()
    doc = load_event(w.save_path)
    assert doc["ballast_overrides"] == {"1": 2}
    assert doc["analysis_options"]["apply_ballast"] is False
    assert analyze_document(doc).ballast.status == "disabled"
    assert analyze_document(doc).ballast.teams["A"].class_label(2) == "100 kg · ręcznie"
    assert analyze_document({**doc, "endurance": False}).ballast is None
    restored = Window()
    qtbot.addWidget(restored)
    restored.open_event(w.save_path)
    restored.forward()
    restored.forward()
    qtbot.waitUntil(lambda: restored.advanced_result is not None)
    assert restored.ballast_page.table.cellWidget(0, 1).currentData() == 2
    assert not restored.ballast_page.apply_correction.isChecked()
    restored.ballast_page.apply_correction.click()
    qtbot.waitUntil(lambda: restored.advanced_result is not None)
    assert restored.advanced_result.ballast.status != "disabled"
    pick(restored, 1)
    assert restored.advanced_result.ballast.teams["A"].class_label(2) == "90 kg · ręcznie"
    pick(restored, None)
    restored.save_event()
    doc = load_event(w.save_path)
    assert doc["ballast_overrides"] == {}
    assert [a["after"] for a in doc["corrections"]] == [2, 1, "Automatycznie"]
    assert doc["sources"][0]["laps"][0]["time_ms"] == 37000
