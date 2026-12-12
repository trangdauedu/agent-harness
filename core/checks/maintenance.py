#!/usr/bin/env python3
"""Check the harness maintenance log and say when the next review is due.

spdd/harness/maintenance-log.json records each maintenance review that
harness/maintenance.md describes. The check fails on an entry with a missing or unknown
field, dates out of order, or an eval case ID that neither eval file defines. `--due`
prints when the next monthly review is due and exits 1 when it is due now; the gate does
not run `--due`, so time passing never fails a change.

    python3 harness/checks/maintenance.py [--due]

Exit codes: 0 ok (or not due), 1 findings (or due), 2 configuration error.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
LOG = Path('spdd/harness/maintenance-log.json')
EVAL_FILES = (Path('harness/evals/core-cases.json'), Path('spdd/harness/eval-cases.json'))
TRIGGERS = {'model-change', 'monthly', 'core-change'}
EVAL_RESULTS = {'pass', 'fail', 'not-run'}
ABLATION_RESULTS = {'kept', 'removed', 'not-tried'}
FIELDS = {'date', 'trigger', 'core_digest', 'hosts', 'evals', 'ablation', 'decision'}
INTERVAL_DAYS = 31


class ConfigError(Exception):
    pass


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ConfigError(f'{path}: cannot read: {error}') from error


def load(root: Path) -> list:
    data = read_json(root / LOG)
    if not isinstance(data, dict) or data.get('schema_version') != 1 or not isinstance(data.get('entries'), list):
        raise ConfigError(f'{LOG}: expected schema_version 1 and an entries list')
    return data['entries']


def case_ids(root: Path) -> set[str]:
    ids = set()
    for path in EVAL_FILES:
        data = read_json(root / path)
        ids |= {case.get('id') for case in data.get('cases', []) if isinstance(case, dict) and text(case.get('id'))}
    return ids


def text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def entry_findings(index: int, entry, known: set[str]) -> list[str]:
    where = f'{LOG}: entry {index + 1}'
    if not isinstance(entry, dict):
        return [f'{where}: not an object']
    found = []
    missing, extra = FIELDS - set(entry), set(entry) - FIELDS
    if missing:
        found.append(f'{where}: missing {", ".join(sorted(missing))}')
    if extra:
        found.append(f'{where}: unknown field {", ".join(sorted(extra))}')
    try:
        dt.date.fromisoformat(entry.get('date', ''))
    except (TypeError, ValueError):
        found.append(f'{where}: date must be YYYY-MM-DD')
    if entry.get('trigger') not in TRIGGERS:
        found.append(f'{where}: trigger must be one of {sorted(TRIGGERS)}')
    if not re.fullmatch(r'[0-9a-f]{12,64}', str(entry.get('core_digest', ''))):
        found.append(f'{where}: core_digest must be 12 to 64 hex characters from harness/manifest.json')
    hosts = entry.get('hosts')
    if not isinstance(hosts, dict) or not all(text(k) and text(v) for k, v in hosts.items()):
        found.append(f'{where}: hosts must map each host run to the model it reported')
    evals = entry.get('evals')
    if not isinstance(evals, dict) or evals.get('result') not in EVAL_RESULTS:
        found.append(f'{where}: evals.result must be one of {sorted(EVAL_RESULTS)}')
    else:
        ran = evals['result'] != 'not-run'
        if not ran and not text(evals.get('reason')):
            found.append(f'{where}: evals not run needs a reason')
        cases = evals.get('cases', [])
        if not isinstance(cases, list) or (ran and not cases):
            found.append(f'{where}: evals.cases must list the case IDs run')
        else:
            unknown = sorted(str(case) for case in cases if not text(case) or case not in known)
            if unknown:
                found.append(f'{where}: unknown eval case {", ".join(unknown)}')
        if ran and not text(evals.get('evidence')):
            found.append(f'{where}: evals.evidence must say where the transcripts are')
        if ran and not hosts:
            found.append(f'{where}: an eval that ran needs at least one host')
    ablation = entry.get('ablation')
    if (not isinstance(ablation, dict) or ablation.get('result') not in ABLATION_RESULTS
            or not text(ablation.get('reason'))):
        found.append(f'{where}: ablation needs result (one of {sorted(ABLATION_RESULTS)}) and a reason')
    elif ablation['result'] != 'not-tried' and not text(ablation.get('component')):
        found.append(f'{where}: ablation needs the component tried')
    if not text(entry.get('decision')):
        found.append(f'{where}: decision must say what changes follow, or "No change."')
    return found


def findings(root: Path) -> list[str]:
    entries, known = load(root), case_ids(root)
    found = []
    for index, entry in enumerate(entries):
        found += entry_findings(index, entry, known)
    dates = [entry.get('date') for entry in entries if isinstance(entry, dict)]
    if all(isinstance(d, str) for d in dates) and dates != sorted(dates):
        found.append(f'{LOG}: entries must be in date order, oldest first')
    return found


def due(root: Path, today: dt.date) -> tuple[bool, str]:
    entries = load(root)
    if not entries:
        return True, 'no maintenance review recorded yet; one is due now'
    last = dt.date.fromisoformat(entries[-1]['date'])
    next_due = last + dt.timedelta(days=INTERVAL_DAYS)
    if today > next_due:
        return True, f'last review {last.isoformat()}; the monthly review was due {next_due.isoformat()}'
    return False, f'last review {last.isoformat()}; next monthly review due {next_due.isoformat()}'


def main(argv: list[str] | None = None, root: Path = ROOT, today: dt.date | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--due', action='store_true', help='say when the next monthly review is due')
    args = parser.parse_args(argv)
    try:
        found = findings(root)
        if args.due and not found:
            is_due, message = due(root, today or dt.date.today())
            print(f'maintenance: {message}.')
            return 1 if is_due else 0
    except ConfigError as error:
        print(f'maintenance: {error}', file=sys.stderr)
        return 2
    for line in found:
        print(line)
    if found:
        print(f'maintenance: {len(found)} finding(s).')
        return 1
    print(f'maintenance: ok, {len(load(root))} entr{"y" if len(load(root)) == 1 else "ies"}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
