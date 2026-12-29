"""Hourly external weather. Halls use separate observations or paired calibration."""
import json
from datetime import datetime, timezone, timedelta
from statistics import median
from urllib.parse import urlencode
from urllib.request import urlopen

STATION = "TOP1 Wrocław 51.09725,16.93029"
SOURCE = "https://api.open-meteo.com/v1/forecast"
STATION_URL = "https://www.timeanddate.com/weather/poland/wroclaw/historic?hd=20261228"


def utc(t):
    dt = datetime.fromisoformat(t) if isinstance(t, str) else t
    if dt.tzinfo is None:
        raise ValueError("Missing UTC offset")
    return dt.astimezone(timezone.utc)


def hour(t):
    return utc(t).replace(minute=0, second=0, microsecond=0).isoformat()


def fetch_weather(day):
    """Query in UTC, including the preceding day for local midnight, also on DST days."""
    base = datetime.fromisoformat(day)
    url = SOURCE + '?' + urlencode(dict(latitude=51.09725, longitude=16.93029,
        hourly="temperature_2m,relative_humidity_2m", timezone="UTC", end_date=day,
        start_date=str((base-timedelta(days=1)).date())))
    with urlopen(url, timeout=12) as res:
        data = json.loads(res.read(256000))
    if data["utc_offset_seconds"] != 0:
        raise ValueError("Time zone mismatch")
    p = data["hourly"]
    return samples([(utc(t+"+00:00"),a,b) for t,a,b in zip(p["time"],p["temperature_2m"],
                  p["relative_humidity_2m"],strict=True) if a is not None and b is not None],
                  datetime.now(timezone.utc))


def samples(rows, available):
    return [dict(station=STATION, source=SOURCE, kind="model", valid_at=utc(t).isoformat(),
                 temp_c=a, rh_pct=b, available_at=utc(available).isoformat()) for t,a,b in rows]


def weather28():
    # Open-Meteo, 28 Dec 2026 23:03 CET, Europe/Warsaw UTC+1. Keep input separate
    # from station observations. Grid centre 51.09514 N, 16.935682 E.
    t = [0.9,1.4,2.3,2.6,2.6,2.8,2.8,3.4,4.0,4.2,4.3,4.6,5.0,6.0,7.3,7.2,7.5,7.3,7.0,6.7,6.6,6.5,6.5,6.2]
    h = [89,88,86,87,88,87,87,82,80,81,82,84,85,86,87,90,89,85,81,84,85,85,83,86]
    start = utc("2026-12-28T00:00:00+01:00")
    grid = samples([(start+timedelta(hours=i),a,b) for i,(a,b) in enumerate(zip(t,h,strict=True))],
                   "2026-12-28T22:04:00+00:00")
    # Full hours 12-17 CET. These observations were retrieved the following day.
    # The earlier forecast remains available to a point-in-time replay.
    obs = [(5,93), (7,87), (8,87), (8,87), (8,87), (7,87)]
    return grid + [dict(station="Wrocław II · CustomWeather", source=STATION_URL,
                        valid_at=(start+timedelta(hours=i)).isoformat(),kind="station",
                        available_at="2026-12-29T10:54:00+00:00",temp_c=a,rh_pct=b)
                   for i,(a,b) in enumerate(obs,12)]


def by_hour(records, as_of):
    """Prefer a direct hall reading. Fit offsets separately from paired, earlier hours.
    Require pairs across days. Never overwrite the raw outdoor or indoor series.
    """
    ceiling = utc(as_of)
    inside, outside = {}, {}
    for w in sorted(records, key=lambda x: (x['kind']=='station', utc(x['available_at']))):
        if utc(w['available_at']) > ceiling or None in (w['temp_c'],w['rh_pct']):
            continue
        target = inside if w['kind']=='indoor' else outside
        target[hour(w['valid_at'])] = w
    result = {}
    pairs = []
    for key in sorted(inside.keys() | outside.keys()):
        if key in inside:
            result[key] = dict(inside[key], scale="indoor")
            if key in outside:
                pairs.append((key,inside[key],outside[key]))
        elif len(pairs) >= 6 and len({p[0][:10] for p in pairs}) >= 3:
            w = outside[key]
            def offset(field):
                return median(a[field]-b[field] for _,a,b in pairs)
            result[key] = dict(w, kind="calibrated", scale="indoor",
                temp_c=w['temp_c']+offset('temp_c'), rh_pct=max(0,min(100,w['rh_pct']+offset('rh_pct'))),
                available_at=max(utc(x['available_at']) for x in
                    [w]+[v for _,a,b in pairs for v in (a,b)]).isoformat())
        else:
            result[key] = dict(outside[key], scale="outdoor")
    return result
