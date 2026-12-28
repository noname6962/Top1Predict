"""Recover a partial 4H race from the offline SQLite document and its MHTs."""
import base64
import email
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from statistics import median

from analysis_core.engine import assign_karts, classify
from analysis_core.models import Settings, Source, Team
from analysis_core.rotation import reconstruct
from analysis_core.selection import select_laps


def _anchor(source):
    """Cross-check a live 4H countdown against the MIME capture timestamp."""
    m = email.message_from_bytes(base64.b64decode(source.content_b64, validate=True))
    if m.get("Snapshot-Content-Location") != "https://live.racefacer.com/top1karting":
        raise ValueError("Expected a TOP1 RaceFacer capture")
    saved = parsedate_to_datetime(m.get("Date", ""))
    if saved.utcoffset() is None:
        raise ValueError("Missing timezone in MHT")
    saved = saved.astimezone(timezone.utc)
    html = next((p.get_payload(decode=True) for p in m.walk()
                 if p.get_content_type() == "text/html"), b"")
    clocks = set(re.findall(rb'fa-clock[^>]*></i>(?:</span>)?<span[^>]*>(\d+):(\d\d):(\d\d)</span>', html))
    if len(clocks) != 1 or b"ENDURANCE SERIES 4H" not in html:
        raise ValueError("Missing or ambiguous 4H countdown")
    h, m, s = map(int, clocks.pop())
    if h >= 4 or max(m, s) >= 60:
        raise ValueError("Invalid 4H countdown")
    return saved, saved + timedelta(hours=h-4, minutes=m, seconds=s)


def _hour(t):
    return t.replace(minute=0, second=0, microsecond=0).isoformat()


def offline_sessions(path):
    """Read only. Require independent, consistent clocks. Do not infer the finish."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT payload FROM event WHERE id=1 AND version=1").fetchone()
    if row is None:
        raise ValueError("Unsupported or empty TOP1 event")
    doc = json.loads(row[0])
    teams = {t["name"]: Team(**t) for t in doc["teams"]}
    rotation = reconstruct(list(teams.values()), doc["sequence"])
    settings = Settings(**doc.get("settings", {}))
    opts = doc.get("analysis_options", {})
    laps, reviews, captures, starts, manual = {}, {}, {}, [], {}
    for data, name in zip(doc["sources"], doc["source_teams"], strict=True):
        if name in laps or name not in teams:
            raise ValueError("Invalid offline team assignment")
        src = Source.from_dict(data)
        captures[name], start = _anchor(src)
        starts.append(start)
        number = teams[name].number
        overrides = doc.get("overrides", {}).get(str(number), {})
        karts = list(rotation.rows[number])
        corrected = doc.get("kart_overrides", {}).get(str(number), {})
        for stint, kart in corrected.items():
            if not 1 <= int(stint) <= len(karts):
                raise ValueError("Invalid stint override")
            karts[int(stint)-1] = kart
        runs, _ = classify(src.laps, settings, overrides)
        assign_karts(runs, karts, overrides)
        if not runs or any(lap.number != i for i, lap in enumerate(runs, 1)):
            raise ValueError("Incomplete offline team clock")
        laps[name] = runs
        reviews[name] = doc.get("lap_reviews", {}).get(src.fingerprint, {})
        manual[name] = {l.number for l in runs if str(l.number) in overrides or str(l.stint) in corrected}

    if (len(set(captures.values())) < 2 or max(starts)-min(starts) > timedelta(seconds=3)
            or max(captures.values())-min(captures.values()) < timedelta(seconds=5)):
        raise ValueError("Independent race clock confirmation unavailable")
    start = datetime.fromtimestamp(median(t.timestamp() for t in starts), timezone.utc)
    keys = ("offsets","events","exclude_first_after_change","excluded_stints","excluded_teams",
            "excluded_drivers","window_minutes")
    selection = select_laps(laps, reviews=reviews, **{k: opts[k] for k in keys if k in opts})
    # The countdown starts before the first timing-line passage. Cumulative
    # lap times and the last observed passage bound the unknown delay.
    margins = {}
    for name, run in laps.items():
        total = sum(l.time_ms for l in run) + int(opts.get("offsets", {}).get(name, 0)*1000)
        slack = captures[name] - start - timedelta(milliseconds=total)
        if not timedelta(seconds=-3) <= slack <= timedelta(seconds=120):
            raise ValueError("Team elapsed time inconsistent with MHT")
        margins[name] = max(slack, timedelta())
    result = []
    known = datetime.now(timezone.utc).isoformat()
    for d in selection.decisions:
        l, name = d.lap, d.team
        early = start + timedelta(milliseconds=d.end_ms)
        a = _hour(early - timedelta(seconds=3))
        b = _hour(early + margins[name] + timedelta(seconds=3))
        previous = laps[name][l.number-2] if l.number > 1 else None
        result.append(dict(run_id=str(teams[name].number), team=name, lap_number=l.number,
                           duration_ms=l.time_ms, sector1_ms=l.sector1_ms, sector2_ms=l.sector2_ms,
                           observed_at=captures[name].isoformat(), known_at=known,
                           passed_at=None, weather_hour=a if a == b else None,
                           timing_quality="hour_only" if a == b else "hour_boundary",
                           driver=l.driver, kart=str(l.kart) if l.kart is not None else None,
                           kart_source="offline_rotation", stint=l.stint, kind=l.kind,
                           pit=l.kind in ("pit","change") or bool(previous and previous.kind=="change"),
                           manual=l.number in manual[name], review=d.review,
                           exclusion_reasons=list(d.reasons),
                           status="excluded" if l.kind == "normal" and not d.eligible else "observed"))
    eid = f"top1karting-{start.date()}"
    return [dict(session_id=eid+"-4h", event_id=eid, name=doc["event_name"], stage="race",
                 started_at=start.isoformat(), ended_at=None, status="partial",
                 last_seen_at=max(captures.values()).isoformat(), source="offline_mht",
                 boundary_quality="mht_countdown", laps=result,
                 expected_counts={str(teams[n].number):len(r) for n,r in laps.items()})]
