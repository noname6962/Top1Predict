"""TOP1predict / Endurance 4H. Python 3.11+ i Streamlit 1.50+.

Uruchomienie: streamlit run streamlit_app.py
Na Streamlit Community Cloud ten plik jest jedynym punktem wejścia.
Poza Streamlit używa tylko biblioteki standardowej Pythona.
Odczyt działa, gdy jest otwarta karta. Pamięć procesu jest tymczasowa.
"""

from __future__ import annotations

import http.client
import json
import math
import re
import ssl
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from statistics import median
from zoneinfo import ZoneInfo

import streamlit as st


DAY = date(2026, 12, 28)
POLAND = ZoneInfo("Europe/Warsaw")
HOST = "live.racefacer.com"
PATH = "/ajax/live-data?slug=top1karting"
MAX_BYTES = 1_048_576
MAX_ROWS = 80
MAX_LAPS = 800
MAX_SESSIONS = 12
PRACTICE, QUALIFYING, RACE = "Trening", "Kwalifikacje", "Wyścig 4H"
UNKNOWN, OTHER = "Etap nieustalony", "Inna sesja"
AUTO = "Automatycznie"
CHOICES = (AUTO, *(f"Trening {i}/4" for i in range(1, 5)), QUALIFYING, RACE, OTHER)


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
        driver = plain(r.get("driver_name")) or plain(r.get("name"))
        team = plain(r.get("team_name")) or plain(r.get("team")) or driver or "Bez nazwy"
        rows.append(Row(
            uid, number(r.get("pos"), 999) or None, team, driver,
            plain(r.get("kart_number"), 12) or plain(r.get("kart"), 12) or "—",
            number(r.get("total_laps"), MAX_LAPS), lap_ms(r, "last_time"),
            lap_ms(r, "best_time"), lap_ms(r, "s1"), lap_ms(r, "s2"),
            gap(r.get("gap")), gap(r.get("int")), number(r.get("number_of_pits"), 999),
            yes(r.get("in_pit")), yes(r.get("has_penalty")),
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
        plain(d.get("event_name"), 120), plain(d.get("session_name")), plain(d.get("sub_track_name"))
    ) if x))
    kind = " ".join(plain(d.get(k), 32) for k in ("type", "session_type", "run_type"))
    return Board(
        name, ident(d.get("session_id")) or ident(d.get("heat_id")), kind,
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
    shared = {r.uid for r in old.rows}.intersection(r.uid for r in new.rows)
    reset = (any((r.count or 0) > 2 for r in old.rows) and bool(new.rows)
             and all(r.count is not None and r.count <= 2 for r in new.rows))
    changed = bool(old.name and new.name and fold(old.name) != fold(new.name))
    if old.rows and new.rows and not shared:
        return changed or reset or old.status == "finished" or not (old.endurance or new.endurance)
    return (changed and reset) or (old.status == "finished" and new.status != "finished" and (changed or reset))


class Monitor:
    """Shared public snapshots only. No UI input can change the stored timing."""

    def __init__(self):
        self.lock = threading.Lock()
        self.heats = deque(maxlen=MAX_SESSIONS)
        self.next_poll = self.last_ok = self.serial = self.last_stamp = 0
        self.error = False
        self.empty = False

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
            laps[r.count] = (r.last, *(saved[1:] if saved else (r.kart, r.driver, r.in_pit)))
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
            if time.monotonic() >= self.next_poll:
                try:
                    board = fetch_board()
                    now = time.time()
                    self.error = not self.ingest(board, now)
                    if not self.error:
                        self.last_ok = now
                except (OSError, http.client.HTTPException, ValueError, OverflowError, RecursionError):
                    self.error = True
                self.next_poll = time.monotonic() + (8 if self.error else 4)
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
    for ms, kart, driver, pit in reversed(heat.history.get(r.uid, {}).values()):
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
        first = heat.first.get(row.uid, 1)
        missed = max(0, (row.count or 0) - first + 1 - len(laps))
        with st.expander("Okrążenia i jakość danych"):
            st.caption(f"Przed dołączeniem {first - 1} · Luki {missed} · Zapisane {len(laps)}")
            st.caption("Tempo to mediana ostatnich 3–5 znanych czasów tego kierowcy w tym gokarcie, bez odczytów z pit lane.")
            table([{"Okr.": n, "Czas": lap(v[0]), "Kart": v[1], "Kierowca": v[2], "Pit": v[3]}
                   for n, v in reversed(laps.items())])


def render_rows(heat, archive=False):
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
        ordered = sorted(rows, key=lambda r: (r.best or math.inf, r.kart))
        table([{"Kart": r.kart, "Rekord": lap(r.best), "Tempo": lap(pace(heat, r)),
                "Ostatnie": lap(r.last), "Załoga": r.team} for r in ordered])
        st.caption("Kolejność według rekordu w sesji. Na czas wpływa również kierowca.")
    elif view == "Sektory":
        table([{"P": r.position, "Kart": r.kart, "S1": lap(r.s1), "S2": lap(r.s2),
                "Ostatnie": lap(r.last), "Kierowca": r.driver} for r in rows])
    else:
        table([{"P": r.position, "Załoga": r.team, "Kart": r.kart, "Ostatnie": lap(r.last),
                "Rekord": lap(r.best), "Strata": r.gap, "Okr.": r.count,
                "Pit": "PIT" if r.in_pit else str(r.pits if r.pits is not None else "—"),
                "Kara": "Tak" if r.penalty else "—", "Kierowca": r.driver} for r in rows])


@st.fragment(run_every=5)
def live():
    heats, received, failed, empty = monitor().read()
    now = time.time()
    if failed:
        st.warning("Brak świeżego odczytu z TOP1. Ponawiam połączenie. Widoczne wyniki mogą być nieaktualne.")
    elif empty:
        st.info("Tor nie publikuje teraz przejazdu. Oczekiwanie na kolejną sesję.")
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
    render_rows(heat)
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
    st.caption("Historia jest wspólna dla widzów i znika po restarcie serwera. Zapis obejmuje tylko odebrane pomiary.")


def main():
    st.set_page_config(page_title="TOP1 Live · 4H", page_icon="🏁", layout="centered",
                       initial_sidebar_state="collapsed")
    st.title("TOP1 · Endurance 4H")
    st.caption("28.12.2026 · Wrocław · czas polski")
    st.caption("4 treningi 12:00–12:30 · Start zawodów ok. 12:55 · Kwalifikacje i wyścig 4H")
    live()
    st.link_button("Tablica RaceFacer", "https://live.racefacer.com/top1karting")


if __name__ == "__main__":
    main()
