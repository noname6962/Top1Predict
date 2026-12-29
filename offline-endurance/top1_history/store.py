"""Transactional enrichment of TOP1 collector SQLite files.

The collector owns PRAGMA user_version. Historical additions live in separate
tables. A team run never receives one inferred driver or kart for all its laps.
"""
from __future__ import annotations

import json
import math
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

# Collector v3 base tables (metadata_json is added by its migration below).
_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY, status TEXT NOT NULL,
    started_at TEXT NOT NULL, stopped_at TEXT,
    initial_snapshot_seen INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_event
    ON events(status) WHERE status = 'RECORDING';
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(event_id),
    source_name TEXT, status TEXT NOT NULL, started_at TEXT NOT NULL,
    ended_at TEXT, partial_start INTEGER NOT NULL DEFAULT 0,
    configuration_id TEXT, boundary_quality TEXT NOT NULL DEFAULT 'observed'
);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(session_id),
    source_run_id TEXT NOT NULL, driver_name TEXT, kart_id TEXT,
    kart_number TEXT, kart_type TEXT, last_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE(session_id, source_run_id)
);
CREATE TABLE IF NOT EXISTS laps (
    run_id TEXT NOT NULL REFERENCES runs(run_id), lap_number INTEGER NOT NULL,
    duration_ms INTEGER, status TEXT NOT NULL, observed_at TEXT NOT NULL,
    PRIMARY KEY(run_id, lap_number)
);
CREATE TABLE IF NOT EXISTS observations (
    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL REFERENCES events(event_id), observed_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS anomalies (
    anomaly_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL REFERENCES events(event_id), session_id TEXT,
    run_id TEXT, observed_at TEXT NOT NULL, kind TEXT NOT NULL, details TEXT
);
CREATE TABLE IF NOT EXISTS processed_commands (
    command_id TEXT PRIMARY KEY, event_id TEXT NOT NULL,
    action TEXT NOT NULL, processed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session_corrections (
    command_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(session_id),
    event_id TEXT NOT NULL REFERENCES events(event_id), configuration TEXT NOT NULL,
    direction TEXT NOT NULL, run_type TEXT NOT NULL, reason TEXT NOT NULL,
    actor_issuer TEXT NOT NULL, actor_subject TEXT NOT NULL, known_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history_sessions (
    session_id TEXT PRIMARY KEY REFERENCES sessions(session_id), metadata TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history_boundaries (
    revision INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(session_id),
    known_at TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT, metadata TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS history_boundary_revision
    ON history_boundaries(session_id,known_at,revision);
CREATE TABLE IF NOT EXISTS history_laps (
    revision INTEGER PRIMARY KEY, run_id TEXT NOT NULL, lap_number INTEGER NOT NULL,
    known_at TEXT NOT NULL, payload TEXT NOT NULL,
    FOREIGN KEY(run_id,lap_number) REFERENCES laps(run_id,lap_number)
);
CREATE INDEX IF NOT EXISTS history_revision
    ON history_laps(run_id,lap_number,known_at,revision);
CREATE TABLE IF NOT EXISTS history_conflicts (
    run_id TEXT, lap_number INTEGER, candidate TEXT, observed_at TEXT NOT NULL,
    PRIMARY KEY(run_id,lap_number,candidate),
    FOREIGN KEY(run_id,lap_number) REFERENCES laps(run_id,lap_number)
);
CREATE TABLE IF NOT EXISTS weather (
    station TEXT NOT NULL, valid_at TEXT NOT NULL, available_at TEXT NOT NULL,
    temp_c REAL, rh_pct REAL CHECK(rh_pct BETWEEN 0 AND 100),
    source TEXT NOT NULL, kind TEXT NOT NULL,
    PRIMARY KEY(station,valid_at,source,kind,available_at)
);
CREATE VIEW IF NOT EXISTS historical_laps_with_weather AS
WITH current_laps AS (
    SELECT l.*, ROW_NUMBER() OVER (
        PARTITION BY run_id,lap_number ORDER BY known_at DESC,revision DESC
    ) AS seq FROM history_laps l
), readings AS (
    SELECT w.*, ROW_NUMBER() OVER (
        PARTITION BY valid_at ORDER BY CASE kind WHEN 'indoor' THEN 2
        WHEN 'station' THEN 1 ELSE 0 END DESC, available_at DESC, station, source
    ) AS seq FROM weather w WHERE temp_c IS NOT NULL AND rh_pct IS NOT NULL
), annotated AS (
    SELECT s.event_id, s.session_id, s.source_name AS session_name,
           r.source_run_id, l.lap_number, l.known_at, l.payload,
           CASE WHEN json_extract(payload,'$.timing_quality') IN ('hour_boundary','interrupted_clock')
                THEN NULL ELSE coalesce(
                  substr(json_extract(payload,'$.passed_at'),1,13) || ':00:00+00:00',
                  json_extract(payload,'$.weather_hour')) END AS weather_hour
    FROM current_laps l JOIN runs r USING(run_id) JOIN sessions s USING(session_id)
    WHERE l.seq=1
)
SELECT a.event_id,a.session_id,a.session_name,a.source_run_id,a.lap_number,
       json_extract(payload,'$.team') AS team, json_extract(payload,'$.driver') AS driver,
       json_extract(payload,'$.kart') AS kart, json_extract(payload,'$.stint') AS stint,
       json_extract(payload,'$.duration_ms') AS duration_ms, json_extract(payload,'$.pit') AS pit,
       json_extract(payload,'$.kind') AS lap_kind, json_extract(payload,'$.status') AS status,
       coalesce(json_extract(payload,'$.unlisted_run'),0) AS unlisted_run,
       json_extract(payload,'$.passed_at') AS passed_at, json_extract(payload,'$.timing_quality') AS timing_quality,
       a.weather_hour,a.known_at,w.temp_c,w.rh_pct,w.kind AS weather_kind,
       w.station,w.source,w.available_at AS weather_known_at
FROM annotated a LEFT JOIN readings w ON w.valid_at=a.weather_hour AND w.seq=1;
"""


def _utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"Expected timestamp with UTC offset, got {value!r}")
    return value.astimezone(timezone.utc).isoformat()


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _id(value):
    if type(value) not in (int, str) or not str(value).strip():
        raise ValueError("Missing or invalid identifier")
    return str(value).strip()


def _schema(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if version not in range(4) or (tables and not {"events","sessions","runs","laps"} <= tables):
        raise ValueError("Expected a TOP1 collector SQLite database (v0–3) or an empty file")
    for sql in _SCHEMA.split(";"):  # executescript would commit the open transaction
        if sql.strip():
            db.execute(sql)
    if "metadata_json" not in {r[1] for r in db.execute("PRAGMA table_info(events)")}:
        db.execute("ALTER TABLE events ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'")
    if version < 3:
        db.execute("PRAGMA user_version = 3")


def _weather(db, w, counts):
    key = (_id(w["station"]), _utc(w["valid_at"]), _id(w["source"]), _id(w["kind"]))
    available = _utc(w["available_at"])
    temp, rh = w.get("temp_c"), w.get("rh_pct")
    if temp is None and rh is None:
        raise ValueError("Empty weather sample")
    if any(v is not None and (type(v) not in (float, int) or not math.isfinite(v))
           for v in (temp, rh)) or (rh is not None and not 0 <= rh <= 100):
        raise ValueError("Invalid temperature or relative humidity")
    previous = db.execute(
        "SELECT temp_c,rh_pct,available_at FROM weather WHERE station=? AND valid_at=? "
        "AND source=? AND kind=? AND available_at<=? ORDER BY available_at DESC LIMIT 1",
        (*key, available)).fetchone()
    if previous:
        if (temp, rh) == previous[:2]:
            return
        if available == previous[2]:
            raise ValueError(f"Conflicting weather sample at {key[1]} with identical availability")
    db.execute("INSERT INTO weather(station,valid_at,source,kind,available_at,temp_c,rh_pct) "
               "VALUES(?,?,?,?,?,?,?)", (*key, available, temp, rh))
    counts["weather_added"] += 1


def _lap(db, sid, lap, counts):
    source = _id(lap.get("source_run_id") or lap["run_id"])
    n, ms = lap["lap_number"], lap.get("duration_ms")
    if type(n) is not int or n < 1 or (ms is not None and (type(ms) is not int or ms <= 0)):
        raise ValueError("Invalid lap number or duration")
    observed = _utc(lap["observed_at"])
    known = max(observed, _utc(lap.get("known_at") or observed))
    status = lap.get("status") or ("observed" if ms is not None else "missing")
    if status == "observed" and ms is None:
        status = "missing"
    db.execute("INSERT INTO runs(run_id,session_id,source_run_id,last_count) VALUES(?,?,?,?) "
               "ON CONFLICT(session_id,source_run_id) DO UPDATE SET last_count=excluded.last_count "
               "WHERE runs.last_count<excluded.last_count",
               (str(uuid.uuid4()), sid, source, n))
    rid = db.execute("SELECT run_id FROM runs WHERE session_id=? AND source_run_id=?",
                     (sid, source)).fetchone()[0]
    base = db.execute("SELECT duration_ms,status,observed_at FROM laps WHERE run_id=? AND lap_number=?",
                      (rid,n)).fetchone()
    last = db.execute("SELECT payload,known_at FROM history_laps WHERE run_id=? AND lap_number=? "
                      "ORDER BY known_at DESC,revision DESC LIMIT 1", (rid,n)).fetchone()
    old = json.loads(last[0]) if last else {}
    values = {k:v for k,v in lap.items() if k not in ("known_at","observed_at")}
    values.update(run_id=_id(lap["run_id"]),source_run_id=source, status=status, duration_ms=ms,
                  passed_at=_utc(lap["passed_at"]) if lap.get("passed_at") else None)
    if lap.get("weather_hour") is not None:
        # A training session can be anchored to one weather observation even
        # when neither the lap clock nor the exact start is recoverable.
        hour = datetime.fromisoformat(_utc(lap["weather_hour"]))
        if hour.minute or hour.second or hour.microsecond:
            raise ValueError("weather_hour must identify a full UTC hour")
        values["weather_hour"] = hour.isoformat()
    if base:
        # A conflicting duration or identity must not silently overwrite an
        # earlier manual assignment or a measurement made by the collector.
        conflict = base[0] is not None and ms is not None and ms != base[0]
        for field in ("driver_id","kart_id","driver","kart","team","sector1_ms","sector2_ms"):
            if old.get(field) not in (None, "") and values.get(field) not in (None, ""):
                conflict |= str(old[field]) != str(values[field])
        if conflict:
            db.execute("INSERT OR IGNORE INTO history_conflicts VALUES(?,?,?,?)",
                       (rid,n,_json(values),observed))
            counts["conflicts"] += 1
            return
        if base[0] is None and ms is not None and base[1] in ("missing","before_start"):
            db.execute("UPDATE laps SET duration_ms=?,status=?,observed_at=? WHERE run_id=? AND lap_number=?",
                       (ms, status, observed, rid, n))
        else:
            values.update(duration_ms=base[0],status=base[1])
            observed = _utc(base[2])
    else:
        db.execute("INSERT INTO laps(run_id,lap_number,duration_ms,status,observed_at) VALUES(?,?,?,?,?)",
                   (rid,n,ms,status,observed))
    merged = dict(old)
    for key, value in values.items():
        if merged.get(key) in (None, "") and value not in (None, ""):
            merged[key] = value
    if values["passed_at"] and not old.get("passed_at"):
        merged["timing_quality"] = values.get("timing_quality")
    if last and known >= last[1] and not old.get("manual"):
        # A recovered pit or missing kart can affect a whole stint.
        for key in ("stint", "kind", "pit", "weather_hour"):
            if values.get(key) is not None:
                merged[key] = values[key]
    merged.update(observed_at=observed, duration_ms=values["duration_ms"], status=values["status"])
    if merged == old:
        return
    known = max(known, observed, last[1] if last else observed)
    db.execute("INSERT INTO history_laps(run_id,lap_number,known_at,payload) VALUES(?,?,?,?)",
               (rid,n,known,_json(merged)))
    counts["laps_updated" if base else "laps_added"] += 1


def _session(db, s, counts):
    eid, sid = _id(s["event_id"]), _id(s["session_id"])
    start = _utc(s["started_at"])
    end = _utc(s["ended_at"]) if s.get("ended_at") else None
    if end and end < start:
        raise ValueError("Session ends before it starts")
    event = db.execute("SELECT status FROM events WHERE event_id=?", (eid,)).fetchone()
    if event and event[0] != "STOPPED":
        raise ValueError("Cannot import into an active event")
    db.execute("INSERT INTO events(event_id,status,started_at,stopped_at) VALUES(?,'STOPPED',?,?) "
               "ON CONFLICT(event_id) DO UPDATE SET started_at=min(events.started_at,excluded.started_at), "
               "stopped_at=coalesce(max(events.stopped_at,excluded.stopped_at),events.stopped_at,excluded.stopped_at) "
               "WHERE events.started_at>excluded.started_at OR events.stopped_at<excluded.stopped_at "
               "OR (events.stopped_at IS NULL AND excluded.stopped_at IS NOT NULL)", (eid,start,end))
    old = db.execute("SELECT metadata FROM history_sessions WHERE session_id=?", (sid,)).fetchone()
    metadata = json.loads(old[0]) if old else {}
    session = db.execute("SELECT event_id,started_at,ended_at,status FROM sessions WHERE session_id=?",
                         (sid,)).fetchone()
    status = "finished" if end and s.get("status") != "interrupted" else "interrupted"
    if session:
        if session[0] != eid or session[3] == "recording":
            raise ValueError(f"Session collision: {sid}")
        previous = _utc(session[1])
        quality = s.get("boundary_quality")
        if metadata.get("boundary_quality") == "first_seen":
            if quality == "verified_start" or start < previous:
                if session[2] and _utc(session[2]) < start:
                    raise ValueError("Verified start follows session end")
                db.execute("UPDATE sessions SET started_at=? WHERE session_id=?", (start,sid))
                metadata["boundary_quality"] = quality or "first_seen"
        elif previous != start and quality != "first_seen":
            raise ValueError(f"Conflicting session start: {sid}")
        if end and not session[2]:
            db.execute("UPDATE sessions SET ended_at=?,status=? WHERE session_id=?", (end,status,sid))
    else:
        db.execute("INSERT INTO sessions(session_id,event_id,source_name,status,started_at,ended_at) "
                   "VALUES(?,?,?,?,?,?)", (sid,eid,s.get("name"),status,start,end))
        counts["sessions_added"] += 1
    extra = {k:v for k,v in s.items() if k not in
             ("laps","session_id","event_id","name","started_at","ended_at","status") and v is not None}
    for run, number in extra.get("expected_counts", {}).items():
        expected = metadata.setdefault("expected_counts", {})
        if expected.get(run) is None or (number is not None and number > expected[run]):
            expected[run] = number
    for key,value in extra.items():
        metadata.setdefault(key, value)
    changed = db.execute("INSERT INTO history_sessions VALUES(?,?) ON CONFLICT(session_id) DO UPDATE "
                         "SET metadata=excluded.metadata WHERE metadata!=excluded.metadata",
                         (sid,_json(metadata))).rowcount
    times = db.execute("SELECT started_at, ended_at FROM sessions WHERE session_id=?", (sid,)).fetchone()
    if changed or not session or times[:] != session[1:3]:
        # A subsequently supplied timing anchor must not leak into a replay
        # preceding recovery. Keep session metadata once per revision, not per lap.
        first_observation = min((_utc(lap["observed_at"]) for lap in s.get("laps", [])), default=start)
        known = _utc(s.get("known_at") or first_observation)
        db.execute("INSERT INTO history_boundaries(session_id,known_at,started_at,ended_at,metadata) "
                   "VALUES(?,?,?,?,?)", (sid,known,*times,_json(metadata)))
    for lap in s.get("laps", []):
        _lap(db, sid, lap, counts)


def _check(db):
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("SQLite integrity check failed")


def import_day(path, sessions, weather):
    """Atomic import. Retain a WAL-aware backup before changing a populated file."""
    path = Path(path).resolve()
    counts = dict(sessions_added=0, laps_added=0, laps_updated=0, weather_added=0, conflicts=0, backup=None)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        # Avoid an exclusive lock before reading the pre-commit backup,
        # even if a large import outgrows SQLite's default page cache.
        db.execute("PRAGMA cache_spill=OFF")
        db.execute("BEGIN IMMEDIATE")
        populated = db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
        version = db.execute("PRAGMA schema_version").fetchone()
        _schema(db)
        for session in sessions:
            _session(db, session, counts)
        for sample in weather:
            _weather(db, sample, counts)
        _check(db)
        if populated and (db.total_changes or version != db.execute("PRAGMA schema_version").fetchone()):
            # The reserved lock prevents competing writes. A second connection
            # still sees the pre-import snapshot, including committed WAL pages.
            backup = path.with_name(path.name + "." + uuid.uuid4().hex + ".bak")
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as src, \
                    closing(sqlite3.connect(backup)) as dst:
                src.backup(dst)
                _check(dst)
            counts["backup"] = str(backup)
    return counts


def _reader(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def read_weather(path, as_of=None):
    """Read the latest revision per provider and timestamp visible at cutoff."""
    cutoff = _utc(as_of) if as_of is not None else "9999"
    with closing(_reader(path)) as db:
        rows = db.execute("""
            SELECT w.* FROM weather w JOIN (
                SELECT station,valid_at,source,kind,MAX(available_at) available_at FROM weather
                WHERE available_at<=? GROUP BY station,valid_at,source,kind
            ) USING(station,valid_at,source,kind,available_at)
            ORDER BY valid_at,station,source,kind""", (cutoff,))
        return [dict(row) for row in rows]


def read_laps(path, as_of=None):
    """Return assignments known at cutoff. Prefer passed_at to optional weather_hour."""
    cutoff = _utc(as_of) if as_of is not None else "9999"
    empty = dict.fromkeys(("driver","driver_id","kart","kart_id","stint","pit","passed_at","team",
                           "weather_hour","timing_quality","kind","status","sector1_ms","sector2_ms"))
    result = []
    with closing(_reader(path)) as db:
        for row in db.execute("""
            SELECT s.session_id,s.event_id,s.source_name name,m.started_at,m.ended_at,
                   m.metadata,l.known_at,l.payload
            FROM history_laps l JOIN runs r USING(run_id) JOIN sessions s USING(session_id)
            JOIN history_boundaries m ON m.revision=(SELECT b.revision FROM history_boundaries b
                WHERE b.session_id=s.session_id AND b.known_at<=?
                ORDER BY b.known_at DESC,b.revision DESC LIMIT 1)
            WHERE l.revision=(SELECT revision FROM history_laps h
                WHERE h.run_id=l.run_id AND h.lap_number=l.lap_number AND h.known_at<=?
                ORDER BY h.known_at DESC,h.revision DESC LIMIT 1)
            ORDER BY m.started_at,s.session_id,r.source_run_id,l.lap_number""", (cutoff,cutoff)):
            data = dict(row)
            metadata, payload = json.loads(data.pop("metadata")), json.loads(data.pop("payload"))
            if data["ended_at"] and _utc(data["ended_at"]) > cutoff:
                data["ended_at"] = None
            result.append({"stage":None, "restart_of":None, **metadata, **empty, **payload, **data})
    return result
