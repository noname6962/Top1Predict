import pytest
from analysis_core.models import Lap, Settings, Team
from analysis_core.engine import assign_karts, classify, grouped, metrics
from analysis_core.rotation import InputError, reconstruct


TEAMS = [Team("EWI", 1, 8), Team("TOP1 RACING", 2, 2), Team("TOP1 R", 3, 5),
         Team("TOP1 KARTING", 4, 17), Team("TOP1 Racing 2.0", 5, 18),
         Team("WHITE", 6, 10), Team("EKOSKLEJKA", 7, 9), Team("EXCUSE", 8, 21),
         Team("BLACK", 9, 7), Team("WROCLAW", 10, 22), Team("BRACING", 11, 13)]
SEQ = [10, 18, 17, 5, 2, 8, 14, 13]


def test_reference_rotation():
    rotation = reconstruct(TEAMS, SEQ)
    assert rotation.reference.name == "BRACING"
    assert rotation.spare_last == 14
    assert rotation.rows[3] == [22, 7, 21, 9, 10, 18, 17, 5]
    for i in range(len(SEQ)):
        assigned = [row[i] for row in rotation.rows.values()]
        assert len(set(assigned)) == len(TEAMS)


def test_rotation_reports_inconsistent_and_unknown():
    with pytest.raises(InputError, match="Stint"):
        reconstruct(TEAMS, [99, *SEQ[1:]])
    uncertain = reconstruct(TEAMS, [13])
    assert uncertain.spare_last is None
    assert uncertain.warnings
    assert uncertain.rows[11] == [13]
    with pytest.raises(InputError):
        reconstruct([Team("A", 1, 5), Team("B", 1, 6)], [5])


def test_classification_manual_override_and_metrics():
    laps = [Lap(i, "A" if i <= 8 else "B", 37000) for i in range(1, 16)]
    laps[4].time_ms = 49000
    laps[7].time_ms = 67000
    analyzed, warnings = classify(laps, Settings(min_pits=1))
    assert analyzed[4].kind == "pit"
    assert analyzed[7].kind == "change"
    assert analyzed[7].stint == 1 and analyzed[8].stint == 2
    assert not warnings
    assert not assign_karts(analyzed, [22, 7])
    assert analyzed[8].kart == 7
    assert metrics(analyzed)["valid"] == 12
    assert metrics(analyzed)["median"] == 37000
    assert len(grouped({"Team": analyzed}, "driver")) == 2
    changed, _ = classify(laps, Settings(min_pits=0), {"5": {"kind": "normal"}, "8": {"kind": "change"}})
    assert changed[4].kind == "normal" and changed[4].confidence == "ręczna"


def test_driver_boundary_with_typical_lap_is_counted_but_flagged():
    laps = [Lap(i, "A" if i < 6 else "B", 37000) for i in range(1, 11)]
    analyzed, warnings = classify(laps, Settings(min_pits=0))
    assert analyzed[4].stint == 1 and analyzed[5].stint == 2
    assert any("Zmiana kierowcy" in w for w in warnings)
    corrected, _ = classify(laps, Settings(min_pits=0), {"6": {"stint": 2}})
    assert corrected[5].stint == 2


def test_unusual_driver_change_does_not_hide_later_stints():
    laps = [Lap(i, "A" if ((i - 1) // 10) % 2 == 0 else "B", 37000) for i in range(1, 81)]
    for boundary in (10, 20, 30, 40, 50, 60, 70):
        laps[boundary-1].time_ms = {20: 51676, 50: 82185}.get(boundary, 67000)
    analyzed, warnings = classify(laps, Settings())
    assert [l.number for l in analyzed if l.kind == "change"] == [10, 20, 30, 40, 50, 60, 70]
    assert len(warnings) == 2
    assert all("nietypowy" in warning for warning in warnings)
    assert {key[0]: m["stints"] for key, m in grouped({"Team": analyzed}, "driver")} == {"A": 4, "B": 4}
    assign_karts(analyzed, list(range(1, 9)))
    assert analyzed[20].kart == 3 and analyzed[-1].kart == 8


def test_manual_classification_and_stint_remain_authoritative():
    laps = [Lap(i, "A" if i <= 5 else "B", 37000 if i != 5 else 51000) for i in range(1, 11)]
    analyzed, warnings = classify(laps, Settings(), {"5": {"kind": "pit"}, "6": {"stint": 3}})
    assert analyzed[4].kind == "pit" and analyzed[4].confidence == "ręczna"
    assert analyzed[5].stint == 3
    assert any("ręcznej klasyfikacji" in warning for warning in warnings)


def test_pit_stops_filter_laps_without_minimum_count_warning():
    laps = [Lap(i, "A", 37000 if i not in (4, 8, 12) else 49000) for i in range(1, 21)]
    analyzed, warnings = classify(laps, Settings())
    assert sum(lap.kind == "pit" for lap in analyzed) == 3
    assert not any("pit stopów" in warning for warning in warnings)
    assert metrics(analyzed)["valid"] == 16  # start i trzy pit stopy są pominięte


def test_zero_pit_stops_has_no_minimum_warning():
    analyzed, warnings = classify([Lap(i, "A", 37000) for i in range(1, 11)], Settings())
    assert all(lap.kind != "pit" for lap in analyzed)
    assert not warnings
