"""Public TOP1 lap-table reader. All viewers share one bounded background scan."""
from __future__ import annotations

import re
import shutil
import threading
import time
from dataclasses import dataclass
from queue import SimpleQueue
from urllib.parse import urlsplit


URL = "https://live.racefacer.com/top1karting"
# Order of the public RaceFacer run IDs (official team numbers 1..15).
# One spare kart. This map is ONLY valid for this particular restart.
RESTART_ID = "c8c8b520-5b2c-4edf-8263-669713197b54"
ORDER = "24113 24056 24054 24061 24060 24109 24111 24062 24112 24057 24110 24055 24108 24058 24059".split()
# Observed after pit 1 (kart 16 subsequently confirmed on team 1 after pit 2).
AFTER_ONE = (1, 2, 22, 19, 21, 5, 18, 3, 8, 24, 9, 6, 14, 10, 13, 16)


def rotation(board_id, row, stint):
    if (board_id != RESTART_ID or row.uid not in ORDER or row.pits is None
            or not 1 <= stint <= row.pits + 1 <= 16 or row.in_pit):
        return None
    i = ORDER.index(row.uid)
    if str(AFTER_ONE[(i + 1 - row.pits) % 16]) != row.kart:
        return None
    return str(AFTER_ONE[(i + 2 - stint) % 16])


def gaps(heat):
    return {r.uid: r.count - len(heat.history.get(r.uid, {})) for r in heat.board.rows
            if r.count and r.count > len(heat.history.get(r.uid, {}))}


def needs_assignment(heat, row):
    """Retry a known missing kart, even if a previous scan found every time."""
    if not rotation(heat.board.uid, row, 1):
        return False
    return any(v[1] in ("—", "") for v in heat.history.get(row.uid, {}).values())


def pending(heat):
    todo = gaps(heat)
    for row in heat.board.rows:
        if row.uid not in todo and needs_assignment(heat, row):
            todo[row.uid] = 0
    return todo


def _route(route):
    req = route.request
    url = urlsplit(req.url)
    # No user-supplied URLs or credentials. Only the public timing UI and
    # its fixed Alpine dependency. Avoid loading images, ads and trackers.
    allowed = (url.scheme == "https" and url.netloc == "live.racefacer.com"
               or req.url == "https://unpkg.com/alpinejs@3.7.0/dist/cdn.min.js")
    if allowed and req.resource_type in ("document", "script", "xhr", "fetch", "stylesheet"):
        route.continue_()
    else:
        route.abort()


def _open_team(page, kart):
    # The board alternates between driver and team labels. Find by kart,
    # then verify the name in the dialog AND the lap overlap before merging.
    if not re.fullmatch(r"[0-9]{1,3}", kart):
        raise ValueError("unreadable kart")
    line = page.locator("tr:visible").filter(
        has=page.locator("td:nth-child(2)").filter(has_text=re.compile(r"^\s*"+kart+r"\s*$")))
    line.locator("td:last-child").click(timeout=2700)
    laps = page.locator("table:visible").filter(has_text="Lap Time").filter(
        has=page.get_by_text("#", exact=True))
    laps.wait_for(state="visible", timeout=6000)
    laps.locator("tr").nth(1).wait_for(state="visible", timeout=3200)
    title = re.split(r"\n\s*Close\s*\n", page.locator("body").inner_text())[-1].strip().split("\n")[0]
    cells = laps.evaluate("""t => [...t.rows].slice(0,801).map(r =>
        [...r.cells].slice(0,12).map(c => c.innerText.trim().slice(0,128)))""")
    return title, cells


def scan(targets, emit):
    from playwright.sync_api import sync_playwright, Error
    executable = shutil.which("chromium") or shutil.which("google-chrome")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=executable, headless=True,
                                     args=["--disable-dev-shm-usage"], timeout=15000)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block")
            page.set_default_timeout(5000)
            page.route("**/*", _route)
            page.goto(URL, wait_until="domcontentloaded", timeout=18000)
            page.locator("tr:visible td:last-child:has(i.fa-chevron-right)").first.wait_for(timeout=15000)
            deadline = time.monotonic() + 90
            close = page.get_by_text("Close", exact=True).filter(visible=True)
            for row in targets:
                if time.monotonic() > deadline:
                    break
                try:
                    title, cells = _open_team(page, row.kart)
                    emit(row, title, cells)
                except (Error, ValueError, IndexError):
                    pass  # A kart may have gone into the pits. Retry from a new board.
                finally:
                    if close.count():
                        close.click(timeout=2000)
                        close.wait_for(state="hidden", timeout=2200)
                time.sleep(0.35)
        finally:
            browser.close()


@dataclass
class Batch:
    key: int
    board_id: str
    targets: list
    results: SimpleQueue


class Recovery:
    """Called under Monitor.lock. The worker only puts immutable observations on a queue."""
    def __init__(self):
        self.batch = None
        self.retry_at = 0
        self.failures = 0
        self.key = None
        self.problem = ""
        self.recovered = 0

    @staticmethod
    def _work(batch):
        try:
            scan(batch.targets, lambda *args: batch.results.put(args))
        except (ImportError, FileNotFoundError):
            batch.results.put("Brak modułu odczytu historii.")
        except Exception:
            batch.results.put("RaceFacer nie udostępnił teraz tabeli okrążeń.")
        finally:
            batch.results.put(None)

    def update(self, heat, connected, merge):
        if self.key != heat.key:
            self.key = heat.key
            self.retry_at = self.failures = self.recovered = 0
            self.problem = ""
        batch = self.batch
        while batch and not batch.results.empty():
            item = batch.results.get_nowait()
            same = (batch.key == heat.key and batch.board_id == heat.board.uid)
            if item is None:
                self.batch = None
                if same and pending(heat):
                    self.failures += 1
                    self.retry_at = time.monotonic() + min(180, 10 * 2**min(5, self.failures-1))
                    self.problem = self.problem or "Część okrążeń czeka na ponowny odczyt."
                break
            if not same:
                continue
            if isinstance(item, str):
                self.problem = item
                continue
            before = len(heat.history.get(item[0].uid, {}))
            heat = merge(heat, *item)
            self.recovered += len(heat.history.get(item[0].uid, {})) - before
        needed = pending(heat)
        if not needed:
            self.retry_at = self.failures = 0
            self.problem = ""
        elif connected and not self.batch and time.monotonic() >= self.retry_at:
            targets = [r for r in heat.board.rows if r.uid in needed and not r.in_pit and r.last]
            if targets:
                targets.sort(key=lambda r: (r.team.casefold() != "circuit breakers", -needed[r.uid]))
                self.problem = ""
                self.batch = Batch(heat.key, heat.board.uid, targets, SimpleQueue())
                threading.Thread(target=self._work, args=(self.batch,), daemon=True,
                                 name="top1-lap-recovery").start()
        return heat
