"""Backup for the finished morning sessions. Device data never enters the shared monitor."""
import json

SCRIPT = """
export default function({data, setStateValue}) {
  const name = "top1-prior-v1-" + data.day;
  try {
    let saved = JSON.parse(localStorage.getItem(name) || "{}");
    const present = Object.keys(data.sessions);
    for (const id of present) saved[id] = data.sessions[id];
    if (present.length) localStorage.setItem(name, JSON.stringify(saved));
    const extra = Object.fromEntries(Object.entries(saved).filter(([id]) => !present.includes(id)));
    const value = JSON.stringify(extra);
    if (value !== data.sent && value.length < 1500000) setStateValue("extra", value);
  } catch (_) { /* Private browsing can disable local storage. */ }
}
"""


def pack(heats):
    return {f"{int(h.started)}-{h.key}": [h.stage, h.started, [
        [r.uid, r.team, [[n, *v[:8]] for n, v in h.history.get(r.uid, {}).items()]]
        for r in h.board.rows]] for h in heats if h.history}


def unpack(text, app, current):
    # Only for the requesting viewer. No IDs are sent to RaceFacer from here.
    if not isinstance(text, str) or len(text) > 1_500_000:
        return []
    try:
        payload = json.loads(text)
        if not isinstance(payload, dict) or len(payload) > 8:
            return []
        sessions = []
        for i, (stage, start, entries) in enumerate(payload.values()):
            if (stage not in (app.PRACTICE, app.RACE) or type(start) not in (int, float)
                    or not 0 < current.started - start < 43200 or app.local(start).date() != app.DAY
                    or not isinstance(entries, list) or len(entries) > app.MAX_ROWS):
                continue
            rows, history = [], {}
            for uid, team, samples in entries:
                if not app.ident(uid) or uid in history or len(samples) > app.MAX_LAPS:
                    continue
                laps = {}
                for sample in samples:
                    n, ms, kart, driver, pit, *tail = sample
                    if not app.number(n, app.MAX_LAPS) or not app.number(ms, 3600000):
                        continue
                    driver, team = app.plain(driver), app.plain(team)
                    named = bool(tail[0]) if tail else bool(driver and app.fold(driver) != app.fold(team))
                    clocks = [app.number(x, 86400000) for x in (tail[1:4] + [None]*3)[:3]]
                    laps[n] = (ms, app.plain(kart, 12), driver, bool(pit), named, *clocks)
                if laps:
                    history[uid] = dict(sorted(laps.items()))
                    rows.append(app.Row(uid, None, app.plain(team), "", "—", max(laps), None, None,
                                        None, None, "—", "—", None, False, False))
            if history:
                board = app.Board(stage, "", "", "", stage == app.RACE, None, None, None, "finished", tuple(rows))
                sessions.append(app.Heat(-i-1, start, start, start, board, stage, None, "Kopia przeglądarki", history))
        return sorted(sessions, key=lambda h: h.started)
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError, AttributeError):
        return []


def widget(st):
    if not hasattr(widget, "component"):
        widget.component = st.components.v2.component("top1_prior", js=SCRIPT)
    return widget.component
