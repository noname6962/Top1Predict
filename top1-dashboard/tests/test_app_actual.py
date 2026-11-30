"""Streamlit interaction tests, run in an environment permitting local sockets."""

import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest


class ActualAppTests(unittest.TestCase):
    def setUp(self):
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py'), default_timeout=15).run()

    def test_unconfigured_ranking_is_explicit(self):
        self.assertFalse(self.app.exception)
        self.assertTrue(any('Połącz źródło danych' in x.value for x in self.app.info))

    def test_viewer_cannot_see_start_control(self):
        self.app.radio[0].set_value('Administracja').run()
        self.assertFalse(self.app.exception)
        self.assertFalse(any('Rozpocznij zawody' in b.label for b in self.app.button))

    def test_sessions_without_database_have_clear_state(self):
        self.app.radio[0].set_value('Sesje').run()
        self.assertFalse(self.app.exception)
        self.assertTrue(any('Połącz źródło danych' in x.value for x in self.app.info))


if __name__ == '__main__':
    unittest.main()
