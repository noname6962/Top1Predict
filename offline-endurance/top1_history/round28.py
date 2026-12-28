"""Reconcile the archived 28 Dec 2026 TOP1 snapshot, preserving all source IDs.

All hours are UTC. This adapter is specific to the saved RaceFacer board. It
does not manufacture passes from gaps in lap numbering or from sector sums.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from .importer import RESTART_ID, parse_sessions


def _utc(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc)


def _hour(t):
    return t.replace(minute=0, second=0, microsecond=0).isoformat()


def _runs(session):
    groups = defaultdict(list)
    for lap in session["laps"]:
        groups[lap["run_id"]].append(lap)
    return groups


def _clock(board):
    return board["stamp"] - (board["minutes"] * 60 - board["remaining"])


def _resume_times(run, start):
    # A passing is timestamped only if the two nearest measured cumulative
    # clocks agree with the intervening lap durations. #24113 has a corrected
    # interval, including a duplicate 36.972 s. Retain the uncertain times.
    anchor = None
    for lap in reversed(run):
        if lap["elapsed_ms"] is not None:
            anchor = _utc(start) + timedelta(milliseconds=lap["elapsed_ms"])
            lap.update(passed_at=anchor.isoformat(), timing_quality="elapsed")
        if anchor is None:
            raise ValueError("Missing final RaceFacer cumulative clock")
        forward = datetime.fromisoformat(lap["passed_at"])
        lo, hi = sorted((forward, anchor))
        if (hi - lo).total_seconds() > 0.25:
            lap.update(passed_at=None, timing_quality="clock_disagreement")
        # Timestamp and countdown are rounded to whole seconds.
        early = _hour(lo - timedelta(seconds=1))
        late = _hour(hi + timedelta(seconds=1))
        lap["weather_hour"] = early if early == late else None
        if early != late:
            lap.update(passed_at=None, timing_quality="hour_boundary")
        anchor -= timedelta(milliseconds=lap["duration_ms"])


def _restart_stints(uid, run, row):
    # In this specific restart each team had completed five scheduled changes.
    # Use the long pit-ins, verified against stable crews on both sides.
    # Three ambiguous clusters were reviewed against the archived lap tables.
    # Explicitly keep the extra stop of Circuit Breakers out of the pace data.
    special = {"24113": (25, 75, 121, 169, 216),
               "24111": (36, 83, 136, 179, 229),
               "24062": (38, 85, 139, 182, 229)}
    pits = special.get(uid, tuple(l["lap_number"] for l in run if l["duration_ms"] >= 65_000))
    if len(pits) != row["pits"] or len(pits) != 5:
        raise ValueError(f"Unverified pit boundaries for {uid}")
    if uid == "24111":
        # Restart order, team 7. The first four and last stints agree with
        # live-4h/racefacer_history.rotation; lap 228 also confirms #19.
        if [run[i-1]["kart"] for i in (1, 38, 85, 138, 228, 231)] != [
                "3", "18", "5", "21", "19", "22"]:
            raise ValueError("Unexpected Circuit Breakers rotation")
        for lap in run[179:227]:
            if not lap["kart"]:
                lap.update(kart="19", kart_source="restart_rotation")
    for lap in run:
        n = lap["lap_number"]
        lap["stint"] = 1 + sum(n > p for p in pits)
        if (any(n in (p, p + 1) for p in pits) or
                uid == "24113" and 73 <= n <= 76 or
                uid == "24111" and 227 <= n <= 230 or
                uid == "24056" and n == 26):
            lap["pit"] = True
        if uid == "24113" and n in (80, 83, 86):
            lap["kind"] = "suspicious"
    for stint in range(1, 7):
        pairs = {(l["driver"], l["kart"]) for l in run
                 if l["stint"] == stint and not l["pit"] and l["kind"] == "normal"}
        if len(pairs) != 1 or not all(next(iter(pairs))):
            raise ValueError(f"Ambiguous crew for {uid}, stint {stint}")


def _interrupted(session, board, roster):
    rows = {r["uid"]: r for r in board["rows"]}
    # The countdown advanced 2305 s but even the largest elapsed time is
    # only 2127.716 s. Bound the start using both clocks. Do not assign a
    # fabricated exact pass time across the interruption.
    earliest = _utc(_clock(board))
    latest = _utc(board["stamp"] - max(r["elapsed_ms"] for r in rows.values()) / 1000)
    if not 170 < (latest - earliest).total_seconds() < 185:
        raise ValueError("Unexpected 4H timer offset")
    session.update(status="interrupted", boundary_quality="first_seen",
                   last_seen_at=_utc(board["stamp"]).isoformat())
    for uid, run in _runs(session).items():
        if uid not in rows:
            # Separate single-pass run IDs. Their lap times are incompatible
            # with lap 2 of the main race. Keep them out of the race totals.
            if len(run) != 1 or run[0]["lap_number"] != 1:
                raise ValueError("Unexpected unlisted run")
            lap = run[0]
            teams = roster[lap["driver"]]
            if len(teams) == 1:
                lap.update(team=next(iter(teams)), team_source="same_day_roster")
            lap.update(kind="start", stint=1, unlisted_run=True,
                       timing_quality="hour_only", weather_hour=_hour(earliest))
            continue
        row = rows[uid]
        if (row["elapsed_ms"] != run[-1]["elapsed_ms"] or
                row["count"] != run[-1]["lap_number"] or row["pits"] not in (0, 1)):
            raise ValueError(f"Unverified 4H board for {uid}")
        first = run[0]["kart"], run[0]["driver"]
        for lap in run:
            delta = timedelta(milliseconds=lap["elapsed_ms"])
            a, b = _hour(earliest + delta), _hour(latest + delta)
            lap.update(weather_hour=a if a == b else None,
                       timing_quality="hour_only" if a == b else "interrupted_clock",
                       stint=1 if (lap["kart"], lap["driver"]) == first else 2)
        for i in range(1, len(run)):
            if run[i]["stint"] != run[i - 1]["stint"] and run[i]["duration_ms"] > 60_000:
                run[i]["pit"] = True
                if i+1 < len(run) and run[i+1]["lap_number"] == run[i]["lap_number"] + 1:
                    run[i+1]["pit"] = True


def sessions28(path):
    """Return training 2–4, interrupted 4H and resumed 3H from this checkpoint."""
    return archived_sessions(json.loads(Path(path).read_text(encoding="utf-8-sig")))


def archived_sessions(data):
    if [h["key"] for h in data] != [2, 3, 4, 5, 6]:
        raise ValueError("Expected the five heats from the Dec 28 checkpoint")
    restart = data[-1]["board"]
    start = _clock(restart)
    if (restart["uid"] != RESTART_ID or restart["minutes"] != 180 or
            abs(start - data[-1]["started"]) > 5 or
            abs(restart["stamp"] - start - max(r["elapsed_ms"] for r in restart["rows"])/1000) > 5):
        raise ValueError("Unconfirmed 3H timing")
    result = parse_sessions(data, starts={RESTART_ID: _utc(start).isoformat()})
    if [s["stage"] for s in result] != ["practice"]*3 + ["race", "restart"]:
        raise ValueError("Unexpected heat classification")
    for heat, session in zip(data[:3], result[:3]):
        # Trening 4 remained on-screen for about 33 min. The session itself
        # was eight minutes, entirely in the 12:00 local weather interval.
        first = _utc(heat["started"])
        if first.hour != 11 or heat["board"]["minutes"] != 8:
            raise ValueError("Unverified practice hour")
        session.update(last_seen_at=_utc(heat["seen"]).isoformat(), ended_at=None)
        for lap in session["laps"]:
            lap.update(weather_hour=_hour(first), timing_quality="hour_only", stint=1)
    rows = {r["uid"]: r for r in restart["rows"]}
    resumed = result[-1]
    resumed.update(last_seen_at=_utc(restart["stamp"]).isoformat(), status="partial",
                   boundary_quality="countdown_checked")
    for uid, run in _runs(resumed).items():
        row = rows[uid]
        if len(run) != row["count"] or run[-1]["elapsed_ms"] != row["elapsed_ms"]:
            raise ValueError(f"Missing passages for {uid}")
        _resume_times(run, start)
        _restart_stints(uid, run, row)
    roster = defaultdict(set)
    for session in result[-2:]:
        for lap in session["laps"]:
            if lap["team"] and lap["driver"]:
                roster[lap["driver"]].add(lap["team"])
    _interrupted(result[-2], data[3]["board"], roster)
    return result
