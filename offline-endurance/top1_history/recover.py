"""Merge optional RaceFacer profile results with the shared checkpoint."""
from datetime import timedelta
import json
from pathlib import Path
from .round28 import sessions28
from .meteo import samples, weather28, utc
from .store import import_day
from .importer import load_sessions


def november_weather():
    # Open-Meteo forecast API for TOP1 using local Polish time.
    start = utc("2026-11-30T00:00:00+01:00")
    temps = [-5.2,-5.3,-5.7,-5.5,-5.5,-5.3,-4.7,-4.1,-4.1,-3.5,-2.3,-0.9,0.6,1.3,1.4,1.1,0.5,0.4,-0.1,-0.6,-1.2,-1.5,-1.7,-1.6]
    rhs = [77,77,77,78,80,81,80,79,81,79,77,75,70,69,72,74,75,76,78,80,83,85,86,86]
    return samples([(start+timedelta(hours=i),a,b) for i,(a,b) in enumerate(zip(temps,rhs,strict=True))],
                   '2026-12-28T22:10:00Z')


def add_profile(sessions, p):
    second = sessions[0]
    target, = [l for l in second['laps'] if l['driver']==p['driver']]
    series = p['practice_2']
    if (target['duration_ms']!=series[-1][0] or target['lap_number']!=len(series)+1
        or min(x[0] for x in series)!=37284):
        raise ValueError("The live passing and profile are not aligned")
    # The profile excludes a timing-line crossing from numbered full laps.
    # Preserve BOTH number systems. Never import 'return to pits' as a time.
    def convert(base, readings, shift):
        for i,(ms,s1) in enumerate(readings,1):
            yield dict(base,lap_number=i+shift,profile_number=i,duration_ms=ms,
                       sector1_ms=s1,sector2_ms=ms-s1,kind='start' if i==1 else
                       'suspicious' if ms>=45000 else 'normal',profile_source=p['source'])
    second['laps'].remove(target)
    second['laps'].extend(convert(target,series,1))
    second['profile_id']=p['session_2']
    base=dict(target,run_id="profile-1",source_run_id="profile-1",kart=None,
              weather_hour="2026-12-28T11:00:00+00:00",timing_quality="scheduled_hour")
    first=dict(session_id=p['session_1'],event_id=second['event_id'],name="TRENING 1",stage="practice",
               boundary_quality="scheduled_hour",started_at=base['weather_hour'],ended_at=None,
               source=p['source'],standings=p['results_1'],laps=list(convert(base,p['practice_1'],0)))
    # An hour bucket, not a measured start. Store standings separately from lap times.
    return [first]+sessions


def prepare(checkpoint,profile=None):
    rows=sessions28(checkpoint)
    data=json.loads(Path(checkpoint).read_text(encoding="utf-8-sig"))
    for s,h in zip(rows,data,strict=True):
        s['standings']=[[r['team'],r['count'],r['best']] for r in h['board']['rows']]
    if profile:
        rows=add_profile(rows,json.loads(Path(profile).read_text(encoding="utf-8-sig")))
    return rows


def identify(sessions, confirmations):
    """Resolve cross-round identities only for explicitly confirmed stints."""
    groups = {}
    for session in sessions:
        for lap in session["laps"]:
            key = session["session_id"], str(lap["run_id"]), lap["stint"]
            groups.setdefault(key, []).append(lap)
    used = set()
    for row in confirmations:
        key = row["session_id"], str(row["run_id"]), row["stint"]
        if key in used or key not in groups:
            raise ValueError(f"Unknown or duplicate assignment {key}")
        used.add(key)
        known = utc(row["known_at"])
        targets = [l for l in groups[key] if not l.get("pit") and not l.get("unlisted_run")]
        pairs = {(l["driver"],str(l["kart"])) for l in targets}
        if not row.get("driver") or not row.get("kart") or pairs != {(row["driver"],str(row["kart"]))}:
            raise ValueError(f"Ambiguous or mismatched assignment {key}")
        if not all(isinstance(row.get(k),str) and row[k].strip() for k in ("driver_id","kart_id")):
            raise ValueError("Both verified IDs are required")
        for lap in targets:
            lap.update(driver_id=row["driver_id"].strip(),kart_id=row["kart_id"].strip(),
                       identity_known_at=known.isoformat(),
                       known_at=max(known,utc(lap.get("known_at",lap["observed_at"]))).isoformat())


def main():
    import argparse
    parser=argparse.ArgumentParser(description="TOP1 — odzyskiwanie pomiarów")
    parser.add_argument("--db", default="private/top1.sqlite")
    parser.add_argument("--checkpoint", default="private/top1-2026-12-28.json")
    parser.add_argument("--profile",default="private/profile.json")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--extra",action="append",default=[])
    parser.add_argument("--weather",type=Path,help="Lista pomiarów JSON, np. z hali")
    parser.add_argument("--ids",type=Path,help="Potwierdzone tożsamości kierowców i gokartów według stintów")
    args=parser.parse_args()
    sessions=prepare(args.checkpoint,args.profile if Path(args.profile).exists() else None)
    weather=weather28()
    if args.previous:
        from .offline import offline_sessions
        sessions=offline_sessions(args.previous)+sessions
        weather+=november_weather()
    if args.weather:
        weather+=json.loads(args.weather.read_text(encoding='utf-8-sig'))
    if args.extra:
        from .importer import reconcile_sessions
        sessions=reconcile_sessions(sessions+[s for p in args.extra for s in load_sessions(p)])
    if args.ids:
        identify(sessions,json.loads(args.ids.read_text(encoding="utf-8-sig")))
    print(import_day(args.db,sessions,weather))


if __name__=="__main__":
    main()
