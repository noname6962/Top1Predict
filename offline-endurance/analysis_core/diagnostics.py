"""Podział komunikatów z importu, również dla starszych zapisanych wydarzeń."""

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
