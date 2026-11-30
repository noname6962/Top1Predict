"""Recalculate model predictions after local timing data or metadata changes."""

import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone

MODEL_DIR = Path(__file__).resolve().parent.parent / 'top1-model'
sys.path.insert(0, str(MODEL_DIR))
from top1_model.data import load_collector_snapshot, parse_time
from top1_model.model import predict_as_of

LOG = logging.getLogger('top1_pipeline')


def utc_now():
    return datetime.now(timezone.utc)


def _versions(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def merge_session_metadata(db, metadata, cutoff):
    """Combine explicitly recorded event settings, local metadata and corrections."""
    if not isinstance(metadata, dict):
        raise ValueError('Plik metadanych musi zawierać obiekt JSON')
    merged = dict(metadata)
    merged['sessions'] = {}
    source_sessions = metadata.get('sessions', {})
    if not isinstance(source_sessions, dict):
        raise ValueError('sessions musi być obiektem')
    has_corrections = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_corrections'").fetchone()
    sessions = db.execute('SELECT s.session_id,s.event_id,s.ended_at,s.status,e.started_at,e.metadata_json '
                          'FROM sessions s JOIN events e ON e.event_id=s.event_id').fetchall()
    groups = set()
    groups_by_session = {}
    for session in sessions:
        sid = session['session_id']
        changes = []
        event_settings = json.loads(session['metadata_json'] or '{}')
        if not isinstance(event_settings, dict):
            raise ValueError('Nieprawidłowe metadane zawodów w SQLite')
        if event_settings:
            changes.append((parse_time(session['started_at']), 0, {
                key: event_settings[key] for key in ('configuration', 'direction', 'run_type') if key in event_settings
            }))
        for revision in _versions(source_sessions.get(sid)):
            if not isinstance(revision, dict):
                raise ValueError(f'Nieprawidłowa wersja metadanych sesji {sid}')
            changes.append((parse_time(revision['known_at']), 1, {
                key: revision[key] for key in ('configuration', 'direction', 'run_type') if key in revision
            }))
        if has_corrections:
            for row in db.execute('SELECT * FROM session_corrections WHERE session_id=? ORDER BY known_at, rowid', (sid,)):
                changes.append((parse_time(row['known_at']), 2, {
                    key: row[key] for key in ('configuration', 'direction', 'run_type') if key in row.keys()
                }))
        # The precedence on equal timestamps is recorded configuration, explicit
        # metadata, then an administrator correction. Later known values win.
        changes.sort(key=lambda change: (change[0], change[1]))
        current = {}
        versions = []
        for known, _, fields in changes:
            current.update(fields)
            value = {**current, 'known_at': known.isoformat()}
            if versions and versions[-1]['known_at'] == value['known_at']:
                versions[-1] = value
            else:
                versions.append(value)
        if versions:
            merged['sessions'][sid] = versions
        known_versions = [version for version in versions if parse_time(version['known_at']) <= cutoff]
        if not known_versions or session['status'] != 'finished' or not session['ended_at']:
            continue
        if parse_time(session['ended_at']) > cutoff:
            continue
        selected = known_versions[-1]
        group = (selected.get('configuration'), selected.get('direction'), selected.get('run_type'))
        if (group[0] in ('indoor', 'outdoor') and group[1] in ('normal', 'reverse')
                and group[2] in ('race', 'training', 'qualifying')):
            groups.add(group)
            groups_by_session[sid] = group
    return merged, groups, groups_by_session


def ensure_tables(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS sync_sequence(id INTEGER PRIMARY KEY CHECK(id=1),revision INTEGER NOT NULL);
        INSERT OR IGNORE INTO sync_sequence(id,revision) VALUES(1,0);
        CREATE TABLE IF NOT EXISTS outbox(message_id TEXT PRIMARY KEY,object_id TEXT NOT NULL,kind TEXT NOT NULL,
                                          revision INTEGER NOT NULL,payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS published_state(object_id TEXT PRIMARY KEY,state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sync_conflicts(kind TEXT PRIMARY KEY,revision INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS pipeline_state(group_key TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,
                                                   prediction_id TEXT NOT NULL,calculated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS pipeline_predictions(prediction_id TEXT PRIMARY KEY,group_key TEXT NOT NULL,
                                                         as_of TEXT NOT NULL,payload TEXT NOT NULL);
    ''')


def run_once(database_path, metadata, *, as_of=None, lookback_days=90):
    """Process a consistent snapshot; return counts, never private input records."""
    cutoff = parse_time(as_of) if as_of is not None else utc_now()
    source_path = Path(database_path).expanduser().resolve(strict=True)
    if not source_path.is_file():
        raise ValueError('Baza kolektora musi być plikiem')
    if not isinstance(metadata, dict):
        raise ValueError('Metadane muszą być obiektem')
    source = sqlite3.connect(source_path.as_uri() + '?mode=rw', uri=True, timeout=30)
    source.row_factory = sqlite3.Row
    try:
        ensure_tables(source)
        with tempfile.TemporaryDirectory(prefix='top1-snapshot-') as temporary:
            snapshot_path = Path(temporary) / 'collector.sqlite'
            copy = sqlite3.connect(snapshot_path)
            try:
                source.backup(copy)
                copy.row_factory = sqlite3.Row
                merged, groups, sessions = merge_session_metadata(copy, metadata, cutoff)
            finally:
                copy.close()
            rows, diagnostics = load_collector_snapshot(snapshot_path, merged, cutoff)
            previous = source.execute('SELECT group_key FROM pipeline_state').fetchall()
            for row in previous:
                group = tuple(json.loads(row['group_key']))
                if len(group) == 3:
                    groups.add(group)
            produced = []
            for group in sorted(groups):
                key = json.dumps(group, ensure_ascii=False, separators=(',', ':'))
                inputs = [row for row in rows if (row['configuration'], row['direction'], row['run_type']) == group
                          and parse_time(row['session_ended_at']) >= cutoff - timedelta(days=lookback_days)]
                # A new finished session invalidates the group even if all of its
                # drivers await verified identity. Eligible inputs change as soon
                # as a run expires from the rolling lookback window.
                session_ids = sorted(sid for sid, assigned in sessions.items() if assigned == group)
                canonical = {'inputs': inputs, 'sessions': session_ids, 'lookback_days': lookback_days}
                fingerprint = hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False,
                                                         separators=(',', ':')).encode('utf-8')).hexdigest()
                old = source.execute('SELECT fingerprint FROM pipeline_state WHERE group_key=?', (key,)).fetchone()
                if old and old['fingerprint'] == fingerprint:
                    continue
                prediction = predict_as_of(cutoff, group[0], group[1], rows, run_type=group[2],
                                           lookback_days=lookback_days, data_version=fingerprint)
                # Numerical-library diagnostics can contain input labels; keep
                # machine-readable status/reason but never publish those strings.
                prediction.pop('detail', None)
                prediction.pop('warnings', None)
                prediction_json = json.dumps(prediction, ensure_ascii=False, sort_keys=True, allow_nan=False)
                published_json = json.dumps(prediction, ensure_ascii=False, sort_keys=True,
                                            separators=(',', ':'), allow_nan=False)
                prediction_id = prediction['prediction_id']
                object_id = 'prediction:' + prediction_id
                message_id = str(uuid.uuid5(uuid.NAMESPACE_URL, object_id))
                source.execute('BEGIN IMMEDIATE')
                if source.execute('SELECT 1 FROM sync_conflicts LIMIT 1').fetchone():
                    source.rollback()
                    raise ValueError('Publikacja wstrzymana: konflikt synchronizacji kolektora wymaga wyjaśnienia')
                current = source.execute('SELECT fingerprint,calculated_at FROM pipeline_state WHERE group_key=?', (key,)).fetchone()
                if current and (current['fingerprint'] == fingerprint or parse_time(current['calculated_at']) > cutoff):
                    source.rollback()
                    continue
                source.execute('UPDATE sync_sequence SET revision=revision+1 WHERE id=1')
                revision = source.execute('SELECT revision FROM sync_sequence WHERE id=1').fetchone()[0]
                payload = dict(prediction, message_id=message_id, object_id=object_id, revision=revision)
                source.execute('INSERT OR IGNORE INTO pipeline_predictions VALUES(?,?,?,?)',
                               (prediction_id, key, cutoff.isoformat(), prediction_json))
                source.execute('INSERT OR IGNORE INTO outbox VALUES(?,?,?,?,?)',
                               (message_id, object_id, 'prediction', revision, json.dumps(payload, ensure_ascii=False)))
                source.execute('INSERT OR IGNORE INTO published_state VALUES(?,?)', (object_id, published_json))
                source.execute('INSERT INTO pipeline_state VALUES(?,?,?,?) ON CONFLICT(group_key) DO UPDATE SET '
                               'fingerprint=excluded.fingerprint,prediction_id=excluded.prediction_id,calculated_at=excluded.calculated_at',
                               (key, fingerprint, prediction_id, cutoff.isoformat()))
                source.commit()
                produced.append({'group': list(group), 'status': prediction['status'], 'prediction_id': prediction_id})
            return {'created': produced, 'accepted_runs': len(rows), 'diagnostics': diagnostics}
    finally:
        source.close()


def main():
    parser = argparse.ArgumentParser(description='Automatyczne przeliczanie prognoz TOP1')
    parser.add_argument('--db', required=True)
    parser.add_argument('--metadata', required=True, help='Prywatny plik JSON z potwierdzonymi tożsamościami i sesjami')
    parser.add_argument('--interval', type=float, default=30)
    parser.add_argument('--lookback-days', type=float, default=90)
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    if args.interval <= 0 or args.lookback_days <= 0:
        parser.error('Odstęp oraz okno danych muszą być dodatnie')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    while True:
        try:
            metadata = json.loads(Path(args.metadata).read_text(encoding='utf-8-sig'))
            result = run_once(args.db, metadata, lookback_days=args.lookback_days)
            if result['created']:
                LOG.info('Dodano prognozy do kolejki: %s', result['created'])
        except (OSError, ValueError, KeyError, sqlite3.Error) as error:
            LOG.error('Błąd przeliczania: %s', error)
            if args.once:
                return 1
        if args.once:
            return 0
        time.sleep(args.interval)


if __name__ == '__main__':
    raise SystemExit(main())
