"""Porównania stintów i model wydarzenia; dane czasu są przybliżeniem, nie telemetrią."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from statistics import median
import math

import numpy as np

from .anomalies import flag_context
from .ballast import BallastResult, empty_ballast, infer_ballast
from .selection import LapDecision, sector_quality, select_laps

MODEL_VERSION = "Huber 2.1"
RIDGE = 0.15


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
    decisions: list[LapDecision] = field(default_factory=list)
    ballast: BallastResult | None = None


def _observations(decisions):
    groups = defaultdict(list)
    for decision in decisions:
        if decision.eligible:
            lap = decision.lap
            key = decision.team, lap.stint, lap.driver, lap.kart, decision.window
            groups[key].append(lap)
    return [Observation(team, stint, driver, kart, window, median(l.time_ms for l in laps)/1000,
                        len(laps), laps[0].number, laps[-1].number,
                        tuple(l.time_ms/1000 for l in laps), tuple(l.number for l in laps))
            for (team, stint, driver, kart, window), laps in sorted(groups.items())]


def prepare_observations(team_laps, **options):
    selection = select_laps(team_laps, **options)
    return _observations(selection.decisions), selection.warnings, selection.exclusions


def _connected_components(graph):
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


def _network(usable):
    """Liczba odrębnych stintów na parę i połączenia, od których zależy spójność."""
    stints = defaultdict(set)
    graph = defaultdict(set)
    for o in usable:
        stints[o.driver, o.kart].add((o.team, o.stint))
        d, k = ("driver", o.driver), ("kart", o.kart)
        graph[d].add(k)
        graph[k].add(d)
    bridges = []
    for driver, kart in sorted(stints):
        source, target = ("driver", driver), ("kart", kart)
        todo, seen = list(graph[source] - {target}), {source}
        while todo and target not in seen:
            node = todo.pop()
            if node not in seen:
                seen.add(node)
                todo.extend(graph[node] - seen)
        if target not in seen:
            bridges.append((driver, kart))
    return {pair: len(ids) for pair, ids in stints.items()}, bridges, _connected_components(graph)


def _fit_robust(x, y, penalty, class_variance=None):
    weights = np.ones(len(y)); beta = np.zeros(x.shape[1])
    for _ in range(10):
        normal = x.T @ (weights[:, None] * x) + penalty
        if class_variance is not None:
            # Dla nieznanej klasy E[z²] = p, a kolumna średnich daje p².
            normal[-1, -1] += weights @ class_variance
        bread = np.linalg.pinv(normal)
        new_beta = bread @ (x.T @ (weights * y))
        residual = y - x @ new_beta
        scale = max(1.4826 * float(np.median(np.abs(residual - np.median(residual)))), .03)
        new_weights = np.minimum(1, 1.5 * scale / np.maximum(np.abs(residual), 1e-12))
        if np.max(np.abs(x @ (new_beta-beta))) < 1e-7:
            return new_beta, new_weights
        beta, weights = new_beta, new_weights
    return beta, weights


def _fit_event(x, y, penalty, observations, rule, invalid_teams):
    base, weights = _fit_robust(x, y, penalty)
    if rule is None:
        return base, weights, None
    mass = infer_ballast(rule, observations, y - x @ base, invalid_teams)
    confirmed = {t: n for t, n in rule.manual.items() if 1 <= n <= rule.stints}
    seen_heavy = any(confirmed.get(o.team) == o.stint for o in observations)
    seen_light = any(o.team in confirmed and 1 <= o.stint <= rule.stints and confirmed[o.team] != o.stint
                     for o in observations)
    if not mass.inferable and not (seen_heavy and seen_light):
        mass.status = "weak"
        return base, weights, mass
    p = np.array([mass.exposure(o.team, o.stint) for o in observations])
    design = np.column_stack((x, p))
    if len(y) <= design.shape[1] or np.linalg.matrix_rank(design) < design.shape[1]:
        mass.status = "confounded"
        return base, weights, mass
    extended = np.pad(penalty, ((0, 1), (0, 1)))
    beta, adjusted_weights = _fit_robust(design, y, extended, p*(1-p))
    if beta[-1] <= 0:
        mass.status, mass.seconds = "zero", 0.0
        return base, weights, mass
    mass.status, mass.seconds = "fitted", float(beta[-1])
    return beta[:-1], adjusted_weights, mass


def _sector_summary(team_laps, observations):
    lap_index = {team: {lap.number: lap for lap in laps} for team, laps in team_laps.items()}
    grouped = defaultdict(list)
    for o in observations:
        for number in o.lap_numbers:
            lap = lap_index[o.team][number]
            if sector_quality(lap) != "poprawne":
                continue
            grouped[(o.team, o.stint, o.driver, o.kart)].append(lap)
    return [{"team": team, "stint": stint, "driver": driver, "kart": kart, "laps": len(laps),
             "s1": median(l.sector1_ms for l in laps)/1000, "s2": median(l.sector2_ms for l in laps)/1000}
            for (team, stint, driver, kart), laps in sorted(grouped.items())]


def analyze(team_laps, *, window_minutes=5, offsets=None, events=None, exclude_first_after_change=False, excluded_stints=None,
            excluded_teams=None, excluded_drivers=None, reviews=None, sources=None, all_stints=True,
            ballast_rule=None, apply_ballast=True):
    if ballast_rule and set(team_laps) - set(ballast_rule.teams):
        raise ValueError("Zespół z pomiarami nie występuje w rotacji balastu.")
    mass = empty_ballast(ballast_rule) if ballast_rule else None
    if mass and not apply_ballast:
        mass.status = "disabled"
    invalid_teams = {team for team, laps in team_laps.items()
                     if ballast_rule and any(l.stint is not None and not 1 <= l.stint <= ballast_rule.stints for l in laps)}
    selection = select_laps(team_laps, window_minutes=window_minutes, offsets=offsets,
        events=events, exclude_first_after_change=exclude_first_after_change, excluded_stints=excluded_stints,
        excluded_teams=excluded_teams, excluded_drivers=excluded_drivers, reviews=reviews, sources=sources)
    decisions = selection.decisions
    flag_context(decisions)
    obs, warnings, exclusions = _observations(decisions), selection.warnings, selection.exclusions
    comparisons = _comparisons(obs)
    sectors = _sector_summary(team_laps, obs)
    teams_by_window = defaultdict(set)
    for o in obs: teams_by_window[o.window].add(o.team)
    # Pojedynczy zespół w oknie nie identyfikuje wspólnego tempa stawki.
    shared_windows = {d.window for d in decisions if d.shared_window}
    usable = [o for o in obs if o.window in shared_windows]
    pair_stints, bridges, components = _network(usable)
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
            "window_minutes": window_minutes, "model_version": MODEL_VERSION}
    diag["pair_stints"], diag["bridges"] = pair_stints, bridges
    if len(usable) < 8 or len(drivers) < 2 or len(karts) < 2 or len(clusters) < 4 or len(components) != 1:
        warnings.append("Brak wystarczającej połączonej sieci kierowców, gokartów i wspólnych okien: ocena skorygowana niedostępna.")
        return Analysis(obs, comparisons, [], [], [], [], warnings, exclusions, False, diag, sectors, decisions=decisions, ballast=mass)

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
        return Analysis(obs, comparisons, [], [], [], [], warnings, exclusions, False, diag, sectors, decisions=decisions, ballast=mass)

    # Ograniczona regularyzacja i Huber redukują wpływ pojedynczych nietypowych komórek.
    # Ostatni efekt w bloku to minus suma pozostałych. Kara obejmuje każdy pełny efekt.
    penalty = np.eye(columns) * RIDGE
    penalty[0, 0] = 0
    for start, stop in ((d0, k0), (k0, w0), (w0, columns)):
        penalty[start:stop, start:stop] += RIDGE
    fit_rule = ballast_rule if apply_ballast else None
    beta, weights, mass = _fit_event(x, y, penalty, usable, fit_rule, invalid_teams)
    residual = y - x @ beta
    if ballast_rule and not apply_ballast:
        # Kandydaci są opisem wyścigu. Dopasowanie i walidacja używają modelu bazowego.
        mass = infer_ballast(ballast_rule, usable, residual, invalid_teams)
        mass.status = "disabled"
    if mass and mass.status == "fitted":
        residual -= [mass.correction(o.team, o.stint) for o in usable]
        diag["rank"] += 1
        diag["parameters"] += 1
    diag.update({"baseline": float(beta[0]), "residual_median_abs": float(np.median(np.abs(residual))),
                 "method": f"{MODEL_VERSION}, symetryczna kara, błędy grupowane według stintu", "penalty": RIDGE})
    # Test na całych, niewidzianych stintach, tylko gdy skład treningu identyfikuje model.
    cv_errors, cv_reference, cv_betas = [], [], []
    cv_mass = []
    chosen_clusters = clusters if all_stints else [clusters[i] for i in np.linspace(0, len(clusters)-1, min(6, len(clusters)), dtype=int)]
    for cluster in chosen_clusters:
        held = np.array([(o.team, o.stint) == cluster for o in usable])
        train = ~held
        if train.sum() <= columns or np.linalg.matrix_rank(x[train]) < columns:
            continue
        train_obs = [o for o, keep in zip(usable, train) if keep]
        train_beta, _, fold_mass = _fit_event(x[train], y[train], penalty, train_obs, fit_rule, invalid_teams)
        # Wstrzymany czas nie służy do wyboru ciężkiego stintu ani przelicznika.
        if mass and mass.status == "fitted" and fold_mass.status == "confounded":
            continue
        adjustment = 0.0
        if fold_mass:
            adjustment = fold_mass.correction(*cluster) or 0.0
            cv_mass.append(fold_mass.seconds or 0.0)
        cv_betas.append(train_beta)
        cv_errors.append(float(np.mean(np.abs(y[held] - x[held] @ train_beta - adjustment))))
        cv_reference.append(float(np.mean(np.abs(y[held] - np.median(y[train])))))
    diag.update({"cv_stints": len(cv_errors), "cv_attempted": len(chosen_clusters),
                 "cv_model_mae": float(np.mean(cv_errors)) if cv_errors else None,
                 "cv_reference_mae": float(np.mean(cv_reference)) if cv_reference else None})
    cov = None
    if mass and mass.status == "fitted" and cv_mass:
        mass.refit_range = min(cv_mass), max(cv_mass)
    if all_stints:
        if len(cv_betas) == len(clusters):
            # Jackknife dla całego estymatora, z ponownym dopasowaniem wag Hubera.
            fits = np.asarray(cv_betas)
            deviations = fits - fits.mean(axis=0)
            cov = (len(fits)-1)/len(fits) * (deviations.T @ deviations)
        else:
            warnings.append("Po pominięciu części stintów efekty przestają być rozdzielne. Przedziały jackknife są niedostępne.")
        diag["interval_method"] = "jackknife" if cov is not None else "unavailable"
    elif mass and mass.status == "fitted":
        diag["interval_method"] = "ballast_full_required"
        warnings.append("Włącz pełne przeliczenie stintów, aby ocenić przedziały z ponownym wykryciem balastu.")
    else:
        bread = np.linalg.pinv(x.T @ (weights[:, None] * x) + penalty)
        scores = defaultdict(lambda: np.zeros(columns))
        for i, o in enumerate(usable):
            scores[(o.team, o.stint)] += x[i] * (weights[i] * residual[i])
        meat = sum((np.outer(s, s) for s in scores.values()), np.zeros((columns, columns)))
        cov = bread @ meat @ bread * len(scores) / (len(scores)-1)
        diag["interval_method"] = "sandwich"
    def contrast(start, idx, count):
        c = np.zeros(columns)
        set_contrast(c, start, idx, count)
        return c
    def estimate(c):
        val = float(c @ beta)
        if cov is None:
            return val, None, None
        se = math.sqrt(max(0.0, float(c @ cov @ c)))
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
                           "enough": enough, "sensitivity": sensitivity,
                           "first_window": min(o.window for o in subset), "last_window": max(o.window for o in subset)})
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
        mass_effect = mass.correction(team, stint) if mass else None
        driver_adjusted = actual - conditions - kart_effect - (mass_effect or 0.0)
        stint_rows.append({"team": team, "stint": stint, "driver": driver, "kart": kart,
            "laps": sum(o.laps for _, o in entries), "raw": actual, "conditions": conditions,
            "kart_effect": kart_effect, "adjusted": driver_adjusted,
            "mass_class": mass.teams[team].class_label(stint) if mass else "",
            "mass_effect": mass_effect,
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
    for decision in decisions:
        decision.in_model = decision.shared_window
    return Analysis(obs, comparisons, result_rows(drivers, "driver"), result_rows(karts, "kart"),
                    stint_rows, trend, warnings, exclusions, True, diag, sectors, relative, decisions, mass)


def comparison_rows(result, category, reference=None, group=False):
    """Jeden zestaw wartości dla tabeli, wykresu i ich punktu odniesienia."""
    records = result.drivers if category == "driver" else result.karts
    available = [row for row in records if row["enough"]]
    if group:
        reference = None
    elif available and reference not in [r["name"] for r in available]:
        reference = min(available, key=lambda r: (r["effect"], str(r["name"])))["name"]
    display = []
    for row in records:
        name = row["name"]
        estimate = None
        is_reference = False
        if row["enough"]:
            estimate = row if group else result.relative[category][name, reference]
            is_reference = not group and name == reference
        display.append({**row, "is_reference": is_reference,
                        "effect": estimate["effect"] if estimate else None,
                        **{key: estimate[key] if estimate and not is_reference else None
                           for key in ("low", "high", "sensitivity")}})
    display.sort(key=lambda r: (r["effect"] is None, r["effect"] or 0, str(r["name"])))
    return reference, display
