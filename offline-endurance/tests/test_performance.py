import random

import pytest
from analysis_core.models import Lap
from analysis_core.performance import analyze, prepare_observations
from analysis_core.history import analyze_document


def simulated_race():
    rng = random.Random(44)
    teams = {}
    for team in range(5):
        laps = []; number = 0; elapsed = 0
        for stint in range(1, 11):
            driver_id = team*2 + stint % 2
            kart = (team + stint) % 5 + 1
            for _ in range(7 + rng.randrange(3)):
                number += 1
                conditions = (elapsed / 1000 // 300) * .04
                seconds = 37 + (driver_id-4.5)*.10 + (kart-3)*.13 + conditions + rng.gauss(0, .03)
                time_ms = round(seconds * 1000); elapsed += time_ms
                laps.append(Lap(number, f"D{driver_id}", time_ms, kind="normal", stint=stint, kart=kart))
        teams[f"T{team}"] = laps
    return teams


def test_model_recovers_simulated_driver_and_kart_effects():
    result = analyze(simulated_race())
    assert result.model_available
    assert result.diagnostics["components"] == 1
    for row in result.karts:
        assert row["effect"] == pytest.approx((row["name"]-3)*.13, abs=.08)
        assert row["low"] <= row["effect"] <= row["high"]
    for row in result.drivers:
        assert row["effect"] == pytest.approx((int(row["name"][1:])-4.5)*.10, abs=.08)
    assert result.diagnostics["cv_stints"] > 0
    assert result.diagnostics["cv_model_mae"] < result.diagnostics["cv_reference_mae"]
    assert len(result.stints) == 50


def test_relative_effects_use_pairwise_contrasts_and_reverse_consistently():
    result = analyze(simulated_race())
    a, b = result.drivers[:2]
    ab = result.relative["driver"][(a["name"], b["name"])]
    ba = result.relative["driver"][(b["name"], a["name"])]
    assert ab["effect"] == pytest.approx(a["effect"] - b["effect"])
    assert ab["low"] == pytest.approx(-ba["high"])
    assert ab["high"] == pytest.approx(-ba["low"])
    assert ab["sensitivity"] == pytest.approx(ba["sensitivity"])
    assert result.relative["driver"][(a["name"], a["name"])]["effect"] == 0


def test_excluding_driver_keeps_elapsed_time_and_excluding_team_keeps_sources():
    teams = {"A": [Lap(1, "Wykluczony", 60000, stint=1, kart=1),
                   Lap(2, "Drugi", 37000, stint=2, kart=2)],
             "B": [Lap(1, "Drugi", 37000, stint=1, kart=1)]}
    obs, _, excluded = prepare_observations(teams, window_minutes=1, excluded_drivers=["Wykluczony"], excluded_teams=["B"])
    assert [(o.team, o.driver, o.window) for o in obs] == [("A", "Drugi", 1)]
    assert excluded["wyłączony kierowca"] == 1 and excluded["wyłączony zespół"] == 1
    assert len(teams["A"]) == 2 and len(teams["B"]) == 1


def test_disconnected_graph_does_not_create_rankings():
    teams = {}
    for team in range(2):
        teams[str(team)] = [Lap(i, f"D{team}", 37000, kind="normal", stint=(i-1)//8+1, kart=team+1) for i in range(1, 33)]
    result = analyze(teams)
    assert not result.model_available
    assert not result.drivers and not result.karts
    assert result.diagnostics["components"] == 2
    assert result.comparisons


def test_missing_lap_does_not_create_fabricated_race_clock():
    laps = [Lap(1, "A", 37000, stint=1, kart=1), Lap(3, "A", 38000, stint=1, kart=1)]
    obs, warnings, exclusions = prepare_observations({"Team": laps})
    assert len(obs) == 1 and obs[0].laps == 1
    assert exclusions["brak osi czasu"] == 1
    assert any("luka" in warning for warning in warnings)


def test_offset_events_and_first_after_change_filter():
    laps = [Lap(1, "A", 37000, kind="start", stint=1, kart=1),
            Lap(2, "A", 67000, kind="change", stint=1, kart=1),
            Lap(3, "B", 39000, kind="normal", stint=2, kart=2),
            Lap(4, "B", 37000, kind="normal", stint=2, kart=2)]
    obs, _, excluded = prepare_observations({"T": laps}, offsets={"T": 60},
        events=[{"start_minutes": 3, "end_minutes": 4, "exclude": True}], exclude_first_after_change=True)
    assert not obs
    assert excluded["pierwsze po zmianie"] == 1
    assert excluded["wyłączony okres"] == 1


def test_small_or_partial_event_never_produces_confident_ranking():
    laps = [Lap(i, "A", 37000, stint=1, kart=1) for i in range(1, 20)]
    result = analyze({"T": laps})
    assert not result.model_available and result.drivers == [] and result.karts == []


def test_excluding_a_stint_and_validating_sectors():
    laps = [Lap(1, "A", 37000, 19500, 17500, stint=1, kart=1),
            Lap(2, "A", 37000, 19500, 18000, stint=1, kart=1),
            Lap(3, "B", 37000, 19500, 17500, stint=2, kart=2)]
    result = analyze({"T": laps}, excluded_stints=[{"team": "T", "stint": 2}])
    assert result.exclusions["wyłączony stint"] == 1
    assert len(result.sectors) == 1 and result.sectors[0]["laps"] == 1
    assert result.sectors[0]["s1"] == 19.5


def test_stint_warmup_uses_three_consecutive_laps_and_exposes_start_position():
    times = [38000, 37500, 37000, 37100, 37200, 37000, 37100]
    laps = [Lap(i, "A", time, stint=1, kart=1) for i, time in enumerate(times, 1)]
    result = analyze({"T": laps})
    assert result.comparisons[0]["warmup"] == 3


def test_history_reconstructs_saved_event_without_merging_entities():
    from dataclasses import asdict
    laps = [Lap(i, "A", 37000) for i in range(1, 11)]
    doc = {"teams": [{"name": "T", "number": 1, "last_kart": 10}], "sequence": [10],
           "sources": [{"laps": [asdict(lap) for lap in laps]}], "source_teams": ["T"],
           "analysis_options": {"excluded_stints": [{"team": "T", "stint": 1}]}}
    result = analyze_document(doc)
    assert not result.model_available
    assert result.exclusions["wyłączony stint"] == 9  # pierwsze jest oznaczone jako start


def test_history_respects_saved_team_and_driver_exclusions():
    from dataclasses import asdict
    laps = [Lap(i, "A", 37000) for i in range(1, 11)]
    doc = {"teams": [{"name": "T", "number": 1, "last_kart": 10}], "sequence": [10],
           "sources": [{"laps": [asdict(lap) for lap in laps]}], "source_teams": ["T"],
           "analysis_options": {"excluded_drivers": ["A"]}}
    result = analyze_document(doc)
    assert not result.observations and result.exclusions["wyłączony kierowca"] == 10
