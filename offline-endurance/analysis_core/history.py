"""Niezależne analizy zapisanych wydarzeń, bez automatycznego łączenia tożsamości."""
from __future__ import annotations

from .engine import assign_karts, classify
from .ballast import BallastRule
from .models import Settings, Source, Team
from .performance import analyze
from .rotation import reconstruct


def analyze_document(document):
    teams = [Team(**t) for t in document["teams"]]
    rotation = reconstruct(teams, document["sequence"])
    by_name = {t.name: t for t in teams}
    settings = Settings(**document.get("settings", {}))
    overrides = document.get("overrides", {})
    kart_overrides = document.get("kart_overrides", {})
    team_laps = {}
    source_names, reviews = {}, {}
    for data, name in zip(document["sources"], document["source_teams"]):
        team = by_name.get(name)
        if team is None: continue
        source = Source.from_dict(data)
        per_lap = overrides.get(str(team.number), {})
        laps, _ = classify(source.laps, settings, per_lap)
        karts = list(rotation.rows[team.number])
        for i, kart in kart_overrides.get(str(team.number), {}).items():
            if 0 <= int(i)-1 < len(karts): karts[int(i)-1] = kart
        assign_karts(laps, karts, per_lap)
        team_laps[name] = laps
        source_names[name] = source.name
        reviews[name] = document.get("lap_reviews", {}).get(source.fingerprint, {})
    options = document.get("analysis_options", {})
    rule = BallastRule.from_rotation(rotation, document.get("ballast_overrides", {})) if document.get("endurance", True) else None
    return analyze(team_laps, ballast_rule=rule, apply_ballast=options.get("apply_ballast", True),
                   window_minutes=options.get("window_minutes", 5), offsets=options.get("offsets", {}),
                   events=options.get("events", []), exclude_first_after_change=options.get("exclude_first_after_change", False),
                   excluded_stints=options.get("excluded_stints", []),
                   excluded_teams=options.get("excluded_teams", []), excluded_drivers=options.get("excluded_drivers", []),
                   reviews=reviews, sources=source_names, all_stints=options.get("all_stints", True))
