import importlib.util
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest


module_path = Path(__file__).resolve().parents[1] / 'backup_sqlite.py'
spec = importlib.util.spec_from_file_location('backup_sqlite', module_path)
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.source = self.directory / 'source.sqlite'
        self.target = self.directory / 'backup.sqlite'

    def tearDown(self):
        self.temp.cleanup()

    def test_wal_committed_rows_are_included_and_check_passes(self):
        source = sqlite3.connect(self.source)
        try:
            self.assertEqual(source.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            source.execute('CREATE TABLE laps(id INTEGER PRIMARY KEY, ms INTEGER)')
            source.executemany('INSERT INTO laps(ms) VALUES (?)', [(37000,), (38000,)])
            source.commit()
            self.assertTrue(Path(str(self.source) + '-wal').exists())
            result = backup.backup_database(self.source, self.target)
            self.assertEqual(result, self.target)
            with closing(sqlite3.connect(self.target)) as restored:
                self.assertEqual(restored.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                self.assertEqual(restored.execute('SELECT ms FROM laps ORDER BY id').fetchall(), [(37000,), (38000,)])
        finally:
            source.close()

    def test_existing_destination_is_never_overwritten(self):
        with closing(sqlite3.connect(self.source)) as source:
            source.execute('CREATE TABLE example(x)')
            source.commit()
        self.target.write_bytes(b'preserve')
        with self.assertRaises(FileExistsError):
            backup.backup_database(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b'preserve')

    def test_missing_source_does_not_create_empty_database(self):
        with self.assertRaises(FileNotFoundError):
            backup.backup_database(self.source, self.target)
        self.assertFalse(self.source.exists())
        self.assertFalse(self.target.exists())

    def test_non_database_does_not_leave_partial_output(self):
        self.source.write_bytes(b'not a database')
        with self.assertRaises(sqlite3.DatabaseError):
            backup.backup_database(self.source, self.target)
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.directory.glob('.top1-backup-*')))


if __name__ == '__main__':
    unittest.main()
