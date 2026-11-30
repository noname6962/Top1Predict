import json
import tempfile
import unittest
from pathlib import Path

from top1_collector.__main__ import acquire_service_lock, process_commands, queue_summaries, setup_sync, sync
from top1_collector.collector import Collector
from top1_collector.remote import RemoteError


class FakeRemote:
    def __init__(self, commands=()):
        self.commands = list(commands)
        self.acks = []
        self.messages = []
        self.fail_publish = False
        self.reject_publish = False
        self.reject_status = False

    def fetch_pending_commands(self):
        return self.commands

    def acknowledge(self, command_id, status, details):
        self.acks.append((command_id, status, details))

    def post_summary(self, kind, payload):
        self.messages.append((kind, payload))
        if self.fail_publish:
            raise RemoteError('simulated timeout after server accepted message')
        return {'accepted': not self.reject_publish}

    def publish_status(self, payload):
        self.last_status = payload
        return {'accepted': not self.reject_status}


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.collector = Collector(Path(self.temp.name) / 'test.sqlite')
        setup_sync(self.collector.db)

    def tearDown(self):
        self.collector.close()
        self.temp.cleanup()

    def test_repeated_command_is_acknowledged_without_second_event(self):
        command = {'id': 'command-1', 'event_id': 'event-1', 'type': 'START',
                   'expires_at': '2999-01-01T00:00:00Z'}
        remote = FakeRemote([command])
        process_commands(self.collector, remote)
        process_commands(self.collector, remote)
        self.assertEqual(self.collector.db.execute('SELECT COUNT(*) FROM events').fetchone()[0], 1)
        self.assertEqual(remote.acks[0], remote.acks[1])

    def test_start_metadata_is_durable_and_published_in_session(self):
        details = {'name': 'Runda', 'configuration': 'indoor', 'direction': 'reverse', 'source': 'organizator'}
        command = {'id': 'command-1', 'event_id': 'event-1', 'type': 'START',
                   'expires_at': '2999-01-01T00:00:00Z', 'payload': details}
        remote = FakeRemote([command])
        process_commands(self.collector, remote)
        stored = self.collector.db.execute('SELECT metadata_json FROM events').fetchone()[0]
        self.assertEqual(json.loads(stored), details)
        self.collector.ingest({'data': {'event_name': 'Session 1', 'status_string': 'running', 'runs': []}})
        queue_summaries(self.collector.db)
        summary = json.loads(self.collector.db.execute('SELECT payload FROM outbox').fetchone()[0])
        self.assertEqual(summary['configuration'], 'indoor')
        self.assertEqual(summary['direction'], 'reverse')
        self.assertEqual(summary['event_name'], 'Runda')

    def test_expired_command_does_not_start(self):
        remote = FakeRemote([{'id': 'old', 'event_id': 'event-1', 'type': 'START',
                              'expires_at': '2000-01-01T00:00:00Z'}])
        process_commands(self.collector, remote)
        self.assertEqual(remote.acks[0][1], 'expired')
        self.assertIsNone(self.collector.active_event())

    def test_existing_schema_is_migrated_with_no_event_loss(self):
        path = Path(self.temp.name) / 'legacy.sqlite'
        db = __import__('sqlite3').connect(path)
        try:
            db.executescript("CREATE TABLE events(event_id TEXT PRIMARY KEY, status TEXT NOT NULL, "
                             "started_at TEXT NOT NULL, stopped_at TEXT, initial_snapshot_seen INTEGER NOT NULL DEFAULT 0); "
                             "INSERT INTO events(event_id,status,started_at) VALUES('old','STOPPED','2026-01-01T00:00:00Z'); "
                             "PRAGMA user_version=1;")
        finally:
            db.close()
        migrated = Collector(path)
        try:
            self.assertEqual(migrated.db.execute('PRAGMA user_version').fetchone()[0], 3)
            self.assertEqual(migrated.db.execute('SELECT metadata_json FROM events WHERE event_id = ?', ('old',)).fetchone()[0], '{}')
        finally:
            migrated.close()

    def test_only_one_service_can_acquire_database_lock(self):
        path = Path(self.temp.name) / 'service.sqlite'
        lock = acquire_service_lock(path)
        try:
            with self.assertRaises(ValueError):
                acquire_service_lock(path)
        finally:
            lock.close()

    def test_recovered_lap_after_kart_change_stays_uncertain(self):
        self.collector.start('event-1')
        def observation(laps, kart, duration):
            return {'data': {'event_name': 'Session 1', 'status_string': 'running',
                             'runs': [{'id': 1, 'kart_number': kart, 'total_laps': laps,
                                       'last_time_raw': duration}]}}
        self.collector.ingest(observation(0, '14', None))
        self.collector.ingest(observation(1, '14', 37000))
        self.collector.ingest(observation(2, '15', None))
        self.collector.ingest(observation(2, '15', 38000))
        lap = self.collector.db.execute('SELECT duration_ms, status FROM laps WHERE lap_number = 2').fetchone()
        self.assertEqual(tuple(lap), (38000, 'kart_uncertain'))

    def test_outbox_retries_same_message_after_uncertain_response(self):
        self.collector.start('event-1')
        self.collector.ingest({'data': {'event_name': 'Session 1', 'status_string': 'running', 'runs': []}})
        remote = FakeRemote()
        queue_summaries(self.collector.db)
        remote.fail_publish = True
        with self.assertRaises(RemoteError):
            sync(self.collector, remote, None)
        self.assertEqual(self.collector.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0], 1)
        remote.fail_publish = False
        sync(self.collector, remote, None)
        self.assertEqual(remote.messages[0], remote.messages[1])
        self.assertEqual(self.collector.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0], 0)

    def test_rejected_revision_keeps_outbox(self):
        self.collector.start('event-1')
        self.collector.ingest({'data': {'event_name': 'Session 1', 'status_string': 'running', 'runs': []}})
        remote = FakeRemote()
        remote.reject_publish = True
        with self.assertRaisesRegex(RemoteError, 'revision rejected'):
            sync(self.collector, remote, None)
        self.assertEqual(self.collector.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0], 1)
        with self.assertRaisesRegex(RemoteError, 'blocked by summary revision conflict'):
            sync(self.collector, remote, None)
        self.collector.db.execute('DELETE FROM sync_conflicts')
        self.collector.db.commit()
        remote.reject_publish = False
        remote.reject_status = True
        with self.assertRaisesRegex(RemoteError, 'Status revision rejected'):
            sync(self.collector, remote, None)
        revision = self.collector.db.execute('SELECT revision FROM sync_sequence').fetchone()[0]
        with self.assertRaisesRegex(RemoteError, 'blocked by status revision conflict'):
            sync(self.collector, remote, None)
        self.assertEqual(self.collector.db.execute('SELECT revision FROM sync_sequence').fetchone()[0], revision)

    def test_correction_is_atomic_audited_idempotent_and_published(self):
        self.collector.start('event-1', details={'configuration': 'indoor', 'direction': 'normal'})
        self.collector.ingest({'data': {'event_name': 'Session 1', 'status_string': 'running', 'runs': []}})
        session_id = self.collector.db.execute('SELECT session_id FROM sessions').fetchone()[0]
        payload = {'session_id': session_id, 'configuration': 'outdoor', 'direction': 'reverse',
                   'run_type': 'race', 'reason': 'Organizator', 'actor_issuer': 'issuer', 'actor_subject': 'admin'}
        command = {'id': 'correction-1', 'event_id': 'event-1', 'type': 'CORRECT_SESSION',
                   'expires_at': '2999-01-01T00:00:00Z', 'payload': payload}
        remote = FakeRemote([command])
        process_commands(self.collector, remote)
        process_commands(self.collector, remote)
        self.assertEqual([ack[1] for ack in remote.acks], ['applied', 'applied'])
        correction = self.collector.db.execute('SELECT * FROM session_corrections').fetchone()
        self.assertEqual((correction['configuration'], correction['direction'], correction['run_type']),
                         ('outdoor', 'reverse', 'race'))
        self.assertEqual((correction['reason'], correction['actor_issuer'], correction['actor_subject']),
                         ('Organizator', 'issuer', 'admin'))
        self.assertIsNotNone(__import__('datetime').datetime.fromisoformat(correction['known_at']).tzinfo)
        self.assertEqual(self.collector.db.execute('SELECT COUNT(*) FROM session_corrections').fetchone()[0], 1)
        self.assertEqual(json.loads(self.collector.db.execute('SELECT metadata_json FROM events').fetchone()[0])['direction'], 'normal')
        queue_summaries(self.collector.db)
        summary = json.loads(self.collector.db.execute('SELECT payload FROM outbox').fetchone()[0])
        self.assertEqual((summary['configuration'], summary['direction'], summary['run_type']),
                         ('outdoor', 'reverse', 'race'))
        command['payload'] = {**payload, 'direction': 'normal'}
        process_commands(self.collector, remote)
        self.assertEqual(remote.acks[-1][1], 'rejected')
        self.assertEqual(self.collector.db.execute('SELECT COUNT(*) FROM session_corrections').fetchone()[0], 1)

    def test_correction_rejects_wrong_event_missing_actor_and_invalid_enum(self):
        self.collector.start('event-1')
        self.collector.ingest({'data': {'event_name': 'Session 1', 'status_string': 'running', 'runs': []}})
        session_id = self.collector.db.execute('SELECT session_id FROM sessions').fetchone()[0]
        payload = {'session_id': session_id, 'configuration': 'indoor', 'direction': 'normal',
                   'run_type': 'race', 'reason': 'test', 'actor_issuer': 'iss', 'actor_subject': 'sub'}
        for event, bad_payload in [('other', payload), ('event-1', {**payload, 'reason': ''}),
                                   ('event-1', {**payload, 'actor_subject': ''}),
                                   ('event-1', {**payload, 'configuration': 'guess'})]:
            with self.subTest(event=event, payload=bad_payload), self.assertRaises(ValueError):
                self.collector.correct_session(event, 'cmd', bad_payload)
        self.assertEqual(self.collector.db.execute('SELECT COUNT(*) FROM processed_commands').fetchone()[0], 0)
        self.assertEqual(self.collector.db.execute('SELECT COUNT(*) FROM session_corrections').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
