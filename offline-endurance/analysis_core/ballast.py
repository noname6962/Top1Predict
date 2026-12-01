"""Jedna klasa 100 kg na zespół w endurance. Jednostką dowodu jest stint."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class BallastRule:
    stints: int
    teams: tuple[str, ...]
    manual: dict[str, int]

    def __post_init__(self):
        if self.stints < 1 or len(set(self.teams)) != len(self.teams):
            raise ValueError("Reguła balastu wymaga dodatniej liczby stintów i unikalnych zespołów.")
        if any(type(n) is not int for n in self.manual.values()):
            raise ValueError("Ręczne wskazanie balastu musi być numerem stintu.")

    @classmethod
    def from_rotation(cls, rotation, overrides):
        manual = {t.name: overrides[str(t.number)] for t in rotation.teams if str(t.number) in overrides}
        return cls(rotation.stints, tuple(t.name for t in rotation.teams), manual)


@dataclass
class TeamBallast:
    manual: int | None = None
    candidate: int | None = None
    alternative: int | None = None
    gap_seconds: float | None = None
    comparable: int = 0
    evidence: str = "Brak porównania"
    probabilities: tuple[float, ...] = ()

    def class_label(self, stint):
        if stint is None or not 1 <= stint <= len(self.probabilities):
            return "Nieustalona"
        if self.manual is not None and 1 <= self.manual <= len(self.probabilities):
            return "100 kg · ręcznie" if stint == self.manual else "90 kg · ręcznie"
        if len(self.probabilities) == 1:
            return "100 kg · reguła"
        if self.candidate == stint:
            return "100 kg? · hipoteza"
        return "Nieustalona"


@dataclass
class BallastResult:
    teams: dict[str, TeamBallast]
    seconds: float | None = None
    status: str = "unavailable"
    inferable: bool = False
    noise_seconds: float | None = None
    refit_range: tuple[float, float] | None = None

    def exposure(self, team, stint):
        p = self.teams[team].probabilities
        # Również przy braku informacji reguła pozostawia 1/N ekspozycji.
        return p[stint-1] if 1 <= stint <= len(p) else 1/len(p)

    def correction(self, team, stint):
        return self.seconds * self.exposure(team, stint) if self.seconds is not None else None

    def description(self):
        if self.status == "fitted":
            manual = sum(row.manual is not None and 1 <= row.manual <= len(row.probabilities)
                         for row in self.teams.values())
            text = (f"Szacowana strata klasy 100 względem 90 kg: {self.seconds:.3f} s/okr. "
                    f"Ręczne wskazania: {manual}/{len(self.teams)} zespołów. "
                    "Przy automatycznym wyborze korekta uwzględnia możliwe stinty i siłę sygnału.")
            if self.refit_range:
                lo, hi = self.refit_range
                text += f" Po pominięciu pojedynczych stintów: {lo:.3f}–{hi:.3f} s/okr."
            return text
        return {
            "disabled": "Korekta balastu wyłączona dla tego wyścigu. Stinty obu klas uczestniczą w analizie na tych samych zasadach.",
            "unavailable": "Brak rozdzielnego modelu tempa do oszacowania wpływu balastu.",
            "weak": "Dane nie rozstrzygają wspólnej straty klasy 100 kg. Ranking bez korekty masy.",
            "confounded": "Klasa masy pokrywa się z kierowcą, gokartem lub oknem czasu. Ranking bez osobnej korekty masy.",
            "zero": "Dopasowanie nie wykazało dodatniej straty klasy 100 kg. Korekta wynosi 0 s/okr.",
        }[self.status]


def empty_ballast(rule):
    uniform = (1/rule.stints,) * rule.stints
    teams = {}
    for team in rule.teams:
        chosen = rule.manual.get(team)
        p = uniform
        if chosen is not None and 1 <= chosen <= rule.stints:
            p = tuple(float(i == chosen) for i in range(1, rule.stints+1))
        row = TeamBallast(manual=chosen, probabilities=p)
        if chosen is not None and not 1 <= chosen <= rule.stints:
            row.evidence = "Wskazanie poza obecną rotacją"
        elif rule.stints == 1:
            row.evidence = "Jedyny stint w rotacji"
        teams[team] = row
    return BallastResult(teams)


def _assignment_model(centered, leverage, df, fixed):
    """Wiarygodność na resztach stintów po odjęciu średniej zespołu.

    Dla kandydata z próbą log ilorazu względem zerowego efektu wynosi
    (delta*r - delta²*(1-1/m)/2)/wariancja. Brakujący stint pozostaje możliwy.
    """
    count = centered.shape[1]
    known = fixed >= 0
    fixed_rows = np.flatnonzero(known)
    rss = float(np.sum(centered**2))
    floor = .03**2
    null_variance = max(floor, rss/df)
    null_ll = -.5*(df*np.log(null_variance) + rss/null_variance)

    def posterior(delta, variance):
        logp = (delta*centered - .5*delta**2*leverage)/variance
        peak = logp.max(axis=1)
        weights = np.exp(logp - peak[:, None])
        totals = weights.sum(axis=1)
        terms = peak + np.log(totals/count)
        p = weights/totals[:, None]
        terms[known] = logp[fixed_rows, fixed[known]]
        p[known] = 0
        p[fixed_rows, fixed[known]] = 1
        score = -.5*(df*np.log(variance) + rss/variance) + terms.sum()
        return p, float(score)

    best_p, best_ll = posterior(0, null_variance)
    best_variance = null_variance
    # Dwa dodatnie początki pozwalają opuścić rozwiązanie z identycznymi klasami.
    for factor in (.8, 2.4):
        delta, variance = factor*np.sqrt(null_variance), null_variance
        for _ in range(50):
            p, _ = posterior(delta, variance)
            cross = float(np.sum(p*centered))
            information = float(np.sum(p*leverage))
            if information < 1e-10:
                break
            updated = max(0., cross/information)
            new_variance = max(floor, (rss-2*updated*cross+updated**2*information)/df)
            converged = abs(updated-delta) < 1e-5 and abs(new_variance-variance) < 1e-6
            delta, variance = updated, new_variance
            if converged:
                break
        p, ll = posterior(delta, variance)
        if ll > best_ll:
            best_p, best_ll, best_variance = p, ll, variance
    return best_p, np.sqrt(best_variance), 2*(best_ll-null_ll)


def infer_ballast(rule, observations, residuals, invalid_teams):
    """Warunkowe wagi hipotez. Ręczne wskazania są ustalone również poza próbą."""
    result = empty_ballast(rule)
    teams = list(rule.teams)
    size = rule.stints
    driver_stints, kart_stints = defaultdict(set), defaultdict(set)
    for o in observations:
        driver_stints[o.driver].add((o.team, o.stint))
        kart_stints[o.kart].add((o.team, o.stint))
    grouped = defaultdict(list)
    for i, o in enumerate(observations):
        # Jeden występ kierowcy lub gokarta nie daje niezależnego odniesienia dla jego tempa.
        if len(driver_stints[o.driver]) > 1 and len(kart_stints[o.kart]) > 1:
            grouped[o.team, o.stint].append(i)
    centered = np.zeros((len(teams), size))
    leverage = np.zeros_like(centered)
    fixed = np.full(len(teams), -1, dtype=int)
    df = 0
    for i, team in enumerate(teams):
        row = result.teams[team]
        if row.manual is not None:
            if not 1 <= row.manual <= size:
                row.evidence = "Wskazanie poza obecną rotacją"
                continue
            fixed[i] = row.manual-1
        if team in invalid_teams:
            row.evidence = "Sprawdź granice stintów"
            continue
        scores = {}
        for stint in range(1, size+1):
            ids = grouped[team, stint]
            if (sum(observations[j].laps for j in ids) >= 5 and
                    len({observations[j].window for j in ids}) >= 2):
                scores[stint] = float(np.median(residuals[ids]))
        m = row.comparable = len(scores)
        if m < size:
            row.evidence = "Niepełne porównanie stintów"
        if m < 2:
            continue
        df += m-1
        mean = sum(scores.values())/m
        for stint, score in scores.items():
            centered[i, stint-1] = score-mean
            leverage[i, stint-1] = 1-1/m
        if m == size:
            first, second = sorted(scores, key=scores.get, reverse=True)[:2]
            row.gap_seconds = scores[first]-scores[second]
            if row.gap_seconds > 1e-6:
                row.candidate, row.alternative = first, second
                row.evidence = "Do potwierdzenia"
            else:
                row.evidence = "Remis kandydatów"
    if not df:
        return result
    probabilities, noise, gain = _assignment_model(centered, leverage, df, fixed)
    # Próg do zastosowania hipotez w rankingu, nie kalibrowane prawdopodobieństwo.
    informative = np.count_nonzero(leverage.any(axis=1))
    result.inferable = informative >= 3 and gain > np.log(max(df, 2))
    result.noise_seconds = float(noise)
    for i, team in enumerate(teams):
        row = result.teams[team]
        if result.inferable and fixed[i] < 0:
            row.probabilities = tuple(probabilities[i].tolist())
        if row.candidate is not None:
            row.evidence = ("Wyraźniejszy sygnał" if result.inferable and row.gap_seconds >= noise
                            else "Słaby sygnał")
    return result
