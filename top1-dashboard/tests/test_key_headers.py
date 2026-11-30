import unittest
from unittest.mock import patch

from repository import SupabaseRepository


class ApiKeyHeaderTests(unittest.TestCase):
    def test_new_secret_is_not_sent_as_a_bearer_jwt(self):
        repo = SupabaseRepository('https://example.supabase.co', 'sb_secret_test', 'local', lambda: {}, [])
        with patch('repository.urlopen') as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b'[]'
            repo.list_sessions()
            request = urlopen.call_args.args[0]
            self.assertEqual(request.get_header('Apikey'), 'sb_secret_test')
            self.assertIsNone(request.get_header('Authorization'))

    def test_legacy_jwt_is_sent_as_bearer(self):
        repo = SupabaseRepository('https://example.supabase.co', 'legacy.jwt.value', 'local', lambda: {}, [])
        with patch('repository.urlopen') as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b'[]'
            repo.list_sessions()
            self.assertEqual(urlopen.call_args.args[0].get_header('Authorization'), 'Bearer legacy.jwt.value')
