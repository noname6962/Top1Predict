from __future__ import annotations

import base64
from email import policy
from email.parser import BytesParser
import re

from lxml import html

from analysis_core.models import Lap, Source
from analysis_core.diagnostics import COMPLETENESS_INFO

MAX_BYTES = 30 * 1024 * 1024


def parse_time(value: str) -> int | None:
    value = value.strip().replace(",", ".")
    if not value or value in {"-", "—"}:
        return None
    if not re.fullmatch(r"(?:\d+:)?\d+(?:\.\d{1,3})?", value):
        raise ValueError(f"Nieprawidłowy czas: {value}")
    parts = value.split(":")
    seconds = float(parts[-1]) + (int(parts[0]) * 60 if len(parts) == 2 else 0)
    return round(seconds * 1000)


def cells(row):
    return [" ".join(c.text_content().split()) for c in row.xpath("./th|./td")]


def field(root, label):
    for node in root.xpath("//*[normalize-space(text())=$label]", label=label):
        parent = node.getparent()
        if parent is not None:
            value = " ".join(parent.text_content().split())
            if value.startswith(label):
                return value[len(label):].strip()
    return ""


def parse_mht(name: str, data: bytes) -> Source:
    if len(data) > MAX_BYTES:
        raise ValueError("Plik przekracza limit 30 MB.")
    msg = BytesParser(policy=policy.default).parsebytes(data)
    parts = [p for p in msg.walk() if p.get_content_type() == "text/html"]
    if not parts:
        raise ValueError("Brak dokumentu HTML w pliku MHT.")
    warnings = []
    candidates = []
    for part in parts:
        raw = part.get_payload(decode=True)
        if not raw:
            continue
        try:
            doc = html.fromstring(raw)
        except (ValueError, TypeError) as exc:
            warnings.append(f"Nie udało się odczytać części HTML: {exc}")
            continue
        tables = []
        for table in doc.xpath("//table"):
            rows = table.xpath(".//tr")
            if not rows:
                continue
            header = [x.casefold() for x in cells(rows[0])]
            if all(x in header for x in ("#", "driver", "lap time")):
                indices = {k: header.index(k) for k in ("#", "driver", "lap time")}
                indices.update({k: header.index(k) for k in ("s1", "s2") if k in header})
                parsed = {}
                errors = []
                information = []
                for row in rows[1:]:
                    values = cells(row)
                    if not values:
                        continue
                    try:
                        number = int(values[indices["#"]])
                        driver = values[indices["driver"]].strip()
                        time = parse_time(values[indices["lap time"]])
                        if number <= 0 or not driver or time is None or time <= 0:
                            raise ValueError("brak numeru, kierowcy lub czasu")
                        sectors = []
                        for sector in ("s1", "s2"):
                            try:
                                val = parse_time(values[indices[sector]]) if sector in indices else None
                                if val is not None and (val < 0 or val > time):
                                    raise ValueError("czas sektora poza zakresem")
                            except (ValueError, IndexError):
                                information.append(f"Okrążenie {number}: niepoprawny sektor {sector.upper()}; czas okrążenia zachowano. Analiza tempa wykorzystuje czas całego okrążenia.")
                                val = None
                            sectors.append(val)
                        lap = Lap(number, driver, time, *sectors)
                        if number in parsed:
                            errors.append(f"Powtórzony numer okrążenia {number} w tabeli.")
                        else:
                            parsed[number] = lap
                    except (ValueError, IndexError) as exc:
                        errors.append(f"Niepoprawny wiersz {values[:5]}: {exc}")
                if parsed:
                    tables.append((parsed, errors, information))
        if tables:
            # Te same widoki responsywne bywają powtórzone. Rozbieżności nie są scalane po cichu.
            chosen, errors, information = max(tables, key=lambda x: len(x[0]))
            for other, _, _ in tables:
                if set(chosen) != set(other):
                    errors.append("Kopie tabel zawierają różne numery okrążeń; użyto najpełniejszej tabeli.")
                for number in set(chosen) & set(other):
                    if chosen[number] != other[number]:
                        errors.append(f"Kopie tabel różnią się na okrążeniu {number}.")
                        break
            team_name = field(doc, "Team:")
            total = field(doc, "Total Laps:")
            laps = sorted(chosen.values(), key=lambda l: l.number)
            if total:
                match = re.search(r"\d+", total)
                if match and int(match.group()) != len(laps):
                    errors.append(f"Podsumowanie: {match.group()} okrążeń, tabela: {len(laps)}.")
            if laps[0].number != 1 or len(laps) != laps[-1].number:
                errors.append("Numery okrążeń nie tworzą pełnego ciągu od 1.")
            # Kontrola sumy okrążeń w podsumowaniu kierowców.
            for table in doc.xpath("//table"):
                rows = table.xpath(".//tr")
                if not rows: continue
                h = [x.casefold() for x in cells(rows[0])]
                if all(x in h for x in ("driver", "stints", "laps")):
                    try:
                        total_driver = sum(int(cells(row)[h.index("laps")]) for row in rows[1:] if cells(row))
                        if total_driver != len(laps):
                            errors.append(f"Podsumowanie kierowców: {total_driver} okrążeń, tabela: {len(laps)}.")
                    except (ValueError, IndexError):
                        pass
                    break
            information.append(COMPLETENESS_INFO)
            candidates.append(Source(name, team_name, laps, list(dict.fromkeys(warnings + errors)), base64.b64encode(data).decode("ascii"), list(dict.fromkeys(information))))
    if not candidates:
        raise ValueError("Nie znaleziono tabeli okrążeń z kolumnami #, Driver i Lap Time.")
    return max(candidates, key=lambda x: len(x.laps))
