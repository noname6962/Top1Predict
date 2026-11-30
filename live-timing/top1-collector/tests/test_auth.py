import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from top1_collector.auth import AuthenticationError, SupabasePasswordAuth


def response(token, refresh):
    class Reply(io.BytesIO):
        pass
    return Reply(json.dumps({'access_token': token, 'refresh_token': refresh, 'expires_in': 3600}).encode())


class AuthTests(unittest.TestCase):
    def test_login_then_refresh_without_exposing_credentials(self):
        auth = SupabasePasswordAuth('https://example.com', 'api', 'user@example.com', 'secret')
        with patch('top1_collector.auth.urlopen', side_effect=[response('first', 'r1'), response('second', 'r2')]) as request:
            self.assertEqual(auth(), 'first')
            self.assertEqual(auth(), 'first')
            auth.invalidate()
            self.assertEqual(auth(), 'second')
            self.assertEqual(request.call_count, 2)
            self.assertIn('grant_type=refresh_token', request.call_args.args[0].full_url)

    def test_network_failure_does_not_fall_back_to_password_login(self):
        auth = SupabasePasswordAuth('https://example.com', 'api', 'name', 'secret')
        with patch('top1_collector.auth.urlopen', return_value=response('first', 'r1')):
            auth()
        auth.invalidate()
        with patch('top1_collector.auth.urlopen', side_effect=OSError('offline')) as request:
            with self.assertRaises(AuthenticationError) as error:
                auth()
            self.assertNotIn('secret', str(error.exception))
            self.assertEqual(request.call_count, 1)

    def test_invalid_refresh_reauthenticates(self):
        auth = SupabasePasswordAuth('https://example.com', 'api', 'name', 'secret')
        with patch('top1_collector.auth.urlopen', return_value=response('first', 'r1')):
            auth()
        auth.invalidate()
        invalid = HTTPError('https://example.com', 400, 'error', {}, None)
        with patch('top1_collector.auth.urlopen', side_effect=[invalid, response('new', 'r2')]):
            self.assertEqual(auth(), 'new')


if __name__ == '__main__':
    unittest.main()
