"""Import the TOP1 Wrocław round of 2026-12-28 without manufacturing laps.

Supported exports are live-4h's heats-v1.json, top1-prior-v1-2026-12-28
and the mobile timing.mjs JSON download. A checkpoint's "started" is when
the monitor connected. Pass starts={heat_id: ISO8601_with_offset} only for
confirmed, uninterrupted race clocks. Unknown wall times stay null.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

from analysis_core.engine import classify
from analysis_core.models import Lap, Settings

EVENT_ID = "top1karting-2026-12-28"
RESTART_ID = "c8c8b520-5b2c-4edf-8263-669713197b54"
# UTC limits for this one December day in Europe/Warsaw, also on Windows
# installations without the IANA database.
BEGIN = datetime(2026, 12, 27, 23, tzinfo=timezone.utc)
END = BEGIN + timedelta(days=1)
MAX_BYTES = 24 * 1024 * 1024


def _fold(s):
    return "".join(ch for ch in unicodedata.normalize("NFD", s.strip().casefold())
                   if not unicodedata.combining(ch))


def _timestamp(value):
    if type(value) not in (int, float) or not 1e9 < value < 1e10:
        raise ValueError("Invalid archive timestamp")
    return datetime.fromtimestamp(value, timezone.utc)


def _anchor(value):
    if value is None:
        return None
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or not BEGIN <= result < END:
        raise ValueError("Expected a time with UTC offset on 28 December in Poland")
    return result.astimezone(timezone.utc)


def _integer(value, high):
    if type(value) is str and re.fullmatch(r"[0-9]{1,9}", value):
        value = int(value)
    if type(value) is not int or not 0 < value <= high:
        raise ValueError("Invalid lap number, time or counter")
    return value


def _unique(items):
    out = {}
    for k, v in items:
        if k in out:
            raise ValueError("Duplicate record in timing export")
        out[k] = v
    return out


def _packed(value):
    stage, started, entries = value
    history, rows = {}, []
    for uid, team, samples in entries:
        uid = str(uid)
        if uid in history:
            raise ValueError("Duplicate run in morning backup")
        rows.append(dict(uid=uid, team=team))
        history[uid] = _unique((n, item) for n, *item in samples)
    return dict(started=started, stage=stage, history=history, board=dict(rows=rows))


def _mobile(item):
    frame = item["frame"]
    rows = [dict(uid=str(row["id"]), team=row.get("team") or row.get("driver", ""),
                 count=row.get("laps")) for row in frame["rows"]]
    samples = {}
    for key, run in item["history"].items():
        uid = key.removeprefix("run:")
        samples[uid] = {n: [v["ms"], v.get("kart"), v.get("driver"), v.get("pit", False)]
                        for n, v in run["items"].items()}
    return dict(started=item["started"] / 1000, seen=item["seen"] / 1000,
                stage=item.get("manual") or item.get("phase", ""), history=samples,
                board=dict(uid=frame.get("sessionId"), name=frame.get("name", ""),
                           rows=rows, endurance=frame.get("endurance"),
                           status="finished" if frame.get("finished") else "active"))


def _heats(packet):
    if isinstance(packet, list):
        return "heats-v1", packet
    if not isinstance(packet, dict):
        raise ValueError("Expected a TOP1 archive")
    if "state" in packet:
        packet = packet["state"]
    if packet.get("version") == 1 and isinstance(packet.get("sessions"), list):
        return "mobile-v1", [_mobile(s) for s in packet["sessions"]]
    if "board" in packet and "history" in packet:
        return "heats-v1", [packet]
    if all(re.fullmatch(r"[0-9]{10}--?[0-9]+", k) for k in packet):
        return "prior-v1", [_packed(v) for v in packet.values()]
    raise ValueError("Unknown TOP1 archive format")


def _phase(stage, uid, name):
    if uid == RESTART_ID:
        return "restart"
    if re.search(r"wynajem|voucher|urodzin|rental|sprint cup|final dnia", _fold(name)):
        return None
    phase = _fold(stage)
    if phase.startswith(("trening", "practice")):
        return "practice"
    if phase.startswith(("kwalifik", "qualifying")):
        return "qualifying"
    three_hours = re.search(r"\b3\s*h\b", _fold(name)) and "endu" in _fold(name)
    if "3h" in phase or phase == "restart" or three_hours:
        return "restart"
    if phase in ("race", "wyscig 4h"):
        return "race"
    return None


def _parse_sample(value, team, team_event):
    ms, kart, name, pit, *tail = value
    ms = _integer(ms, 3_600_000)
    if type(pit) is not bool or tail and type(tail[0]) is not bool:
        raise ValueError("Invalid pit or named-driver flag")
    name = (name or "").strip()
    named = tail[0] if tail else bool(team and _fold(name) != _fold(team))
    if (team_event and (not named or _fold(name) == _fold(team))
            or _fold(name) in ("driver", "unknown", "brak", "n/a", "guest", "kierowca", "—")):
        name = ""
    number = re.fullmatch(r"(?:#|(?:kart|sr5)\s*#?)?\s*([0-9]{1,3})", str(kart).strip(), re.I)
    kart = str(int(number[1])) if number and int(number[1]) else None
    elapsed, s1, s2 = (tail[1:4] + [None] * 3)[:3]
    if elapsed is not None:
        elapsed = _integer(elapsed, 86_400_000)
    if not (type(s1) is type(s2) is int and min(s1, s2) > 0 and abs(s1 + s2 - ms) <= 250):
        s1 = s2 = None
    return ms, kart, name, pit, elapsed, s1, s2


def _run(uid, team, samples, team_event, anchor, observed):
    values = _unique((_integer(n, 800), _parse_sample(v, team, team_event))
                     for n, v in samples.items())
    raw = [Lap(n, _fold(v[2]), v[0], v[5], v[6]) for n, v in values.items()]
    classified, _ = classify(raw, Settings())
    previous, clock, stint = None, 0, 1
    for lap in classified:
        n = lap.number
        ms, kart, driver, pit, elapsed, s1, s2 = values[n]
        gap = n != (previous.number + 1 if previous else 1)
        if previous and (gap or lap.stint != previous.stint or values[previous.number][1] != kart):
            stint += 1
        if gap:
            clock = None
        if elapsed is not None and (elapsed < ms or clock is not None and elapsed <= clock):
            # Keep the actual time even if a stale cumulative field makes
            # absolute timing unreliable until the next trustworthy anchor.
            clock = None
        elif elapsed is not None:
            clock = elapsed
        elif clock is not None:
            clock += ms
        passed = None
        if anchor is not None and clock is not None:
            passed = anchor + timedelta(milliseconds=clock)
            if not BEGIN <= passed < END:
                raise ValueError("Lap outside the event day")
        quality = "unknown" if passed is None else "elapsed" if elapsed else "sum"
        yield dict(run_id=uid, source_run_id=uid, team=team, lap_number=n, duration_ms=ms,
                   driver=driver or None, kart=kart, passed_at=passed.isoformat() if passed else None,
                   observed_at=observed, pit=pit or lap.kind in ("pit", "change"),
                   stint=stint, status="observed", kind=lap.kind, timing_quality=quality,
                   elapsed_ms=elapsed,
                   sector1_ms=s1, sector2_ms=s2)
        previous = lap


def parse_sessions(packet, *, starts=None):
    """Convert decoded JSON. Keep source run IDs scoped to the individual heat."""
    source, heats = _heats(packet)
    observed = datetime.now(timezone.utc).isoformat()
    sessions = []
    for heat in heats:
        first_seen = _timestamp(heat["started"])
        if not BEGIN <= first_seen < END:
            continue
        board = heat["board"]
        name = board.get("name") or heat["stage"]
        session_id = str(board.get("uid") or f"top1-{int(heat['started'] * 1000)}")
        stage = _phase(heat["stage"], session_id, name)
        if not stage:
            continue
        team_event = stage in ("race", "restart") or board.get("endurance")
        anchor = _anchor((starts or {}).get(session_id))
        started = anchor or first_seen
        ended = None
        if board.get("status") == "finished" and heat.get("seen"):
            ended = _timestamp(heat["seen"])
            if ended < started:
                raise ValueError("Negative session duration")
        rows = _unique((str(r["uid"]), r) for r in board["rows"])
        counts = {uid: r.get("count") for uid, r in rows.items()}
        for count in counts.values():
            if count is not None and (type(count) is not int or not 0 <= count <= 800):
                raise ValueError("Invalid RaceFacer total lap count")
        laps = []
        for uid, samples in heat["history"].items():
            uid = str(uid)
            if not uid or not samples:
                continue
            team = rows.get(uid, {}).get("team") or ""
            counts.setdefault(uid, None)
            for lap in _run(uid, team, samples, team_event, anchor, observed):
                if counts[uid] is not None and lap["lap_number"] > counts[uid]:
                    raise ValueError("Lap number exceeds published count")
                if ended and lap["passed_at"] and datetime.fromisoformat(lap["passed_at"]) > ended + timedelta(seconds=2):
                    raise ValueError("Passing after the end of the session, verify supplied start")
                laps.append(lap)
        if not laps:
            continue
        sessions.append(dict(session_id=session_id, event_id=EVENT_ID, name=name, stage=stage,
                             started_at=started.isoformat(), ended_at=ended.isoformat() if ended else None,
                             source=source, expected_counts=counts, laps=laps,
                             boundary_quality="verified_start" if anchor else "first_seen"))
    return reconcile_sessions(sessions)


def _same_heat(a, b):
    """Browser backups lack board.uid. Require more than a matching title."""
    if a["stage"] != b["stage"] or a["event_id"] != b["event_id"]:
        return False
    if a["session_id"] == b["session_id"]:
        return True
    if not any(s["session_id"].startswith("top1-") for s in (a, b)):
        return False
    if a["started_at"] != b["started_at"] and not any(
            s["boundary_quality"] == "verified_start" for s in (a, b)):
        return False
    old = {(l["source_run_id"], l["lap_number"]): l for l in a["laps"]}
    for lap in b["laps"]:
        check = old.get((lap["source_run_id"], lap["lap_number"]))
        if (check and check["team"] and _fold(check["team"]) == _fold(lap["team"])
                and check["duration_ms"] == lap["duration_ms"]):
            return True
    return False


def _merge_heat(a, b):
    # Keep the canonical board ID even if only the browser export supplied
    # the clock anchor. Never merge across a conflicting measurement.
    if a["session_id"].startswith("top1-") and not b["session_id"].startswith("top1-"):
        a, b = b, a
    result = a.copy()
    anchors = {s["started_at"] for s in (a, b) if s["boundary_quality"] == "verified_start"}
    if len(anchors) > 1:
        raise ValueError("Conflicting session start times")
    anchor = _anchor(next(iter(anchors), None))
    result["started_at"] = anchor.isoformat() if anchor else min(a["started_at"], b["started_at"])
    result["boundary_quality"] = "verified_start" if anchor else "first_seen"
    result["ended_at"] = max((s["ended_at"] for s in (a, b) if s["ended_at"]), default=None)
    counts = dict(a.get("expected_counts", {}))
    for uid, count in b.get("expected_counts", {}).items():
        counts[uid] = max((c for c in (count, counts.get(uid)) if c is not None), default=None)
    result["expected_counts"] = counts
    runs = {}
    checked = {}
    for lap in a["laps"] + b["laps"]:
        if lap.get("weather_hour") or lap.get("timing_quality") in ("hour_boundary","interrupted_clock"):
            checked[lap["source_run_id"],lap["lap_number"]] = lap
        run = runs.setdefault(lap["source_run_id"], {})
        current = run.setdefault(lap["lap_number"], lap.copy())
        for field in ("duration_ms", "team", "driver", "kart", "elapsed_ms", "sector1_ms", "sector2_ms"):
            if not current[field]:
                current[field] = lap[field]
            elif lap[field] and current[field] != lap[field]:
                raise ValueError(f"Conflicting {field} in overlapping exports, run {lap['source_run_id']}, lap {lap['lap_number']}")
        current["pit"] |= lap["pit"]
    result["laps"] = []
    for uid, run in runs.items():
        samples = {n: [v["duration_ms"], v["kart"], v["driver"], v["pit"], bool(v["driver"]),
                       v["elapsed_ms"], v["sector1_ms"], v["sector2_ms"]] for n, v in run.items()}
        observed = max(v["observed_at"] for v in run.values())
        team = next((v["team"] for v in run.values() if v["team"]), "")
        for lap in _run(uid, team, samples, a["stage"] in ("race", "restart"), anchor, observed):
            # A second generic export must not undo checked clock or rotation
            # decisions. A newly recovered sector or kart can still be filled.
            prior = checked.get((uid,lap["lap_number"]))
            if prior:
                lap.update({k:v for k,v in prior.items() if v is not None})
                for k in ("passed_at","weather_hour"):
                    lap[k] = prior.get(k)
            result["laps"].append(lap)
    if a["boundary_quality"]=="countdown_checked":
        result.update(boundary_quality=a["boundary_quality"],started_at=a["started_at"])
    return result


def reconcile_sessions(sessions):
    """Consolidate concurrently supplied exports before writing them to SQLite."""
    merged = []
    for candidate in sorted(sessions, key=lambda s: s["session_id"].startswith("top1-")):
        matches = [i for i, old in enumerate(merged) if _same_heat(old, candidate)]
        if len(matches) > 1:
            raise ValueError("Ambiguous morning backup, multiple matching heats")
        if matches:
            i = matches[0]
            merged[i] = _merge_heat(merged[i], candidate)
        else:
            merged.append(candidate.copy())
    sessions = sorted(merged, key=lambda s: s["started_at"])
    prior = {}
    for s in sessions:
        if s["stage"] == "race":
            prior[s["event_id"]] = s
        elif s["stage"] == "restart" and s["event_id"] in prior:
            original = prior[s["event_id"]]
            if s["session_id"] == original["session_id"]:
                raise ValueError("Overlapping source IDs for 4H and 3H")
            s["restart_of"] = original["session_id"]
            original["status"] = "interrupted"
    return sessions


def loads_sessions(data, *, starts=None):
    if len(data) > MAX_BYTES:
        raise ValueError("TOP1 archive exceeds 24 MiB")
    return parse_sessions(json.loads(data, object_pairs_hook=_unique), starts=starts)


def load_sessions(path, *, starts=None):
    with Path(path).open("rb") as f:
        return loads_sessions(f.read(MAX_BYTES + 1), starts=starts)
