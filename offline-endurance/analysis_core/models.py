from __future__ import annotations

from dataclasses import asdict, dataclass, field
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
