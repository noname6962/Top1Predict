"""Lokalny zapis całego wydarzenia i oryginalnych plików w SQLite."""
import json
import sqlite3
from contextlib import closing

SCHEMA_VERSION = 1


def save_event(path, document):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS event (id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL, payload TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO event(id, version, payload) VALUES(1, ?, ?)",
                   (SCHEMA_VERSION, json.dumps(document, ensure_ascii=False)))


def load_event(path):
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT version, payload FROM event WHERE id=1").fetchone()
    if not row:
        raise ValueError("Plik nie zawiera wydarzenia.")
    if row[0] != SCHEMA_VERSION:
        raise ValueError("Nieobsługiwana wersja pliku wydarzenia.")
    return json.loads(row[1])
