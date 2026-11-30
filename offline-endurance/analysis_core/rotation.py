from __future__ import annotations

from dataclasses import dataclass

from .models import Team


class InputError(ValueError):
    pass


@dataclass
class Rotation:
    reference: Team
    teams: list[Team]
    stints: int
    rows: dict[int, list[int | None]]
    spare_last: int | None
    warnings: list[str]


def reconstruct(teams: list[Team], sequence: list[int]) -> Rotation:
    if not teams:
        raise InputError("Dodaj przynajmniej jeden zespół.")
    if any(not t.name.strip() or t.number <= 0 or t.last_kart <= 0 for t in teams):
        raise InputError("Każdy zespół musi mieć nazwę oraz dodatnie numery zespołu i gokarta.")
    if len({t.number for t in teams}) != len(teams):
        raise InputError("Numery zespołów muszą być unikalne.")
    if len({t.last_kart for t in teams}) != len(teams):
        raise InputError("Gokarty z ostatniego stintu muszą być unikalne.")
    if len({t.name.strip().casefold() for t in teams}) != len(teams):
        raise InputError("Nazwy zespołów muszą być unikalne.")
    if not sequence or any(k <= 0 for k in sequence):
        raise InputError("Wpisz dodatnie numery gokartów kolejnych stintów.")
    teams = sorted(teams, key=lambda x: x.number)
    matches = [t for t in teams if t.last_kart == sequence[-1]]
    if len(matches) != 1:
        raise InputError("Ostatni gokart z listy nie wskazuje jednoznacznie zespołu.")
    ref = matches[0]
    n = len(teams)
    position = teams.index(ref) + 1
    final = [None] + [t.last_kart for t in teams]
    for i, kart in enumerate(sequence):
        final_pos = (position + len(sequence) - 1 - i) % (n + 1)
        if final[final_pos] is not None and final[final_pos] != kart:
            raise InputError(f"Stint {i + 1}: wpisano gokart {kart}, lecz rotacja wskazuje {final[final_pos]}.")
        final[final_pos] = kart
    known = [x for x in final if x is not None]
    if len(set(known)) != len(known):
        raise InputError("Lista oznacza, że ten sam gokart zajmuje dwie pozycje w rotacji.")
    rows = {team.number: [final[(pos + len(sequence) - 1 - i) % (n + 1)]
                         for i in range(len(sequence))]
            for pos, team in enumerate(teams, 1)}
    warnings = [] if final[0] is not None else ["Nie udało się ustalić zapasowego gokarta; część przypisań jest nieznana."]
    return Rotation(ref, teams, len(sequence), rows, final[0], warnings)
