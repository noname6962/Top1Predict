from __future__ import annotations

from dataclasses import asdict, dataclass, field
from functools import cached_property
import hashlib
import json
from typing import Optional


@dataclass
class Team:
    name: str
    number: int
    last_kart: int


@dataclass
class Lap:
    number: int
    driver: str
    time_ms: int
    sector1_ms: Optional[int] = None
    sector2_ms: Optional[int] = None
    kind: str = "normal"
    confidence: str = ""
    stint: Optional[int] = None
    kart: Optional[int] = None
    baseline_ms: Optional[int] = None
    note: str = ""


@dataclass
class Source:
    name: str
    team_name: str
    laps: list[Lap]
    warnings: list[str] = field(default_factory=list)
    content_b64: str = ""
    information: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data):
        return cls(data.get("name", ""), data.get("team_name", ""),
                   [Lap(**row) for row in data["laps"]], data.get("warnings", []),
                   data.get("content_b64", ""), data.get("information", []))

    @cached_property
    def fingerprint(self):
        # Adnotacja odnosi się do oryginalnego pomiaru także po zmianie nazwy pliku.
        original = self.content_b64 or json.dumps(
            [(l.number, l.driver, l.time_ms, l.sector1_ms, l.sector2_ms) for l in self.laps],
            ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(original.encode("utf-8")).hexdigest()


@dataclass
class Settings:
    pit_min_ms: int = 10000
    pit_max_ms: int = 25000
    change_min_ms: int = 25000
    change_max_ms: int = 45000
    min_pits: int = 4  # Zgodność z wcześniej zapisanymi wydarzeniami; bez walidacji liczby pitów.
    min_laps: int = 5


def as_dict(obj):
    return asdict(obj)
