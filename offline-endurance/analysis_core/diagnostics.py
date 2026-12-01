"""Podział komunikatów z importu, również dla starszych zapisanych wydarzeń."""

from collections import Counter
import re

from .models import Source

COMPLETENESS_INFO = (
    "Kompletność zapisu MHT nie jest automatycznie potwierdzana. "
    "Różnice liczby okrążeń między zespołami są normalne, np. po zdublowaniu."
)


def source_diagnostics(source: Source) -> tuple[list[str], list[str]]:
    warnings = []
    information = list(source.information)
    for message in source.warnings:
        # Migracja komunikatów z wydarzeń zapisanych przed podziałem na kategorie.
        if "niepoprawny sektor" in message:
            information.append(message + " Analiza tempa wykorzystuje czas całego okrążenia.")
        elif message.startswith("Sprawdź, czy zapis MHT pochodzi z końca wyścigu"):
            information.append(COMPLETENESS_INFO)
        else:
            warnings.append(message)
    return list(dict.fromkeys(warnings)), list(dict.fromkeys(information))


def import_summary(sources):
    differences = Counter()
    other = 0
    for source in sources:
        warnings, _ = source_diagnostics(source)
        for warning in warnings:
            match = re.fullmatch(r"Podsumowanie kierowców: (\d+) okrążeń, tabela: (\d+)\.", warning)
            if match:
                differences[int(match[1]) - int(match[2])] += 1
            else:
                other += 1
    parts = [f"{count} z {len(sources)} plików: suma kierowców minus tabela okrążeń = {delta:+d} okr."
             for delta, count in sorted(differences.items())]
    if other:
        parts.append(f"Inne uwagi importu: {other}")
    return "  ·  ".join(parts)
