"""Chronological estimation of kart effects with crossed random intercepts.

Inputs are one pace measurement per completed driver/kart/session run.  A pace
is supplied in milliseconds and its availability timestamp must be known.
The caller prepares lap quality flags and guarantees the identifier mapping.
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import warnings


def _timestamp(value, field):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError as error:
            raise ValueError(f'{field} must be an ISO timestamp with a timezone') from error
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f'{field} must include a timezone')
    return value.astimezone(timezone.utc)


def _clean_rows(snapshot, cutoff, configuration, direction, run_type, lookback_days):
    records = []
    excluded = defaultdict(int)
    seen = set()
    for row in snapshot:
        if not isinstance(row, dict):
            raise ValueError('Each run must be a dictionary')
        if row.get('available_at') is None:
            excluded['missing_availability'] += 1
            continue
        available = _timestamp(row['available_at'], 'available_at')
        if available > cutoff:
            continue
        ended = _timestamp(row['session_ended_at'], 'session_ended_at') if row.get('session_ended_at') else available
        if ended > available:
            raise ValueError('A run cannot be available before its session ends')
        if lookback_days is not None and ended < cutoff - timedelta(days=lookback_days):
            excluded['outside_lookback'] += 1
            continue
        if row.get('configuration') != configuration or row.get('direction') != direction or row.get('run_type') != run_type:
            excluded['other_configuration_or_type'] += 1
            continue
        if not all(row.get(key) is not None and str(row[key]).strip() for key in ('session_id', 'driver_id', 'kart_id')):
            excluded['missing_identifier'] += 1
            continue
        pace = row.get('pace_ms')
        if isinstance(pace, bool) or not isinstance(pace, (float, int)) or not math.isfinite(pace) or pace <= 0:
            excluded['invalid_pace'] += 1
            continue
        run_id = row.get('run_id')
        if run_id is not None:
            if str(run_id) in seen:
                raise ValueError('Duplicate run_id in data_snapshot')
            seen.add(str(run_id))
        records.append({
            'session_id': str(row['session_id']), 'driver_id': str(row['driver_id']),
            'kart_id': str(row['kart_id']),
            'kart_number': None if row.get('kart_number') is None else str(row['kart_number']),
            'available_at': available.isoformat(), 'pace_s': float(pace) / 1000,
            'session_ended_at': ended.isoformat(),
            'run_quality': row.get('run_quality', 'unknown'),
            'run_id': None if run_id is None else str(run_id),
        })
    return sorted(records, key=lambda item: (item['available_at'], item['session_id'], item['driver_id'],
                                              item['kart_id'], item['run_id'] or '')), dict(excluded)


def _comparable_groups(frame, kart_ids):
    """Identify estimable kart contrasts after absorbing driver and session."""
    import numpy as np
    import pandas as pd

    nuisance = pd.concat([pd.get_dummies(frame['driver_id'], dtype=float),
                          pd.get_dummies(frame['session_id'], dtype=float)], axis=1).to_numpy()
    kart_matrix = np.column_stack([(frame['kart_id'].to_numpy() == kart).astype(float) for kart in kart_ids])
    coefficients = np.linalg.lstsq(nuisance, kart_matrix, rcond=None)[0]
    residual = kart_matrix - nuisance @ coefficients
    _, singular_values, right = np.linalg.svd(residual, full_matrices=False)
    largest = singular_values[0] if len(singular_values) else 0.0
    tolerance = max(residual.shape) * np.finfo(float).eps * max(largest, 1.0) * 100
    rank = int(np.sum(singular_values > tolerance))
    rowspace = right[:rank].T @ right[:rank] if rank else np.zeros((len(kart_ids), len(kart_ids)))
    groups = []
    remaining = set(range(len(kart_ids)))
    while remaining:
        first = min(remaining)
        group = []
        for other in sorted(remaining):
            contrast = np.zeros(len(kart_ids))
            contrast[first] = 1
            contrast[other] -= 1
            if np.linalg.norm(contrast - rowspace @ contrast) <= 1e-7:
                group.append(other)
        groups.append([kart_ids[i] for i in group])
        remaining.difference_update(group)
    return groups, rank


def _base_results(records, groups):
    by_kart = defaultdict(list)
    by_driver = defaultdict(list)
    for row in records:
        by_kart[row['kart_id']].append(row)
        by_driver[row['driver_id']].append(row)
    switch_count = defaultdict(int)
    switch_drivers = defaultdict(set)
    for driver, driver_rows in by_driver.items():
        ordered = sorted(driver_rows, key=lambda row: (row['session_ended_at'], row['available_at']))
        for previous, current in zip(ordered, ordered[1:]):
            if (previous['session_id'] == current['session_id'] or previous['kart_id'] == current['kart_id']
                    or previous['session_ended_at'] == current['session_ended_at']):
                continue
            for kart in (previous['kart_id'], current['kart_id']):
                switch_count[kart] += 1
                switch_drivers[kart].add(driver)
    output = []
    for kart_id in sorted(by_kart):
        rows = by_kart[kart_id]
        group = next(group for group in groups if kart_id in group)
        latest = max(rows, key=lambda row: (row['session_ended_at'], row['available_at']))
        output.append({
            'kart_id': kart_id, 'kart_number': latest['kart_number'],
            'sessions': len({row['session_id'] for row in rows}),
            'drivers': len({row['driver_id'] for row in rows}), 'switches': switch_count[kart_id],
            'drivers_with_switches': len(switch_drivers[kart_id]),
            'observations': len(rows), 'group_id': '|'.join(group),
            'limited_quality_runs': sum(1 for row in rows if row['run_quality'] == 'limited_single_lap'),
            'baseline_mean_s': sum(row['pace_s'] for row in rows) / len(rows),
            'effect_s_per_lap': None, 'lower_s_per_lap': None, 'upper_s_per_lap': None,
            'status': 'incomparable' if len(group) == 1 else 'not_estimated',
        })
    return output


def predict_as_of(as_of, configuration, direction, data_snapshot, *, run_type='race',
                  model_version='1', data_version='unknown', lookback_days=None):
    """Estimate kart pace in seconds using only observations available by as_of.

    ``configuration`` and ``direction`` must be known values. ``run_type`` is
    filtered independently. The interval is a conditional 95% Gaussian interval
    for the kart contrast given fitted variance parameters; it is not calibrated
    predictive coverage. Inputs with naive datetimes fail explicitly.
    """
    if configuration not in ('indoor', 'outdoor') or direction not in ('normal', 'reverse'):
        raise ValueError('configuration and direction must be explicitly known')
    if not isinstance(run_type, str) or not run_type.strip():
        raise ValueError('run_type must be specified')
    if lookback_days is not None and (isinstance(lookback_days, bool) or not isinstance(lookback_days, (int, float)) or not math.isfinite(lookback_days) or lookback_days <= 0):
        raise ValueError('lookback_days must be a positive number')
    cutoff = _timestamp(as_of, 'as_of')
    rows, excluded = _clean_rows(data_snapshot, cutoff, configuration, direction, run_type, lookback_days)
    canonical = {'as_of': cutoff.isoformat(), 'configuration': configuration, 'direction': direction,
                 'run_type': run_type, 'lookback_days': lookback_days, 'model_version': model_version, 'data_version': data_version,
                 'runs': rows}
    prediction_id = hashlib.sha256(json.dumps(canonical, ensure_ascii=False, sort_keys=True,
                                               separators=(',', ':')).encode('utf-8')).hexdigest()
    result = {
        'prediction_id': prediction_id, 'model_version': model_version, 'data_version': data_version,
        'as_of': cutoff.isoformat(), 'configuration': configuration, 'direction': direction,
        'run_type': run_type, 'lookback_days': lookback_days, 'last_observation_at': max((row['available_at'] for row in rows), default=None),
        'method': 'crossed_random_intercepts', 'reference': 'mean kart effect within each comparable group',
        'interval': 'conditional 95% Gaussian interval given fitted variance parameters',
        'excluded': excluded, 'results': [], 'pairs': [], 'status': 'no_data',
    }
    if not rows:
        return result
    try:
        import numpy as np
        import pandas as pd
        import statsmodels.formula.api as smf
    except ImportError:
        result.update(status='fit_failed', reason='model_dependencies_not_installed')
        return result
    frame = pd.DataFrame(rows)
    kart_ids = sorted(frame['kart_id'].unique().tolist())
    groups, rank = _comparable_groups(frame, kart_ids)
    result['comparison_groups'] = groups
    result['contrast_rank'] = rank
    result['results'] = _base_results(rows, groups)
    if len(rows) < 8 or len(kart_ids) < 2 or frame['driver_id'].nunique() < 2 or frame['session_id'].nunique() < 2 or not any(len(group) > 1 for group in groups):
        result.update(status='insufficient_data', reason='too_few_observations_or_estimable_contrasts')
        return result
    try:
        frame['all_data'] = 1
        model = smf.mixedlm('pace_s ~ 1', frame, groups=frame['all_data'], re_formula='0',
                            vc_formula={'driver': '0 + C(driver_id)', 'kart': '0 + C(kart_id)',
                                        'session': '0 + C(session_id)'})
        with warnings.catch_warnings(record=True) as messages:
            warnings.simplefilter('always')
            fitted = model.fit(reml=True, method=['lbfgs', 'bfgs'], disp=False, maxiter=300)
        warning_text = [str(message.message) for message in messages]
        if not fitted.converged:
            result.update(status='fit_failed', reason='not_converged', warnings=warning_text)
            return result
        if any('hessian' in message.lower() or 'singular' in message.lower() for message in warning_text):
            result.update(status='fit_failed', reason='singular_fit_or_hessian', warnings=warning_text)
            return result
        variance_components = dict(zip(model.exog_vc.names, fitted.vcomp))
        if not math.isfinite(float(variance_components.get('kart', float('nan')))) or variance_components['kart'] <= 1e-10:
            result.update(status='fit_failed', reason='kart_variance_near_zero', warnings=warning_text)
            return result
        effects = fitted.random_effects[1]
        covariance = fitted.random_effects_cov[1]
        kart_keys = {kart: f'kart[C(kart_id)[{kart}]]' for kart in kart_ids}
        if any(key not in effects.index or key not in covariance.index for key in kart_keys.values()):
            raise ValueError('Model returned unexpected random effect labels')
        for item in result['results']:
            group = next(group for group in groups if item['kart_id'] in group)
            if len(group) == 1:
                continue
            names = [kart_keys[kart] for kart in group]
            weights = np.full(len(group), -1.0 / len(group))
            weights[group.index(item['kart_id'])] += 1.0
            estimate = float(weights @ effects.loc[names].to_numpy())
            variance = float(weights @ covariance.loc[names, names].to_numpy() @ weights)
            if not math.isfinite(estimate) or not math.isfinite(variance) or variance < -1e-10:
                raise ValueError('Invalid effect estimate or variance')
            radius = 1.959963984540054 * math.sqrt(max(variance, 0))
            item.update(effect_s_per_lap=estimate, lower_s_per_lap=estimate-radius,
                        upper_s_per_lap=estimate+radius, status='ok')
        for group in groups:
            for index, kart_a in enumerate(group):
                for kart_b in group[index + 1:]:
                    names = [kart_keys[kart_a], kart_keys[kart_b]]
                    weights = np.array([1.0, -1.0])
                    estimate = float(weights @ effects.loc[names].to_numpy())
                    variance = float(weights @ covariance.loc[names, names].to_numpy() @ weights)
                    if not math.isfinite(estimate) or not math.isfinite(variance) or variance <= 1e-12:
                        raise ValueError('Invalid pairwise contrast variance')
                    radius = 1.959963984540054 * math.sqrt(variance)
                    by_driver = defaultdict(list)
                    for row in rows:
                        if row['kart_id'] in (kart_a, kart_b):
                            by_driver[row['driver_id']].append(row)
                    common_drivers = sum(1 for values in by_driver.values()
                                         if {row['kart_id'] for row in values} == {kart_a, kart_b})
                    switch_count = 0
                    for values in by_driver.values():
                        ordered = sorted(values, key=lambda row: (row['session_ended_at'], row['available_at']))
                        switch_count += sum(1 for previous, current in zip(ordered, ordered[1:])
                                            if previous['kart_id'] != current['kart_id']
                                            and previous['session_id'] != current['session_id']
                                            and previous['session_ended_at'] != current['session_ended_at'])
                    result['pairs'].append({'kart_a': kart_a, 'kart_b': kart_b,
                                            'difference_s': estimate, 'lower_s': estimate - radius,
                                            'upper_s': estimate + radius, 'group_id': '|'.join(group),
                                            'common_drivers': common_drivers, 'comparisons': switch_count})
        result.update(status='ok', warnings=warning_text)
    except (ValueError, KeyError, TypeError, ArithmeticError, np.linalg.LinAlgError) as error:
        result.update(status='fit_failed', reason='model_error', detail=str(error))
        result['pairs'] = []
        for item in result['results']:
            item.update(effect_s_per_lap=None, lower_s_per_lap=None, upper_s_per_lap=None,
                        status='incomparable' if len(next(group for group in groups if item['kart_id'] in group)) == 1 else 'not_estimated')
    return result
