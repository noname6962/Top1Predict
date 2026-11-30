"""Evaluate saved-before-start predictions against later driver kart switches."""

from collections import defaultdict
from datetime import timedelta
from math import isfinite

from .data import parse_time
from .model import predict_as_of


def replay_sessions(rows, configuration, direction, run_type='race', lookback_days=None):
    """Replay later sessions, measuring raw within-driver changes.

    Each run requires an aware session_started_at and available_at. The outcome
    comparison is not adjusted for differing session conditions or traffic.
    It is a diagnostic, not a causal measurement of the kart effect.
    """
    selected = [r for r in rows if r.get('configuration') == configuration
                and r.get('direction') == direction and r.get('run_type') == run_type]
    sessions = defaultdict(list)
    for row in selected:
        if not row.get('session_id') or not row.get('driver_id') or not row.get('kart_id'):
            continue
        started = parse_time(row['session_started_at'])
        available = parse_time(row['available_at'])
        if available < started:
            raise ValueError('A run cannot be available before its session starts')
        sessions[str(row['session_id'])].append((started, available, row))
    ordered = []
    for session_id, entries in sessions.items():
        starts = {item[0] for item in entries}
        if len(starts) != 1:
            raise ValueError(f'Inconsistent start time for session {session_id}')
        ordered.append((entries[0][0], session_id, entries))
    ordered.sort(key=lambda item: (item[0], item[1]))
    forecasts = []
    comparisons = []
    for started, session_id, entries in ordered:
        cutoff = started - timedelta(microseconds=1)
        prediction = predict_as_of(cutoff, configuration, direction, rows, run_type=run_type,
                                   lookback_days=lookback_days)
        forecasts.append({'session_id': session_id, 'session_started_at': started.isoformat(),
                          'prediction': prediction})
        previous_rows = [r for r in selected if r.get('driver_id') and r.get('kart_id')
                         and parse_time(r['available_at']) < started
                         and str(r.get('session_id')) != session_id]
        last_by_driver = {}
        for previous in sorted(previous_rows, key=lambda r: (parse_time(r['session_started_at']),
                                                             parse_time(r['available_at']))):
            last_by_driver[str(previous['driver_id'])] = previous
        pair_index = {}
        for pair in prediction.get('pairs', []):
            pair_index[(str(pair['kart_a']), str(pair['kart_b']))] = pair
        results = {str(item['kart_id']): item for item in prediction['results']}
        for _, _, current in entries:
            prior = last_by_driver.get(str(current['driver_id']))
            if not prior or str(prior['kart_id']) == str(current['kart_id']):
                continue
            new_kart, old_kart = str(current['kart_id']), str(prior['kart_id'])
            pair = pair_index.get((new_kart, old_kart))
            reverse = False
            if pair is None:
                pair = pair_index.get((old_kart, new_kart))
                reverse = True
            if pair is None:
                continue
            actual = (float(current['pace_ms']) - float(prior['pace_ms'])) / 1000
            predicted = float(pair['difference_s']) * (-1 if reverse else 1)
            lower, upper = float(pair['lower_s']), float(pair['upper_s'])
            if reverse:
                lower, upper = -upper, -lower
            if not all(isfinite(value) for value in (actual, predicted, lower, upper)):
                continue
            new_row, old_row = results[new_kart], results[old_kart]
            baseline = new_row.get('baseline_mean_s') - old_row.get('baseline_mean_s')
            comparisons.append({
                'session_id': session_id, 'driver_id': str(current['driver_id']),
                'previous_kart_id': old_kart, 'current_kart_id': new_kart,
                'prediction_id': prediction['prediction_id'], 'observed_delta_s': actual,
                'predicted_delta_s': predicted, 'lower_s': lower, 'upper_s': upper,
                'baseline_delta_s': baseline,
            })
    def aggregate(items, key):
        if not items:
            return None
        return sum(abs(item[key] - item['observed_delta_s']) for item in items) / len(items)
    non_tied = [item for item in comparisons if item['observed_delta_s'] != 0 and item['predicted_delta_s'] != 0]
    return {
        'description': 'Unadjusted within-driver pace change; includes session and traffic effects.',
        'forecasts': forecasts, 'comparisons': comparisons,
        'metrics': {
            'n_comparisons': len(comparisons),
            'mae_s': aggregate(comparisons, 'predicted_delta_s'),
            'baseline_mae_s': aggregate(comparisons, 'baseline_delta_s'),
            'direction_n': len(non_tied),
            'direction_accuracy': (sum((item['observed_delta_s'] > 0) == (item['predicted_delta_s'] > 0)
                                       for item in non_tied) / len(non_tied)) if non_tied else None,
            'observed_delta_within_conditional_interval_fraction': (sum(item['lower_s'] <= item['observed_delta_s'] <= item['upper_s']
                                                  for item in comparisons) / len(comparisons)) if comparisons else None,
        },
    }
