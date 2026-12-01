"""Rejestr okrążeń pojedynczego wydarzenia. Czas pozostaje w milisekundach."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .models import Lap


KIND_LABELS = {"normal": "jazda", "start": "start", "pit": "pit stop",
               "change": "zmiana", "suspicious": "nietypowy czas"}
REVIEW_LABELS = {"confirmed": "Potwierdzony sygnał", "typical": "Sprawdzone · typowe",
                 "excluded": "Wyłączone ręcznie"}
MANUAL_LAP = "wyłączone okrążenie"


def sector_quality(lap):
    if lap.sector1_ms is None or lap.sector2_ms is None:
        return "niepełne"
    if min(lap.sector1_ms, lap.sector2_ms) <= 0 or abs(lap.sector1_ms + lap.sector2_ms - lap.time_ms) > 250:
        return "niespójne"
    return "poprawne"


@dataclass
class LapDecision:
    team: str
    lap: Lap
    source: str
    start_ms: int | None
    end_ms: int | None
    window: int | None
    reasons: tuple[str, ...]
    review: dict = field(default_factory=dict)
    stint_lap: int = 0
    shared_window: bool = False
    in_model: bool = False
    local_median_ms: float | None = None
    neighbours: int = 0
    atypical: str = ""
    nearby_teams: int = 0

    @property
    def key(self):
        return self.team, self.lap.number

    @property
    def eligible(self):
        return not self.reasons

    @property
    def model_status(self):
        if self.reasons:
            return ", ".join(KIND_LABELS.get(reason, reason) for reason in self.reasons)
        if not self.shared_window:
            return "tylko jeden zespół w oknie"
        return "w modelu" if self.in_model else "brak rozdzielnego modelu"

    @property
    def signals(self):
        issues = []
        if "brak kierowcy, stintu lub gokarta" in self.reasons:
            issues.append("Brak przypisania")
        if "brak osi czasu" in self.reasons:
            issues.append("Luka w zegarze")
        if self.lap.kind == "suspicious":
            issues.append("Nietypowy czas według reguły postoju")
        if self.lap.note:
            issues.append(self.lap.note)
        if self.atypical:
            issues.append(self.atypical)
        if self.nearby_teams:
            issues.append(f"Spowolnienie kilku zespołów · liczba zespołów: {self.nearby_teams}")
        if self.lap.confidence == "do sprawdzenia" and self.lap.kind in {"change", "pit"}:
            issues.append("Możliwa zmiana" if self.lap.kind == "change" else "Możliwy pit stop")
        if sector_quality(self.lap) == "niespójne":
            issues.append("Niespójne sektory")
        return issues

    @property
    def priority(self):
        if self.lap.kart is None or self.start_ms is None or self.lap.kind == "suspicious":
            return 0
        if self.lap.note or self.nearby_teams:
            return 1
        return 2 if self.atypical else 3

    @property
    def pending(self):
        return not self.review and bool(self.signals)


@dataclass
class Selection:
    decisions: list[LapDecision]
    warnings: list[str]
    exclusions: dict[str, int]


def select_laps(team_laps, *, window_minutes=5, offsets=None, events=None,
                exclude_first_after_change=False, excluded_stints=None, excluded_teams=None,
                excluded_drivers=None, reviews=None, sources=None):
    if window_minutes <= 0:
        raise ValueError("Okno czasu musi być dodatnie.")
    offsets, sources, reviews = offsets or {}, sources or {}, reviews or {}
    excluded_teams, excluded_drivers = set(excluded_teams or ()), set(excluded_drivers or ())
    excluded_stints = {(row["team"], int(row["stint"])) for row in excluded_stints or ()}
    periods = [(float(e["start_minutes"])*60000, float(e["end_minutes"])*60000)
               for e in events or () if e.get("exclude")]
    decisions, warnings = [], []
    primary_reasons = Counter()
    teams_per_window = defaultdict(set)
    for team, source_laps in team_laps.items():
        elapsed = int(offsets.get(team, 0) * 1000)
        last_number, last_stint, valid_clock = 0, None, True
        stint_lap = 0
        for lap in sorted(source_laps, key=lambda x: x.number):
            if lap.number != last_number + 1:
                warnings.append(f"{team}: luka przed okrążeniem {lap.number}; dalszy czas jest nieznany.")
                valid_clock = False
            start = elapsed if valid_clock else None
            elapsed += lap.time_ms
            end = elapsed if valid_clock else None
            mid = (start + end)/2 if valid_clock else None
            window = int(mid // (window_minutes * 60000)) if mid is not None and mid >= 0 else None
            first = last_stint is not None and lap.stint is not None and lap.stint != last_stint
            stint_lap = 1 if lap.stint != last_stint else stint_lap + 1
            last_number = lap.number
            if lap.stint is not None:
                last_stint = lap.stint
            review = reviews.get(team, {}).get(str(lap.number), {})
            reasons = []
            if team in excluded_teams:
                reasons.append("wyłączony zespół")
            if lap.driver in excluded_drivers:
                reasons.append("wyłączony kierowca")
            if review.get("status") == "excluded":
                reasons.append(MANUAL_LAP)
            if not valid_clock:
                reasons.append("brak osi czasu")
            if lap.kind != "normal":
                reasons.append(lap.kind)
                if lap.confidence == "ręczna":
                    reasons.append("typ ustawiony ręcznie")
            if first and exclude_first_after_change:
                reasons.append("pierwsze po zmianie")
            if not lap.stint or lap.kart is None or not lap.driver:
                reasons.append("brak kierowcy, stintu lub gokarta")
            if (team, lap.stint) in excluded_stints:
                reasons.append("wyłączony stint")
            if valid_clock and any(start < stop and end > begin for begin, stop in periods):
                reasons.append("wyłączony okres")
            if mid is not None and mid < 0:
                reasons.append("przed początkiem osi czasu")
            decision = LapDecision(team, lap, sources.get(team, ""), start, end, window, tuple(reasons), review, stint_lap)
            decisions.append(decision)
            if reasons:
                # Rozłączny bilans liczbowy. Komplet przyczyn jest widoczny przy okrążeniu.
                primary_reasons[reasons[0]] += 1
            else:
                teams_per_window[window].add(team)
    for decision in decisions:
        decision.shared_window = decision.eligible and len(teams_per_window[decision.window]) >= 2
    if any(len(teams) < 2 for teams in teams_per_window.values()):
        warnings.append("Niektóre okna zawierają dane tylko jednego zespołu. Okrążenia liczą się do porównań stintów.")
    if len(set(team_laps) - excluded_teams) < 2:
        warnings.append("Do wspólnej oceny czasu i warunków potrzeba co najmniej dwóch zespołów.")
    warnings.append("Czas od startu jest przybliżeniem z sumy okrążeń; porównywalny start zespołów wymaga potwierdzenia.")
    return Selection(decisions, warnings, dict(primary_reasons))
