"""Command line interface for producing immutable prediction artifacts."""

import argparse
import json
import os
from pathlib import Path

from .backtest import replay_sessions
from .data import load_collector_snapshot, parse_time
from .model import predict_as_of


def write_immutable(path, value):
    path = Path(path)
    content = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + '\n').encode('utf-8')
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if path.read_bytes() != content:
            raise ValueError(f'Output already exists with different content: {path}') from None
        return
    try:
        with os.fdopen(descriptor, 'wb') as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
    except Exception:
        path.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description='TOP1 kart performance model')
    parser.add_argument('--configuration', required=True, choices=['indoor', 'outdoor'])
    parser.add_argument('--direction', required=True, choices=['normal', 'reverse'])
    parser.add_argument('--run-type', choices=['race', 'training', 'qualifying'], default='race')
    parser.add_argument('--lookback-days', type=float, help='Use runs completed in this many days before each prediction')
    parser.add_argument('--output', required=True, help='New JSON output file')
    parser.add_argument('--as-of', required=True, help='UTC-aware cutoff timestamp')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--collector-db')
    source.add_argument('--runs-json')
    parser.add_argument('--metadata', help='Session and verified identity mapping for collector database')
    parser.add_argument('--replay', action='store_true', help='Evaluate earlier predictions against later sessions')
    args = parser.parse_args()
    if args.collector_db:
        if not args.metadata:
            parser.error('--metadata is required with --collector-db')
        metadata = json.loads(Path(args.metadata).read_text(encoding='utf-8'))
        rows, diagnostics = load_collector_snapshot(args.collector_db, metadata, args.as_of)
    else:
        rows = json.loads(Path(args.runs_json).read_text(encoding='utf-8'))
        if not isinstance(rows, list):
            parser.error('--runs-json must contain a JSON array of runs')
        diagnostics = {}
    if args.replay:
        cutoff = parse_time(args.as_of)
        rows = [row for row in rows if parse_time(row['available_at']) <= cutoff]
        result = replay_sessions(rows, args.configuration, args.direction, args.run_type, args.lookback_days)
    else:
        result = predict_as_of(args.as_of, args.configuration, args.direction, rows, run_type=args.run_type,
                               lookback_days=args.lookback_days)
    result['input_diagnostics'] = diagnostics
    write_immutable(args.output, result)
    print(json.dumps({'output': args.output, 'status': result.get('status', 'replay'),
                      'observations': len(rows)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
