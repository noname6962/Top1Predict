"""Print private collector runs for an administrator to verify locally."""
import argparse
import csv
from pathlib import Path
import sqlite3
import sys


def main():
    parser = argparse.ArgumentParser(description='Lokalna lista występów do ręcznej identyfikacji')
    parser.add_argument('--db', required=True)
    args = parser.parse_args()
    path = Path(args.db).expanduser().resolve(strict=True)
    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    try:
        db.row_factory = sqlite3.Row
        rows = db.execute('SELECT s.started_at,s.source_name,s.session_id,r.run_id,r.driver_name,'
                          'r.kart_number,r.kart_id,r.kart_type FROM runs r '
                          'JOIN sessions s ON s.session_id=r.session_id ORDER BY s.started_at,r.run_id')
        writer = csv.writer(sys.stdout, delimiter='\t', lineterminator='\n')
        writer.writerow(['started_at', 'source_name', 'session_id', 'run_id', 'driver_name',
                         'kart_number', 'kart_id', 'kart_type'])
        for row in rows:
            writer.writerow(tuple(row))
    finally:
        db.close()


if __name__ == '__main__':
    main()
