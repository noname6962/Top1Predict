"""Exercise real component contracts against an in-memory cloud stand-in."""
import sys
import tempfile
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root / 'top1-collector'), str(root / 'top1-dashboard'), str(root / 'top1-integration')]
from top1_collector.collector import Collector
from top1_collector.__main__ import setup_sync, sync
from pipeline import run_once
from repository import SupabaseRepository


class Cloud:
    def __init__(self):
        self.rows = []

    def fetch_pending_commands(self):
        return []

    def post_summary(self, kind, payload):
        self.rows.append((kind, payload))
        return {'accepted': True}

    def publish_status(self, payload):
        return {'accepted': True}

    def request(self, method, path, query=None, body=None):
        return [{'payload': payload, 'updated_at': '2026-01-01T11:00:00Z'}
                for kind, payload in self.rows if kind == query['kind'].removeprefix('eq.')]


class EndToEndTests(unittest.TestCase):
    def test_actual_collector_to_model_to_dashboard_contract(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / 'collector.sqlite'
            collector = Collector(database)
            try:
                setup_sync(collector.db)
                collector.start('event-1', now='2026-01-01T10:00:00Z',
                                details={'configuration': 'indoor', 'direction': 'normal'})
                def snapshot(state, laps, duration):
                    return {'data': {'event_name': 'S1', 'status_string': state,
                                     'is_finished_results': state == 'finished', 'runs': [{
                                         'id': 1, 'kart_id': 14, 'kart_number': '14', 'kart_type': 'SR5',
                                         'name': 'Test driver', 'total_laps': laps, 'last_time_raw': duration}]}}
                collector.ingest(snapshot('running', 0, None), observed_at='2026-01-01T10:01:00Z')
                collector.ingest(snapshot('running', 1, 37000), observed_at='2026-01-01T10:02:00Z')
                collector.ingest(snapshot('finished', 1, 37000), observed_at='2026-01-01T10:03:00Z')
                session_id = collector.db.execute('SELECT session_id FROM sessions').fetchone()[0]
                run_id = collector.db.execute('SELECT run_id FROM runs').fetchone()[0]
                collector.correct_session('event-1', 'correction-1', {
                    'session_id': session_id, 'configuration': 'indoor', 'direction': 'normal',
                    'run_type': 'race', 'reason': 'Confirmed', 'actor_issuer': 'issuer', 'actor_subject': 'admin',
                }, now='2026-01-01T10:04:00Z')
                metadata = {'runs': {run_id: {'driver_id': 'verified-1', 'known_at': '2026-01-01T10:04:00Z'}}}
                result = run_once(database, metadata, as_of='2026-01-01T10:05:00Z')
                self.assertEqual(result['accepted_runs'], 1)
                self.assertEqual(result['created'][0]['status'], 'insufficient_data')
                cloud = Cloud()
                sync(collector, cloud, None)
                repo = SupabaseRepository('https://example.com', 'secret', 'local', lambda: {}, [])
                repo._request = cloud.request
                self.assertEqual(repo.list_sessions()[0]['run_type'], 'race')
                self.assertEqual(repo.list_predictions()[0]['status'], 'insufficient_data')
                self.assertNotIn('verified-1', str(cloud.rows))
            finally:
                collector.close()
