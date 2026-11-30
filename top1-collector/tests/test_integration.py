import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from top1_collector.collector import Collector
from top1_collector.__main__ import process_commands
from test_collector import run, snapshot


class FakeRemote:
    def __init__(self, commands):
        self.commands = commands
        self.acknowledgements = []

    def fetch_pending_commands(self):
        return self.commands

    def acknowledge(self, command_id, status, details):
        self.acknowledgements.append((command_id, status, details))


class IntegrationTests(unittest.TestCase):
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

    def test_late_running_after_finished_cannot_reopen_same_session(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928)]), 2)
        self.ingest(snapshot("Session #1", "finished", [run(1, 1, 37928)]), 3)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928)]), 4)
        self.assertEqual(self.rows("SELECT status FROM sessions"), [("finished",)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM laps"), [(1,)])

    def test_name_change_with_same_runs_is_ambiguous(self):
        self.ingest(snapshot("Session #1", "running", [run(1, 0)]), 1)
        self.ingest(snapshot("Session #1", "running", [run(1, 1, 37928)]), 2)
        self.ingest(snapshot("Session #2", "running", [run(1, 2, 38000)]), 3)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions"), [(1,)])
        self.assertIn(("ambiguous_session_name",), self.rows("SELECT kind FROM anomalies"))

    def test_remote_collision_is_rejected_without_changing_active_event(self):
        remote = FakeRemote([{"id": "start-1", "event_id": "other", "type": "STOP", "expires_at": "2099-01-01T00:00:00Z"}])
        process_commands(self.collector, remote)
        self.assertEqual(remote.acknowledgements[0][0:2], ("start-1", "rejected"))
        self.assertEqual(self.rows("SELECT event_id,status FROM events"), [("one", "RECORDING")])

    def test_duplicate_remote_command_acknowledges_without_new_event(self):
        remote = FakeRemote([{"id": "start-1", "event_id": "one", "type": "START", "expires_at": "2099-01-01T00:00:00Z"}])
        process_commands(self.collector, remote)
        process_commands(self.collector, remote)
        self.assertEqual([a[1] for a in remote.acknowledgements], ["applied", "applied"])
        self.assertEqual(self.rows("SELECT event_id,status FROM events"), [("one", "RECORDING")])


if __name__ == "__main__":
    unittest.main()
