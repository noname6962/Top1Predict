"""Kandydaci do przeglądu po wyścigu. Detektor korzysta z obu stron okrążenia."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from itertools import groupby
from statistics import median

from .selection import MANUAL_LAP


RADIUS_LAPS = 10
DETECTOR_VERSION = "MAD 1.0"
MIN_NEIGHBOURS = 8
SCALE_FLOOR_MS = 120
SLOW_SIGMAS = 4.5
FAST_SIGMAS = 5.0
COINCIDENCE_MS = 25000


def _inspect_run(run):
    """Odrębne ciągi po zmianie obsady, filtrowanym okresie, postoju lub luce."""
    for i, decision in enumerate(run):
        neighbours = [other.lap.time_ms for j, other in enumerate(
            run[max(0, i-RADIUS_LAPS):i+RADIUS_LAPS+1], max(0, i-RADIUS_LAPS))
            if j != i and other.eligible]
        decision.neighbours = len(neighbours)
        if len(neighbours) < MIN_NEIGHBOURS:
            continue
        typical = median(neighbours)
        decision.local_median_ms = typical
        scale = max(SCALE_FLOOR_MS, 1.4826 * median(abs(t-typical) for t in neighbours))
        delta = decision.lap.time_ms - typical
        if delta > SLOW_SIGMAS * scale:
            decision.atypical = "Wolniej od sąsiednich okrążeń"
        elif -delta > FAST_SIGMAS * scale:
            decision.atypical = "Szybciej od sąsiednich okrążeń"


def flag_context(decisions):
    def context(d):
        # Ręcznie wyłączony pomiar nadal można ocenić; nie buduje tła dla sąsiadów.
        if d.stint_lap <= 2 or any(reason != MANUAL_LAP for reason in d.reasons):
            return None
        return d.team, d.lap.stint, d.lap.driver, d.lap.kart

    for key, group in groupby(decisions, key=context):
        if key is not None:
            _inspect_run(list(group))

    slow = sorted((d for d in decisions if d.eligible and d.atypical.startswith("Wolniej")),
                  key=lambda d: d.end_ms)
    ends = [d.end_ms for d in slow]
    for d in slow:
        first = bisect_left(ends, d.end_ms - COINCIDENCE_MS)
        last = bisect_right(ends, d.end_ms + COINCIDENCE_MS)
        count = len({other.team for other in slow[first:last]})
        if count >= 3:
            d.nearby_teams = count
