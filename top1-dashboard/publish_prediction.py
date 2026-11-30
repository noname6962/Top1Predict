"""Queue an existing model prediction for the collector's cloud sync worker."""

import argparse
import json
import sqlite3
import uuid
from pathlib import Path


def queue_prediction(database, prediction_path):
    database = Path(database).expanduser().resolve(strict=True)
    prediction_path = Path(prediction_path).expanduser().resolve(strict=True)
    payload = json.loads(prediction_path.read_text(encoding='utf-8'))
    if not isinstance(payload, dict) or not isinstance(payload.get('prediction_id'), str):
        raise ValueError('Plik nie zawiera identyfikatora prognozy')
    if not isinstance(payload.get('results'), list) or not isinstance(payload.get('pairs'), list):
        raise ValueError('Prognoza wymaga pól results i pairs')
    prediction_id = payload['prediction_id']
    if not prediction_id or len(prediction_id) > 200:
        raise ValueError('Nieprawidłowy identyfikator prognozy')
    object_id = 'prediction:' + prediction_id
    state = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    db = sqlite3.connect(database.as_uri() + '?mode=rw', uri=True, timeout=10)
    try:
        db.execute('BEGIN IMMEDIATE')
        existing = db.execute('SELECT state FROM published_state WHERE object_id = ?', (object_id,)).fetchone()
        if existing:
            if existing[0] != state:
                raise ValueError('Ten identyfikator prognozy ma już inną treść')
            db.rollback()
            return False
        revision_row = db.execute('UPDATE sync_sequence SET revision = revision + 1 WHERE id = 1 RETURNING revision').fetchone()
        if revision_row is None:
            raise ValueError('Brak sekwencji synchronizacji kolektora')
        revision = revision_row[0]
        message_id = str(uuid.uuid5(uuid.NAMESPACE_URL, object_id))
        message = dict(payload)
        message.update(message_id=message_id, object_id=object_id, revision=revision)
        db.execute('INSERT INTO outbox(message_id, object_id, kind, revision, payload) VALUES (?, ?, ?, ?, ?)',
                   (message_id, object_id, 'prediction', revision, json.dumps(message, ensure_ascii=False)))
        db.execute('INSERT INTO published_state(object_id, state) VALUES (?, ?)', (object_id, state))
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description='Przekaż prognozę do kolejki publikacji')
    parser.add_argument('--db', required=True)
    parser.add_argument('--prediction', required=True)
    args = parser.parse_args()
    try:
        queued = queue_prediction(args.db, args.prediction)
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f'Nie dodano prognozy: {error}\n')
    print('Prognozę dodano do kolejki.' if queued else 'Ta prognoza jest już w kolejce lub została wysłana.')


if __name__ == '__main__':
    main()
