from dataclasses import replace
import random

import pytest

from analysis_core.models import Lap
from analysis_core.performance import analyze, comparison_rows
from analysis_core.selection import MANUAL_LAP
from test_performance import simulated_race


def stint(team="A", count=24, slow_ms=0, fast_ms=0):
    laps = [Lap(n, team, 37000, stint=1, kart=1) for n in range(1, count+1)]
    laps[10].time_ms += slow_ms
    laps[15].time_ms -= fast_ms
    return laps


def test_full_decision_register_preserves_clock_ids_and_overlapping_reasons():
    teams = simulated_race()
    teams["Only"] = [Lap(1, "Other", 37000, stint=1, kart=9)]
    result = analyze(teams, offsets={"Only": 9999}, excluded_drivers=["D1"],
                     excluded_stints=[{"team": "T0", "stint": 1}], exclude_first_after_change=True,
                     events=[{"start_minutes": 0, "end_minutes": .5, "exclude": True}])
    by_id = {d.key: d for d in result.decisions}
    assert len(by_id) == sum(map(len, teams.values()))
    assert {"wyłączony kierowca", "wyłączony stint", "wyłączony okres"} <= set(by_id["T0", 1].reasons)
    assert by_id["T0", 2].start_ms == teams["T0"][0].time_ms
    assert sum(result.exclusions.values()) == sum(not d.eligible for d in result.decisions)
    assert by_id["Only", 1].eligible and not by_id["Only", 1].in_model
    assert "jeden zespół" in by_id["Only", 1].model_status
    assert result.model_available
    expected = {(o.team, n) for o in result.observations for n in o.lap_numbers}
    assert {d.key for d in result.decisions if d.eligible} == expected
    common = {o.window for o in result.observations if o.team != "Only"}
    assert {d.key for d in result.decisions if d.in_model} == {
        (o.team, n) for o in result.observations if o.window in common for n in o.lap_numbers
    }


def test_clock_gap_and_inseparable_model_remain_visible():
    data = {"A": [Lap(1, "A", 37000, stint=1, kart=1), Lap(3, "A", 37000, stint=1, kart=None)],
            "B": [Lap(1, "B", 37000, stint=1, kart=2)]}
    r = analyze(data, sources={"A": "a.mht"}, offsets={"A": 1})
    a, gap, b = r.decisions
    assert a.start_ms == 1000 and a.shared_window and b.shared_window
    assert not r.model_available and not any(d.in_model for d in r.decisions)
    assert gap.source == "a.mht" and gap.start_ms is gap.end_ms is None
    assert gap.reasons == ("brak osi czasu", "brak kierowcy, stintu lub gokarta")
    assert gap.pending


def test_context_marks_both_directions_without_automatically_excluding_them():
    laps = stint(slow_ms=2600, fast_ms=2000)
    laps[0].time_ms += 3000
    r = analyze({"A": laps})
    slow, fast = r.decisions[10], r.decisions[15]
    assert slow.atypical.startswith("Wolniej") and fast.atypical.startswith("Szybciej")
    assert slow.local_median_ms == fast.local_median_ms == 37000
    assert not r.decisions[0].atypical
    assert slow.eligible and fast.eligible and slow.pending and fast.pending
    assert not any(d.atypical for d in analyze({"A": laps[0:8]}).decisions)
    assert not any(d.atypical for d in analyze({"A": stint(slow_ms=50)}).decisions)
    reviewed = analyze({"A": laps}, reviews={"A": {"11": {"status": "excluded"}, "16": {"status": "typical"}}})
    assert reviewed.decisions[10].reasons == (MANUAL_LAP,)
    assert reviewed.decisions[10].atypical and not reviewed.decisions[10].pending
    assert reviewed.decisions[15].eligible and not reviewed.decisions[15].pending
    assert laps[10].time_ms == 39600


def test_no_local_baseline_across_pit_or_excluded_period():
    laps = stint()
    laps[10].kind = "pit"
    r = analyze({"A": laps}, events=[{"start_minutes": 11, "end_minutes": 12, "exclude": True}])
    assert not r.decisions[10].eligible
    assert r.decisions[11].neighbours < 8 and r.decisions[11].local_median_ms is None


def test_coincident_slow_laps_respect_team_clock_and_minimum_distinct_teams():
    teams = {t: stint(t, slow_ms=2000) for t in "ABC"}
    r = analyze(teams)
    assert [d.nearby_teams for d in r.decisions if d.atypical] == [3, 3, 3]
    shifted = analyze(teams, offsets={"C": 80})
    assert not any(d.nearby_teams for d in shifted.decisions)


@pytest.mark.parametrize("seed", [2, 41])
def test_symmetric_fit_and_intervals_survive_renaming_and_row_order(seed):
    data = simulated_race()
    rng = random.Random(seed)
    drivers, karts = list(range(10)), list(range(1, 6))
    rng.shuffle(drivers)
    rng.shuffle(karts)
    maps = {"driver": {f"D{i}": f"Z{v}" for i, v in enumerate(drivers)},
            "kart": dict(enumerate(karts, 1))}
    renamed = {}
    for team in reversed(data):
        laps = [replace(l, driver=maps["driver"][l.driver], kart=maps["kart"][l.kart]) for l in data[team]]
        rng.shuffle(laps)
        renamed[team] = laps
    base, other = analyze(data), analyze(renamed)
    for category, lookup in maps.items():
        _, before = comparison_rows(base, category, group=True)
        _, after = comparison_rows(other, category, group=True)
        by_name = {r["name"]: r for r in after}
        for r in before:
            for key in ("effect", "low", "high", "sensitivity"):
                assert by_name[lookup[r["name"]]][key] == pytest.approx(r[key], abs=1e-8)
        for (name, ref), estimate in base.relative[category].items():
            assert other.relative[category][lookup[name], lookup[ref]] == pytest.approx(estimate, abs=1e-8)


def test_complete_stint_sensitivity_and_pair_counts():
    r = analyze(simulated_race(), all_stints=True)
    assert r.diagnostics["cv_attempted"] == r.diagnostics["stints"] == 50
    assert r.diagnostics["cv_stints"] > 6
    assert sum(r.diagnostics["pair_stints"].values()) == 50
    loners = analyze({"A": stint("A"), "B": [replace(l, kart=2) for l in stint("B")]})
    assert loners.diagnostics["bridges"] == [("A", 1), ("B", 2)]


def test_full_intervals_require_all_identifiable_refits():
    from validation.check_offline import race
    data, _ = race(62, "most")
    r = analyze(data)
    assert r.model_available and r.diagnostics["bridges"]
    assert r.diagnostics["cv_stints"] < r.diagnostics["cv_attempted"]
    pair = r.relative["kart"][1, 5]
    assert pair["effect"] is not None and pair["low"] is pair["high"] is None
    assert r.diagnostics["interval_method"] == "unavailable"
    quick = analyze(data, all_stints=False)
    assert quick.diagnostics["interval_method"] == "sandwich"
    assert quick.relative["kart"][1, 5]["effect"] == pytest.approx(pair["effect"])


def test_jackknife_interval_is_computed_from_stint_refits():
    import numpy as np
    from analysis_core import performance
    from unittest.mock import patch
    fits = []
    fit = performance._fit_robust
    def record(*args, **kwargs):
        beta, weights = fit(*args, **kwargs)
        fits.append(beta.copy())
        return beta, weights
    with patch.object(performance, "_fit_robust", record):
        r = analyze(simulated_race())
    assert r.diagnostics["interval_method"] == "jackknife"
    assert len(fits) == r.diagnostics["stints"] + 1
    # Pierwsze dwa efekty kierowców to współrzędne 1 i 2 w bazie kontrastów.
    deltas = np.array([beta[1]-beta[2] for beta in fits[1:]])
    se = np.sqrt((len(deltas)-1)*np.mean((deltas-deltas.mean())**2))
    pair = r.relative["driver"]["D0", "D1"]
    assert pair["high"]-pair["low"] == pytest.approx(2*1.96*se)
