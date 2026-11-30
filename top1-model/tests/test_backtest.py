import copy
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from test_model import AS_OF, BASE, balanced_data, observation
from top1_model.backtest import replay_sessions
from top1_model.__main__ import write_immutable
from top1_model.model import predict_as_of


class BacktestTests(unittest.TestCase):
    def test_replay_makes_pairs_and_uses_only_earlier_results(self):
        rows = balanced_data()
        for row in rows:
            end = datetime.fromisoformat(row['available_at'])
            row['session_started_at'] = (end - timedelta(minutes=5)).isoformat()
            row['session_ended_at'] = end.isoformat()
        replay = replay_sessions(rows, 'indoor', 'normal')
        self.assertGreater(replay['metrics']['n_comparisons'], 0)
        for forecast in replay['forecasts']:
            start = datetime.fromisoformat(forecast['session_started_at'])
            latest = forecast['prediction']['last_observation_at']
            if latest:
                self.assertLess(datetime.fromisoformat(latest), start)
        self.assertIsNotNone(replay['metrics']['mae_s'])
        self.assertIsNotNone(replay['metrics']['baseline_mae_s'])

    def test_previous_run_follows_session_time_not_delayed_import(self):
        rows = balanced_data()
        for row in rows:
            end = datetime.fromisoformat(row['available_at'])
            row['session_started_at'] = (end - timedelta(minutes=5)).isoformat()
            row['session_ended_at'] = end.isoformat()
        # The older session becomes available after the newer one but before s8.
        older = next(row for row in rows if row['session_id'] == 's0' and row['driver_id'] == 'd1')
        older['available_at'] = (BASE + timedelta(minutes=90)).isoformat()
        result = replay_sessions(rows, 'indoor', 'normal')
        entry = next(x for x in result['comparisons'] if x['session_id'] == 's8' and x['driver_id'] == 'd1')
        expected = next(r for r in rows if r['session_id'] == 's7' and r['driver_id'] == 'd1')
        self.assertEqual(entry['previous_kart_id'], expected['kart_id'])

    def test_full_prediction_does_not_change_when_future_data_is_added(self):
        rows = balanced_data()
        future = observation('future', 'd1', 'k1', '2027-01-01T00:00:00Z', 50000,
                             configuration='outdoor')
        original = predict_as_of(AS_OF, 'indoor', 'normal', rows)
        after = predict_as_of(AS_OF, 'indoor', 'normal', rows + [future])
        self.assertEqual(original, after)

    def test_recent_window_uses_end_time_not_delayed_import_time(self):
        rows = balanced_data()
        old = observation('old', 'd-old', 'k-old', '2026-01-01T23:59:00+00:00', 40000,
                          session_ended_at='2025-01-01T00:00:00+00:00')
        prediction = predict_as_of(AS_OF, 'indoor', 'normal', rows + [old], lookback_days=7)
        self.assertNotIn('k-old', {item['kart_id'] for item in prediction['results']})
        self.assertEqual(prediction['excluded']['outside_lookback'], 1)

    def test_prediction_file_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'prediction.json'
            original = {'prediction_id': 'one', 'value': 0.1}
            write_immutable(path, original)
            write_immutable(path, copy.deepcopy(original))
            with self.assertRaises(ValueError):
                write_immutable(path, {'prediction_id': 'two'})

    def test_cli_creates_reproducible_prediction(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'runs.json'
            target = Path(temp) / 'prediction.json'
            source.write_text(json.dumps(balanced_data()), encoding='utf-8')
            command = [sys.executable, '-m', 'top1_model', '--configuration', 'indoor',
                       '--direction', 'normal', '--as-of', AS_OF, '--runs-json', str(source),
                       '--output', str(target)]
            first = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            prediction = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(prediction['status'], 'ok')
            self.assertEqual(len(prediction['pairs']), 3)
            second = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(second.returncode, 0, second.stderr)


if __name__ == '__main__':
    unittest.main()
