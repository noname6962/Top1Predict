import unittest

from top1_collector.remote import RemoteClient


class RemoteSecurityTests(unittest.TestCase):
    def test_remote_http_cannot_receive_token(self):
        with self.assertRaises(ValueError):
            RemoteClient('http://example.com', 'test-token', 'installation')

    def test_https_and_local_http_are_allowed(self):
        RemoteClient('https://example.com', 'test-token', 'installation')
        RemoteClient('http://127.0.0.1:54321', 'test-token', 'installation')


if __name__ == '__main__':
    unittest.main()
