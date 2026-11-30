import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from top1_collector.collector import Collector


def run(run_id, laps, milliseconds=None, kart="14", driver="Driver A"):
    return {
        "id": run_id,
        "kart_id": int(kart),
        "kart_number": kart,
        "kart_type": "SR5",
        "name": driver,
        "total_laps": laps,
        "last_time_raw": milliseconds,
    }


def snapshot(name, state, runs):
    return {
        "data": {
            "event_name": name,
            "type": "session",
            "status_string": state,
            "is_finished_results": state == "finished",
            "track_configuration_id": 1,
            "runs": runs,
        }
    }


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "timing.sqlite"
        self.collector = Collector(self.db_path)
        self.collector.start("event-1", now="2026-01-01T10:00:00Z")

    def tearDown(self):
        self.collector.close()
        self.temp.cleanup()

    def ingest(self, value, second):
        self.collector.ingest(value, observed_at=f"2026-01-01T10:00:{second:02d}Z")

    def rows(self, query, params=()):
        with closing(sqlite3.connect(self.db_path)) as connection:
            return connection.execute(query, params).fetchall()

    def laps(self):
        return self.rows(
            "SELECT CAST(r.source_run_id AS INTEGER), l.lap_number, l.duration_ms, l.status "
            "FROM laps l JOIN runs r ON r.run_id = l.run_id "
            "ORDER BY r.source_run_id, l.lap_number"
        )

    def test_start_during_session_records_only_new_laps(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 3, 38200)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 4, 37928)]), 2)
        self.assertEqual(
            self.laps(),
            [(1, 1, None, "before_start"), (1, 2, None, "before_start"),
             (1, 3, None, "before_start"), (1, 4, 37928, "observed")],
            "Okrążenia sprzed startu należą do stanu początkowego, a nie do zapisu.",
        )
        self.assertEqual(self.rows("SELECT partial_start FROM sessions"), [(1,)])

    def test_finished_baseline_is_ignored_until_new_session(self):
        self.ingest(snapshot("Session #68", "finished", [run(1, 12, 37900)]), 1)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions"), [(0,)])
        self.ingest(snapshot("Session #69", "running", [run(2, 0)]), 2)
        self.ingest(snapshot("Session #69", "running", [run(2, 1, 38500)]), 3)
        self.assertEqual(self.laps(), [(2, 1, 38500, "observed")])

    def test_duplicate_snapshot_does_not_duplicate_lap(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        first = snapshot("Session #1", "running", [run(1, 1, 37928)])
        self.ingest(first, 2)
        self.ingest(first, 3)
        self.assertEqual(self.laps(), [(1, 1, 37928, "observed")])

    def test_lap_jump_records_missing_and_latest(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928)]), 2)
        self.ingest(snapshot("Session #1", "running", [run(1, 4, 38100)]), 3)
        self.assertEqual(
            self.laps(),
            [
                (1, 1, 37928, "observed"),
                (1, 2, None, "missing"),
                (1, 3, None, "missing"),
                (1, 4, 38100, "observed"),
            ],
        )

    def test_restart_resumes_without_replaying_baseline(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928)]), 2)
        self.collector.close()
        self.collector = Collector(self.db_path)
        self.ingest(snapshot("Session #1", "running", [run(1, 3, 38100)]), 3)
        self.assertEqual(
            self.laps(),
            [(1, 1, 37928, "observed"), (1, 2, None, "missing"),
             (1, 3, 38100, "observed")],
        )

    def test_two_sessions_are_not_conflated(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928)]), 2)
        self.ingest(snapshot("Session #1", "finished", [run(1, 1, 37928)]), 3)
        self.ingest(snapshot("Session #2", "running", [run(2, 0, kart="15")]), 4)
        self.ingest(snapshot("Session #2", "running", [run(2, 1, 38000, kart="15")]), 5)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions"), [(2,)])
        self.assertEqual(self.laps(), [(1, 1, 37928, "observed"),
                                       (2, 1, 38000, "observed")])

    def test_one_counter_reset_does_not_create_session(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0), run(2, 0, kart="15")]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928), run(2, 1, 38000, kart="15")]), 2)
        self.ingest(snapshot("Session #1", "running", [run(1, 0), run(2, 2, 38100, kart="15")]), 3)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions"), [(1,)])

    def test_reused_session_name_and_different_runs_create_new_session(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928)]), 2)
        self.ingest(snapshot("Session #1", "finished", [run(1, 1, 37928)]), 3)
        self.ingest(snapshot("Session #1", "running", [run(2, 0, kart="15")]), 4)
        self.ingest(snapshot("Session #1", "running", [run(2, 1, 38000, kart="15")]), 5)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions"), [(2,)])
        self.assertEqual(self.laps(), [(1, 1, 37928, "observed"),
                                       (2, 1, 38000, "observed")])

    def test_stop_prevents_later_observations(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928)]), 2)
        self.collector.stop(now="2026-01-01T10:00:03Z")
        self.ingest(snapshot("Session #1", "running", [run(1, 2, 38000)]), 4)
        self.assertEqual(self.laps(), [(1, 1, 37928, "observed")])
        self.assertEqual(self.rows("SELECT status FROM events WHERE event_id = ?", ("event-1",)), [("STOPPED",)])


if __name__ == "__main__":
    unittest.main()
