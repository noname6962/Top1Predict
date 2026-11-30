import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from top1_collector.collector import Collector
from test_collector import run, snapshot


class CollectorEdgeCases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "timing.sqlite"
        self.collector = Collector(self.path)
        self.collector.start("one", now="2026-01-01T10:00:00Z", command_id="start-1")

    def tearDown(self):
        self.collector.close()
        self.temp.cleanup()

    def ingest(self, payload, second):
        self.collector.ingest(payload, observed_at=f"2026-01-01T10:00:{second:02d}Z")

    def rows(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql).fetchall()

    def test_repeated_finished_baseline_does_not_create_session(self):
        finished = snapshot("Session #68", "finished", [run(1, 12, 37900)])
        self.ingest(finished, 1)
        self.ingest(finished, 2)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions"), [(0,)])

    def test_stop_for_other_event_cannot_stop_active(self):
        with self.assertRaises(ValueError):
            self.collector.stop(event_id="other", command_id="stop-2", now="2026-01-01T10:00:01Z")
        self.assertEqual(self.rows("SELECT event_id,status FROM events"), [("one", "RECORDING")])

    def test_reused_command_id_cannot_start_other_event(self):
        self.collector.stop(event_id="one", command_id="stop-1", now="2026-01-01T10:00:01Z")
        with self.assertRaises(ValueError):
            self.collector.start("two", command_id="start-1", now="2026-01-01T10:00:02Z")
        self.assertEqual(self.rows("SELECT event_id,status FROM events"), [("one", "STOPPED")])

    def test_start_command_id_cannot_be_reused_for_stop(self):
        with self.assertRaises(ValueError):
            self.collector.stop(event_id="one", command_id="start-1", now="2026-01-01T10:00:01Z")
        self.assertEqual(self.rows("SELECT event_id,status FROM events"), [("one", "RECORDING")])

    def test_lap_with_invalid_time_is_filled_from_same_counter_snapshot(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, None)]), 2)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928)]), 3)
        self.assertEqual(self.rows("SELECT lap_number,duration_ms,status FROM laps"),
                         [(1, 37928, "observed")])

    def test_unreasonable_counter_does_not_create_massive_lap_gaps(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 10000, 37928)]), 2)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM laps"), [(0,)])
        self.assertGreater(self.rows("SELECT COUNT(*) FROM anomalies")[0][0], 0)


if __name__ == "__main__":
    unittest.main()
