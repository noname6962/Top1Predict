"""Porównania stintów i model wydarzenia; dane czasu są przybliżeniem, nie telemetrią."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import median
import math

import numpy as np


@dataclass(frozen=True)
class Observation:
    team: str
    stint: int
    driver: str
    kart: int
    window: int
    lap_seconds: float
    laps: int
    first_lap: int
    last_lap: int
    samples: tuple[float, ...] = ()
    lap_numbers: tuple[int, ...] = ()


@dataclass
class Analysis:
    observations: list[Observation]
    comparisons: list[dict]
    drivers: list[dict]
    karts: list[dict]
    stints: list[dict]
    trend: list[dict]
    warnings: list[str]
    exclusions: dict[str, int]
    model_available: bool
    diagnostics: dict
    sectors: list[dict] = field(default_factory=list)
    relative: dict = field(default_factory=dict)


def prepare_observations(team_laps, *, window_minutes=5, offsets=None, events=None,
                         exclude_first_after_change=False, excluded_stints=None,
                         excluded_teams=None, excluded_drivers=None):
    """Sumuje WSZYSTKIE czasy przed filtrowaniem, aby postoje nie przesuwały osi czasu."""
    if window_minutes <= 0:
        raise ValueError("Okno czasu musi być dodatnie.")
    offsets, events = offsets or {}, events or []
    excluded_stints = {(row["team"], int(row["stint"])) for row in (excluded_stints or [])}
    excluded_teams, excluded_drivers = set(excluded_teams or []), set(excluded_drivers or [])
    groups = defaultdict(list)
    warnings = []
    exclusions = Counter()
    teams_per_window = defaultdict(set)
    for team, source_laps in team_laps.items():
        if team in excluded_teams:
            exclusions["wyłączony zespół"] += len(source_laps)
            continue
        laps = sorted(source_laps, key=lambda x: x.number)
        if not laps:
            continue
        elapsed_ms = int(offsets.get(team, 0) * 1000)
        last_number = 0
        time_valid = True
        last_stint = None
        for lap in laps:
            if lap.number != last_number + 1:
                time_valid = False
                if last_number == 0:
                    warnings.append(f"{team}: brak początku okrążeń; nie można ustalić osi czasu.")
                else:
                    warnings.append(f"{team}: luka przed okrążeniem {lap.number}; dalszy czas jest nieznany.")
            last_number = lap.number
            start_ms = elapsed_ms
            elapsed_ms += lap.time_ms
            end_ms = elapsed_ms
            first_of_stint = lap.stint is not None and last_stint is not None and lap.stint != last_stint
            if lap.stint is not None:
                last_stint = lap.stint
            if lap.driver in excluded_drivers:
                exclusions["wyłączony kierowca"] += 1
                continue
            if not time_valid:
                exclusions["brak osi czasu"] += 1
                continue
            if lap.kind != "normal":
                exclusions[lap.kind] += 1
                continue
            if exclude_first_after_change and first_of_stint:
                exclusions["pierwsze po zmianie"] += 1
                continue
            if not lap.stint or lap.kart is None or not lap.driver:
                exclusions["brak kierowcy, stintu lub gokarta"] += 1
                continue
            if (team, lap.stint) in excluded_stints:
                exclusions["wyłączony stint"] += 1
                continue
            # Wyłączamy każde okrążenie nakładające się na oznaczony przedział.
            if any(e.get("exclude", False) and start_ms < float(e["end_minutes"]) * 60000
                   and end_ms > float(e["start_minutes"]) * 60000 for e in events):
                exclusions["wyłączony okres"] += 1
                continue
            mid_ms = (start_ms + end_ms) / 2
            if mid_ms < 0:
                exclusions["przed początkiem osi czasu"] += 1
                continue
            window = int(mid_ms // (window_minutes * 60000))
            key = (team, lap.stint, lap.driver, lap.kart, window)
            groups[key].append(lap)
            teams_per_window[window].add(team)
    observations = []
    for (team, stint, driver, kart, window), laps in sorted(groups.items()):
        # Każda komórka stint/okno ma podobną wagę; liczba okrążeń nie jest liczbą niezależnych prób.
        observations.append(Observation(team, stint, driver, kart, window,
            median(l.time_ms for l in laps) / 1000, len(laps), min(l.number for l in laps), max(l.number for l in laps),
            tuple(l.time_ms / 1000 for l in laps), tuple(l.number for l in laps)))
    if any(len(teams) < 2 for teams in teams_per_window.values()):
        warnings.append("Niektóre okna zawierają dane tylko jednego zespołu; trend jest tam słaby lub nieznany.")
    if len(set(team_laps) - excluded_teams) < 2:
        warnings.append("Do wspólnej oceny czasu i warunków potrzeba co najmniej dwóch zespołów.")
    warnings.append("Czas od startu jest przybliżeniem z sumy okrążeń; porównywalny start zespołów wymaga potwierdzenia.")
    return observations, warnings, dict(exclusions)


def _connected_components(observations):
    graph = defaultdict(set)
    for o in observations:
        driver, kart = ("d", o.driver), ("k", o.kart)
        graph[driver].add(kart); graph[kart].add(driver)
    components = []
    unseen = set(graph)
    while unseen:
        seed = unseen.pop(); todo = [seed]; component = {seed}
        while todo:
            for other in graph[todo.pop()]:
                if other in unseen:
                    unseen.remove(other); component.add(other); todo.append(other)
        components.append(component)
    return components


def _comparisons(observations):
    grouped = defaultdict(list)
    for o in observations:
        grouped[(o.team, o.stint, o.driver, o.kart)].append(o)
    rows = []
    for (team, stint, driver, kart), obs in sorted(grouped.items()):
        lap_times = [(number, sample) for o in sorted(obs, key=lambda x: x.first_lap)
                     for number, sample in zip(o.lap_numbers, o.samples)]
        values = [sample for _, sample in lap_times]
        third = len(values) // 3
        drift = median(values[-third:]) - median(values[:third]) if third >= 2 else None
        typical = median(values)
        warmup = None
        for i in range(len(lap_times)-2):
            sequence = lap_times[i:i+3]
            if sequence[1][0] == sequence[0][0]+1 and sequence[2][0] == sequence[1][0]+1 and all(v <= typical+.3 for _, v in sequence):
                warmup = sequence[0][0] - lap_times[0][0] + 1
                break
        rows.append({"team": team, "stint": stint, "driver": driver, "kart": kart,
                     "first_lap": min(o.first_lap for o in obs), "last_lap": max(o.last_lap for o in obs),
                     "laps": sum(o.laps for o in obs), "median": typical, "drift": drift, "warmup": warmup,
                     "first_window": min(o.window for o in obs), "last_window": max(o.window for o in obs)})
    return rows


def _fit_robust(x, y, penalty):
    weights = np.ones(len(y)); beta = np.zeros(x.shape[1])
    for _ in range(10):
        bread = np.linalg.pinv(x.T @ (weights[:, None] * x) + penalty)
        new_beta = bread @ (x.T @ (weights * y))
        residual = y - x @ new_beta
        scale = max(1.4826 * float(np.median(np.abs(residual - np.median(residual)))), .03)
        new_weights = np.minimum(1, 1.5 * scale / np.maximum(np.abs(residual), 1e-12))
        if np.max(np.abs(new_beta-beta)) < 1e-7:
            return new_beta, new_weights
        beta, weights = new_beta, new_weights
    return beta, weights


def _sector_summary(team_laps, observations):
    lap_index = {team: {lap.number: lap for lap in laps} for team, laps in team_laps.items()}
    grouped = defaultdict(list)
    for o in observations:
        for number in o.lap_numbers:
            lap = lap_index[o.team][number]
            if lap.sector1_ms is None or lap.sector2_ms is None:
                continue
            if lap.sector1_ms <= 0 or lap.sector2_ms <= 0 or abs(lap.sector1_ms + lap.sector2_ms - lap.time_ms) > 250:
                continue
            grouped[(o.team, o.stint, o.driver, o.kart)].append(lap)
    return [{"team": team, "stint": stint, "driver": driver, "kart": kart, "laps": len(laps),
             "s1": median(l.sector1_ms for l in laps)/1000, "s2": median(l.sector2_ms for l in laps)/1000}
            for (team, stint, driver, kart), laps in sorted(grouped.items())]


def analyze(team_laps, *, window_minutes=5, offsets=None, events=None, exclude_first_after_change=False, excluded_stints=None,
            excluded_teams=None, excluded_drivers=None):
    obs, warnings, exclusions = prepare_observations(team_laps, window_minutes=window_minutes, offsets=offsets,
        events=events, exclude_first_after_change=exclude_first_after_change, excluded_stints=excluded_stints,
        excluded_teams=excluded_teams, excluded_drivers=excluded_drivers)
    comparisons = _comparisons(obs)
    sectors = _sector_summary(team_laps, obs)
    teams_by_window = defaultdict(set)
    for o in obs: teams_by_window[o.window].add(o.team)
    # Pojedynczy zespół w oknie nie identyfikuje wspólnego tempa stawki.
    usable = [o for o in obs if len(teams_by_window[o.window]) >= 2]
    components = _connected_components(usable)
    driver_teams = defaultdict(set)
    for o in usable: driver_teams[o.driver].add(o.team)
    for driver, teams in driver_teams.items():
        if len(teams) > 1:
            warnings.append(f"Kierowca {driver} występuje w kilku zespołach; sprawdź, czy to ta sama osoba.")
    drivers = sorted({o.driver for o in usable})
    karts = sorted({o.kart for o in usable})
    windows = sorted({o.window for o in usable})
    clusters = sorted({(o.team, o.stint) for o in usable})
    diag = {"teams": len({o.team for o in usable}), "drivers": len(drivers), "karts": len(karts),
            "stints": len(clusters), "windows": len(windows), "observations": len(usable), "components": len(components),
            "window_minutes": window_minutes}
    if len(usable) < 8 or len(drivers) < 2 or len(karts) < 2 or len(clusters) < 4 or len(components) != 1:
        warnings.append("Brak wystarczającej połączonej sieci kierowców, gokartów i wspólnych okien: ocena skorygowana niedostępna.")
        return Analysis(obs, comparisons, [], [], [], [], warnings, exclusions, False, diag, sectors)

    # Kontrasty sumujące się do zera: wynik każdego kierowcy i gokarta jest względny.
    dmap, kmap, wmap = ({v: i for i, v in enumerate(vals)} for vals in (drivers, karts, windows))
    d0, k0, w0 = 1, len(drivers), len(drivers) + len(karts) - 1
    columns = 1 + len(drivers)-1 + len(karts)-1 + len(windows)-1
    x = np.zeros((len(usable), columns), dtype=float)
    y = np.array([o.lap_seconds for o in usable], dtype=float)
    x[:, 0] = 1
    def set_contrast(row, start, idx, count):
        if idx == count-1: row[start:start+count-1] = -1
        else: row[start+idx] = 1
    for row, o in zip(x, usable):
        set_contrast(row, d0, dmap[o.driver], len(drivers))
        set_contrast(row, k0, kmap[o.kart], len(karts))
        if len(windows) > 1: set_contrast(row, w0, wmap[o.window], len(windows))
    rank = int(np.linalg.matrix_rank(x)); diag["rank"] = rank; diag["parameters"] = columns
    if rank < columns or len(usable) <= columns or len(clusters) <= 3:
        warnings.append("Efektów nie można jednoznacznie rozdzielić przy tych połączeniach i oknach czasu; ranking skorygowany ukryto.")
        return Analysis(obs, comparisons, [], [], [], [], warnings, exclusions, False, diag, sectors)

    # Ograniczona regularyzacja i Huber redukują wpływ pojedynczych nietypowych komórek.
    penalty = np.eye(columns) * 0.15; penalty[0, 0] = 0
    beta, weights = _fit_robust(x, y, penalty)
    residual = y - x @ beta
    bread = np.linalg.pinv(x.T @ (weights[:, None] * x) + penalty)
    scores = defaultdict(lambda: np.zeros(columns))
    for i, o in enumerate(usable):
        scores[(o.team, o.stint)] += x[i] * (weights[i] * residual[i])
    meat = sum((np.outer(s, s) for s in scores.values()), np.zeros((columns, columns)))
    cov = bread @ meat @ bread * len(scores) / (len(scores)-1)
    diag.update({"baseline": float(beta[0]), "residual_median_abs": float(np.median(np.abs(residual))),
                 "method": "Robust ridge, odchylenia grupowane według stintu", "penalty": 0.15})
    # Test na całych, niewidzianych stintach, tylko gdy skład treningu identyfikuje model.
    cv_errors, cv_reference, cv_betas = [], [], []
    chosen_clusters = [clusters[i] for i in np.linspace(0, len(clusters)-1, min(6, len(clusters)), dtype=int)]
    for cluster in chosen_clusters:
        held = np.array([(o.team, o.stint) == cluster for o in usable])
        train = ~held
        if train.sum() <= columns or np.linalg.matrix_rank(x[train]) < columns:
            continue
        train_beta, _ = _fit_robust(x[train], y[train], penalty)
        cv_betas.append(train_beta)
        cv_errors.append(float(np.mean(np.abs(y[held] - x[held] @ train_beta))))
        cv_reference.append(float(np.mean(np.abs(y[held] - np.median(y[train])))))
    diag.update({"cv_stints": len(cv_errors),
                 "cv_model_mae": float(np.mean(cv_errors)) if cv_errors else None,
                 "cv_reference_mae": float(np.mean(cv_reference)) if cv_reference else None})
    def contrast(start, idx, count):
        c = np.zeros(columns)
        set_contrast(c, start, idx, count)
        return c
    def estimate(c):
        val = float(c @ beta); se = math.sqrt(max(0.0, float(c @ cov @ c)))
        return val, val-1.96*se, val+1.96*se
    def result_rows(values, category):
        result = []
        for idx, value in enumerate(values):
            if category == "driver":
                subset = [o for o in usable if o.driver == value]; counterparts = {o.kart for o in subset}
                c = contrast(d0, idx, len(drivers))
            else:
                subset = [o for o in usable if o.kart == value]; counterparts = {o.driver for o in subset}
                c = contrast(k0, idx, len(karts))
            effect, low, high = estimate(c)
            sensitivity = max((abs(float(c @ (other-beta))) for other in cv_betas), default=None)
            nstints = len({(o.team, o.stint) for o in subset})
            enough = nstints >= 2 and len(counterparts) >= 2 and len(clusters) >= 8
            result.append({"name": value, "effect": effect, "low": low, "high": high,
                           "stints": nstints, "counterparts": len(counterparts), "laps": sum(o.laps for o in subset),
                           "enough": enough, "sensitivity": sensitivity})
        return result
    trend = []
    for idx, window in enumerate(windows):
        c = contrast(w0, idx, len(windows)) if len(windows) > 1 else np.zeros(columns)
        value, _, _ = estimate(c)
        trend.append({"minutes": (window + .5)*window_minutes, "effect": value,
                      "teams": len(teams_by_window[window])})
    stint_data = defaultdict(list)
    for i, o in enumerate(usable): stint_data[(o.team, o.stint, o.driver, o.kart)].append((i, o))
    stint_rows = []
    for key, entries in sorted(stint_data.items()):
        team, stint, driver, kart = key
        actual = median(o.lap_seconds for _, o in entries)
        conditions = median(float(x[i, w0:] @ beta[w0:]) for i, _ in entries) if len(windows) > 1 else 0
        kart_effect = float(contrast(k0, kmap[kart], len(karts)) @ beta)
        driver_adjusted = actual - conditions - kart_effect
        stint_rows.append({"team": team, "stint": stint, "driver": driver, "kart": kart,
            "laps": sum(o.laps for _, o in entries), "raw": actual, "conditions": conditions,
            "kart_effect": kart_effect, "adjusted": driver_adjusted,
            "start_min": min(o.window for _, o in entries)*window_minutes,
            "end_min": (max(o.window for _, o in entries)+1)*window_minutes})
    relative = {}
    for category, values, start in (("driver", drivers, d0), ("kart", karts, k0)):
        pairs = {}
        for i, name in enumerate(values):
            for j, reference in enumerate(values):
                c = contrast(start, i, len(values)) - contrast(start, j, len(values))
                effect, low, high = estimate(c)
                sensitivity = max((abs(float(c @ (other-beta))) for other in cv_betas), default=None)
                pairs[(name, reference)] = {"effect": effect, "low": low, "high": high, "sensitivity": sensitivity}
        relative[category] = pairs
    return Analysis(obs, comparisons, result_rows(drivers, "driver"), result_rows(karts, "kart"),
                    stint_rows, trend, warnings, exclusions, True, diag, sectors, relative)
