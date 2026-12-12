#!/usr/bin/env python3
"""Check the format of the harness eval cases.

harness/evals/core-cases.json is the shared core set, the same in every repository;
spdd/harness/eval-cases.json holds this repository's own cases in the same format and
names the core file. The check fails on a missing field, an unknown priority or
applicability, a duplicate ID, a repository ID that reuses a core ID, or a core case
that names a stack tool (core cases must hold in any repository).

    python3 harness/checks/evals.py [--list]

Exit 0 clean, 1 findings, 2 a file cannot be read.
"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
CORE = Path('harness/evals/core-cases.json')
REPOSITORY = Path('spdd/harness/eval-cases.json')
FIELDS = ('id', 'scenario', 'priority', 'prompt', 'expected', 'applicability', 'fixture', 'assertion_method')
PRIORITIES = {'P0', 'P1', 'P2'}
APPLICABILITY = {'required', 'conditional', 'discovery_only'}
STACK_TERMS = re.compile(r'\b(pnpm|npm|cargo|clippy|nextest|vitest|playwright|msw|tsx|react|remix|rust|'
                         r'axum|postgres|superpowers|view-kit)\b|@app/|validate:', re.I)


def load(root, path):
    try:
        data = json.loads((root / path).read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f'{path}: cannot read: {error}') from error
    if not isinstance(data, dict) or not isinstance(data.get('cases'), list):
        raise ValueError(f'{path}: expected an object with a cases list')
    return data


def problems(root=ROOT):
    core, repository = load(root, CORE), load(root, REPOSITORY)
    found = []
    for path, data, kind in ((CORE, core, 'core'), (REPOSITORY, repository, 'repository')):
        if data.get('schema_version') != 1 or data.get('set') != kind:
            found.append(f'{path}: needs schema_version 1 and set "{kind}"')
        if not isinstance(data.get('profile'), dict):
            found.append(f'{path}: needs a profile object')
        seen = set()
        for index, case in enumerate(data['cases']):
            where = f'{path}: case {case.get("id", index) if isinstance(case, dict) else index}'
            if not isinstance(case, dict):
                found.append(f'{where}: not an object')
                continue
            for field in FIELDS:
                if not isinstance(case.get(field), str) or not case[field].strip():
                    found.append(f'{where}: missing {field}')
            if not isinstance(case.get('priority'), str) or case['priority'] not in PRIORITIES:
                found.append(f'{where}: priority must be one of {sorted(PRIORITIES)}')
            if not isinstance(case.get('applicability'), str) or case['applicability'] not in APPLICABILITY:
                found.append(f'{where}: applicability must be one of {sorted(APPLICABILITY)}')
            if 'from' in case and (not isinstance(case['from'], list)
                                   or not all(isinstance(x, str) and x for x in case['from'])):
                found.append(f'{where}: from must be a list of earlier IDs')
            if not isinstance(case.get('id'), str):
                continue
            if case['id'] in seen:
                found.append(f'{where}: duplicate ID')
            seen.add(case.get('id'))
            if kind == 'core':
                text = ' '.join(str(case.get(field, '')) for field in ('scenario', 'prompt', 'expected'))
                term = STACK_TERMS.search(text)
                if term:
                    found.append(f'{where}: names a stack tool ({term[0]}); move it to {REPOSITORY}')
    if repository.get('core') != str(CORE):
        found.append(f'{REPOSITORY}: core must be "{CORE}"')
    def valid_ids(data):
        return {c['id'] for c in data['cases'] if isinstance(c, dict) and isinstance(c.get('id'), str)}

    clash = valid_ids(core) & valid_ids(repository)
    if clash:
        found.append(f'{REPOSITORY}: IDs reuse core IDs: {sorted(clash)}')
    return found, core, repository


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('--list', action='store_true', help='print every case ID and scenario')
    args = parser.parse_args(argv)
    try:
        found, core, repository = problems(root)
    except ValueError as error:
        print(f'evals: {error}', file=sys.stderr)
        return 2
    for problem in found:
        print(f'evals: {problem}', file=sys.stderr)
    if args.list:
        for data in (core, repository):
            for case in (c for c in data['cases'] if isinstance(c, dict)):
                print(f'{case.get("id")}\t{case.get("priority")}\t{case.get("applicability")}\t{case.get("scenario")}')
    if found:
        return 1
    print(f'evals: ok, {len(core["cases"])} core and {len(repository["cases"])} repository cases.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
