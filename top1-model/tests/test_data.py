"""Independent contract tests for the collector-to-model adapter."""

import copy
import sqlite3
import tempfile
import unittest
from pathlib import Path

from top1_model.data import load_collector_snapshot, parse_time


START = '2026-01-01T10:00:00+00:00'
END = '2026-01-01T10:10:00+00:00'
CUTOFF = '2026-01-01T10:20:00+00:00'
LATE = '2026-01-01T11:00:00+00:00'


class CollectorAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'collector.sqlite'
        self.db = sqlite3.connect(self.path)
        self.db.executescript('''
            CREATE TABLE sessions (
                session_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, source_name TEXT,
                status TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT,
                partial_start INTEGER NOT NULL DEFAULT 0, configuration_id TEXT,
                boundary_quality TEXT NOT NULL DEFAULT 'observed'
            );
            CREATE TABLE runs (
                run_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, source_run_id TEXT NOT NULL,
                driver_name TEXT, kart_id TEXT, kart_number TEXT, kart_type TEXT,
                last_count INTEGER NOT NULL DEFAULT 0, UNIQUE(session_id, source_run_id)
            );
            CREATE TABLE laps (
                run_id TEXT NOT NULL, lap_number INTEGER NOT NULL, duration_ms INTEGER,
                status TEXT NOT NULL, observed_at TEXT NOT NULL,
                PRIMARY KEY(run_id, lap_number)
            );
            INSERT INTO sessions VALUES
                ('session-1','event-1','Session 1','finished',
                 '2026-01-01T10:00:00+00:00','2026-01-01T10:10:00+00:00',0,'1','observed');
            INSERT INTO runs VALUES ('run-1','session-1','10','Niepewna nazwa',
                                     'kart-1','14','SR5',3);
            INSERT INTO laps VALUES ('run-1',1,37000,'observed','2026-01-01T10:01:00+00:00');
            INSERT INTO laps VALUES ('run-1',2,39000,'observed','2026-01-01T10:02:00+00:00');
            INSERT INTO laps VALUES ('run-1',3,NULL,'missing','2026-01-01T10:03:00+00:00');
        ''')
        self.db.commit()
        self.metadata = {
            'sessions': {'session-1': {'configuration': 'indoor', 'direction': 'normal',
                                       'run_type': 'race', 'known_at': START}},
            'runs': {'run-1': {'driver_id': 'verified-driver', 'known_at': START}},
            'lap_exclusions': {},
        }

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def load(self, cutoff=CUTOFF, metadata=None):
        return load_collector_snapshot(self.path, self.metadata if metadata is None else metadata, cutoff)

    def test_verified_run_produces_median_and_availability(self):
        rows, diagnostics = self.load()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['pace_ms'], 38000)
        self.assertEqual(rows[0]['laps_used'], 2)
        self.assertEqual(rows[0]['driver_id'], 'verified-driver')
        self.assertEqual(rows[0]['kart_id'], 'kart-1')
        self.assertEqual(rows[0]['available_at'], END)
        self.assertEqual(diagnostics['lap_not_usable'], 1)

    def test_live_or_future_session_does_not_reach_model(self):
        rows, diagnostics = self.load('2026-01-01T10:09:59+00:00')
        self.assertEqual(rows, [])
        self.assertEqual(diagnostics['session_not_finished'], 1)
        self.db.execute("UPDATE sessions SET status = 'recording', ended_at = NULL")
        self.db.commit()
        rows, diagnostics = self.load()
        self.assertEqual(rows, [])
        self.assertEqual(diagnostics['session_not_finished'], 1)

    def test_no_automatic_identity_or_track_mapping(self):
        no_driver = copy.deepcopy(self.metadata)
        no_driver['runs'] = {}
        rows, diagnostics = self.load(metadata=no_driver)
        self.assertEqual(rows, [])
        self.assertEqual(diagnostics['run_driver_unconfirmed'], 1)
        no_session = copy.deepcopy(self.metadata)
        no_session['sessions'] = {}
        rows, diagnostics = self.load(metadata=no_session)
        self.assertEqual(rows, [])
        self.assertEqual(diagnostics['session_metadata_missing'], 1)

    def test_metadata_known_after_cutoff_is_not_used(self):
        for field, key, diagnostic in [('sessions', 'session-1', 'session_metadata_missing'),
                                       ('runs', 'run-1', 'run_driver_unconfirmed')]:
            with self.subTest(field=field):
                later = copy.deepcopy(self.metadata)
                later[field][key]['known_at'] = LATE
                rows, diagnostics = self.load(metadata=later)
                self.assertEqual(rows, [])
                self.assertEqual(diagnostics[diagnostic], 1)

    def test_late_lap_is_available_only_after_observation(self):
        self.db.execute("UPDATE laps SET observed_at = ? WHERE run_id = 'run-1' AND lap_number = 2", (LATE,))
        self.db.commit()
        early, diagnostics = self.load()
        late, _ = self.load('2026-01-01T11:01:00+00:00')
        self.assertEqual(early[0]['pace_ms'], 37000)
        self.assertNotIn('lap_after_cutoff', diagnostics)
        self.assertEqual(late[0]['pace_ms'], 38000)
        self.assertEqual(late[0]['available_at'], LATE)

    def test_late_exclusion_does_not_change_earlier_snapshot(self):
        self.metadata['lap_exclusions']['run-1'] = [
            {'lap_number': 2, 'known_at': LATE, 'reason': 'pit stop'}
        ]
        early, _ = self.load()
        late, diagnostics = self.load('2026-01-01T11:01:00+00:00')
        self.assertEqual(early[0]['pace_ms'], 38000)
        self.assertEqual(late[0]['pace_ms'], 37000)
        self.assertEqual(late[0]['available_at'], LATE)
        self.assertEqual(diagnostics['lap_excluded'], 1)

    def test_missing_uncertain_and_before_start_laps_are_not_used(self):
        self.db.executemany('INSERT INTO laps VALUES (?, ?, ?, ?, ?)', [
            ('run-1', 4, 30000, 'kart_uncertain', START),
            ('run-1', 5, 31000, 'before_start', START),
            ('run-1', 6, 32000, 'missing', START),
        ])
        self.db.commit()
        rows, diagnostics = self.load()
        self.assertEqual(rows[0]['pace_ms'], 38000)
        self.assertEqual(rows[0]['laps_used'], 2)
        self.assertEqual(diagnostics['lap_not_usable'], 4)

    def test_single_qualifying_lap_is_retained(self):
        self.metadata['sessions']['session-1']['run_type'] = 'qualifying'
        self.db.execute("DELETE FROM laps WHERE run_id = 'run-1' AND lap_number > 1")
        self.db.commit()
        rows, _ = self.load()
        self.assertEqual(rows[0]['run_type'], 'qualifying')
        self.assertEqual(rows[0]['pace_ms'], 37000)
        self.assertEqual(rows[0]['laps_used'], 1)

    def test_timezone_offset_is_normalized_and_naive_time_rejected(self):
        rows, _ = self.load('2026-01-01T11:20:00+01:00')
        self.assertEqual(rows[0]['available_at'], END)
        with self.assertRaises(ValueError):
            parse_time('2026-01-01T10:20:00')

    def test_non_sr5_and_provisional_session_are_excluded(self):
        self.db.execute("UPDATE runs SET kart_type = 'JUNIOR'")
        self.db.commit()
        rows, diagnostics = self.load()
        self.assertEqual(rows, [])
        self.assertEqual(diagnostics['run_kart_unconfirmed'], 1)
        self.db.execute("UPDATE runs SET kart_type = 'SR5'")
        self.db.execute("UPDATE sessions SET boundary_quality = 'provisional'")
        self.db.commit()
        rows, diagnostics = self.load()
        self.assertEqual(rows, [])
        self.assertEqual(diagnostics['session_boundary_uncertain'], 1)

    def test_read_only_snapshot_does_not_change_source(self):
        before = self.db.execute('SELECT * FROM laps ORDER BY lap_number').fetchall()
        self.load()
        after = self.db.execute('SELECT * FROM laps ORDER BY lap_number').fetchall()
        self.assertEqual(before, after)

    def test_future_session_and_laps_do_not_change_earlier_snapshot_or_diagnostics(self):
        earlier = self.load()
        self.db.execute('INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                        ('session-future', 'event-1', 'Session future', 'finished', LATE,
                         '2026-01-01T11:10:00+00:00', 0, '1', 'observed'))
        self.db.execute('INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                        ('run-future', 'session-future', '11', 'Driver', 'kart-2', '15', 'SR5', 1))
        self.db.execute('INSERT INTO laps VALUES (?, ?, ?, ?, ?)',
                        ('run-future', 1, 32000, 'observed', LATE))
        self.db.execute('INSERT INTO laps VALUES (?, ?, ?, ?, ?)',
                        ('run-1', 4, 33000, 'observed', LATE))
        self.db.commit()
        self.metadata['sessions']['session-future'] = {
            'configuration': 'indoor', 'direction': 'normal', 'run_type': 'race', 'known_at': LATE,
        }
        self.metadata['runs']['run-future'] = {'driver_id': 'driver-future', 'known_at': LATE}
        self.assertEqual(earlier, self.load())

    def test_future_identity_for_unconfirmed_run_does_not_change_earlier_diagnostics(self):
        metadata = copy.deepcopy(self.metadata)
        metadata['runs'] = {}
        earlier = self.load(metadata=metadata)
        metadata['runs']['run-1'] = {'driver_id': 'verified-driver', 'known_at': LATE}
        self.assertEqual(earlier, self.load(metadata=metadata))

    def test_future_session_metadata_does_not_change_earlier_diagnostics(self):
        metadata = copy.deepcopy(self.metadata)
        metadata['sessions'] = {}
        earlier = self.load(metadata=metadata)
        metadata['sessions']['session-1'] = {
            'configuration': 'indoor', 'direction': 'normal', 'run_type': 'race', 'known_at': LATE,
        }
        self.assertEqual(earlier, self.load(metadata=metadata))

    def test_future_lap_with_missing_or_uncertain_status_does_not_change_diagnostics(self):
        earlier = self.load()
        self.db.executemany('INSERT INTO laps VALUES (?, ?, ?, ?, ?)', [
            ('run-1', 4, None, 'missing', LATE),
            ('run-1', 5, 36000, 'kart_uncertain', LATE),
        ])
        self.db.commit()
        self.assertEqual(earlier, self.load())

    def test_metadata_version_known_after_cutoff_does_not_overwrite_original(self):
        earlier = self.load()
        self.metadata['sessions']['session-1'] = [
            {'configuration': 'indoor', 'direction': 'normal', 'run_type': 'race', 'known_at': START},
            {'configuration': 'outdoor', 'direction': 'reverse', 'run_type': 'race', 'known_at': LATE},
        ]
        self.metadata['runs']['run-1'] = [
            {'driver_id': 'verified-driver', 'known_at': START},
            {'driver_id': 'corrected-driver', 'known_at': LATE},
        ]
        self.assertEqual(earlier, self.load())
        later, _ = self.load('2026-01-01T11:01:00+00:00')
        self.assertEqual(later[0]['configuration'], 'outdoor')
        self.assertEqual(later[0]['direction'], 'reverse')
        self.assertEqual(later[0]['driver_id'], 'corrected-driver')
        self.assertEqual(later[0]['available_at'], LATE)

    def test_future_exclusion_does_not_change_entire_earlier_snapshot(self):
        earlier = self.load()
        self.metadata['lap_exclusions']['run-1'] = [
            {'lap_number': 2, 'known_at': LATE, 'reason': 'potwierdzony pit stop'}
        ]
        self.assertEqual(earlier, self.load())


if __name__ == '__main__':
    unittest.main()
