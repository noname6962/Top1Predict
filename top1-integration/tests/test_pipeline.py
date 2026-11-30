import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import run_once


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / 'collector.sqlite'
        db = sqlite3.connect(self.db_path)
        try:
            db.executescript('''
                CREATE TABLE events(event_id TEXT PRIMARY KEY, started_at TEXT, metadata_json TEXT);
                CREATE TABLE sessions(session_id TEXT PRIMARY KEY,event_id TEXT,started_at TEXT,ended_at TEXT,
                                      status TEXT,boundary_quality TEXT);
                CREATE TABLE runs(run_id TEXT PRIMARY KEY,session_id TEXT,kart_id TEXT,kart_number TEXT,kart_type TEXT);
                CREATE TABLE laps(run_id TEXT,lap_number INTEGER,duration_ms INTEGER,status TEXT,observed_at TEXT);
                CREATE TABLE session_corrections(command_id TEXT, session_id TEXT, event_id TEXT,
                    configuration TEXT,direction TEXT,run_type TEXT,reason TEXT,actor_issuer TEXT,
                    actor_subject TEXT,known_at TEXT);
                INSERT INTO events VALUES('event-1','2026-01-01T10:00:00Z',
                    '{"configuration":"indoor","direction":"normal"}');
                INSERT INTO sessions VALUES('s1','event-1','2026-01-01T10:01:00Z',
                    '2026-01-01T10:10:00Z','finished','observed');
                INSERT INTO runs VALUES('r1','s1','kart-14','14','SR5');
                INSERT INTO laps VALUES('r1',1,37000,'observed','2026-01-01T10:05:00Z');
            ''')
            db.commit()
        finally:
            db.close()
        self.metadata = {'sessions': {'s1': {'configuration': 'indoor', 'direction': 'normal',
                                             'run_type': 'race', 'known_at': '2026-01-01T10:00:30Z'}},
                         'runs': {'r1': {'driver_id': 'private-driver-id', 'known_at': '2026-01-01T10:00:30Z'}}}

    def tearDown(self):
        self.temp.cleanup()

    def read(self, query):
        db = sqlite3.connect(self.db_path)
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()

    def test_prediction_is_queued_and_rerun_is_idempotent(self):
        first = run_once(self.db_path, self.metadata, as_of='2026-01-01T10:11:00Z')
        again = run_once(self.db_path, self.metadata, as_of='2026-01-01T10:12:00Z')
        self.assertEqual(len(first['created']), 1)
        self.assertEqual(again['created'], [])
        self.assertEqual(self.read('SELECT count(*) FROM outbox')[0][0], 1)
        payload = self.read('SELECT payload FROM outbox')[0][0]
        self.assertNotIn('private-driver-id', payload)
        self.assertEqual(json.loads(payload)['status'], 'insufficient_data')

    def test_unverified_driver_is_not_invented(self):
        self.metadata['runs'] = {}
        result = run_once(self.db_path, self.metadata, as_of='2026-01-01T10:11:00Z')
        self.assertEqual(result['accepted_runs'], 0)
        self.assertEqual(result['created'][0]['status'], 'no_data')
        self.assertEqual(result['diagnostics']['run_driver_unconfirmed'], 1)

    def test_future_session_is_not_published_early(self):
        result = run_once(self.db_path, self.metadata, as_of='2026-01-01T10:09:00Z')
        self.assertEqual(result['created'], [])
        self.assertEqual(self.read('SELECT count(*) FROM outbox')[0][0], 0)

    def test_later_correction_recalculates_old_and_new_group(self):
        run_once(self.db_path, self.metadata, as_of='2026-01-01T10:11:00Z')
        db = sqlite3.connect(self.db_path)
        try:
            db.execute("INSERT INTO session_corrections VALUES('c1','s1','event-1','outdoor','reverse',"
                       "'race','korekta','issuer','admin','2026-01-01T10:20:00Z')")
            db.commit()
        finally:
            db.close()
        before = run_once(self.db_path, self.metadata, as_of='2026-01-01T10:19:00Z')
        self.assertEqual(before['created'], [])
        after = run_once(self.db_path, self.metadata, as_of='2026-01-01T10:21:00Z')
        groups = {tuple(item['group']): item['status'] for item in after['created']}
        self.assertEqual(groups[('outdoor', 'reverse', 'race')], 'insufficient_data')
        self.assertEqual(groups[('indoor', 'normal', 'race')], 'no_data')

    def test_rolling_lookback_expiry_recalculates_without_new_session(self):
        run_once(self.db_path, self.metadata, as_of='2026-01-02T10:09:59Z', lookback_days=1)
        after = run_once(self.db_path, self.metadata, as_of='2026-01-02T10:10:01Z', lookback_days=1)
        self.assertEqual(after['created'][0]['status'], 'no_data')

    def test_library_diagnostics_are_not_published(self):
        private = 'private-driver-id'
        prediction = {'prediction_id': 'p', 'status': 'fit_failed', 'results': [], 'pairs': [],
                      'warnings': [private], 'detail': private}
        with patch('pipeline.predict_as_of', return_value=prediction):
            run_once(self.db_path, self.metadata, as_of='2026-01-01T10:11:00Z')
        self.assertNotIn(private, self.read('SELECT payload FROM outbox')[0][0])

    def test_conflict_blocks_revision_and_queue_until_resolved(self):
        db = sqlite3.connect(self.db_path)
        try:
            db.execute('CREATE TABLE sync_conflicts(kind TEXT PRIMARY KEY, revision INTEGER NOT NULL)')
            db.execute("INSERT INTO sync_conflicts VALUES('summary', 7)")
            db.commit()
        finally:
            db.close()
        with self.assertRaisesRegex(ValueError, 'konflikt synchronizacji'):
            run_once(self.db_path, self.metadata, as_of='2026-01-01T10:11:00Z')
        self.assertEqual(self.read('SELECT revision FROM sync_sequence')[0][0], 0)
        self.assertEqual(self.read('SELECT count(*) FROM outbox')[0][0], 0)
        db = sqlite3.connect(self.db_path)
        try:
            db.execute('DELETE FROM sync_conflicts')
            db.commit()
        finally:
            db.close()
        self.assertEqual(len(run_once(self.db_path, self.metadata, as_of='2026-01-01T10:12:00Z')['created']), 1)


if __name__ == '__main__':
    unittest.main()
