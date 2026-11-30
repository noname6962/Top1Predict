"""Create and verify a consistent, non-overwriting SQLite backup."""

import argparse
import os
from pathlib import Path
import sqlite3
import tempfile


def backup_database(source, destination):
    source = Path(source).expanduser().resolve(strict=True)
    destination = Path(destination).expanduser().absolute()
    if not source.is_file():
        raise ValueError('Źródło musi być istniejącym plikiem SQLite')
    if destination.exists():
        raise FileExistsError(f'Plik docelowy już istnieje: {destination}')
    if not destination.parent.is_dir():
        raise FileNotFoundError(f'Katalog docelowy nie istnieje: {destination.parent}')
    if source == destination.resolve():
        raise ValueError('Baza źródłowa i kopia muszą mieć różne ścieżki')

    descriptor, name = tempfile.mkstemp(prefix='.top1-backup-', suffix='.sqlite', dir=destination.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        source_connection = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True, timeout=30)
        try:
            target_connection = sqlite3.connect(temporary, timeout=30)
            try:
                source_connection.backup(target_connection, pages=256, sleep=0.05)
                result = target_connection.execute('PRAGMA integrity_check').fetchall()
                if result != [('ok',)]:
                    raise ValueError(f'Kontrola integralności kopii nie powiodła się: {result}')
            finally:
                target_connection.close()
        finally:
            source_connection.close()
        # Windows rename fails when destination exists. On POSIX a hard link
        # supplies the same no-overwrite guarantee. Both operate on one volume.
        if os.name == 'nt':
            os.rename(temporary, destination)
        else:
            os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description='Bezpieczna kopia bazy SQLite kolektora')
    parser.add_argument('--source', required=True, help='Ścieżka do istniejącej bazy SQLite')
    parser.add_argument('--output', required=True, help='Ścieżka do nowego pliku kopii')
    args = parser.parse_args()
    try:
        path = backup_database(args.source, args.output)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f'Nie utworzono kopii: {error}\n')
    print(f'Kopia utworzona i sprawdzona: {path}')


if __name__ == '__main__':
    main()
