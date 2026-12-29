"""Chronological, stage-specific weather corrections for clean TOP1 stints.

All times are timezone-aware and all pace/effect values are milliseconds per lap.
Pass one comparable layout, direction, kart class and weather scale per fit.
Inputs are stint medians after pit, incident and known ballast corrections.
Only pass confirmed driver and kart IDs. Never use team names as identities.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import combinations
from math import isfinite, sqrt
from statistics import mean, median, stdev


MODEL_VERSION = "weather-1"
COMPONENTS = ("common", "driver", "kart")
MIN_TRAIN_EVENTS = 3
MIN_VALIDATION_EVENTS = 3


def _utc(value):
    t = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError("A timezone offset is required")
    return t.astimezone(timezone.utc)


def _conditions(t, rh):
    # A missing humidity is not 0%. Never silently impute one weather variable.
    if t is None or rh is None:
        return None
    try:
        t, rh = float(t), float(rh)
    except (ValueError, TypeError):
        return None
    return (t, rh) if isfinite(t) and 0 <= rh <= 100 else None


@dataclass(frozen=True)
class _Stint:
    event: str
    session: str
    stage: str
    driver: str
    kart: str
    pace: float
    start: datetime
    available: datetime
    weather: tuple | None
    weather_known: datetime | None
    identity_known: datetime | None


def _eligible(stints, cutoff):
    for r in stints:
        if not all(r.get(k) for k in ("event_id", "session_id", "stage", "driver_id",
                                      "kart_id", "started_at", "available_at")):
            continue
        start, available = _utc(r["started_at"]), _utc(r["available_at"])
        identity = _utc(r["identity_known_at"]) if r.get("identity_known_at") else None
        available = max(start, available, identity or start)
        if available > cutoff:
            continue
        pace = float(r.get("pace_ms") or 0)
        if not isfinite(pace) or pace <= 0 or int(r.get("laps_used") or 0) < 1:
            continue
        known = _utc(r["weather_available_at"]) if r.get("weather_available_at") else None
        weather = _conditions(r.get("temp_c"), r.get("rh_pct"))
        if known and known > cutoff:
            weather = None
        yield _Stint(*(str(r[k]) for k in ("event_id", "session_id", "stage", "driver_id", "kart_id")),
                     pace, start, available, weather, known, identity)


def _group(rows, attr):
    groups = defaultdict(list)
    for r in rows:
        groups[getattr(r, attr)].append(r)
    return groups


def _slopes(rows, residual, shrink):
    """Two-variable ridge regression on event means, not repeated laps.

    Using one vote per event prevents a long endurance race from counting as
    hundreds of independent temperature changes. Shrinkage is stronger for
    individual reactions. 5 C and 15 percentage points define feature scales.
    """
    events = _group(rows, "event")
    if len(events) < MIN_TRAIN_EVENTS:
        return 0., 0.
    points = [(mean(r.weather[0] for r in group), mean(r.weather[1] for r in group),
               median(residual(r) for r in group)) for group in events.values()]
    t0, h0, p0 = map(mean, zip(*points))
    xx = yy = shrink
    xy = xp = yp = 0.
    for temp, rh, pace in points:
        x, y = (temp-t0)/5, (rh-h0)/15
        xx += x*x
        yy += y*y
        xy += x*y
        xp += x*(pace-p0)
        yp += y*(pace-p0)
    det = xx*yy - xy*xy
    return (yy*xp - xy*yp)/det/5, (xx*yp - xy*xp)/det/15


def _dot(slopes, delta):
    return slopes[0]*delta[0] + slopes[1]*delta[1]


def _components(rows):
    """Prevent spurious pace predictions across disconnected driver/kart pools."""
    graph, components = defaultdict(set), {}
    for r in rows:
        driver, kart = ("driver", r.driver), ("kart", r.kart)
        graph[driver].add(kart)
        graph[kart].add(driver)
    for root in graph:
        if root in components:
            continue
        todo = [root]
        while todo:
            node = todo.pop()
            if node not in components:
                components[node] = root
                todo.extend(graph[node])
    return components


class _Stage:
    def __init__(self, rows, cutoff):
        self.rounds = len(_group(rows, "event"))
        self.components = _components(rows)
        pools = defaultdict(list)
        for r in rows:
            pools[self.components["driver", r.driver]].append(r)
        self.centers = {pool: median(r.pace for r in group) for pool, group in pools.items()}

        def center(row):
            return self.centers[self.components["driver", row.driver]]

        by_driver, by_kart = _group(rows, "driver"), _group(rows, "kart")
        self.driver_switches = {k: len({r.kart for r in v}) for k,v in by_driver.items()}
        self.kart_drivers = {k: len({r.driver for r in v}) for k,v in by_kart.items()}
        # Alternating robust additive effects. Regularization keeps small
        # samples near the group. No weather is used in this reference fit.
        self.karts = dict.fromkeys(by_kart, 0.)
        for _ in range(8):
            self.drivers = {
                d: median(r.pace - center(r) - self.karts[r.kart] for r in group)
                * len(group)/(len(group)+1) for d, group in by_driver.items()}
            self.karts = {
                k: median(r.pace - center(r) - self.drivers[r.driver] for r in group)
                * len(group)/(len(group)+1) for k, group in by_kart.items()}
            self.centers = {pool: median(r.pace - self.drivers[r.driver] - self.karts[r.kart] for r in group)
                            for pool, group in pools.items()}

        def residual(r):
            return r.pace - self.base(r.driver, r.kart)

        self.effects = {"driver": {}, "kart": {}}
        observed = [r for r in rows if r.weather and (r.weather_known or r.available) <= cutoff]
        self.common = _slopes(observed, residual, 1.)
        self.bounds = [(min(values), mean(values), max(values))
                       for values in zip(*(r.weather for r in observed))]
        for name, partner in (("driver", "kart"), ("kart", "driver")):
            for key, group in _group(observed, name).items():
                if len(_group(group, partner)) < 2 or len(_group(group, "event")) < MIN_TRAIN_EVENTS:
                    continue
                if len({r.weather for r in group}) < 2:
                    continue
                self.effects[name][key] = _slopes(
                    group, lambda r: residual(r)-_dot(self.common, self.delta(r.weather)), 5.)
            # Individual effects are *contrasts*. Repeated common weather
            # shrinkage must not look like a benefit for each driver and kart.
            if self.effects[name]:
                t0, h0 = map(mean, zip(*self.effects[name].values()))
                self.effects[name] = {key: (t-t0, h-h0)
                                      for key, (t, h) in self.effects[name].items()}

    def delta(self, conditions):
        # No extrapolation beyond the historical range of either variable.
        return [min(max(v, low), high)-mid
                for v, (low, mid, high) in zip(conditions, self.bounds)]

    def base(self, driver, kart):
        if driver not in self.drivers or kart not in self.karts:
            return None
        if self.components["driver", driver] != self.components["kart", kart]:
            return None
        return self.centers[self.components["driver", driver]] + self.drivers[driver] + self.karts[kart]

    def adjustments(self, driver, kart, conditions):
        if not conditions or not self.bounds:
            return dict.fromkeys(COMPONENTS, 0.)
        delta = self.delta(conditions)
        return {"common": _dot(self.common, delta),
                "driver": _dot(self.effects["driver"].get(driver, (0., 0.)), delta),
                "kart": _dot(self.effects["kart"].get(kart, (0., 0.)), delta)}


def _replay(rows, as_of):
    """Fit on earlier events only, never on a sibling restart or ongoing event."""
    groups = _group(rows, "event")
    ends = {event: max(r.start for r in group) for event, group in groups.items()}
    for event, test in groups.items():
        cutoff = min(r.start for r in test)
        previous = [r for r in rows if ends[r.event] < cutoff]
        if len(_group(previous, "event")) < MIN_TRAIN_EVENTS:
            continue
        prior = [r for r in previous if r.available < cutoff]
        history = _Stage(prior, cutoff) if len(_group(prior, "event")) >= MIN_TRAIN_EVENTS else None
        reconstructed = None
        for r in test:
            if not r.weather:
                continue
            live = bool(history and r.weather_known and r.weather_known <= r.start
                        and (not r.identity_known or r.identity_known <= r.start)
                        and history.base(r.driver, r.kart) is not None)
            if not live and reconstructed is None:
                # Imported archives may have been collected long after racing.
                # They can be studied separately, never used for activation.
                reconstructed = _Stage(previous, as_of)
            fit = history if live else reconstructed
            base = fit.base(r.driver, r.kart)
            if base is not None:
                yield r, base, fit.adjustments(r.driver, r.kart, r.weather), live


def _scores(samples, enabled):
    errors = defaultdict(list)
    pairs = {"driver": defaultdict(list), "kart": defaultdict(list)}
    for r, base, effects, _live in samples:
        predicted = base + sum(effects[name] for name in enabled)
        errors[r.event].append(abs(r.pace-predicted))
        # A kart comparison requires the same driver and vice versa.
        for name, fixed in (("kart", r.driver), ("driver", r.kart)):
            pairs[name][r.event, r.session, fixed].append((getattr(r, name), r.pace, predicted))
    out = {"tested_rounds": len(errors), "tested_stints": len(samples),
           "mae_ms": mean(map(mean, errors.values())) if errors else None}
    for name in pairs:
        wins, n, events = 0., 0, set()
        for (event, _, _), group in pairs[name].items():
            for (id1, a, p), (id2, b, q) in combinations(group, 2):
                if id1 == id2 or a == b:
                    continue
                wins += .5 if p == q else float((a < b) == (p < q))
                events.add(event)
                n += 1
        out[name+"_pair_rounds"] = len(events)
        out[name+"_pairs"] = n
        out[name+"_accuracy"] = wins/n if n else None
    return out, {event: mean(values) for event, values in errors.items()}


def _gain(before, after):
    gains = [before[e] - after[e] for e in before]
    return (mean(gains) if gains else None,
            stdev(gains)/sqrt(len(gains)) if len(gains)>1 else None,
            sum(v > 0 for v in gains))


def _report(samples):
    base, before = _scores(samples, ())
    trial, after = _scores(samples, COMPONENTS)
    gain, se, _ = _gain(before, after)
    trial.update(baseline_mae_ms=base["mae_ms"], weather_mae_ms=trial.pop("mae_ms"),
                 gain_ms=gain, gain_se_ms=se, driver_baseline_accuracy=base["driver_accuracy"],
                 kart_baseline_accuracy=base["kart_accuracy"])
    return trial


def _activate(samples):
    # Each new term must improve the already accepted model on whole events.
    # A lower group MAE alone cannot justify an untested change to a ranking.
    active = []
    current, errors = _scores(samples, active)
    if current["tested_rounds"] < MIN_VALIDATION_EVENTS:
        return active, current
    for name in COMPONENTS:
        if name != "common" and current[name+"_pair_rounds"] < MIN_VALIDATION_EVENTS:
            continue
        trial, new_errors = _scores(samples, active + [name])
        gain, se, improved = _gain(errors, new_errors)
        if gain <= max(se, 1.) or improved <= len(errors)/2:
            continue
        if any(trial[k] is not None and trial[k] < current[k]
               for k in ("driver_accuracy", "kart_accuracy")):
            continue
        active.append(name)
        current, errors = trial, new_errors
    return active, current


class WeatherModel:
    def __init__(self, rows, cutoff):
        self._fits, self._active, self._mae = {}, {}, {}
        live, late = [], []
        for stage, group in _group(rows, "stage").items():
            self._fits[stage] = _Stage(group, cutoff)
            samples = []
            for sample in _replay(group, cutoff):
                (samples if sample[-1] else late).append(sample)
            live.extend(samples)
            active, metrics = _activate(samples)
            self._active[stage] = active
            self._mae[stage] = metrics["mae_ms"]
        self.validation = dict(_report(live), rounds=len(_group(rows, "event")), stints=len(rows),
                               weather_stints=sum(r.weather is not None for r in rows),
                               enabled=[k for k in COMPONENTS if any(k in v for v in self._active.values())],
                               enabled_by_stage={s: list(v) for s,v in self._active.items()},
                               retrospective=_report(late))

    def predict(self, *, driver_id, kart_id, stage, temp_c, rh_pct, baseline_ms=None,
                apply_weather=True):
        """Return production and experimental estimates. Negative means faster.

        Supply a weather-neutral baseline, not a contemporaneous pace estimate
        already corrected for the same conditions. uncertainty_ms is the
        event-balanced replay MAE of the internal model, not a confidence bound.
        """
        stage, driver, kart = str(stage), str(driver_id), str(kart_id)
        fit = self._fits.get(stage)
        if baseline_ms is None and fit:
            baseline_ms = fit.base(driver, kart)
        if baseline_ms is not None and (not isfinite(baseline_ms) or baseline_ms <= 0):
            raise ValueError("baseline_ms must be positive and finite")
        weather = _conditions(temp_c, rh_pct)
        trial = fit.adjustments(driver, kart, weather) if fit else dict.fromkeys(COMPONENTS, 0.)
        enabled = self._active.get(stage, []) if weather and apply_weather else []
        actual = {name+"_ms": trial[name] if name in enabled else 0. for name in COMPONENTS}
        change, experimental = sum(actual.values()), sum(trial.values())
        # A single pairing cannot distinguish the two contributions.
        driver_effect = kart_effect = None
        if fit and fit.base(driver, kart) is not None:
            if fit.driver_switches[driver] >= 2:
                driver_effect = fit.drivers[driver]+actual["driver_ms"]
            if fit.kart_drivers[kart] >= 2:
                kart_effect = fit.karts[kart]+actual["kart_ms"]
        return dict(actual, mode="weather" if enabled else "baseline",
                    driver_effect_ms=driver_effect, kart_effect_ms=kart_effect,
                    rounds=fit.rounds if fit else 0, correction_ms=change, baseline_ms=baseline_ms,
                    pace_ms=baseline_ms+change if baseline_ms is not None else None,
                    experimental_ms=experimental, experimental_components_ms=trial,
                    experimental_pace_ms=baseline_ms+experimental if baseline_ms is not None else None,
                    uncertainty_ms=self._mae.get(stage), model_version=MODEL_VERSION)


def fit_weather(stints, *, as_of):
    cutoff = _utc(as_of)
    return WeatherModel(list(_eligible(stints, cutoff)), cutoff)


def validate_weather(stints, *, as_of):
    return fit_weather(stints, as_of=as_of).validation
