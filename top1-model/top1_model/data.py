"""Build point-in-time model observations from a collector SQLite database."""

from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import median


def parse_time(value):
    """Parse an offset-aware datetime into UTC, rejecting ambiguous local times."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('Timestamp must include a timezone')
    return value.astimezone(timezone.utc)


def metadata_as_of(value, cutoff):
    """Select the last known metadata revision; a single dict is also accepted."""
    if value is None:
        return None
    revisions = value if isinstance(value, list) else [value]
    if not revisions or not all(isinstance(item, dict) for item in revisions):
        raise ValueError('Metadata revisions must be objects')
    candidates = []
    for item in revisions:
        try:
            known = parse_time(item['known_at'])
        except (KeyError, TypeError, ValueError):
            raise ValueError('Metadata revision needs an aware known_at') from None
        if known <= cutoff:
            candidates.append((known, item))
    if not candidates:
        return None
    candidates.sort(key=lambda entry: entry[0])
    if len(candidates) > 1 and candidates[-1][0] == candidates[-2][0] and candidates[-1][1] != candidates[-2][1]:
        raise ValueError('Conflicting metadata revisions with the same known_at')
    return candidates[-1][1]


def load_collector_snapshot(database_path, metadata, as_of):
    """Return observations and exclusion counts from a consistent, read-only snapshot.

    metadata['sessions'][session_id] contains configuration, direction, run_type,
    known_at. metadata['runs'][run_id] contains verified driver_id and known_at.
    metadata['lap_exclusions'][run_id] is an optional list of dicts containing
    lap_number, known_at and reason. Each piece of metadata is available only at
    or after its known_at; no driver identities are inferred from display names.
    """
    cutoff = parse_time(as_of)
    if not isinstance(metadata, dict):
        raise ValueError('metadata must be an object')
    sessions_meta = metadata.get('sessions', {})
    runs_meta = metadata.get('runs', {})
    lap_exclusions = metadata.get('lap_exclusions', {})
    if not all(isinstance(x, dict) for x in (sessions_meta, runs_meta, lap_exclusions)):
        raise ValueError('metadata sections must be objects')
    path = Path(database_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    counts = Counter()
    observations = []
    try:
        db.execute('BEGIN')
        sessions = db.execute('SELECT * FROM sessions ORDER BY started_at, session_id').fetchall()
        for session in sessions:
            try:
                started_at = parse_time(session['started_at'])
            except (ValueError, TypeError):
                counts['invalid_session_time'] += 1
                continue
            if started_at > cutoff:
                continue
            if session['status'] != 'finished' or not session['ended_at']:
                counts['session_not_finished'] += 1
                continue
            try:
                ended_at = parse_time(session['ended_at'])
                if started_at > ended_at:
                    raise ValueError('Session ends before it starts')
            except (ValueError, TypeError):
                counts['invalid_session_time'] += 1
                continue
            if ended_at > cutoff:
                counts['session_not_finished'] += 1
                continue
            if session['boundary_quality'] != 'observed':
                counts['session_boundary_uncertain'] += 1
                continue
            try:
                meta = metadata_as_of(sessions_meta.get(session['session_id']), cutoff)
            except ValueError:
                counts['session_metadata_invalid'] += 1
                continue
            if not isinstance(meta, dict):
                counts['session_metadata_missing'] += 1
                continue
            try:
                session_known = parse_time(meta['known_at'])
                configuration = meta['configuration']
                direction = meta['direction']
                run_type = meta['run_type']
            except (KeyError, TypeError, ValueError):
                counts['session_metadata_invalid'] += 1
                continue
            if session_known > cutoff:
                counts['session_metadata_missing'] += 1
                continue
            if configuration not in ('indoor', 'outdoor') or direction not in ('normal', 'reverse') or run_type not in ('race', 'training', 'qualifying'):
                counts['session_metadata_unresolved'] += 1
                continue
            runs = db.execute('SELECT * FROM runs WHERE session_id = ? ORDER BY run_id', (session['session_id'],)).fetchall()
            for run in runs:
                if (run['kart_type'] or '').upper() != 'SR5' or not run['kart_id'] or not run['kart_number']:
                    counts['run_kart_unconfirmed'] += 1
                    continue
                try:
                    identity = metadata_as_of(runs_meta.get(run['run_id']), cutoff)
                except ValueError:
                    counts['run_driver_invalid'] += 1
                    continue
                if not isinstance(identity, dict):
                    counts['run_driver_unconfirmed'] += 1
                    continue
                try:
                    driver_id = identity['driver_id']
                    driver_known = parse_time(identity['known_at'])
                except (KeyError, TypeError, ValueError):
                    counts['run_driver_invalid'] += 1
                    continue
                if not isinstance(driver_id, str) or not driver_id.strip() or driver_known > cutoff:
                    counts['run_driver_unconfirmed'] += 1
                    continue
                excluded = set()
                exclusion_known = []
                for flag in lap_exclusions.get(run['run_id'], []):
                    try:
                        known = parse_time(flag['known_at'])
                        number = int(flag['lap_number'])
                        reason = flag['reason']
                        if not isinstance(reason, str) or not reason.strip() or number <= 0:
                            raise ValueError('Missing exclusion reason or invalid lap')
                    except (TypeError, KeyError, ValueError):
                        raise ValueError(f'Invalid lap exclusion for run {run["run_id"]}') from None
                    if known <= cutoff:
                        excluded.add(number)
                        exclusion_known.append(known)
                usable = []
                usable_times = []
                laps = db.execute('SELECT * FROM laps WHERE run_id = ? ORDER BY lap_number', (run['run_id'],)).fetchall()
                for lap in laps:
                    try:
                        observed = parse_time(lap['observed_at'])
                    except (ValueError, TypeError):
                        counts['lap_time_invalid'] += 1
                        continue
                    if observed > cutoff:
                        continue
                    if lap['status'] != 'observed' or lap['duration_ms'] is None:
                        counts['lap_not_usable'] += 1
                        continue
                    if lap['lap_number'] in excluded:
                        counts['lap_excluded'] += 1
                        continue
                    if not isinstance(lap['duration_ms'], int) or lap['duration_ms'] <= 0:
                        counts['lap_duration_invalid'] += 1
                        continue
                    usable.append(lap['duration_ms'])
                    usable_times.append(observed)
                if not usable:
                    counts['run_no_usable_laps'] += 1
                    continue
                available = max([ended_at, session_known, driver_known, *usable_times, *exclusion_known])
                observations.append({
                    'run_id': run['run_id'], 'session_id': session['session_id'],
                    'driver_id': driver_id.strip(), 'kart_id': str(run['kart_id']),
                    'kart_number': str(run['kart_number']), 'available_at': available.isoformat(),
                    'configuration': configuration, 'direction': direction, 'run_type': run_type,
                    'pace_ms': float(median(usable)), 'laps_used': len(usable),
                    'run_quality': 'limited_single_lap' if len(usable) == 1 and run_type != 'qualifying' else 'standard',
                    'session_started_at': started_at.isoformat(),
                    'session_ended_at': ended_at.isoformat(),
                })
                counts['runs_accepted'] += 1
        db.rollback()
    finally:
        db.close()
    return observations, dict(counts)
