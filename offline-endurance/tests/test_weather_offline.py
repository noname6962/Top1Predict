import base64
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from top1_history.offline import offline_sessions


def _saved_capture(name, second, countdown):
    mht = ("Snapshot-Content-Location: https://live.racefacer.com/top1karting\r\n"
           f"Date: Mon, 30 Nov 2026 18:02:{second:02} GMT\r\n"
           "Content-Type: text/html\r\n\r\n"
           'ENDURANCE SERIES 4H<i class="fa-clock"></i>'
           f"<span>03:57:{countdown:02}</span>")
    return dict(name=name, team_name=name, content_b64=base64.b64encode(mht.encode()).decode(),
                laps=[dict(number=n, driver="A", time_ms=38000) for n in range(1,4)])


def _event(path, countdown=50):
    document = dict(event_name="4H", teams=[dict(name=t, number=i, last_kart=i)
                                              for i,t in enumerate(("a","b"), 1)],
                    sequence=[1], source_teams=["a","b"],
                    sources=[_saved_capture("a",5,55),_saved_capture("b",10,countdown)],
                    overrides={"1":{"2":{"driver":"C","kart":8}}},
                    kart_overrides={"2":{"1":7}}, analysis_options={"excluded_teams":["b"]})
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE event (id INTEGER, version INTEGER, payload TEXT)")
        db.execute("INSERT INTO event VALUES (1,1,?)", (json.dumps(document),))


def test_offline_uses_mime_clocks_and_corrections(tmp_path):
    path = tmp_path / "synthetic.top1db"
    _event(path)
    original = path.read_bytes()
    session, = offline_sessions(path)
    assert original == path.read_bytes()
    assert session["started_at"] == "2026-11-30T18:00:00+00:00"
    assert session["ended_at"] is None
    a = session["laps"][1]
    assert a["manual"] and a["driver"] == "C" and a["kart"] == "8"
    b = session["laps"][-1]
    assert b["kart"] == "7" and b["status"] == "excluded"
    assert b["weather_hour"] == session["started_at"] and b["passed_at"] is None


def test_inconsistent_countdowns_are_rejected(tmp_path):
    path = tmp_path / "synthetic.top1db"
    _event(path, countdown=21)
    with pytest.raises(ValueError, match="clock confirmation"):
        offline_sessions(path)


def test_private_offline_round_when_available():
    path = Path(__file__).resolve().parents[1] / "Endurance-Series-4H.top1db"
    if not path.exists():
        pytest.skip("Private November race fixture is not distributed")
    session, = offline_sessions(path)
    assert session["started_at"] == "2026-11-30T17:13:07+00:00"
    assert session["last_seen_at"] == "2026-11-30T21:00:37+00:00"
    laps = session["laps"]
    assert len(laps) == 3965
    assert sum(l["weather_hour"] is None for l in laps) == 31
    assert len({(l["run_id"],l["stint"]) for l in laps}) == 88
    assert all(l["kart"] for l in laps)
