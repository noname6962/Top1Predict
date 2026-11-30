"""Run the local collector or operate it from a terminal."""

import argparse
import json
import logging
import os
import queue
import sys
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .collector import Collector, utc_now
from .remote import RemoteClient, RemoteError


LOG = logging.getLogger('top1_collector')
URL = 'https://live.racefacer.com/ajax/live-data?slug=top1karting'


def fetch_snapshot():
    request = urllib.request.Request(URL, headers={'User-Agent': 'TOP1-Collector/1.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def start_socket(messages, stop_signal):
    try:
        import socketio
    except ImportError:
        LOG.warning('python-socketio is not installed; using HTTP polling only')
        return None
    client = socketio.Client(reconnection=True, logger=False, engineio_logger=False)

    @client.event
    def connect():
        client.emit('join', 'top1karting')
        LOG.info('Connected to RaceFacer live updates')

    @client.on('top1karting')
    def receive(payload):
        if isinstance(payload, dict):
            messages.put((payload, utc_now()))

    def worker():
        while not stop_signal.is_set():
            try:
                client.connect('https://live.racefacer.com:3123', wait_timeout=10)
                while client.connected and not stop_signal.wait(1):
                    pass
            except Exception:
                LOG.warning('RaceFacer socket disconnected; HTTP polling remains active')
            finally:
                if client.connected:
                    client.disconnect()
            stop_signal.wait(5)

    thread = threading.Thread(target=worker, daemon=True, name='racefacer-socket')
    thread.start()
    return thread


def setup_sync(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS sync_sequence (id INTEGER PRIMARY KEY CHECK(id = 1), revision INTEGER NOT NULL);
        INSERT OR IGNORE INTO sync_sequence(id, revision) VALUES (1, 0);
        CREATE TABLE IF NOT EXISTS outbox (
            message_id TEXT PRIMARY KEY, object_id TEXT NOT NULL, kind TEXT NOT NULL,
            revision INTEGER NOT NULL, payload TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS published_state (object_id TEXT PRIMARY KEY, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sync_conflicts (kind TEXT PRIMARY KEY, revision INTEGER NOT NULL);
    ''')
    db.commit()


def acquire_service_lock(path):
    """Hold an advisory OS lock for the lifetime of this process."""
    lock_file = open(str(path) + '.service.lock', 'a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            lock_file.seek(0)
            if not lock_file.read(1):
                lock_file.write(b'0')
                lock_file.flush()
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_file.close()
        raise ValueError('Another collector service already uses this database') from None
    return lock_file


def next_revision(db):
    db.execute('UPDATE sync_sequence SET revision = revision + 1 WHERE id = 1')
    return db.execute('SELECT revision FROM sync_sequence WHERE id = 1').fetchone()[0]


def queue_summaries(db):
    sessions = db.execute('SELECT * FROM sessions ORDER BY rowid').fetchall()
    with db:
        for session in sessions:
            event = db.execute('SELECT metadata_json FROM events WHERE event_id = ?', (session['event_id'],)).fetchone()
            metadata = json.loads(event['metadata_json']) if event else {}
            correction = db.execute('SELECT * FROM session_corrections WHERE session_id = ? '
                                    'ORDER BY known_at DESC, rowid DESC LIMIT 1', (session['session_id'],)).fetchone()
            counts = db.execute('SELECT COUNT(DISTINCT r.run_id), '
                                "SUM(CASE WHEN l.status = 'observed' THEN 1 ELSE 0 END), "
                                "SUM(CASE WHEN l.status = 'missing' THEN 1 ELSE 0 END), "
                                "SUM(CASE WHEN l.status = 'kart_uncertain' THEN 1 ELSE 0 END) "
                                'FROM runs r LEFT JOIN laps l ON l.run_id = r.run_id WHERE r.session_id = ?',
                                (session['session_id'],)).fetchone()
            body = {'event_id': session['event_id'], 'session_id': session['session_id'],
                    'source_name': session['source_name'], 'status': session['status'],
                    'started_at': session['started_at'], 'ended_at': session['ended_at'],
                    'partial_start': bool(session['partial_start']), 'configuration_id': session['configuration_id'],
                    'boundary_quality': session['boundary_quality'],
                    'configuration': metadata.get('configuration'), 'direction': metadata.get('direction'),
                    'event_name': metadata.get('name'), 'configuration_source': metadata.get('source'),
                    'runs': counts[0], 'laps_observed': counts[1] or 0, 'laps_missing': counts[2] or 0,
                    'laps_kart_uncertain': counts[3] or 0}
            body['run_type'] = metadata.get('run_type')
            if correction:
                body.update(configuration=correction['configuration'], direction=correction['direction'],
                            run_type=correction['run_type'], configuration_source='admin',
                            correction_known_at=correction['known_at'], correction_reason=correction['reason'])
            state = json.dumps(body, sort_keys=True, ensure_ascii=False)
            old = db.execute('SELECT state FROM published_state WHERE object_id = ?', (session['session_id'],)).fetchone()
            if old and old['state'] == state:
                continue
            revision = next_revision(db)
            message_id = str(uuid.uuid4())
            body.update(message_id=message_id, object_id=session['session_id'], revision=revision)
            db.execute('INSERT INTO outbox VALUES (?, ?, ?, ?, ?)',
                       (message_id, session['session_id'], 'session', revision, json.dumps(body, ensure_ascii=False)))
            db.execute('INSERT INTO published_state(object_id, state) VALUES (?, ?) '
                       'ON CONFLICT(object_id) DO UPDATE SET state = excluded.state', (session['session_id'], state))


def process_commands(collector, remote):
    for command in remote.fetch_pending_commands():
        command_id = command['id']
        event_id = command['event_id']
        action = command['type']
        done = collector.db.execute('SELECT * FROM processed_commands WHERE command_id = ?', (command_id,)).fetchone()
        if done:
            if done['event_id'] != event_id or done['action'] != action:
                remote.acknowledge(command_id, 'rejected', {'reason': 'command_id_collision'})
                continue
            if action == 'CORRECT_SESSION':
                try:
                    collector.correct_session(event_id, command_id, command.get('payload'), now=done['processed_at'])
                except (ValueError, KeyError, TypeError) as error:
                    remote.acknowledge(command_id, 'rejected', {'reason': str(error)})
                    continue
            remote.acknowledge(command_id, 'applied', {'processed_at': done['processed_at']})
            continue
        try:
            expires = datetime.fromisoformat(command['expires_at'].replace('Z', '+00:00'))
            if expires.tzinfo is None:
                raise ValueError('Expiration timestamp has no timezone')
            if expires <= datetime.now(timezone.utc):
                remote.acknowledge(command_id, 'expired', {'reason': 'command_expired'})
                continue
            now = utc_now()
            if action == 'START':
                collector.start(event_id, now, command_id, details=command.get('payload') or {})
            elif action == 'STOP':
                collector.stop(now, command_id, event_id)
            elif action == 'CORRECT_SESSION':
                collector.correct_session(event_id, command_id, command.get('payload'), now=now)
            else:
                remote.acknowledge(command_id, 'rejected', {'reason': 'unknown_action'})
                continue
        except (ValueError, KeyError, TypeError) as error:
            remote.acknowledge(command_id, 'rejected', {'reason': str(error)})
            continue
        remote.acknowledge(command_id, 'applied', {'processed_at': now})


def sync(collector, remote, last_source_at):
    # Continue accepting control commands even when publication needs reconciliation.
    process_commands(collector, remote)
    conflict = collector.db.execute('SELECT kind, revision FROM sync_conflicts LIMIT 1').fetchone()
    if conflict:
        raise RemoteError(f"Synchronization blocked by {conflict['kind']} revision conflict; resolve manually")
    queue_summaries(collector.db)
    for _ in range(10):
        entry = collector.db.execute('SELECT * FROM outbox ORDER BY revision LIMIT 1').fetchone()
        if not entry:
            break
        response = remote.post_summary(entry['kind'], json.loads(entry['payload']))
        if not isinstance(response, dict) or response.get('accepted') is not True:
            if isinstance(response, dict) and response.get('accepted') is False:
                with collector.db:
                    collector.db.execute('INSERT OR REPLACE INTO sync_conflicts VALUES (?, ?)', ('summary', entry['revision']))
            raise RemoteError('Summary revision rejected by server; local outbox retained')
        with collector.db:
            collector.db.execute('DELETE FROM outbox WHERE message_id = ?', (entry['message_id'],))
    with collector.db:
        revision = next_revision(collector.db)
    state = collector.status()
    state.update(revision=revision, observed_at=utc_now(), last_source_at=last_source_at)
    response = remote.publish_status(state)
    if not isinstance(response, dict) or response.get('accepted') is not True:
        if isinstance(response, dict) and response.get('accepted') is False:
            with collector.db:
                collector.db.execute('INSERT OR REPLACE INTO sync_conflicts VALUES (?, ?)', ('status', revision))
        raise RemoteError('Status revision rejected by server; resolve the revision conflict')


def start_sync_worker(database_path, remote, interval, shared, stop_signal):
    def worker():
        collector = Collector(database_path)
        try:
            setup_sync(collector.db)
            while not stop_signal.is_set():
                try:
                    sync(collector, remote, shared['last_source_at'])
                except (RemoteError, OSError, KeyError, ValueError) as error:
                    LOG.warning('Cloud synchronization failed: %s', error)
                except Exception:
                    LOG.exception('Unexpected cloud synchronization error')
                stop_signal.wait(interval)
        finally:
            collector.close()
    thread = threading.Thread(target=worker, daemon=True, name='cloud-sync')
    thread.start()
    return thread


def main():
    parser = argparse.ArgumentParser(description='Local TOP1 RaceFacer collector')
    parser.add_argument('--db', default='top1.sqlite', help='Path to local SQLite database')
    commands = parser.add_subparsers(dest='action', required=True)
    start = commands.add_parser('start', help='Start recording locally')
    start.add_argument('event_id')
    commands.add_parser('stop', help='Stop recording locally')
    commands.add_parser('status', help='Show local recording status')
    run = commands.add_parser('run', help='Run collection service')
    run.add_argument('--poll-seconds', type=float, default=3)
    run.add_argument('--sync-seconds', type=float, default=10)
    run.add_argument('--no-socket', action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    Path(args.db).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    lock_file = acquire_service_lock(Path(args.db).expanduser()) if args.action == 'run' else None
    collector = Collector(Path(args.db).expanduser())
    try:
        if args.action == 'start':
            collector.start(args.event_id)
            print(json.dumps(collector.status()))
            return
        if args.action == 'stop':
            collector.stop()
            print(json.dumps(collector.status()))
            return
        if args.action == 'status':
            print(json.dumps(collector.status()))
            return
        if args.poll_seconds <= 0 or args.sync_seconds <= 0:
            parser.error('Intervals must be positive')
        setup_sync(collector.db)
        url = os.environ.get('TOP1_SUPABASE_URL')
        token = os.environ.get('TOP1_COLLECTOR_TOKEN')
        installation_id = os.environ.get('TOP1_INSTALLATION_ID')
        api_key = os.environ.get('TOP1_SUPABASE_API_KEY')
        email = os.environ.get('TOP1_AUTH_EMAIL')
        password = os.environ.get('TOP1_AUTH_PASSWORD')
        if email or password:
            if not all((url, api_key, email, password, installation_id)) or token:
                parser.error('Configure one complete collector authentication method and installation ID')
            from .auth import SupabasePasswordAuth
            provider = SupabasePasswordAuth(url, api_key, email, password)
            remote = RemoteClient(url, provider, installation_id, api_key=api_key, timeout=5)
        elif any((url, token, installation_id, api_key)):
            if not all((url, token, installation_id)):
                parser.error('Configure URL, collector token and installation ID together')
            remote = RemoteClient(url, token, installation_id, api_key=api_key, timeout=5)
        else:
            remote = None
        messages = queue.Queue()
        stop_signal = threading.Event()
        shared = {'last_source_at': None}
        last_poll = 0.0
        socket_started = False
        if remote:
            start_sync_worker(Path(args.db).expanduser(), remote, args.sync_seconds, shared, stop_signal)
        LOG.info('Collector service running')
        try:
            while True:
                tick = time.monotonic()
                while not messages.empty():
                    data, observed_at = messages.get_nowait()
                    if collector.active_event():
                        try:
                            collector.ingest(data, observed_at)
                            shared['last_source_at'] = observed_at
                        except ValueError:
                            LOG.warning('Invalid RaceFacer live message')
                if collector.active_event() and tick - last_poll >= args.poll_seconds:
                    try:
                        data = fetch_snapshot()
                        observed_at = utc_now()
                        # Notifications received during the request may be newer
                        # than its response. Process them before the next poll.
                        if messages.empty():
                            collector.ingest(data, observed_at)
                            shared['last_source_at'] = observed_at
                        if not args.no_socket and not socket_started:
                            start_socket(messages, stop_signal)
                            socket_started = True
                    except (OSError, ValueError) as error:
                        LOG.warning('RaceFacer polling failed: %s', error)
                    last_poll = tick
                while not messages.empty():
                    data, observed_at = messages.get_nowait()
                    if collector.active_event():
                        try:
                            collector.ingest(data, observed_at)
                            shared['last_source_at'] = observed_at
                        except ValueError:
                            LOG.warning('Invalid RaceFacer live message')
                time.sleep(0.25)
        except KeyboardInterrupt:
            LOG.info('Collector service stopped; recording state is retained for restart')
        finally:
            stop_signal.set()
    finally:
        collector.close()
        if lock_file:
            lock_file.close()


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
