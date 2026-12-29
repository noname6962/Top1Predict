"""TOP1predict / Endurance 4H. Python 3.11+ i Streamlit 1.50+.

Uruchomienie: streamlit run streamlit_app.py
Na Streamlit Community Cloud uruchom live-timing/streamlit_app.py z repozytorium.
Ranking korzysta z offline-endurance/analysis_core i NumPy.
Odczyt działa, gdy jest otwarta karta. Kopia sesji jest lokalna dla instancji.
"""

from __future__ import annotations

import http.client
import json
import math
import re
import ssl
import sys
import threading
import time
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

import streamlit as st
import numpy as np

import session_store
import racefacer_history
import prior_sessions

# The deployed repository has two sibling directories. A desktop checkout
# may already have analysis_core at its root. Never import from a URL.
ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "offline-endurance"
if not (CORE / "analysis_core" / "performance.py").is_file():
    CORE = ROOT
if (CORE / "analysis_core" / "performance.py").is_file() and str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))
try:
    from analysis_core.ballast import BallastRule
    from analysis_core.engine import classify
    from analysis_core.models import Lap, Settings
    from analysis_core.performance import MODEL_VERSION, analyze, comparison_rows
    HAS_CORE = True
except ModuleNotFoundError as exc:
    if exc.name != "analysis_core":
        raise
    HAS_CORE = False


DAY = date(2026, 12, 28)
POLAND = ZoneInfo("Europe/Warsaw")
HOST = "live.racefacer.com"
PATH = "/ajax/live-data?slug=top1karting"
MAX_BYTES = 1_048_576
MAX_ROWS = 80
MAX_LAPS = 800
MAX_SESSIONS = 12
PRACTICE, QUALIFYING, RACE = "Trening", "Kwalifikacje", "Wyścig 4H"
RESUMED = "Wyścig 3H · wznowienie"
RACES = (RACE, RESUMED)
UNKNOWN, OTHER = "Etap nieustalony", "Inna sesja"
AUTO = "Automatycznie"
CHOICES = (AUTO, *(f"Trening {i}/4" for i in range(1, 5)), QUALIFYING, RACE, RESUMED, OTHER)


def local(ts):
    return datetime.fromtimestamp(ts, POLAND)


def plain(value, limit=72):
    """Keep printable names, without markup, control characters or formula prefixes."""
    if type(value) not in (str, int):
        return ""
    value = unicodedata.normalize("NFKC", str(value)[:256])
    value = "".join(c if c.isalnum() or c in " .,'-–—_/#&()" else " " for c in value)
    return " ".join(value.split()).lstrip(" -–—")[:limit]


def fold(value):
    norm = unicodedata.normalize("NFKD", value.casefold().replace("ł", "l").replace("Ł", "L"))
    return "".join(c for c in norm if not unicodedata.combining(c))


def number(v, maximum=1_000_000):
    if isinstance(v, str) and re.fullmatch(r"[0-9]{1,14}", v):
        v = int(v)
    if type(v) is float and v.is_integer() and 0 <= v <= maximum:
        v = int(v)
    return v if type(v) is int and 0 <= v <= maximum else None


def yes(v):
    return v is True or (type(v) is int and v == 1) or v in ("1", "true")


def ident(value):
    if type(value) in (str, int) and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", str(value)):
        return str(value)
    return ""


def lap_ms(row, key):
    raw = number(row.get(key + "_raw"), 3_600_000)
    if raw:
        return raw
    value = row.get(key)
    if type(value) not in (str, int, float):
        return None
    m = re.fullmatch(r"(?:(\d{1,2}):)?(\d{1,3})(?:[.,](\d{1,3}))?", str(value)[:32], re.ASCII)
    if not m or (m[1] and int(m[2]) >= 60):
        return None
    result = (int(m[1] or 0) * 60 + int(m[2])) * 1000 + int((m[3] or "").ljust(3, "0"))
    return result if 0 < result <= 3_600_000 else None


def gap(value):
    if type(value) not in (str, int, float):
        return "—"
    value = str(value).strip()
    if not re.fullmatch(r"[+]?[0-9]{1,4}(?::[0-9]{2}){0,2}(?:[.,][0-9]{1,3})?(?: *(?:laps?|okr\.?|L))?", value, re.I | re.ASCII):
        return "—"
    return value.lstrip("+")


def total_ms(r):
    """RaceFacer cumulative clock, used only to synchronise incomplete recordings."""
    raw = number(r.get("total_time_raw"), 86_400_000)
    if raw:
        return raw
    value = r.get("total_time")
    if not isinstance(value, str):
        return None
    m = re.fullmatch(r"(?:(\d{1,2}):)?(\d{1,3}):([0-5]\d)(?:[.,](\d{1,3}))?", value, re.ASCII)
    if not m:
        return None
    ms = ((int(m[1] or 0) * 60 + int(m[2])) * 60 + int(m[3])) * 1000 + int((m[4] or "").ljust(3, "0"))
    return ms if 0 < ms <= 86_400_000 else None


@dataclass(frozen=True)
class Row:
    uid: str
    position: int | None
    team: str
    driver: str
    kart: str
    count: int | None
    last: int | None
    best: int | None
    s1: int | None
    s2: int | None
    gap: str
    interval: str
    pits: int | None
    in_pit: bool
    penalty: bool
    elapsed_ms: int | None = None
    named_driver: bool = False


@dataclass(frozen=True)
class Board:
    name: str
    uid: str
    kind: str
    ranking: str
    endurance: bool
    minutes: int | None
    remaining: int | None
    stamp: int | None
    status: str
    rows: tuple[Row, ...]


def parse(payload, now):
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise ValueError("data")
    d = payload["data"]
    runs = d.get("runs")
    if not isinstance(runs, list) or len(runs) > MAX_ROWS:
        raise ValueError("runs")
    rows, seen = [], set()
    for r in runs:
        if not isinstance(r, dict):
            raise ValueError("run")
        uid = ident(r.get("id")) or ident(r.get("run_id"))
        if not uid or uid in seen:
            raise ValueError("id")
        seen.add(uid)
        explicit = plain(r.get("current_driver_name")) or plain(r.get("driver_name"))
        team_label = plain(r.get("team_name")) or plain(r.get("team"))
        driver = explicit or plain(r.get("name"))
        if team_label and (not driver or fold(driver) == fold(team_label)):
            first, last = plain(r.get("first_name"), 32), plain(r.get("last_name"), 40)
            if first and last and fold(first + " " + last) != fold(team_label):
                driver = first + " " + last
        team = team_label or driver or "Bez nazwy"
        rows.append(Row(
            uid, number(r.get("pos"), 999) or None, team, driver,
            plain(r.get("kart_number"), 12) or plain(r.get("kart"), 12) or "—",
            number(r.get("total_laps"), MAX_LAPS), lap_ms(r, "last_time"),
            lap_ms(r, "best_time"), lap_ms(r, "s1"), lap_ms(r, "s2"),
            gap(r.get("gap")), gap(r.get("int")), number(r.get("number_of_pits"), 999),
            yes(r.get("in_pit")) or yes(r.get("is_in_pit")), yes(r.get("has_penalty")), total_ms(r),
            bool(driver and ((team_label and fold(driver) != fold(team_label))
                             or (not team_label and explicit))),
        ))
    status = fold(plain(d.get("status_string")))
    if (yes(d.get("is_finished_results")) or status in ("finished", "ended", "complete", "closed")
            or (runs and all(r.get("run_status") == "finished" for r in runs))):
        status = "finished"
    elif re.search("pause|stopped|red.flag|przerw|suspend", status):
        status = "paused"
    elif not rows or re.search("waiting|ready|pending|not.started|scheduled|pre.?start|upcoming", status):
        status = "waiting"
    else:
        status = "active"
    stamp = number(d.get("timestamp"), 9_999_999_999_999)
    if stamp and stamp > 1_000_000_000_000:
        stamp //= 1000
    if stamp and not 1_500_000_000 <= stamp <= now + 90:
        raise ValueError("timestamp")
    remaining = number(d.get("time_left_in_seconds"), 86_400)
    if remaining is None:
        left = d.get("time_left")
        if isinstance(left, str) and re.fullmatch(r"(?:[0-9]{1,2}:)?[0-5][0-9]:[0-5][0-9]", left):
            remaining = sum(int(n) * 60**i for i, n in enumerate(reversed(left.split(":"))))
    name = " · ".join(dict.fromkeys(x for x in (
        plain(d.get("event_name"), 120), plain(d.get("session_name")) or plain(d.get("stage_label")), plain(d.get("sub_track_name"))
    ) if x))
    kind = " ".join(plain(d.get(k), 32) for k in ("type", "session_type", "run_type"))
    return Board(
        name, ident(d.get("race_heat_uuid")) or ident(d.get("session_id")) or ident(d.get("heat_id")), kind,
        fold(plain(d.get("ranking_key"), 40)), yes(d.get("is_endurance")),
        number(d.get("total_laps"), 1440) if d.get("duration_type") == "min" else None,
        remaining, stamp or None, status, tuple(sorted(rows, key=lambda r: r.position or 1000)),
    )


def unique_fields(items):
    out = {}
    for key, value in items:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


def finite_number(token):
    n = float(token)
    if not math.isfinite(n):
        raise ValueError("nonfinite")
    return n


def fetch_board():
    # No URL, headers, query, files or credentials are taken from the visitor.
    # http.client does not follow redirects. TLS verifies certificate and hostname.
    conn = http.client.HTTPSConnection(HOST, timeout=5, context=ssl.create_default_context())
    try:
        conn.request("GET", PATH, headers={
            "User-Agent": "TOP1predict/1.0", "Accept": "application/json",
            "Accept-Encoding": "identity", "Cache-Control": "no-cache",
        })
        with conn.getresponse() as response:
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise ValueError("response")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("encoding")
            if response.length is not None and response.length > MAX_BYTES:
                raise ValueError("size")
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("size")
    finally:
        conn.close()
    packet = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields,
                        parse_float=finite_number, parse_constant=finite_number)
    return parse(packet, time.time())


def phase(board, started, previous=None):
    """Names of individual heats take precedence over the meeting's 4H title."""
    dt = local(started)
    minute = dt.hour * 60 + dt.minute
    today = dt.date() == DAY
    title = fold(board.name + " " + board.kind)
    by_time = bool(re.search("by_time|best|fastest|lap_time", board.ranking))
    by_laps = bool(re.search("position|by_laps|by_distance|by_place|last_passing|by_race", board.ranking))
    four = bool(re.search(r"\b(?:4\s*(?:h(?:ours?)?|godz\w*)|240\s*min\w*)\b", title)) or board.minutes == 240
    long_race = 10_800 < (board.remaining or 0) <= 14_400
    endurance = board.endurance or "endurance" in title or "druzynow" in title
    race = bool(re.search(r"\b(?:wyscig\w*|race|final)\b", title))
    if re.search("final dnia|wynajem|voucher|urodzin|rental|sprint cup", title):
        return OTHER, None, "Nazwa innego przejazdu"
    if re.search(r"\b(?:kwal\w*|qual\w*|czasowk\w*|time trial|super ?pole|q[1-4]?)\b", title):
        return QUALIFYING, None, "Nazwa sesji"
    if re.search(r"\b(?:trening\w*|practi[cs]e|training|warm[ -]?up|rozgrzewk\w*|fp[1-4])\b", title):
        nr = (re.search(r"\b(?:trening\w*|practi[cs]e|training|fp)\s*(?:nr\.?|grupa|gr\.?)?\s*[#./-]?\s*([1-4])\b(?!\s*(?:h|godz|min))", title)
              or re.search(r"\b([1-4])\.?\s+(?:trening|practice)", title))
        return PRACTICE, int(nr[1]) if nr else None, "Nazwa sesji"
    three = board.minutes == 180 or re.search(r"\b(?:3\s*h(?:ours?)?|180\s*min\w*)\b", title)
    if today and three and endurance and (race or by_laps or (board.minutes == 180 and not by_time)):
        return RESUMED, None, "Wznowione zawody TOP1 po przerwaniu 4H"
    if re.search(r"\b(?:[1-35-9]|1\d|2[0-4])\s*h\b", title) and not four:
        return OTHER, None, "Inny dystans czasowy"
    if (four and race) or (long_race and (endurance or four or race)) or (board.minutes == 240 and endurance and not by_time):
        return RACE, None, "Nazwa lub czas trwania wyścigu"
    if today and 720 <= minute < 750 and not (race or by_laps or long_race):
        return PRACTICE, None, "Szacunek według godziny treningów"
    if (today and 750 <= minute < 840 and by_time and not (race or long_race)
            and (endurance or four or previous == PRACTICE or minute >= 770)):
        return QUALIFYING, None, "Szacunek według pory i klasyfikacji czasowej"
    if ((four and endurance and by_laps) or
            (today and 765 <= minute <= 1080 and (four or endurance or long_race)
             and (by_laps or race or long_race or (not by_time and previous == QUALIFYING)))):
        return RACE, None, "Szacunek według formatu endurance i klasyfikacji"
    return (UNKNOWN if today and 715 <= minute < 1080 else OTHER), None, "Brak jednoznacznego oznaczenia"


@dataclass(frozen=True)
class Heat:
    key: int
    started: float
    seen: float
    changed: float
    board: Board
    stage: str
    number: int | None
    reason: str
    history: dict = field(default_factory=dict)
    first: dict = field(default_factory=dict)

    @property
    def label(self):
        return f"Trening {self.number}/4" if self.stage == PRACTICE and self.number else self.stage


def different(old, new):
    if old.uid and new.uid and old.uid != new.uid:
        return True
    if old.minutes == 240 and new.minutes == 180:
        return True
    shared = {r.uid for r in old.rows}.intersection(r.uid for r in new.rows)
    reset = (any((r.count or 0) > 2 for r in old.rows) and bool(new.rows)
             and all(r.count is not None and r.count <= 2 for r in new.rows))
    changed = bool(old.name and new.name and fold(old.name) != fold(new.name))
    if old.rows and new.rows and not shared:
        return changed or reset or old.status == "finished" or not (old.endurance or new.endurance)
    return (changed and reset) or (old.status == "finished" and new.status != "finished" and (changed or reset))


def read_lap_table(row, title, cells):
    """Parse only the team's public lap table. Do not trust the positional row on its own."""
    if fold(plain(title)) != fold(row.team) or not cells or len(cells) > MAX_LAPS + 1:
        return {}
    header = [str(x).strip().lower() for x in cells[0]]
    if not {"#", "lap time"} <= set(header):
        return {}
    out = {}
    for line in cells[1:]:
        data = dict(zip(header, line))
        n = number(data.get("#"), row.count)
        ms = lap_ms(data, "lap time")
        if not n or not ms:
            continue
        name = plain(data.get("driver"))
        if not name and not row.pits and not row.in_pit:
            name = row.driver
        kart = plain(data.get("kart"), 12)
        s1, s2 = lap_ms(data, "s1"), lap_ms(data, "s2")
        if not s1 or not s2 or abs(s1+s2-ms) > 250:
            s1 = s2 = None
        if n in out and out[n][0] != ms:
            return {}
        out[n] = (ms, kart if kart_no(kart) else "—", name, False,
                  bool(name and fold(name) != fold(row.team)), None, s1, s2)
    return out


def reconcile_stints(heat, row, detail, saved):
    """Team history identifies the actual driver of the passing, including pit-in.

    The live board sometimes switches driver and kart while still displaying
    the previous driver's last lap. Only use the published stint boundaries
    if they explain every stop and the current kart agrees with the rotation.
    """
    if (len(detail) != row.count or not racefacer_history.rotation(heat.board.uid, row, 1)
            or not all(v[4] for v in detail.values())):
        return None
    changes = [n for n in range(1, row.count)
               if fold(detail[n][2]) != fold(detail[n+1][2])]
    if len(changes) != row.pits:
        return None
    baseline = median(v[0] for v in detail.values())
    if any(v[0] >= baseline + 25000 and i not in changes for i, v in detail.items()):
        return None  # Possible extra stop or incomplete transition.
    merged = saved.copy()
    boundaries = [0, *changes, row.count]
    for stint, (start, end) in enumerate(zip(boundaries, boundaries[1:]), 1):
        expected = racefacer_history.rotation(heat.board.uid, row, stint)
        # Preserve evidence of a replacement kart. Do not extrapolate the
        # rotation across conflicting, non-pit observations.
        anchors = {saved[n][1] for n in range(start+1, end+1) if n in saved
                   and not saved[n][3] and kart_no(saved[n][1])
                   and fold(saved[n][2]) == fold(detail[n][2])}
        if anchors and anchors != {expected}:
            return None
        for n in range(start+1, end+1):
            ms, explicit, name, _, named, _, s1, s2 = detail[n]
            original = saved.get(n)
            edge = n in changes or n-1 in changes
            if original:
                if original[0] != ms:
                    continue
                from_live = len(original) <= 8
                early = ((original[3] or edge) and fold(original[2]) != fold(name))
                if kart_no(original[1]) and not early:
                    if edge and not original[3]:
                        merged[n] = (*original[:3], True, *original[4:])
                    continue
                elapsed = original[5] if len(original) >= 6 else None
                label = "Live · korekta pit" if from_live else "RaceFacer · rotacja"
            else:
                elapsed, label = None, "RaceFacer · rotacja"
            marked = edge or ms >= baseline + 10000 or bool(original and original[3])
            if explicit != "—":
                label = "RaceFacer"
            merged[n] = (ms, expected if explicit == "—" else explicit, name, marked,
                         named, elapsed, s1, s2, label)
    return dict(sorted(merged.items()))


def merge_laps(heat, row, title, cells):
    current = next((r for r in heat.board.rows if r.uid == row.uid), None)
    if (not current or not row.count or (current.count or 0) < row.count
            or fold(row.team) != fold(current.team)):
        return heat
    detail = read_lap_table(row, title, cells)
    saved = heat.history.get(row.uid, {})
    # A matching timing at a common passing protects against a dialog opened
    # after a kart swap, a heat rollover, and an out-of-date timing page.
    common = saved.keys() & detail.keys()
    if not common or not any(saved[i][0] == detail[i][0] for i in sorted(common)[-3:]):
        return heat
    if not (detail.keys() - saved.keys()) and not racefacer_history.needs_assignment(heat, row):
        return heat
    aligned = reconcile_stints(heat, row, detail, saved)
    if aligned is not None:
        return replace(heat, history={**heat.history, row.uid: aligned},
                       first={**heat.first, row.uid: 1})
    merged = dict(sorted({**detail, **saved}.items()))
    # Keep live timing assignments. Infer missing numbers within a single
    # continuous driver stint only, never across a gap, pit or driver change.
    entries = [(i, v) for i, v in merged.items() if i <= row.count]
    baseline = median(v[0] for _, v in entries)
    blocks, stops = [[]], set()
    continuous = entries[0][0] == 1 and entries[-1][0] == len(entries) == row.count
    for ix, (i, v) in enumerate(entries):
        if ix:
            last_i, prev = entries[ix-1]
            change = bool(v[2] and prev[2] and fold(v[2]) != fold(prev[2]))
            # Backfilled out-laps also carry the exclusion flag. They do
            # not signal a *second* stop when a later gap is repaired.
            pit_in = (prev[3] and len(prev) <= 8) or prev[0] >= baseline + 25000
            if i != last_i+1 or change or pit_in:
                blocks.append([])
                if change or pit_in:
                    stops.update((last_i, i))
        blocks[-1].append(i)
    complete = continuous and row.pits is not None and len(blocks) == row.pits+1
    for stint, block in enumerate(blocks, 1):
        anchors = {merged[i][1] for i in block if i not in stops and kart_no(merged[i][1])}
        kart = next(iter(anchors)) if len(anchors) == 1 else None
        source = "stint"
        if not anchors and complete:
            kart = racefacer_history.rotation(heat.board.uid, row, stint)
            source = "rotacja"
            if not kart and stint == len(blocks) and not row.in_pit:
                kart, source = row.kart, "stint"
        for i in block:
            # A partial response may have brought the time without enough
            # context to infer the kart. Only revisit these unassigned imports.
            if i in saved and (len(saved[i]) <= 8 or kart_no(saved[i][1])):
                continue
            ms, explicit, name, pit, named, elapsed, s1, s2 = merged[i][:8]
            marked = pit or i in stops or ms >= baseline + 10000
            tag = "RaceFacer" if explicit != "—" or not kart else "RaceFacer · " + source
            merged[i] = (ms, explicit if explicit != "—" else kart or "—", name, marked,
                         named, elapsed, s1, s2, tag)
    history = {**heat.history, row.uid: merged}
    return replace(heat, history=history, first={**heat.first, row.uid: min(merged)})


class Monitor:
    """Shared public snapshots only. No UI input can change the stored timing."""

    def __init__(self):
        self.lock = threading.Lock()
        self.heats = deque(maxlen=MAX_SESSIONS)
        self.next_poll = self.last_ok = self.serial = self.last_stamp = 0
        self.error = False
        self.empty = False

    def restore_once(self):
        # Do not discard snapshots still held by the previous deployed version.
        if getattr(self, "restored", False):
            return
        self.restored = True
        self.disk_error = False
        self.checkpoint_at = 0
        if not self.heats:
            try:
                saved = session_store.restore(Heat, Board, Row)
                self.heats.extend(h for h in saved if local(h.started).date() == local(time.time()).date())
                if self.heats:
                    self.serial = self.heats[-1].key
                    self.last_ok = self.heats[-1].seen
                    self.last_stamp = self.heats[-1].board.stamp or 0
            except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
                self.disk_error = True
        for i, h in enumerate(self.heats):
            if h.stage == OTHER and phase(h.board, h.started)[0] == RESUMED:
                self.heats[i] = replace(h, stage=RESUMED, reason="Wznowienie po przerwaniu 4H")

    def save(self):
        if not self.heats or time.monotonic() < self.checkpoint_at:
            return
        try:
            session_store.checkpoint(self.heats)
            self.disk_error = False
        except (OSError, ValueError, TypeError, AttributeError):
            self.disk_error = True
        self.checkpoint_at = time.monotonic() + 10

    def ingest(self, b, now):
        if b.stamp and b.stamp < self.last_stamp:
            return False
        old = self.heats[-1] if self.heats else None
        at = b.stamp or now
        if not b.rows:
            if old and b.status == "finished" and b.name and b.name == old.board.name:
                b = replace(b, rows=old.board.rows)
            else:
                self.empty = True
                return True
        new = not old or local(at).date() != local(old.started).date() or different(old.board, b)
        if new:
            ids = {r.uid for r in b.rows}
            for prior in list(self.heats)[:-1]:
                if (prior.board.name == b.name and local(prior.started).date() == local(at).date()
                        and (not b.uid or b.uid == prior.board.uid)
                        and ids.issubset({r.uid for r in prior.board.rows})):
                    return False
            start = at
            before = old.stage if old and local(old.started).date() == local(at).date() else None
            stage, nr, reason = phase(b, at, before)
            if stage == PRACTICE and nr is None:
                if before == PRACTICE and old.number and old.number < 4 and 0 <= at - old.seen <= 150:
                    nr = old.number + 1
                elif local(at).date() == DAY and 718 <= local(at).hour * 60 + local(at).minute < 728:
                    nr = 1
            history, first = {}, {}
            changed = now
            self.serial += 1
        else:
            if old.board.status == "finished" and b.status != "finished":
                return False
            counts = {r.uid: r.count or 0 for r in old.board.rows}
            if any(r.count is not None and r.count < counts.get(r.uid, 0) for r in b.rows):
                return False
            start = old.started
            stage, nr, reason = phase(b, start)
            if stage in (UNKNOWN, OTHER) and old.stage not in (UNKNOWN, OTHER):
                stage, reason = old.stage, old.reason
            if stage == PRACTICE:
                nr = nr or old.number
            history, first = old.history.copy(), old.first.copy()
            changed = old.changed if replace(old.board, stamp=b.stamp) == b else now
        for r in b.rows:
            if r.count is None or (r.uid not in first and len(first) >= MAX_ROWS):
                continue
            first.setdefault(r.uid, max(1, r.count))
            if not r.count or not r.last:
                continue
            prev = history.get(r.uid, {})
            saved = prev.get(r.count)
            if saved and saved[0] == r.last:
                continue
            laps = prev.copy()
            # Keep the actual crew from the first passing even during a pit
            # stop. A correction of the lap time must not assign it to the
            # next driver or to the kart that just left the pits.
            laps[r.count] = (r.last, *(saved[1:] if saved else (
                r.kart, r.driver, r.in_pit, getattr(r, "named_driver", False),
                getattr(r, "elapsed_ms", None), r.s1, r.s2)))
            history[r.uid] = laps
        heat = Heat(self.serial, start, at, changed, b, stage, nr, reason, history, first)
        if new:
            self.heats.append(heat)
        else:
            self.heats[-1] = heat
        self.last_stamp = b.stamp or self.last_stamp
        self.empty = False
        return True

    def read(self):
        with self.lock:
            Monitor.restore_once(self)
            if time.monotonic() >= self.next_poll:
                try:
                    board = fetch_board()
                    now = time.time()
                    self.error = not Monitor.ingest(self, board, now)
                    if not self.error:
                        self.last_ok = now
                except (OSError, http.client.HTTPException, ValueError, OverflowError, RecursionError):
                    self.error = True
                self.next_poll = time.monotonic() + (8 if self.error else 4)
            if not isinstance(getattr(self, "recovery", None), racefacer_history.Recovery):
                self.recovery = racefacer_history.Recovery()
            if self.heats:
                latest = self.heats[-1]
                updated = self.recovery.update(latest, not self.error and not self.empty, merge_laps)
                if updated is not latest:
                    self.heats[-1] = updated
                    self.checkpoint_at = 0
            Monitor.save(self)
            return tuple(self.heats), self.last_ok, self.error, self.empty


@st.cache_resource(show_spinner=False)
def monitor():
    return Monitor()


def lap(ms):
    if not ms:
        return "—"
    minutes, rest = divmod(round(ms), 60000)
    return (f"{minutes}:" if minutes else "") + f"{rest / 1000:06.3f}"


def clock(sec):
    if sec is None:
        return "—"
    return f"{sec // 3600:02}:{sec // 60 % 60:02}:{sec % 60:02}"


def pace(heat, r):
    times = []
    for ms, kart, driver, pit, *_ in reversed(heat.history.get(r.uid, {}).values()):
        if kart != r.kart or driver != r.driver:
            break
        if not pit:
            times.append(ms)
        if len(times) == 5:
            break
    return median(times) if len(times) >= 3 else None


def table(rows):
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch", height=min(540, 39 + 35 * len(rows)))


def recovered_count(laps):
    return sum(len(v) > 8 and v[8].startswith("RaceFacer") for v in laps.values())


def detail(heat, row):
    with st.container(border=True):
        st.text(f"P{row.position or '—'}   ·   #{row.kart}   ·   {row.team}")
        if row.driver and row.driver != row.team:
            st.text(row.driver)
        if row.in_pit or row.penalty:
            st.warning(" · ".join(t for t, show in (("Pit lane", row.in_pit), ("Kara", row.penalty)) if show))
        st.text(f"Ostatnie  {lap(row.last)}     Rekord  {lap(row.best)}\n"
                f"Tempo  {lap(pace(heat, row))}     Pit stopy  {row.pits if row.pits is not None else '—'}\n"
                f"S1  {lap(row.s1)}     S2  {lap(row.s2)}\n"
                f"Strata  {row.gap}     Odstęp  {row.interval}")
        laps = heat.history.get(row.uid, {})
        missed = max(0, (row.count or 0) - len(laps))
        restored = recovered_count(laps)
        with st.expander("Okrążenia i jakość danych"):
            st.caption(f"Zapisane {len(laps)} · Uzupełnione {restored} · Brakuje {missed}")
            st.caption("Tempo to mediana ostatnich 3–5 znanych czasów tego kierowcy w tym gokarcie, bez odczytów z pit lane.")
            table([{"Okr.": n, "Czas": lap(v[0]), "Kart": v[1], "Kierowca": v[2], "Pit / zmiana": v[3],
                    "Źródło": v[8] if len(v)>8 else "Live"}
                   for n, v in reversed(laps.items())])


def model_input(heat):
    """Read both the original four-field cache and current laps, without mutating either."""
    teams = {r.uid: fold(r.team) for r in heat.board.rows}
    records = []
    for uid, samples in sorted(heat.history.items()):
        laps = []
        for n, value in sorted(samples.items()):
            if not isinstance(value, (tuple, list)) or len(value) < 4:
                continue
            ms, kart, name, pit = value[:4]
            if not isinstance(name, str) or not isinstance(kart, str) or not number(ms, 3_600_000):
                continue
            named = (bool(value[4]) if len(value) >= 5 else
                     bool(name and teams.get(uid) and fold(name) != teams[uid]))
            elapsed, s1, s2 = (tuple(value[5:8]) + (None, None, None))[:3]
            laps.append((n, (int(ms), kart, name, pit, named, elapsed, s1, s2)))
        if laps:
            records.append((uid, tuple(laps)))
    return tuple(records)


def kart_no(value):
    match = re.fullmatch(r"(?:#|(?:kart|sr5)\s*#?)?\s*([0-9]{1,3})", value, re.I | re.ASCII)
    return (int(match[1]) or None) if match else None


def prepare_laps(records, team_event):
    """Adapt observed assignments to the desktop engine without guessing the rotation."""
    teams, offsets = {}, {}
    counts = dict(no_driver=0, no_kart=0, gaps=0, partial=0, no_clock=0, pit=0)
    for uid, saved in records:
        if not saved:
            continue
        raw, pit_marks, clocks = [], set(), {}
        for n, (ms, kart, name, pit, named, elapsed, s1, s2) in saved:
            # A team label alone is not a driver identity in an endurance event.
            driver = name if (named or not team_event) else ""
            if fold(driver) in ("", "driver", "unknown", "brak", "n/a", "guest", "kierowca"):
                driver = ""
                counts["no_driver"] += 1
            number_kart = kart_no(kart)
            if number_kart is None:
                counts["no_kart"] += 1
            if pit:
                counts["pit"] += 1
                pit_marks.add(n)
            # Do not merge two people's results on the strength of a shared nickname.
            driver_key = f"{uid}:{fold(driver)}" if driver else ""
            raw.append(Lap(n, driver_key, ms, s1, s2, kart=number_kart))
            clocks[n] = elapsed

        classified, _ = classify(raw, Settings())
        first = classified[0]
        start = 0
        if first.number > 1:
            counts["partial"] += 1
            anchor = clocks[first.number]
            if not anchor or anchor < first.time_ms:
                counts["no_clock"] += len(classified)
                continue
            start = anchor - first.time_ms
        offsets[uid] = start / 1000
        elapsed, stint, prev = start, 1, None
        laps = []
        for sample in classified:
            kind, ms = sample.kind, sample.time_ms
            if prev:
                broken = sample.number != prev.number + 1
                if sample.stint != prev.stint or sample.kart != prev.kart or broken:
                    stint += 1
                if broken:
                    counts["gaps"] += sample.number - prev.number - 1
                    # Preserve time alignment using the measured cumulative clock.
                    # The whole interval ending at this passing is excluded. It is
                    # never a performance sample or written into the raw history.
                    end = clocks[sample.number]
                    if not end or end <= elapsed + ms:
                        counts["no_clock"] += len(classified) - len(laps)
                        break
                    ms, kind = end - elapsed, "suspicious"
            if sample.number in pit_marks and kind == "normal":
                kind = "pit"
            laps.append(replace(sample, number=len(laps) + 1, kind=kind, time_ms=ms, stint=stint))
            elapsed += ms
            prev = sample
        teams[uid] = laps
    return teams, offsets, counts


@st.cache_resource(max_entries=5, show_spinner=False)
def fit_karts(records, team_event, ballast_stints, finished):
    """Read-only result shared across viewers. Changes of the countdown don't trigger a fit."""
    teams, offsets, counts = prepare_laps(records, team_event)
    # Keep CPU and matrix size bounded even on corrupt upstream data.
    laps = [lap for group in teams.values() for lap in group]
    stints = {(t, l.stint) for t, group in teams.items() for l in group}
    if (len(laps) > 16000 or len(stints) > 400 or len({l.driver for l in laps}) > 120
            or len({l.kart for l in laps}) > 100
            or any(offsets[t] * 1000 + sum(l.time_ms for l in group) > 21_600_000
                   for t, group in teams.items())):
        raise ValueError("model size")
    rule = None
    if (ballast_stints and teams and not counts["gaps"] and not counts["partial"]
            and all(l.stint <= ballast_stints for l in laps)):
        rule = BallastRule(ballast_stints, tuple(sorted(teams)), {})
    # Both modes fit the same central estimate. The desktop fast mode limits
    # leave-one-stint-out refits to six until the finish.
    result = analyze(teams, window_minutes=5, offsets=offsets, ballast_rule=rule,
                     apply_ballast=bool(rule), all_stints=finished, exclude_first_after_change=True)
    return result, counts


def practice_runs(heat, require_named=False):
    groups = defaultdict(list)
    for uid, history in model_input(heat):
        for n, (ms, kart, name, pit, named, *_) in history:
            k = kart_no(kart)
            if not k or pit or n <= 1 or not 20_000 <= ms <= 90_000:
                continue
            known = named or (not require_named and not heat.board.endurance)
            who = " ".join(name.casefold().split()) if known else ""
            if who in ("guest", "driver", "unknown", "kierowca", "brak", "n/a"):
                who = ""
            groups[uid, k, who].append(ms)
    for (uid, k, who), times in groups.items():
        base = median(sorted(times)[:max(1, int(len(times)*.8))])
        clean = [t for t in times if -5000 <= t-base < 10000]
        if clean:
            yield uid, k, who, median(clean), len(clean)


def practice_scores(heats):
    """One vote per run and kart, with a separate baseline for each training."""
    samples = []
    raw = defaultdict(list)
    for heat in heats:
        runs = [(k, who, ms, count) for _, k, who, ms, count in practice_runs(heat)]
        # A single kart provides raw pace, but no comparison with the field.
        per_kart = defaultdict(list)
        for k, who, ms, count in runs:
            per_kart[k].append(ms)
        center = median(median(v) for v in per_kart.values()) if len(per_kart) > 1 else None
        for k, who, ms, count in runs:
            raw[k].append((heat.key, who, ms, count, ms-center if center is not None else None))
            samples.append((heat.key, k, who, ms))

    # Estimate separate driver, session and kart effects only if the crossed
    # assignments identify them. Never use a team as a substitute for a driver.
    adjusted = {}
    drivers = sorted({s[2] for s in samples})
    sessions = sorted({s[0] for s in samples})
    karts = sorted(raw)
    width = len(drivers) + len(sessions) + len(karts) - 2
    if (len(karts) >= 2 and "" not in drivers and 2 <= len(drivers) <= 100
            and width <= 180 and width <= len(samples) <= 500):
        x = np.array([[float(who == d) for d in drivers] +
                      [float(h == s) for s in sessions[1:]] +
                      [float(k == kart) for kart in karts[1:]]
                      for h, k, who, ms in samples])
        try:
            beta, _, rank, _ = np.linalg.lstsq(x, [s[3] for s in samples], rcond=None)
            if rank == width:
                effects = np.r_[0., beta[-(len(karts)-1):]]
                adjusted = dict(zip(karts, effects - np.mean(effects)))
        except np.linalg.LinAlgError:
            pass

    rows = []
    for k, values in raw.items():
        differences = [v[4] for v in values if v[4] is not None]
        score = adjusted.get(k) if adjusted else (median(differences) if differences else None)
        rows.append((k, score, median(v[2] for v in values), sum(v[3] for v in values),
                     len({v[0] for v in values}), len({v[1] for v in values if v[1]})))
    rows.sort(key=lambda r: (r[1] is None, r[1] or 0, r[2], r[0]))
    return rows, bool(adjusted)


def render_practice(heats):
    rows, adjusted = practice_scores(heats)
    st.subheader("Treningi · wstępny ranking gokartów")
    st.caption(f"Sesje z pomiarem {len(heats)}/4 · Gokarty {len(rows)} · Okrążenia {sum(r[3] for r in rows)}")
    if not rows:
        st.info("Czekam na pierwsze okrążenie po starcie. Zostaw kartę otwartą.")
        return
    if adjusted:
        st.caption("Wstępna korekta kierowcy i sesji. Δ względem średniego gokarta w s/okr. Mniej = szybciej.")
    else:
        st.caption("Δ względem mediany w danym treningu, w s/okr. Mniej = szybciej. Za mało przesiadek lub danych do oddzielenia kierowców.")
    table([{"P": i if delta is not None else None, "Kart": k,
            "Δ s/okr.": f"{delta/1000:+.3f}" if delta is not None else "—",
            "Tempo": lap(ms), "Okr.": count, "Sesje": sessions, "Kierowcy": drivers or None}
           for i, (k, delta, ms, count, sessions, drivers) in enumerate(rows, 1)])
    st.caption("Tempo to mediana temp przejazdów. Bez pierwszego okrążenia i postojów. Przy pojedynczym pomiarze wynik jest orientacyjny.")


def provisional_scores(heat, practices, result, earlier=(), used=None):
    """Compare within each practice and each shared 5-minute race window."""
    windows = defaultdict(list)
    identities, crews = defaultdict(set), defaultdict(set)

    def add(session, labels, window, uid, k, who, ms, n):
        who = fold(who)
        if who:
            identities[session.key, who].add(uid)
            team = labels.get(uid, "")
            if team and team != who:
                crews[who].add(team)
        windows[session.key, window].append((k, who, ms, n))

    for session in practices:
        if session.key >= heat.key or local(session.started).date() != local(heat.started).date():
            continue
        labels = {r.uid: fold(r.team) for r in session.board.rows}
        for run in practice_runs(session, require_named=True):
            add(session, labels, None, *run)

    # Use the same classified laps as the desktop analysis. Unknown drivers
    # contribute only raw pace and never become a synthetic shared driver.
    race_keys = {heat.key}
    for session, decisions in [*earlier, (heat, result.decisions)]:
        race_keys.add(session.key)
        groups = defaultdict(list)
        for d in decisions:
            l = d.lap
            if (l.kind == "normal" and l.kart and d.window is not None
                    and 20_000 <= l.time_ms <= 90_000
                    and (d.eligible or (not l.driver and d.reasons == ("brak kierowcy, stintu lub gokarta",)))):
                groups[d.window, d.team, l.stint, l.kart, l.driver].append(l.time_ms)
        labels = {r.uid: fold(r.team) for r in session.board.rows}
        for (window, uid, stint, k, driver), times in groups.items():
            add(session, labels, window, uid, k, driver.partition(":")[2], median(times), len(times))

    ambiguous = {who for (_, who), ids in identities.items() if len(ids) > 1}
    ambiguous.update(who for who, teams in crews.items() if len(teams) > 1)
    samples, drivers, assignments = [], defaultdict(set), defaultdict(set)
    counts = defaultdict(lambda: [0, 0])
    for (key, window), runs in windows.items():
        by_kart = defaultdict(list)
        for k, who, ms, n in runs:
            by_kart[k].append(ms)
        if len(by_kart) < 2:
            continue
        center = median(median(v) for v in by_kart.values())
        racing = key in race_keys
        if used is not None:
            used[key] = used.get(key, 0) + sum(run[3] for run in runs)
        for k, who, ms, n in runs:
            counts[k][int(racing)] += n
            if who and who not in ambiguous:
                drivers[k].add(who)
                assignments[who].add(k)
            samples.append((k, who, ms - center, n if racing else n * .5))

    # Weighted regression on relative pace. Only estimate driver offsets
    # where a driver changed karts and shares one with another known driver.
    # Shrink sparse driver estimates toward zero by three race laps.
    crossed = sorted(who for who, ks in assignments.items()
                     if len(ks) > 1 and any(len(drivers[k]) > 1 for k in ks))
    karts = sorted(counts)
    if not karts:
        return []
    kart_col = {k: i for i, k in enumerate(karts)}
    if len(crossed) > 120 or len(karts) > 100:
        crossed = []
    driver_col = {v: i for i, v in enumerate(crossed, len(karts))}
    size = len(karts) + len(driver_col)
    matrix, target = np.zeros((size, size)), np.zeros(size)
    corrected = set()
    for k, who, delta, weight in samples:
        i = kart_col[k]
        matrix[i, i] += weight
        target[i] += weight * delta
        if who in driver_col:
            j = driver_col[who]
            matrix[i, j] += weight
            matrix[j, i] += weight
            matrix[j, j] += weight
            target[j] += weight * delta
            corrected.add(k)
    for j in driver_col.values():
        matrix[j, j] += 3
    try:
        scores = (np.linalg.solve(matrix, target)[:len(karts)] if driver_col
                  else target / matrix.diagonal())
    except np.linalg.LinAlgError:
        scores = (target / matrix.diagonal())[:len(karts)]
        corrected.clear()
    scores -= scores.mean()
    return sorted(((k, float(scores[i]) / 1000, *counts[k], k in corrected)
                   for k, i in kart_col.items()), key=lambda r: (r[1], r[0]))


def render_provisional(heat, practices, result, previous=()):
    from analysis_core.selection import select_laps

    earlier = []
    for h in previous:
        if h.key < heat.key and local(h.started).date() == local(heat.started).date():
            teams, offsets, _ = prepare_laps(model_input(h), True)
            decisions = select_laps(teams, offsets=offsets, exclude_first_after_change=True).decisions
            earlier.append((h, decisions))
    used = {}
    rows = provisional_scores(heat, practices, result, earlier, used)
    if not rows:
        st.caption("Wstępny ranking pojawi się po czystych okrążeniach dwóch gokartów w tym samym treningu lub oknie wyścigu.")
        return
    training = sum(r[2] for r in rows)
    old_n = sum(used.get(h.key, 0) for h, _ in earlier)
    current_n = used.get(heat.key, 0)
    st.markdown("**Prognoza tempa gokartów**")
    sources = (f"4H · {old_n} okr.   3H · {current_n} okr." if heat.stage == RESUMED
               else f"Wyścig · {current_n} okr.")
    st.caption(f"Treningi · {training} okr.   {sources}   Δ względem średniej w s/okr. Mniej = szybciej.")
    if any(r[4] for r in rows):
        st.caption("Częściowa korekta kierowcy tylko dla oznaczonych gokartów. Pozostałe wyniki obejmują tempo kierowcy.")
    else:
        st.caption("Na razie widzisz łączne tempo kierowcy i gokarta. Do korekty potrzebne są przesiadki.")
    table([{"P": i, "Kart": k, "Δ s/okr.": f"{score:+.3f}", "Okr. wyśc.": race_n,
            "Okr. tren.": train_n, "Korekta kierowcy": "częściowa" if adjusted else "brak"}
           for i, (k, score, train_n, race_n, adjusted) in enumerate(rows, 1)])
    st.caption("Porównuję mediany w każdym treningu i w 5-minutowych odcinkach wyścigu. Okrążenie wyścigowe ma wagę dwóch treningowych. Bez korekty balastu.")


def render_ranking(heat, race, archive=False, practices=(), previous=()):
    st.subheader("Ranking gokartów")
    if not HAS_CORE:
        st.error("Brakuje katalogu offline-endurance/analysis_core w repozytorium. Ranking jest niedostępny.")
        return
    team_event = race or heat.board.endurance
    prefix = f"{heat.key}_{archive}"
    ballast = 0
    with st.expander("Ustawienia pełnego modelu"):
        ref = st.radio("Odniesienie", ["Średnia grupy", "Najszybszy gokart", "Wybrany gokart"],
                       key="reference_" + prefix, horizontal=True)
        if race:
            if st.checkbox("Jeden stint 100 kg na zespół, pozostałe 90 kg",
                           value=heat.stage != RESUMED, key="ballast_" + prefix):
                plan = st.selectbox("Planowana liczba stintów na zespół", tuple(range(2, 17)),
                                    index=6, key="plan_" + prefix)
                ballast = plan if type(plan) is int and 2 <= plan <= 16 else 0
                st.caption("Włącz tylko przy zgodności z regulaminem bieżącej sesji.")
    try:
        result, counts = fit_karts(model_input(heat), team_event, ballast, heat.board.status == "finished")
    except (ValueError, ArithmeticError, np.linalg.LinAlgError):
        st.warning("Nie udało się bezpiecznie dopasować modelu do tych odczytów.")
        return
    d = result.diagnostics
    available = sorted(r["name"] for r in result.karts if r["enough"])
    choice = None
    if available and ref == "Wybrany gokart":
        choice = st.selectbox("Gokart odniesienia", available, key="kart_ref_" + prefix)
    reference, ranked = comparison_rows(result, "kart", reference=choice, group=ref == "Średnia grupy")
    eligible = [r for r in ranked if r["effect"] is not None]
    if race:
        render_provisional(heat, practices, result, previous)
    if len(eligible) >= 2:
        st.markdown("**Pełny model · bieżąca sesja**" if race else "**Pełny model sesji**")
        st.caption("Wpływ gokarta po korekcie kierowcy i zmian tempa stawki. Mniej = szybciej.")
        st.caption("Względem średniej grupy" if reference is None else f"Względem gokarta #{reference}")
        table([{"P": i, "Kart": r["name"], "Δ s/okr.": f"{r['effect']:+.3f}",
                "Kierowcy": r["counterparts"], "Stinty": r["stints"], "Okr.": r["laps"],
                "Przedział 95%": (f"{r['low']:+.3f} do {r['high']:+.3f}" if r["low"] is not None else "—")}
               for i, r in enumerate(eligible, 1)])
    elif race:
        st.markdown("**Pełny model · bieżąca sesja**")
    if len(eligible) < 2:
        ranking_status(result, counts)
    st.caption(f"{MODEL_VERSION} · Kierowcy {d['drivers']} · Gokarty {d['karts']} · Stinty {d['stints']} · Wspólne okna 5 min {d['windows']}")
    if result.ballast:
        st.caption(result.ballast.description())
    elif ballast:
        st.caption("Bez korekty balastu. Sprawdź kompletność zapisu i liczbę stintów.")
    with st.expander("Jakość pełnego modelu"):
        st.caption("Tylko bieżąca sesja. Model pomija starty, postoje, zmiany i nietypowe okrążenia. Nie przypisuje wyniku gokartowi, który ma mniej niż dwóch kierowców lub dwa stinty.")
        st.caption(f"Bez kierowcy {counts['no_driver']} · Bez numeru gokarta {counts['no_kart']} · Luki {counts['gaps']} · Bez synchronizacji {counts['no_clock']}")
        st.caption(f"Późno dołączone załogi {counts['partial']} · Obserwacje {d['observations']} · Stinty sprawdzone poza próbą {d.get('cv_stints', 0)}")
        if heat.board.status != "finished":
            st.caption("W trakcie jazdy trwa szybka walidacja do 6 stintów. Po mecie model przelicza wszystkie stinty.")
        if ranked:
            table([{"Kart": r["name"], "Kierowcy": r["counterparts"], "Stinty": r["stints"],
                    "Okr.": r["laps"], "Wystarczająca próba": r["enough"]} for r in ranked])


def ranking_status(result, counts):
    d = result.diagnostics
    if counts["no_clock"] and not d["observations"]:
        st.info("Brakuje wspólnej osi czasu. Po późnym dołączeniu potrzebny jest czas łączny przejazdu z toru.")
    elif counts["no_driver"] and not d["drivers"]:
        st.info("Brakuje nazw kierowców. Z samej nazwy zespołu nie da się oddzielić wpływu kierowcy od gokarta.")
    elif counts["no_kart"] and not d["karts"]:
        st.info("Brakuje numerów gokartów w pomiarze toru.")
    elif d["components"] > 1:
        st.info(f"Potrzebne są przesiadki. Kierowcy i gokarty tworzą jeszcze {d['components']} osobnych grup.")
    elif d["observations"] < 8 or d["stints"] < 8:
        st.info("Pełny model potrzebuje 8 stintów łącznie w całej stawce i 8 obserwacji w oknach porównawczych.")
    elif not result.model_available:
        st.info("Przy tych zmianach kierowców i gokartów nie można jeszcze rozdzielić ich wpływu od warunków na torze.")
    else:
        st.info("Do porównania potrzeba przynajmniej dwóch gokartów z co najmniej dwoma kierowcami i dwoma stintami każdy.")


def render_rows(heat, race, practices=(), archive=False, previous=()):
    rows = heat.board.rows
    lookup = {r.uid: r for r in rows}
    ids = sorted(lookup)

    def label(uid):
        r = lookup.get(uid)
        return f"#{r.kart} · {r.team}" if r else "Wybierz zawodnika"

    watch = st.selectbox("Obserwuj załogę", ids, index=None, format_func=label,
                         placeholder="Wybierz zawodnika lub zespół",
                         key=f"follow_{heat.key}_{archive}")
    if isinstance(watch, str) and watch in lookup:
        detail(heat, lookup[watch])
    view = st.segmented_control("Klasyfikacja", ["Pozycje", "Gokarty", "Sektory"],
                                default="Pozycje", label_visibility="collapsed", key="view")
    if view == "Gokarty":
        in_practice = bool(practices and practices[-1].key == heat.key)
        if in_practice:
            render_practice(practices)
        else:
            if practices:
                with st.expander("Wyniki treningów", expanded=not race):
                    render_practice(practices)
            render_ranking(heat, race, archive, practices, previous)
        with st.expander("Surowe czasy załóg"):
            st.caption("Rekord załogi może pochodzić z jazdy innym gokartem.")
            table([{"Załoga": r.team, "Aktualny kart": r.kart, "Rekord załogi": lap(r.best),
                    "Tempo": lap(pace(heat, r)), "Ostatnie": lap(r.last)} for r in rows])
    elif view == "Sektory":
        table([{"P": r.position, "Kart": r.kart, "S1": lap(r.s1), "S2": lap(r.s2),
                "Ostatnie": lap(r.last), "Kierowca": r.driver} for r in rows])
    else:
        table([{"P": r.position, "Załoga": r.team, "Kart": r.kart, "Ostatnie": lap(r.last),
                "Rekord": lap(r.best), "Strata": r.gap, "Okr.": r.count,
                "Pit": "PIT" if r.in_pit else str(r.pits if r.pits is not None else "—"),
                "Kara": "Tak" if r.penalty else "—", "Kierowca": r.driver} for r in rows])


def prior_backup(heat, practices, races):
    if not hasattr(st.components, "v2"):
        return practices, races
    key = "morning_backup_v1"
    component = prior_sessions.widget(st)
    sent = st.session_state.get(key, {}).get("extra", "{}")
    state = component(key=key, data={"day": str(DAY), "sent": sent,
                      "sessions": prior_sessions.pack([*practices, *races])},
                      default={"extra": "{}"}, on_extra_change=lambda: None)
    if not practices or not races:
        recovered = prior_sessions.unpack(state.extra, sys.modules[__name__], heat)
        if not practices:
            practices = [h for h in recovered if h.stage == PRACTICE][-4:]
        if not races:
            races = [h for h in recovered if h.stage == RACE]
    return practices, races



@st.cache_resource(show_spinner=False)
def history_modules():
    """Refresh only stale analysis code on a hot Community Cloud update.

    The RaceFacer monitor must keep running, including its archived heats.
    """
    import importlib
    from top1_history import meteo, pipeline
    from analysis_core import weather_model
    if not hasattr(meteo, "STATION_URL"):
        importlib.invalidate_caches()
        importlib.reload(meteo)
        importlib.reload(weather_model)
        importlib.reload(pipeline)
    if not hasattr(meteo, "STATION_URL"):
        raise ImportError("Weather update pending")
    return meteo, pipeline


@st.cache_data(show_spinner=False, max_entries=2, ttl=3600)
def archived_forecast(packet):
    from datetime import timezone
    from top1_history.round28 import archived_sessions
    meteo, pipeline = history_modules()
    sessions = archived_sessions(json.loads(packet))
    laps = [dict(l, **{k:s[k] for k in ("name","event_id","session_id","started_at","stage")})
            for s in sessions for l in s["laps"]]
    return pipeline.forecast(laps, meteo.weather28(), as_of=datetime.now(timezone.utc))


def render_weather(heats):
    import os
    from dataclasses import asdict
    from datetime import timezone
    with st.expander("Pogoda i prognozy · 28 grudnia"):
        try:
            meteo, _ = history_modules()
        except (ImportError, OSError):
            st.info("Trwa aktualizacja danych pogodowych. Pomiar czasu działa niezależnie.")
            return
        st.caption("Stacja Wrocław II · temperatura i wilgotność na zewnątrz. Brak pomiaru w hali.")
        table([{"Godz. PL":t.strftime("%H:%M"), "°C":w["temp_c"], "Wilg. %":w["rh_pct"]}
               for w in meteo.by_hour(meteo.weather28(),datetime.now(timezone.utc)).values()
               if 12 <= (t:=datetime.fromisoformat(w["valid_at"]).astimezone(POLAND)).hour <= 17])
        st.link_button("Obserwacje stacji · CustomWeather", meteo.STATION_URL)
        st.caption("Brakujące godziny uzupełnia model Open-Meteo (open-meteo.com).")
        if not st.checkbox("Pokaż prognozy z kopii rundy", key="show_weather_predictions"):
            return
        packet = json.dumps([asdict(h) for h in heats if h.stage in (*RACES, PRACTICE, QUALIFYING)
                             and local(h.started).date()==DAY], ensure_ascii=False)
        # Optional owner-only export. No credentials or private DB in the repository.
        if os.environ.get("TOP1_EXPORT_CODE"):
            from secrets import compare_digest
            code = st.text_input("Kod eksportu",type="password",key="owner_export")
            if code and compare_digest(code.encode(),os.environ["TOP1_EXPORT_CODE"].encode()):
                st.download_button("Pobierz okrążenia JSON",packet,file_name="top1-2026-12-28.json",
                                   mime="application/json",on_click="ignore")
        try:
            result = archived_forecast(packet)
        except (ValueError, KeyError, TypeError, IndexError):
            st.info("Brakuje wymaganej kopii rundy na serwerze. Pełniejsza historia jest w lokalnej bazie.")
            return
        st.caption("Kopia częściowa do 17:24 · treningi 2–4 oraz przejazdy 4H i 3H. "
                   "Prognoza po zawodach, minimum dwa czyste okrążenia na stint.")
        st.write(result["mode"])
        table(result["summary"])
        stage = st.radio("Pary kierowca i gokart", ["Wyścig","Trening"], horizontal=True)
        rows = [r for r in result["predictions"] if r["etap"]==("race" if stage=="Wyścig" else "practice")]
        table([{"Kierowca":r["kierowca"], "Kart":r["gokart"], "Tempo s":r["tempo_s"],
                "Pogoda s":r["korekta_s"], "Stinty":r["stinty"],
                "Efekt kierowcy s":r.get("efekt_kierowcy_s"), "Efekt gokarta s":r.get("efekt_gokarta_s")}
               for r in sorted(rows,key=lambda x:x["tempo_s"])])
        st.caption("Wartość ujemna oznacza szybsze tempo w grupie porównawczej. "
                   "Efekt kierowcy wymaga przesiadki, a efekt gokarta co najmniej dwóch kierowców.")

@st.fragment(run_every=5)
def live():
    # A hot deployment can retain a Monitor instance from an older module.
    # Use the current reader while retaining its lock and recorded heats.
    heats, received, failed, empty = Monitor.read(monitor())
    now = time.time()
    if failed:
        st.warning("Brak świeżego odczytu z TOP1. Ponawiam połączenie. Widoczne wyniki mogą być nieaktualne.")
    elif empty:
        st.info("Tor nie publikuje teraz przejazdu. Oczekiwanie na kolejną sesję.")
    if HAS_CORE:
        render_weather(heats)
    if not heats:
        if not failed and not empty:
            st.info("Oczekiwanie na pierwszy pomiar.")
        return
    heat = heats[-1]
    b = heat.board
    stale = (now - heat.changed > 75 or now - received > 30 or
             (b.stamp is not None and now - b.stamp > 90))
    if failed or empty:
        status = "Ostatni zapis"
    elif b.status == "finished":
        status = "Zakończono"
    elif b.status == "waiting":
        status = "Przed startem"
    elif b.status == "paused":
        status = "Przerwa"
    elif stale:
        status = "Brak zmian"
    else:
        status = "Na żywo"
    with st.expander("Etap i źródło pomiaru"):
        st.text(b.name or "Sesja bez nazwy")
        st.text(f"{heat.label} · {heat.reason}")
        manual = st.selectbox("Etap tylko w Twoim widoku", CHOICES, key=f"stage_{heat.key}")
        st.caption("Korekta wygasa ze zmianą sesji. Odczyt co 5 s przy otwartej karcie.")
    heading = manual if manual in CHOICES[1:] else heat.label
    st.subheader(heading)
    st.caption(f"{status}  ·  Odczyt {local(received):%H:%M:%S}  ·  Pomiar {local(heat.seen):%d.%m %H:%M:%S}")
    if heat.stage == OTHER or local(heat.seen).date() != DAY:
        st.info("Tablica pokazuje inną sesję niż zaplanowane zawody 4H.")
    if status == "Brak zmian":
        st.warning("Pomiar nie zmienia się. Poniżej ostatnie znane wyniki.")
    leader = max((r.count or 0 for r in b.rows), default=0)
    st.text(f"Zegar toru  {clock(b.remaining)}    ·    Okr. {leader}    ·    Załóg {len(b.rows)}")
    missing_by_team = racefacer_history.gaps(heat)
    missing = sum(missing_by_team.values())
    recovery = monitor().recovery
    total = sum(r.count or 0 for r in b.rows)
    unassigned = sum(v[1] in ("—", "") for r in b.rows for v in heat.history.get(r.uid, {}).values())
    if missing:
        label = ("Pobieram historię zespołów z RaceFacera…" if recovery.batch else
                 (recovery.problem + " Ponowię automatycznie." if recovery.problem else "Czekam na dane z toru."))
        st.caption(f"Okrążenia {total-missing}/{total} · {label}")
    elif unassigned:
        st.caption(f"Okrążenia {total}/{total} · bez numeru gokarta {unassigned}"
                   + (" · weryfikuję historię zmian…" if recovery.batch else ""))
    elif total and all(r.count is not None for r in b.rows):
        st.caption(f"Komplet okrążeń · {total}/{total}")
    # Keep the training comparison available after the board switches to qualifying.
    if manual in CHOICES[1:]:
        st.session_state["stage_fix_" + str(heat.key)] = manual
    else:
        st.session_state.pop("stage_fix_" + str(heat.key), None)
    practices = [h for h in heats if local(h.started).date() == DAY and
                 st.session_state.get("stage_fix_" + str(h.key), h.label).startswith(PRACTICE)][-4:]
    previous_races = [h for h in heats[:-1] if local(h.started).date() == DAY and
                      st.session_state.get("stage_fix_" + str(h.key), h.stage) == RACE] if heading == RESUMED else []
    if heading == RESUMED:
        try:
            practices, previous_races = prior_backup(heat, practices, previous_races)
        except Exception:
            st.caption("Kopia przeglądarki niedostępna. Korzystam z sesji serwera.")
        device = any(h.key < 0 for h in [*practices, *previous_races])
        prior_status = "4H zapisany" if previous_races else "brak zapisu 4H"
        st.caption(f"Sesje · treningi {len(practices)}/4 · {prior_status} · 3H"
                   + (" · z kopią przeglądarki" if device else ""))
    render_rows(heat, heading in RACES, practices, previous=previous_races)
    if len(heats) > 1:
        with st.expander("Poprzednie sesje"):
            previous = {h.key: h for h in reversed(heats[:-1])}
            selected = st.selectbox("Zapisane sesje", list(previous),
                                    format_func=lambda k: f"{local(previous[k].started):%H:%M} · {previous[k].label}"
                                    if k in previous else "Sesja", key="previous")
            if type(selected) is int and selected in previous:
                old = previous[selected]
                st.text(old.board.name)
                table([{"P": r.position, "Załoga": r.team, "Kart": r.kart, "Rekord": lap(r.best),
                        "Okr.": r.count, "Strata": r.gap} for r in old.board.rows])
                if st.checkbox("Pokaż ranking tej sesji", key="show_previous_ranking"):
                    render_ranking(old, old.stage in RACES, archive=True)
    with st.expander("Synchronizacja okrążeń"):
        st.caption("Po powrocie do aplikacji uzupełniam braki z tabel zespołów bieżącej sesji. Numery z rotacji to szacunki dla wznowienia 3H. Bez przypisania okrążenie nie wchodzi do rankingu.")
        table([{"Załoga": r.team, "Okr.": r.count, "Brak": missing_by_team.get(r.uid, 0),
                "Uzupełniono": recovered_count(heat.history.get(r.uid, {})),
                "Bez nr gokarta": sum(not kart_no(v[1]) for v in heat.history.get(r.uid, {}).values())}
               for r in b.rows])
    if monitor().disk_error:
        st.warning("Brak lokalnej kopii sesji. Dane dostępne w pamięci procesu.")
    st.caption("RaceFacer · kopia na tej instancji Streamlit. Podczas 3H przeglądarka przechowuje też dostępne treningi i 4H do prognoz.")


def main():
    st.set_page_config(page_title="TOP1 Live · Endurance", page_icon="🏁", layout="centered",
                       initial_sidebar_state="collapsed")
    st.title("TOP1 · Endurance")
    st.caption("28.12.2026 · Wrocław · czas polski")
    st.caption("Treningi · wyścig 4H przerwany · wznowienie 3H")
    live()
    st.link_button("Tablica RaceFacer", "https://live.racefacer.com/top1karting")


if __name__ == "__main__":
    main()
