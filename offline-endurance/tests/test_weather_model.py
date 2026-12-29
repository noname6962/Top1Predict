import json
from datetime import datetime, timedelta, timezone

import pytest

from analysis_core.weather_model import fit_weather, validate_weather


START = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
NOW = START + timedelta(days=40)


def examples(*, individual=False, days=14, humid=False):
    rows = []
    for day in range(days):
        time = START + timedelta(days=day)
        delta = (-6, 5, 0, 3, -4, 6, -5)[day % 7]
        for driver in range(3):
            for kart in range(3):
                sensitivity = 40 + (15*(kart-1) - 13*(driver-1) if individual else 0)
                pace = 40000 + driver*60 + kart*40 + delta*sensitivity
                rows.append(dict(driver_id=f"d{driver}", kart_id=f"k{kart}", stage="race",
                                 event_id=f"e{day}", session_id=f"s{day}", started_at=time.isoformat(),
                                 temp_c=10 if humid else 10+delta, rh_pct=60+3*delta if humid else 60,
                                 pace_ms=pace, laps_used=7, available_at=(time+timedelta(hours=1)).isoformat(),
                                 weather_available_at=time.isoformat()))
    return rows


def forecast(model, **overrides):
    return model.predict(**dict(dict(driver_id="d0", kart_id="k0", stage="race", temp_c=16,
                                     rh_pct=60), **overrides))


def test_empty_and_sparse_history_preserve_supplied_baseline():
    model = fit_weather([], as_of=NOW)
    assert forecast(model)["pace_ms"] is None
    assert forecast(model, baseline_ms=37500)["pace_ms"] == 37500
    assert model.validation["gain_ms"] is None
    one = examples(days=1)
    for i, row in enumerate(one):
        row["session_id"] = f"restart-{i}"
    report = validate_weather(one, as_of=NOW)
    assert report["rounds"] == 1
    assert report["tested_rounds"] == 0
    assert report["enabled"] == []


@pytest.mark.parametrize("humid", [True, False])
def test_group_change_does_not_reorder_rankings(humid):
    model = fit_weather(examples(humid=humid), as_of=NOW)
    report = model.validation
    json.dumps(report, allow_nan=False)
    assert report["tested_rounds"] == 11
    assert report["enabled"] == ["common"]
    assert report["gain_ms"] > report["gain_se_ms"] > 0
    assert report["kart_accuracy"] == report["driver_accuracy"] == 1
    warm = forecast(model, rh_pct=78)
    assert warm["common_ms"] > 150
    other = forecast(model, kart_id="k1", driver_id="d2", rh_pct=78)
    assert warm["correction_ms"] == pytest.approx(other["correction_ms"])
    assert warm["uncertainty_ms"] is not None
    assert forecast(model, rh_pct=None, baseline_ms=37000)["pace_ms"] == 37000
    assert forecast(model, apply_weather=False, baseline_ms=37000)["pace_ms"] == 37000


def test_separate_interactions_and_unverified_actors():
    data = examples(individual=True, days=28)
    model = fit_weather(data, as_of=NOW)
    assert model.validation["enabled"] == ["common", "driver", "kart"]
    first, last = forecast(model), forecast(model, driver_id="d2", kart_id="k2")
    base = forecast(model, apply_weather=False)
    assert first["driver_effect_ms"]-base["driver_effect_ms"] == pytest.approx(first["driver_ms"])
    assert first["kart_effect_ms"]-base["kart_effect_ms"] == pytest.approx(first["kart_ms"])
    assert first["driver_ms"] > 0 > last["driver_ms"]
    assert first["kart_ms"] < 0 < last["kart_ms"]
    assert forecast(model, driver_id="unknown")["driver_ms"] == 0
    assert forecast(model, stage="practice")["pace_ms"] is None
    assert forecast(model, stage="practice", baseline_ms=41000)["pace_ms"] == 41000
    assert forecast(model, temp_c=38) == forecast(model, temp_c=16)
    for row in data:
        row["driver_id"] = None
    assert validate_weather(data, as_of=NOW)["stints"] == 0


def test_backfilled_past_weather_is_not_evidence_for_live_accuracy():
    data = examples()
    for r in data:
        r["weather_available_at"] = r["available_at"]
    model = fit_weather(data, as_of=NOW)
    report = model.validation
    assert report["retrospective"]["tested_rounds"] == 11
    assert report["retrospective"]["gain_ms"] > 0
    assert report["tested_rounds"] == 0
    assert report["enabled"] == []
    assert forecast(model)["mode"] == "baseline"
    assert forecast(model)["experimental_ms"] > 150
    for r in data:
        r["available_at"] = r["weather_available_at"] = NOW
    imported = validate_weather(data, as_of=NOW)
    assert imported["retrospective"]["tested_rounds"] == 11
    assert imported["tested_rounds"] == 0
    assert imported["enabled"] == []


def test_as_of_excludes_late_runs_and_weather():
    data = examples()
    cutoff = START + timedelta(days=8)
    earlier = fit_weather(data, as_of=cutoff)
    for r in data[8*9:]:
        r.update(temp_c=-25, rh_pct=80, pace_ms=29000)
    later = fit_weather(data, as_of=cutoff)
    assert later.validation == earlier.validation
    assert forecast(earlier) == forecast(later)
    for r in data:
        r["weather_available_at"] = NOW
    no_weather = fit_weather(data, as_of=cutoff)
    assert no_weather.validation["weather_stints"] == 0
    assert forecast(no_weather)["experimental_ms"] == 0
    with pytest.raises(ValueError):
        fit_weather(data, as_of="2026-03-01T10:00:00")


def test_no_individual_response_when_driver_never_switches():
    rows = [r for r in examples(individual=True) if r["driver_id"][-1] == r["kart_id"][-1]]
    model = fit_weather(rows, as_of=NOW)
    assert not model.validation["kart_pairs"]
    assert not model.validation["driver_pairs"]
    trial = forecast(model)["experimental_components_ms"]
    assert trial["driver"] == trial["kart"] == 0
    assert forecast(model, kart_id="k2")["pace_ms"] is None


def test_unrelated_round_with_local_ids_cannot_shift_baseline():
    rows = examples(days=1)
    extra = [dict(r, event_id="other", driver_id="other"+r["driver_id"],
                  kart_id="other"+r["kart_id"], pace_ms=r["pace_ms"]+3000) for r in rows]
    original = forecast(fit_weather(rows, as_of=NOW))
    combined = forecast(fit_weather(rows+extra, as_of=NOW))
    assert combined["baseline_ms"] == original["baseline_ms"]


def test_no_individual_response_without_weather_variation_or_enough_comparison_rounds():
    rows = examples(individual=True)
    for r in rows:
        if r["driver_id"] == "d0":
            r["temp_c"] = 10
        # All rows except two early events have isolated session IDs.
        if r["event_id"] not in {"e4", "e5"}:
            r["session_id"] += r["driver_id"] + r["kart_id"]
    model = fit_weather(rows, as_of=NOW)
    assert forecast(model)["experimental_components_ms"]["driver"] == 0
    assert model.validation["driver_pair_rounds"] == 2
    assert "driver" not in model.validation["enabled"]
    assert "kart" not in model.validation["enabled"]
