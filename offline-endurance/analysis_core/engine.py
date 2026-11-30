from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from statistics import median, mean

from .models import Lap, Settings


def classify(laps: list[Lap], settings: Settings, overrides: dict | None = None):
    """Klasyfikacja i stinty; zwraca nowe obiekty, nigdy nie modyfikuje źródeł."""
    overrides = overrides or {}
    ordered = [replace(lap) for lap in sorted(laps, key=lambda x: x.number)]
    if not ordered:
        return ordered, []
    for lap in ordered:
        override = overrides.get(str(lap.number), {})
        if "driver" in override:
            lap.driver = override["driver"]
    normal_candidates = sorted(l.time_ms for l in ordered)
    global_base = median(normal_candidates[:max(1, int(len(normal_candidates) * .8))])
    for i, lap in enumerate(ordered):
        nearby = [x.time_ms for x in ordered[max(0, i-10):i+11]
                  if x is not lap and global_base - 5000 <= x.time_ms <= global_base + 8000]
        base = round(median(nearby)) if len(nearby) >= 3 else round(global_base)
        delta = lap.time_ms - base
        lap.baseline_ms = base
        next_driver = i + 1 < len(ordered) and ordered[i+1].driver != lap.driver
        if settings.change_min_ms <= delta <= settings.change_max_ms:
            lap.kind = "change"
            lap.confidence = "wysoka" if next_driver else "do sprawdzenia"
        elif settings.pit_min_ms <= delta < settings.pit_max_ms:
            lap.kind = "pit"
            lap.confidence = "do sprawdzenia"
        elif delta >= settings.pit_min_ms or delta < -5000:
            lap.kind = "suspicious"
            lap.confidence = "do sprawdzenia"
        else:
            lap.kind = "normal"
            lap.confidence = ""
        override = overrides.get(str(lap.number), {})
        if next_driver and lap.kind != "change" and "kind" not in override:
            if delta >= settings.pit_min_ms:
                # Zmiana nazwiska jest niezależnym sygnałem nawet poza zakresem czasu zmiany.
                lap.kind = "change"
                lap.confidence = "do sprawdzenia"
            lap.note = "Zmiana kierowcy wskazuje granicę stintu; czas zmiany jest nietypowy — sprawdź."
        if "kind" in override:
            lap.kind = override["kind"]
            lap.confidence = "ręczna"
            if next_driver and lap.kind != "change":
                lap.note = "Zmiana kierowcy wskazuje granicę stintu mimo ręcznej klasyfikacji okrążenia."
        if lap.number == 1 and lap.kind == "normal" and "kind" not in override:
            lap.kind = "start"
    stint = 1
    for i, lap in enumerate(ordered):
        override = overrides.get(str(lap.number), {})
        if "stint" in override:
            stint = int(override["stint"])
        lap.stint = stint
        next_driver = i + 1 < len(ordered) and ordered[i+1].driver != lap.driver
        if lap.kind == "change" or next_driver:
            stint += 1
    warnings = []
    warnings.extend(f"Okrążenie {l.number}: {l.note}" for l in ordered if l.note)
    return ordered, warnings


def assign_karts(laps: list[Lap], karts: list[int | None], overrides: dict | None = None):
    overrides = overrides or {}
    for lap in laps:
        lap.kart = karts[lap.stint - 1] if lap.stint and 0 < lap.stint <= len(karts) else None
        override = overrides.get(str(lap.number), {})
        if "kart" in override:
            lap.kart = override["kart"]
    warnings = []
    count = max((l.stint or 0 for l in laps), default=0)
    if count != len(karts):
        warnings.append(f"Wykryto {count} stintów, a lista gokartów ma {len(karts)} pozycji; sprawdź granice.")
    if any(l.kart is None for l in laps):
        warnings.append("Część okrążeń nie ma ustalonego gokarta.")
    return warnings


def metrics(laps: list[Lap], min_laps=5):
    valid = [l.time_ms for l in laps if l.kind == "normal"]
    if not valid:
        return {"laps": len(laps), "valid": 0, "best": None, "median": None, "mean": None, "iqr": None, "enough": False}
    values = sorted(valid)
    # Interpolowany percentyl jest dobrze określony także dla małych próbek.
    def percentile(p):
        x = (len(values)-1)*p
        lo = int(x); hi = min(lo+1, len(values)-1)
        return values[lo] + (values[hi]-values[lo])*(x-lo)
    return {"laps": len(laps), "valid": len(valid), "best": min(valid),
            "median": round(median(valid)), "mean": round(mean(valid)),
            "iqr": round(percentile(.75)-percentile(.25)), "enough": len(valid) >= min_laps}


def grouped(team_laps, dimension, min_laps=5):
    groups = defaultdict(list)
    contexts = defaultdict(list)
    for team, laps in team_laps.items():
        for lap in laps:
            if dimension == "driver": key = (lap.driver,)
            elif dimension == "stint": key = (team, lap.stint, lap.driver, lap.kart)
            elif dimension == "kart": key = (lap.kart,)
            else: raise ValueError(dimension)
            groups[key].append(lap)
            contexts[key].append((team, lap))
    results = []
    for key, items in sorted(groups.items(), key=lambda item: str(item[0])):
        summary = metrics(items, min_laps)
        entries = contexts[key]
        summary.update({"stints": len({(team, lap.stint) for team, lap in entries if lap.stint is not None}),
                        "drivers": len({lap.driver for _, lap in entries}),
                        "karts": sorted({lap.kart for _, lap in entries if lap.kart is not None}),
                        "first": min(lap.number for _, lap in entries),
                        "last": max(lap.number for _, lap in entries)})
        results.append((key, summary))
    return results
