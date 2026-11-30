"""Panel-to-collector contract using a fake cloud, no external services."""
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

from repository import SupabaseRepository

collector_path = Path(__file__).resolve().parents[2] / 'top1-collector'
sys.path.insert(0, str(collector_path))
try:
    from top1_collector.collector import Collector
    from top1_collector.__main__ import process_commands, queue_summaries, setup_sync
except ImportError:
    Collector = None


@unittest.skipIf(Collector is None, 'Requires sibling top1-collector project')
class FullLocalFlowTests(unittest.TestCase):
    def test_admin_start_collect_two_sessions_stop(self):
        class Cloud:
            def __init__(self):
                self.commands = []
            def request(self, method, path, query=None, body=None):
                self.commands.append({'id': body['p_command_id'], 'event_id': body['p_event_id'],
                                      'type': body['p_type'], 'payload': body['p_payload'],
                                      'status': 'pending', 'expires_at': '2999-01-01T00:00:00Z'})
                return self.commands[-1]
            def fetch_pending_commands(self):
                return [c for c in self.commands if c['status'] == 'pending']
            def acknowledge(self, command_id, status, details):
                next(c for c in self.commands if c['id'] == command_id)['status'] = status
        cloud = Cloud()
        repo = SupabaseRepository('https://example.com', 'secret', 'unit',
                                  lambda: {'is_logged_in': True, 'iss': 'issuer', 'sub': 'admin'},
                                  {('issuer', 'admin')})
        repo._request = cloud.request
        with tempfile.TemporaryDirectory() as temp:
            collector = Collector(Path(temp) / 'db.sqlite')
            try:
                setup_sync(collector.db)
                event = str(uuid.uuid4())
                payload = {'event_id': event, 'request_id': str(uuid.uuid4()),
                           'details': {'name': 'Runda', 'configuration': 'indoor',
                                       'direction': 'normal', 'source': 'organizator'}}
                result = repo.submit_command('START', payload, 'admin')
                self.assertEqual(result['status'], 'pending')
                process_commands(collector, cloud)
                self.assertEqual(collector.status()['status'], 'RECORDING')
                def snapshot(name, status, run_id, lap, duration):
                    return {'data': {'event_name': name, 'status_string': status,
                                     'runs': [{'id': run_id, 'name': 'Driver', 'kart_number': '14',
                                               'kart_type': 'SR5', 'total_laps': lap, 'last_time_raw': duration}]}}
                collector.ingest(snapshot('S1', 'running', 1, 0, None))
                collector.ingest(snapshot('S1', 'running', 1, 1, 37000))
                collector.ingest(snapshot('S1', 'finished', 1, 1, 37000))
                collector.ingest(snapshot('S2', 'running', 2, 0, None))
                collector.ingest(snapshot('S2', 'running', 2, 1, 37500))
                collector.ingest(snapshot('S2', 'finished', 2, 1, 37500))
                queue_summaries(collector.db)
                self.assertEqual(collector.db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0], 2)
                self.assertEqual(collector.db.execute("SELECT COUNT(*) FROM laps WHERE status='observed'").fetchone()[0], 2)
                repo.submit_command('STOP', {'event_id': event, 'request_id': str(uuid.uuid4()), 'details': {}}, 'admin')
                process_commands(collector, cloud)
                self.assertEqual(collector.status()['status'], 'IDLE')
            finally:
                collector.close()


if __name__ == '__main__':
    unittest.main()
