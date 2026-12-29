import sqlite3
from contextlib import closing

import pytest

from top1_history.store import import_day, read_laps, read_weather


START = "2026-12-28T11:00:00+00:00"
SEEN = "2026-12-28T12:15:00+00:00"
LATER = "2026-12-28T16:00:00+00:00"
WEATHER = dict(station="station-1", valid_at=START, available_at=SEEN,
               temp_c=6.1, rh_pct=80., source="test", kind="outdoor")
LAP = dict(run_id="1", team="A", lap_number=1, duration_ms=42000,
           driver="D", kart="3", observed_at=SEEN, stint=1,
           pit=False, passed_at=None, timing_quality="unknown")
RACE = dict(session_id="race", event_id="e", started_at=START, ended_at=SEEN,
            stage="race", name="4H", laps=[LAP])


def test_weather_view_keeps_missing_hours_and_prefers_station(tmp_path):
    p = tmp_path / 'top1.sqlite'
    laps = [dict(LAP, weather_hour=START), dict(LAP,lap_number=2)]
    import_day(p, [dict(RACE,laps=laps)], [WEATHER,dict(WEATHER,kind="station",temp_c=5.)])
    import_day(p, [dict(RACE,laps=[dict(laps[0],driver_id="driver",known_at=LATER)])], [])
    with closing(sqlite3.connect(p)) as db:
        rows=db.execute("SELECT lap_number,temp_c,weather_kind FROM historical_laps_with_weather "
                        "ORDER BY lap_number").fetchall()
    assert rows==[(1,5.,"station"),(2,None,None)]


def test_restart_isolated_and_reimport_is_noop(tmp_path):
    p = tmp_path / "top1.sqlite"
    restart = dict(RACE, session_id="restart", stage="restart", restart_of="race",
                   started_at=SEEN, ended_at=LATER, laps=[dict(LAP, pit=True, observed_at=LATER)])
    result = import_day(p, [RACE,restart], [WEATHER])
    assert result["laps_added"] == result["sessions_added"] == 2
    before = p.read_bytes()
    later_copy = dict(RACE, laps=[dict(LAP, observed_at=LATER)])
    result = import_day(p, [later_copy,restart], [dict(WEATHER, available_at=LATER)])
    assert not any(result.values())
    assert p.read_bytes() == before
    lap, other = read_laps(p)
    assert lap["session_id"] == other["restart_of"] == "race"
    assert not lap["pit"] and other["pit"]
    assert lap["observed_at"] == SEEN
    assert read_weather(p) == [WEATHER]


def test_recover_and_preserve_wal_snapshot(tmp_path):
    p = tmp_path / "top1.sqlite"
    import_day(p, [RACE], [])
    with closing(sqlite3.connect(p)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("INSERT INTO laps SELECT run_id,2,NULL,'missing',? FROM runs",(SEEN,))
        db.commit()
        second = dict(LAP, lap_number=2, observed_at=LATER)
        third = dict(second, lap_number=3, pit=True, kart="8", driver="E", stint=2)
        updated = dict(LAP, driver_id="d-confirmed", observed_at=LATER)
        race = dict(RACE, laps=[updated,second,third])
        report = import_day(p, [race], [WEATHER])
        assert report["laps_added"] == 1 and report["laps_updated"] == 2
        assert read_laps(p, SEEN)[0]["driver_id"] is None
        a,b,c = read_laps(p)
        assert a["known_at"] == LATER and a["driver_id"] == "d-confirmed"
        assert a["observed_at"] == SEEN
        assert b["duration_ms"] == 42000 and b["status"] == "observed"
        assert c["driver"] == "E" and c["stint"] == 2
        assert not any(import_day(p, [race], [WEATHER]).values())
        with closing(sqlite3.connect(report["backup"])) as backup:
            assert backup.execute("SELECT duration_ms FROM laps ORDER BY lap_number").fetchall() == [(42000,), (None,)]
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_conflicting_measurement_is_quarantined(tmp_path):
    p = tmp_path / "top1.sqlite"
    import_day(p, [RACE], [])
    for changed in (dict(LAP, duration_ms=35000), dict(LAP, kart="8")):
        assert import_day(p, [dict(RACE, laps=[changed])], [])["conflicts"] == 1
    assert read_laps(p)[0]["duration_ms"] == 42000
    assert read_laps(p)[0]["kart"] == "3"
    with closing(sqlite3.connect(p)) as db:
        assert db.execute("SELECT COUNT(*) FROM history_conflicts").fetchone()[0] == 2


def test_timing_upgrade_and_weather_revisions(tmp_path):
    p = tmp_path / "top1.sqlite"
    import_day(p, [dict(RACE, boundary_quality="first_seen")], [WEATHER])
    verified = dict(RACE, started_at="2026-12-28T10:59:50Z", boundary_quality="verified_start",
                    laps=[dict(LAP, observed_at=LATER, timing_quality="elapsed",
                               passed_at="2026-12-28T12:00:32+01:00")])
    revision = dict(WEATHER, rh_pct=87, available_at=LATER)
    import_day(p, [verified], [revision])
    assert read_laps(p, SEEN)[0]["passed_at"] is None
    assert read_laps(p, SEEN)[0]["started_at"] == START
    assert read_laps(p, SEEN)[0]["boundary_quality"] == "first_seen"
    assert read_laps(p)[0]["boundary_quality"] == "verified_start"
    assert read_laps(p)[0]["timing_quality"] == "elapsed"
    assert read_laps(p)[0]["passed_at"] == "2026-12-28T11:00:32+00:00"
    assert read_weather(p, START) == []
    assert read_weather(p, SEEN) == [WEATHER]
    assert read_weather(p) == [revision]


@pytest.mark.parametrize("bad", [dict(WEATHER, rh_pct=101),dict(WEATHER, temp_c=float("nan")),
                                  dict(WEATHER, valid_at="2026-12-28T12:00:00")])
def test_transaction_rolls_back(tmp_path, bad):
    p = tmp_path / "top1.sqlite"
    import_day(p, [], [WEATHER])
    snapshot = p.read_bytes()
    with pytest.raises(ValueError):
        import_day(p, [RACE], [bad])
    assert p.read_bytes() == snapshot and not read_laps(p)


def test_refuse_noncollector_database(tmp_path):
    p = tmp_path / "offline.top1db"
    with closing(sqlite3.connect(p)) as db:
        db.execute("CREATE TABLE event (id INTEGER PRIMARY KEY, payload TEXT)")
    before = p.read_bytes()
    with pytest.raises(ValueError):
        import_day(p, [RACE], [WEATHER])
    assert p.read_bytes() == before


def test_training_weather_hour_and_missing_lap_fields(tmp_path):
    p = tmp_path / "top1.sqlite"
    initial = dict(run_id="1", lap_number=1, observed_at=SEEN, duration_ms=42000,
                   weather_hour="2026-12-28T12:00:00+01:00")
    session = dict(RACE, stage="training", laps=[initial])
    import_day(p, [session], [])
    lap, = read_laps(p)
    assert lap["weather_hour"] == START and lap["passed_at"] is None
    assert lap["status"] == "observed"
    fields = dict(kind="normal", driver="D", kart="3", team="A", pit=False,
                  sector1_ms=19000, sector2_ms=23000)
    assert all(lap[key] is None for key in fields)
    updated = dict(initial, **fields, observed_at=LATER, weather_hour="2026-12-28T12:00:00Z")
    final = dict(session, laps=[updated])
    assert import_day(p, [final], [])["laps_updated"] == 1
    assert read_laps(p, SEEN) == [lap]
    current, = read_laps(p)
    assert current["weather_hour"] == "2026-12-28T12:00:00+00:00"
    assert all(current[key] == value for key, value in fields.items())
    assert not any(import_day(p, [final], []).values())
    with pytest.raises(ValueError, match="weather_hour"):
        import_day(p, [dict(session, laps=[dict(initial, weather_hour=SEEN)])], [])
