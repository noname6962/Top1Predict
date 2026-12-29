"""One adapter shared by Streamlit, the desktop window and reproducible reports."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median
from analysis_core.weather_model import fit_weather
from .meteo import by_hour, hour, utc
from .store import read_laps, read_weather
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def local_time(value):
    instant=utc(value)
    try:
        zone=ZoneInfo("Europe/Warsaw")
    except ZoneInfoNotFoundError:
        # Windows without tzdata. Both archived events are in standard time.
        if instant.month not in (1,2,11,12):
            return instant.strftime("%Y-%m-%d %H:%M UTC")
        zone=timezone(timedelta(hours=1))
    return instant.astimezone(zone).strftime("%Y-%m-%d %H:%M PL")


def _hour(lap):
    if lap.get("timing_quality") in ("hour_boundary","interrupted_clock"):
        return None
    t=lap.get("passed_at") or lap.get("weather_hour")
    return hour(t) if t else None


def clean(lap):
    return (lap.get("kind")=="normal" and not lap.get("pit") and not lap.get("unlisted_run")
            and lap.get("status")=="observed" and not lap.get("exclusion_reasons")
            and lap.get("review") not in ("excluded","confirmed")
            and bool(lap.get("duration_ms")) and bool(lap.get("driver")) and bool(lap.get("kart")))


def stint_rows(laps, weather):
    """IDs reconstructed from labels are local to the same event and team.
    Cross-day pooling requires verified IDs. Never blend hall and outside scales.
    """
    groups=defaultdict(list)
    for l in laps:
        if not clean(l):
            continue
        e=l["event_id"]
        driver=l.get("driver_id") or f"{e}:{l['team']}:{l['driver']}"
        kart=l.get("kart_id") or f"{e}:kart:{l['kart']}"
        groups[l["session_id"],l["run_id"],l["stint"],driver,kart].append(l)
    for (sid,run,stint,driver,kart), group in groups.items():
        first=group[0]
        # Robust guard for traffic, yellow flags and isolated unusually short laps.
        centre=median(x["duration_ms"] for x in group)
        mad=median(abs(x["duration_ms"]-centre) for x in group)
        rows=[x for x in group if abs(x["duration_ms"]-centre)<=max(600,4.5*mad)]
        if len(rows)<2:
            continue
        total=sum(x["duration_ms"] for x in rows)
        by_scale=defaultdict(list)
        for l in rows:
            w=weather.get(_hour(l))
            if w:
                by_scale[w["scale"]].append((l["duration_ms"],w))
        weighted=max(by_scale.values(),key=lambda g:sum(v for v,_ in g),default=[])
        weight=sum(v for v,_ in weighted)
        def avg(k):
            return sum(v*w[k] for v,w in weighted)/weight if weight>=total*.8 else None
        stage="race" if first["stage"]=="restart" else first["stage"]
        start=first.get("passed_at")
        start=(utc(start)-timedelta(milliseconds=first["duration_ms"])).isoformat() if start else first["started_at"]
        yield dict(event_id=first["event_id"],session_id=sid,stage=stage,stint=stint,run_id=run,
                   driver_id=driver,kart_id=kart,driver=first["driver"],kart=first["kart"],
                   team=first["team"],laps_used=len(rows),started_at=start,
                   pace_ms=median(x["duration_ms"]-x.get("ballast_ms",0) for x in rows),
                   temp_c=avg("temp_c"),rh_pct=avg("rh_pct"),coverage=weight/total,
                   scale=weighted[0][1]["scale"] if weighted else None,
                   available_at=max(utc(x.get("known_at") or x["observed_at"]) for x in rows).isoformat(),
                   identity_known_at=max(utc(x.get("identity_known_at") or x.get("known_at") or x["observed_at"]) for x in rows).isoformat(),
                   weather_available_at=max((w["available_at"] for v,w in weighted),default=None))


def forecast(laps, records, *, as_of, temp_c=None, rh_pct=None, apply_weather=True):
    cutoff=utc(as_of)
    wx=by_hour(records,cutoff)
    sessions=defaultdict(list)
    for l in laps:
        if utc(l.get("known_at") or l["observed_at"])<=cutoff and utc(l["started_at"])<=cutoff:
            sessions[l["session_id"]].append(l)
    summary=[]
    matched=set()
    for group in sessions.values():
        first=group[0]
        keys=[_hour(x) for x in group if not x.get("unlisted_run")]
        matched.update(k for k in keys if k in wx)
        summary.append({"sesja":first["name"],"okrążenia":len(keys),"pogoda":sum(k in wx for k in keys),
                        "czyste":sum(clean(l) for l in group),"osobno":len(group)-len(keys)})
    hourly=[dict(godzina=local_time(key),temp_c=round(wx[key]["temp_c"],2),
                 rh_pct=round(wx[key]["rh_pct"],1), źródło=wx[key]["kind"]+" · "+wx[key]["station"])
            for key in sorted(matched)]
    target=wx.get(max(matched),{}) if matched else {}
    if (temp_c is None)!=(rh_pct is None):
        raise ValueError("Podaj obie wartości pogody.")
    if temp_c is None:
        temp_c,rh_pct=target.get("temp_c"),target.get("rh_pct")
    scale=target.get("scale","outdoor")
    stints=list(stint_rows((l for group in sessions.values() for l in group),wx))
    for s in stints:
        if s["scale"]!=scale:
            s.update(temp_c=None,rh_pct=None)
    model=fit_weather(stints,as_of=cutoff)
    combos=Counter((s["stage"],s["driver_id"],s["kart_id"]) for s in stints)
    predictions=[]
    for s in reversed(stints):
        key=s["stage"],s["driver_id"],s["kart_id"]
        if not combos[key]:
            continue
        pred=model.predict(stage=key[0],driver_id=key[1],kart_id=key[2],
                           temp_c=temp_c,rh_pct=rh_pct,apply_weather=apply_weather)
        if pred["pace_ms"] is None:
            continue
        def sec(k):
            return round(pred[k]/1000,3) if pred[k] is not None else None
        predictions.append(dict(data=s["event_id"][-10:],etap=key[0],kierowca=s["driver"],gokart=s["kart"],
               tempo_s=sec("pace_ms"),korekta_s=sec("correction_ms"),tor_s=sec("common_ms"),
               efekt_kierowcy_s=sec("driver_effect_ms"),efekt_gokarta_s=sec("kart_effect_ms"),
               kierowca_s=sec("driver_ms"),gokart_s=sec("kart_ms"),MAE_s=sec("uncertainty_ms"),
               tryb=pred["mode"],stinty=combos[key]))
        combos[key]=0
    source="hala" if scale=="indoor" else "pogoda zewnętrzna jako przybliżenie"
    status="Aktywna korekta" if any(r["tryb"]=="weather" for r in predictions) else "Tempo bazowe bez korekty"
    label=f"{temp_c:.1f}°C, {rh_pct:.0f}%" if temp_c is not None else "brak danych"
    return dict(summary=summary,hourly=hourly,predictions=predictions,validation=model.validation,
                mode=f"{status} · {source} · {label}. Prognozy dla zaobserwowanych par. "
                     "Bez potwierdzonych ID nazwiska i numery są porównywane tylko w obrębie rundy.",
                stints=stints)


def dashboard(path, *, as_of=None, temp_c=None, rh_pct=None, apply_weather=True):
    ts=utc(as_of or datetime.now(timezone.utc)).isoformat()
    return forecast(read_laps(path,ts),read_weather(path,ts),as_of=ts,temp_c=temp_c,
                    rh_pct=rh_pct,apply_weather=apply_weather)
