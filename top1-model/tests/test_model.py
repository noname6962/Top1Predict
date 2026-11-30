"""Independent synthetic tests for temporal filtering and statistical behaviour."""

import copy
import math
import unittest
from datetime import datetime, timedelta, timezone

from top1_model.model import predict_as_of


BASE = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
AS_OF = '2026-01-02T00:00:00+00:00'


def observation(session, driver, kart, available_at, pace_ms, **changes):
    value = {
        'session_id': session,
        'driver_id': driver,
        'kart_id': kart,
        'kart_number': kart,
        'available_at': available_at,
        'configuration': 'indoor',
        'direction': 'normal',
        'run_type': 'race',
        'pace_ms': pace_ms,
    }
    value.update(changes)
    return value


def balanced_data():
    """Each driver drives every kart under several shared session conditions."""
    rows = []
    drivers = [('d1', -300), ('d2', 0), ('d3', 300)]
    karts = [('k1', -200), ('k2', 0), ('k3', 200)]
    for i in range(9):
        session_effect = [0, 400, -300, 200, -100, 300, -200, 100, -400][i]
        timestamp = (BASE + timedelta(minutes=i * 12)).isoformat()
        for j, (driver, driver_effect) in enumerate(drivers):
            kart, kart_effect = karts[(j + i) % len(karts)]
            # Small residual avoids assuming that the estimator accepts perfect fit.
            residual = ((i * 7 + j * 3) % 5 - 2) * 3
            rows.append(observation(f's{i}', driver, kart, timestamp,
                                    37000 + session_effect + driver_effect + kart_effect + residual))
    return rows


def results_by_kart(prediction):
    return {str(row['kart_id']): row for row in prediction['results']}


class PredictionTests(unittest.TestCase):
    def predict(self, data, **kwargs):
        return predict_as_of(AS_OF, 'indoor', 'normal', data, **kwargs)

    def test_balanced_data_recovers_direction_despite_drivers_and_conditions(self):
        results = results_by_kart(self.predict(balanced_data()))
        self.assertEqual(set(results), {'k1', 'k2', 'k3'})
        fast = results['k1']['effect_s_per_lap']
        middle = results['k2']['effect_s_per_lap']
        slow = results['k3']['effect_s_per_lap']
        self.assertTrue(all(isinstance(x, (int, float)) and math.isfinite(x) for x in (fast, middle, slow)))
        self.assertLess(fast, middle)
        self.assertLess(middle, slow)
        self.assertGreater(slow - fast, 0.15)
        for row in results.values():
            self.assertLessEqual(row['lower_s_per_lap'], row['effect_s_per_lap'])
            self.assertGreaterEqual(row['upper_s_per_lap'], row['effect_s_per_lap'])
            self.assertGreater(row['sessions'], 0)
            self.assertGreater(row['drivers'], 0)

    def test_future_data_do_not_change_an_earlier_prediction(self):
        rows = balanced_data()
        original = self.predict(rows, data_version='same')
        future = [observation('future', f'd{i}', f'k{i}', '2026-01-03T10:00:00+00:00',
                              30000 + 1000 * i) for i in range(1, 4)]
        replay = self.predict(rows + future, data_version='same')
        self.assertEqual(original['last_observation_at'], replay['last_observation_at'])
        self.assertEqual(original['results'], replay['results'])

    def test_equivalent_timezones_have_the_same_cutoff(self):
        rows = balanced_data()
        utc = predict_as_of('2026-01-02T00:00:00+00:00', 'indoor', 'normal', rows)
        local = predict_as_of('2026-01-02T01:00:00+01:00', 'indoor', 'normal', rows)
        self.assertEqual(utc['results'], local['results'])

    def test_other_configurations_directions_and_run_types_are_excluded(self):
        rows = balanced_data()
        wrong_conditions = []
        for j, field in enumerate(('configuration', 'direction', 'run_type')):
            vals = ('outdoor', 'reverse', 'qualifying')
            for i, (d, k) in enumerate((('d1', 'k1'), ('d2', 'k2'), ('d3', 'k3'))):
                wrong_conditions.append(observation(f'extra{j}', d, k, BASE.isoformat(),
                                                    25000 + i * 5000, **{field: vals[j]}))
        original = self.predict(rows)
        amended = self.predict(rows + wrong_conditions)
        self.assertEqual(original['results'], amended['results'])

    def test_confounded_kart_and_session_cannot_produce_confident_fleet_ranking(self):
        # Drivers cross karts, so driver-kart graph is connected. But each
        # session has only one kart: the kart effect is identical to session.
        rows = []
        for i, kart in enumerate(('k1', 'k1', 'k2', 'k2')):
            for j in range(3):
                rows.append(observation(f's{i}', f'd{j}', kart,
                                        (BASE + timedelta(minutes=i)).isoformat(),
                                        37000 + 100 * j + (0 if kart == 'k1' else 500)))
        result = self.predict(rows)
        estimates = results_by_kart(result)
        if {'k1', 'k2'} <= set(estimates):
            first, second = estimates['k1'], estimates['k2']
            both_report_confident = all(row.get('effect_s_per_lap') is not None and
                                        row.get('status') in {'ok', 'reliable'}
                                        for row in (first, second))
            self.assertFalse(both_report_confident, 'Efekty gokarta i sesji są nierozróżnialne.')

    def test_empty_input_is_handled_without_inventing_rankings(self):
        result = self.predict([])
        self.assertEqual(result['results'], [])
        self.assertIsNone(result['last_observation_at'])

    def test_unknown_driver_does_not_create_a_false_bridge(self):
        # An unverified name/absence of an identity cannot join otherwise
        # unrelated kart and driver groups.
        rows = []
        for i, kart in enumerate(('k1', 'k1', 'k2', 'k2')):
            for j in range(2):
                rows.append(observation(f's{i}', f'{kart}-driver{j}', kart,
                                        (BASE + timedelta(minutes=i)).isoformat(),
                                        37000 + i * 70 + j * 100))
        rows.extend([
            observation('s4', None, 'k1', (BASE + timedelta(minutes=4)).isoformat(), 37000),
            observation('s5', None, 'k2', (BASE + timedelta(minutes=5)).isoformat(), 37050),
        ])
        try:
            result = self.predict(rows)
        except ValueError:
            # Rejecting an input with missing identity is also safe.
            return
        estimates = results_by_kart(result)
        if {'k1', 'k2'} <= set(estimates):
            self.assertFalse(all(estimates[k].get('status') == 'ok' and
                                 estimates[k].get('effect_s_per_lap') is not None
                                 for k in ('k1', 'k2')))

    def test_two_disconnected_groups_are_not_combined_in_one_ranking(self):
        first = balanced_data()
        second = []
        for row in first:
            other = dict(row)
            other['session_id'] = 'other-' + row['session_id']
            other['driver_id'] = 'other-' + row['driver_id']
            other['kart_id'] = 'other-' + row['kart_id']
            other['kart_number'] = 'other-' + row['kart_number']
            other['pace_ms'] += 700
            second.append(other)
        prediction = self.predict(first + second)
        groups = [set(group) for group in prediction['comparison_groups']]
        self.assertTrue(any({'k1', 'k2', 'k3'} <= group for group in groups))
        self.assertTrue(any({'other-k1', 'other-k2', 'other-k3'} <= group for group in groups))
        for group in groups:
            self.assertFalse(any(k.startswith('other-') for k in group) and
                             any(not k.startswith('other-') for k in group))

    def test_input_is_not_mutated(self):
        rows = balanced_data()
        original = copy.deepcopy(rows)
        self.predict(rows)
        self.assertEqual(rows, original)

    def test_naive_cutoff_is_rejected(self):
        with self.assertRaises((ValueError, TypeError)):
            predict_as_of('2026-01-02T00:00:00', 'indoor', 'normal', balanced_data())


if __name__ == '__main__':
    unittest.main()
