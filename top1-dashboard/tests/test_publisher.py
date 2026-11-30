import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from publish_prediction import queue_prediction


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / 'collector.sqlite'
        self.path = Path(self.temp.name) / 'prediction.json'
        conn = sqlite3.connect(self.db)
        try:
            conn.executescript('''
                CREATE TABLE sync_sequence(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL);
                INSERT INTO sync_sequence VALUES(1, 0);
                CREATE TABLE published_state(object_id TEXT PRIMARY KEY, state TEXT NOT NULL);
                CREATE TABLE outbox(message_id TEXT PRIMARY KEY, object_id TEXT NOT NULL,
                                    kind TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL);
            ''')
        finally:
            conn.close()
        self.prediction = {'prediction_id': 'example', 'results': [], 'pairs': [], 'status': 'no_data'}
        self.path.write_text(json.dumps(self.prediction), encoding='utf-8')

    def tearDown(self):
        self.temp.cleanup()

    def test_queue_and_repeat_are_idempotent(self):
        self.assertTrue(queue_prediction(self.db, self.path))
        self.assertFalse(queue_prediction(self.db, self.path))
        conn = sqlite3.connect(self.db)
        try:
            rows = conn.execute('SELECT kind,revision,payload FROM outbox').fetchall()
        finally:
            conn.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0:2], ('prediction', 1))
        self.assertEqual(json.loads(rows[0][2])['prediction_id'], 'example')

    def test_same_id_with_changed_content_is_rejected(self):
        queue_prediction(self.db, self.path)
        self.prediction['status'] = 'ok'
        self.path.write_text(json.dumps(self.prediction), encoding='utf-8')
        with self.assertRaises(ValueError):
            queue_prediction(self.db, self.path)

    def test_nonexistent_database_is_not_created(self):
        path = Path(self.temp.name) / 'absent.sqlite'
        with self.assertRaises(FileNotFoundError):
            queue_prediction(path, self.path)
        self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
