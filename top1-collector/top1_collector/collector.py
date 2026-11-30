"""Persist event and lap observations without inferring missing lap times."""

import json
import math
import sqlite3
import uuid
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class Collector:
    def __init__(self, path):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1, 2, 3):
            raise ValueError(f'Unsupported database schema version: {version}')
        self.db.executescript("""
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
        """)
        columns = {row['name'] for row in self.db.execute('PRAGMA table_info(events)')}
        if 'metadata_json' not in columns:
            self.db.execute("ALTER TABLE events ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'")
        self.db.execute('PRAGMA user_version = 3')
        self.db.commit()

    def close(self):
        self.db.close()

    def active_event(self):
        return self.db.execute("SELECT * FROM events WHERE status = 'RECORDING'").fetchone()

    def start(self, event_id, now=None, command_id=None, details=None):
        now = now or utc_now()
        if details is not None and not isinstance(details, dict):
            raise ValueError('Event details must be an object')
        metadata = json.dumps(details or {}, ensure_ascii=False, sort_keys=True)
        with self.db:
            if command_id and self._command_done(command_id, event_id, 'START'):
                existing = self.db.execute('SELECT metadata_json FROM events WHERE event_id = ?', (event_id,)).fetchone()
                if existing and existing['metadata_json'] != metadata:
                    raise ValueError('Command ID has different event details')
                return
            active = self.active_event()
            if active:
                if active['event_id'] != event_id:
                    raise ValueError('Another event is already recording')
            else:
                existing = self.db.execute('SELECT status FROM events WHERE event_id = ?', (event_id,)).fetchone()
                if existing:
                    raise ValueError('This event has already been stopped')
                self.db.execute('INSERT INTO events(event_id, status, started_at, metadata_json) VALUES (?, ?, ?, ?)',
                                (event_id, 'RECORDING', now, metadata))
            if command_id:
                self.db.execute('INSERT OR IGNORE INTO processed_commands VALUES (?, ?, ?, ?)',
                                (command_id, event_id, 'START', now))

    def stop(self, now=None, command_id=None, event_id=None):
        now = now or utc_now()
        with self.db:
            if command_id:
                previous = self.db.execute('SELECT * FROM processed_commands WHERE command_id = ?', (command_id,)).fetchone()
                if previous:
                    if previous['action'] != 'STOP' or (event_id and previous['event_id'] != event_id):
                        raise ValueError('Command ID is already associated with another action')
                    return
            event = self.active_event()
            if event is None:
                if event_id and self.db.execute('SELECT 1 FROM events WHERE event_id = ? AND status = ?',
                                                (event_id, 'STOPPED')).fetchone():
                    if command_id:
                        self.db.execute('INSERT OR IGNORE INTO processed_commands VALUES (?, ?, ?, ?)',
                                        (command_id, event_id, 'STOP', now))
                    return
                raise ValueError('No event is recording')
            if event_id and event['event_id'] != event_id:
                raise ValueError('STOP does not match the active event')
            self.db.execute("UPDATE sessions SET status = 'interrupted', ended_at = ? "
                            "WHERE event_id = ? AND status = 'recording'", (now, event['event_id']))
            self.db.execute("UPDATE events SET status = 'STOPPED', stopped_at = ? WHERE event_id = ?",
                            (now, event['event_id']))
            if command_id:
                self.db.execute('INSERT OR IGNORE INTO processed_commands VALUES (?, ?, ?, ?)',
                                (command_id, event['event_id'], 'STOP', now))

    def _command_done(self, command_id, event_id, action):
        previous = self.db.execute('SELECT * FROM processed_commands WHERE command_id = ?', (command_id,)).fetchone()
        if previous and (previous['event_id'] != event_id or previous['action'] != action):
            raise ValueError('Command ID is already associated with another action')
        return previous is not None

    def correct_session(self, event_id, command_id, payload, now=None):
        """Append an audited correction atomically with its processed command."""
        now = now or utc_now()
        if not isinstance(payload, dict) or not command_id:
            raise ValueError('Correction requires a command and payload')
        session_id = payload.get('session_id')
        configuration = payload.get('configuration')
        direction = payload.get('direction')
        run_type = payload.get('run_type')
        reason = payload.get('reason')
        issuer = payload.get('actor_issuer')
        subject = payload.get('actor_subject')
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError('Missing session ID')
        if configuration not in ('indoor', 'outdoor', 'unknown') or direction not in ('normal', 'reverse', 'unknown'):
            raise ValueError('Invalid track configuration or direction')
        if run_type not in ('race', 'training', 'qualifying', 'unknown'):
            raise ValueError('Invalid session type')
        if not all(isinstance(x, str) and x.strip() for x in (reason, issuer, subject)):
            raise ValueError('Correction needs reason and authenticated administrator identity')
        values = (session_id, event_id, configuration, direction, run_type, reason.strip(), issuer, subject)
        with self.db:
            if self._command_done(command_id, event_id, 'CORRECT_SESSION'):
                existing = self.db.execute('SELECT session_id,event_id,configuration,direction,run_type,reason,actor_issuer,actor_subject '
                                           'FROM session_corrections WHERE command_id = ?', (command_id,)).fetchone()
                if not existing or tuple(existing) != values:
                    raise ValueError('Correction command conflicts with previously applied data')
                return
            session = self.db.execute('SELECT event_id FROM sessions WHERE session_id = ?', (session_id,)).fetchone()
            if not session or session['event_id'] != event_id:
                raise ValueError('Session does not belong to event')
            self.db.execute('INSERT INTO session_corrections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                            (command_id, *values, now))
            self.db.execute('INSERT INTO processed_commands VALUES (?, ?, ?, ?)',
                            (command_id, event_id, 'CORRECT_SESSION', now))

    def _anomaly(self, event_id, session_id, run_id, now, kind, details):
        self.db.execute('INSERT INTO anomalies(event_id, session_id, run_id, observed_at, kind, details) '
                        'VALUES (?, ?, ?, ?, ?, ?)',
                        (event_id, session_id, run_id, now, kind, json.dumps(details, ensure_ascii=False)))

    def ingest(self, payload, observed_at=None):
        now = observed_at or utc_now()
        data = payload.get('data')
        if not isinstance(data, dict) or not isinstance(data.get('runs'), list):
            raise ValueError('Invalid RaceFacer payload: data.runs must be a list')
        with self.db:
            event = self.active_event()
            if event is None:
                return
            eid = event['event_id']
            serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            previous_observation = self.db.execute('SELECT payload FROM observations WHERE event_id = ? '
                                                   'ORDER BY observation_id DESC LIMIT 1', (eid,)).fetchone()
            if previous_observation and previous_observation['payload'] == serialized:
                return
            self.db.execute('INSERT INTO observations(event_id, observed_at, payload) VALUES (?, ?, ?)',
                            (eid, now, serialized))
            finished = bool(data.get('is_finished_results')) or str(data.get('status_string', '')).lower() == 'finished'
            source_name = data.get('event_name')
            initial = not event['initial_snapshot_seen']
            self.db.execute('UPDATE events SET initial_snapshot_seen = 1 WHERE event_id = ?', (eid,))
            session = self.db.execute('SELECT * FROM sessions WHERE event_id = ? ORDER BY rowid DESC LIMIT 1',
                                      (eid,)).fetchone()
            if initial and finished:
                return
            if session is None and finished:
                # A stale finished board may stay visible for multiple polls.
                return
            if session and session['status'] == 'recording' and source_name == session['source_name']:
                prior_runs = self.db.execute('SELECT source_run_id, last_count FROM runs WHERE session_id = ?',
                                             (session['session_id'],)).fetchall()
                prior_ids = {row['source_run_id'] for row in prior_runs}
                incoming_ids = {str(item['id']) for item in data['runs'] if item.get('id') is not None}
                incoming_counts = [item.get('total_laps') for item in data['runs'] if item.get('id') is not None]
                if (len(prior_ids) >= 2 and len(incoming_ids) >= 2 and not prior_ids.intersection(incoming_ids)
                        and any(row['last_count'] > 2 for row in prior_runs)
                        and all(isinstance(count, int) and 0 <= count <= 2 for count in incoming_counts)):
                    self._anomaly(eid, session['session_id'], None, now, 'possible_session_boundary',
                                  {'reason': 'replaced_runs_and_reset'})
                    self.db.execute("UPDATE sessions SET status = 'interrupted', ended_at = ?, "
                                    "boundary_quality = 'provisional' WHERE session_id = ?",
                                    (now, session['session_id']))
                    session = None
            if session and session['status'] == 'recording' and source_name and session['source_name'] and source_name != session['source_name']:
                current_ids = {row['source_run_id'] for row in self.db.execute(
                    'SELECT source_run_id FROM runs WHERE session_id = ?', (session['session_id'],))}
                incoming_ids = {str(item['id']) for item in data['runs'] if item.get('id') is not None}
                if not incoming_ids or not current_ids or current_ids.intersection(incoming_ids):
                    self._anomaly(eid, session['session_id'], None, now, 'ambiguous_session_name',
                                  {'previous': session['source_name'], 'incoming': source_name})
                    return
                earlier = self.db.execute('SELECT session_id FROM sessions WHERE event_id = ? AND source_name = ? '
                                          'AND session_id != ? ORDER BY rowid DESC LIMIT 1',
                                          (eid, source_name, session['session_id'])).fetchone()
                if earlier:
                    earlier_ids = {row['source_run_id'] for row in self.db.execute(
                        'SELECT source_run_id FROM runs WHERE session_id = ?', (earlier['session_id'],))}
                    if incoming_ids.issubset(earlier_ids):
                        self._anomaly(eid, session['session_id'], None, now, 'late_session', {'source_name': source_name})
                        return
                self.db.execute("UPDATE sessions SET status = 'interrupted', ended_at = ?, boundary_quality = 'provisional' WHERE session_id = ?",
                                (now, session['session_id']))
                session = None
            elif session and session['status'] != 'recording':
                if finished:
                    return
                old_ids = {row['source_run_id'] for row in self.db.execute(
                    'SELECT source_run_id FROM runs WHERE session_id = ?', (session['session_id'],))}
                incoming_ids = {str(item['id']) for item in data['runs'] if item.get('id') is not None}
                if old_ids and incoming_ids and incoming_ids.issubset(old_ids) and source_name == session['source_name']:
                    self._anomaly(eid, session['session_id'], None, now, 'late_or_ambiguous_session', {'source_name': source_name})
                    return
                session = None
            if session is None:
                sid = str(uuid.uuid4())
                self.db.execute('INSERT INTO sessions(session_id, event_id, source_name, status, started_at, '
                                'partial_start, configuration_id) VALUES (?, ?, ?, ?, ?, ?, ?)',
                                (sid, eid, source_name, 'recording', now, int(initial),
                                 str(data['track_configuration_id']) if data.get('track_configuration_id') is not None else None))
                session = self.db.execute('SELECT * FROM sessions WHERE session_id = ?', (sid,)).fetchone()
            sid = session['session_id']
            for item in data['runs']:
                if item.get('id') is None:
                    self._anomaly(eid, sid, None, now, 'missing_run_id', item)
                    continue
                source_id = str(item['id'])
                run = self.db.execute('SELECT * FROM runs WHERE session_id = ? AND source_run_id = ?',
                                      (sid, source_id)).fetchone()
                if run is None:
                    rid = str(uuid.uuid4())
                    self.db.execute('INSERT INTO runs(run_id, session_id, source_run_id, driver_name, kart_id, '
                                    'kart_number, kart_type) VALUES (?, ?, ?, ?, ?, ?, ?)',
                                    (rid, sid, source_id, item.get('name'),
                                     str(item['kart_id']) if item.get('kart_id') is not None else None,
                                     str(item['kart_number']) if item.get('kart_number') is not None else None,
                                     item.get('kart_type')))
                    run = self.db.execute('SELECT * FROM runs WHERE run_id = ?', (rid,)).fetchone()
                rid = run['run_id']
                try:
                    count = int(item.get('total_laps') or 0)
                    if count < 0 or count > 1000:
                        raise ValueError
                except (TypeError, ValueError):
                    self._anomaly(eid, sid, rid, now, 'invalid_lap_count', {'value': item.get('total_laps')})
                    continue
                previous = run['last_count']
                if count < previous:
                    self._anomaly(eid, sid, rid, now, 'counter_reset', {'before': previous, 'after': count})
                    continue
                kart_uncertain = self.db.execute('SELECT 1 FROM anomalies WHERE run_id = ? AND kind = ? LIMIT 1',
                                                  (rid, 'kart_changed')).fetchone() is not None
                if (not kart_uncertain and run['kart_number'] and item.get('kart_number') is not None and
                        run['kart_number'] != str(item['kart_number'])):
                    self._anomaly(eid, sid, rid, now, 'kart_changed',
                                  {'before': run['kart_number'], 'after': item['kart_number'], 'lap_count': count})
                    kart_uncertain = True
                raw_time = item.get('last_time_raw')
                valid_time = (isinstance(raw_time, (int, float)) and not isinstance(raw_time, bool)
                              and math.isfinite(raw_time) and raw_time > 0 and int(raw_time) == raw_time)
                if count == previous and count > 0 and valid_time:
                    lap = self.db.execute('SELECT * FROM laps WHERE run_id = ? AND lap_number = ?', (rid, count)).fetchone()
                    if lap and lap['status'] == 'missing':
                        recovered_status = 'kart_uncertain' if kart_uncertain else 'observed'
                        self.db.execute("UPDATE laps SET duration_ms = ?, status = ?, observed_at = ? "
                                        "WHERE run_id = ? AND lap_number = ?", (int(raw_time), recovered_status, now, rid, count))
                    elif lap and lap['status'] == 'observed' and lap['duration_ms'] != int(raw_time):
                        self._anomaly(eid, sid, rid, now, 'conflicting_lap', {'lap': count, 'original_ms': lap['duration_ms'], 'new_ms': raw_time})
                for lap_number in range(previous + 1, count + 1):
                    baseline = initial
                    duration = int(raw_time) if lap_number == count and valid_time and not baseline else None
                    status = 'before_start' if baseline else ('kart_uncertain' if duration is not None and kart_uncertain
                                                              else 'observed' if duration is not None else 'missing')
                    self.db.execute('INSERT INTO laps(run_id, lap_number, duration_ms, status, observed_at) VALUES (?, ?, ?, ?, ?)',
                                    (rid, lap_number, duration, status, now))
                self.db.execute('UPDATE runs SET last_count = ? WHERE run_id = ?', (count, rid))
            if finished:
                self.db.execute("UPDATE sessions SET status = 'finished', ended_at = ? WHERE session_id = ?", (now, sid))

    def status(self):
        event = self.active_event()
        latest_lap = None
        if event:
            latest_lap = self.db.execute(
                "SELECT MAX(l.observed_at) FROM laps l JOIN runs r ON r.run_id=l.run_id "
                "JOIN sessions s ON s.session_id=r.session_id WHERE s.event_id=? "
                "AND l.status IN ('observed', 'kart_uncertain')", (event['event_id'],)).fetchone()[0]
        return {'event_id': event['event_id'] if event else None,
                'status': event['status'] if event else 'IDLE', 'last_lap_at': latest_lap}
