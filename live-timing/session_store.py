"""Small, process-independent checkpoint on the current Streamlit host."""
import json
import os
import tempfile
from dataclasses import asdict, replace
from pathlib import Path


CACHE = Path.home() / ".cache" / "top1predict" / "heats-v1.json"
MAX_SIZE = 24 * 1024 * 1024


def checkpoint(heats, path=None):
    path = path or CACHE
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    # Copy the metadata, not every timing tuple on each board refresh.
    packet = [dict(asdict(replace(h, history={})), history=h.history) for h in heats]
    raw = json.dumps(packet, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > MAX_SIZE:
        raise ValueError("checkpoint too large")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(raw)
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def restore(Heat, Board, Row, path=None):
    path = path or CACHE
    if not path.exists():
        return []
    with path.open("rb") as f:
        raw = f.read(MAX_SIZE + 1)
    if len(raw) > MAX_SIZE:
        raise ValueError("checkpoint too large")
    heats = []
    for h in json.loads(raw):
        b = h.pop("board")
        rows = tuple(Row(**r) for r in b.pop("rows"))
        history = {uid: {int(n): tuple(lap) for n, lap in laps.items()}
                   for uid, laps in h.pop("history").items()}
        heats.append(Heat(board=Board(rows=rows, **b), history=history, **h))
    return heats
