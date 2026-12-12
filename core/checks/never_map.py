#!/usr/bin/env python3
"""Check that every "Never" rule of the harness names the sensor that enforces it.

harness/never-map.json (repository file) lists where the rules are (`sources`: a file,
or a glob, with the `heading` whose bullets are rules or the `word` that marks a rule
line) and, for each rule, the sensors that fail when it is broken. A rule with no
sensor is enforced by review only and must say why. The check fails when a rule is not mapped, a mapping
matches no rule, or a sensor does not resolve.

Sensor forms: `policy:<rule id>` (harness/policy/commands.json), `<path>` (a tracked
file), `<path>::<symbol>` (the symbol appears in that file).

Exit codes: 0 ok, 1 findings, 2 configuration error. `--report` prints the table.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CONFIG = Path('harness/never-map.json')
POLICY = Path('harness/policy/commands.json')
COVERAGE = ('full', 'partial', 'none')


class ConfigError(Exception):
    pass


def load(root: Path) -> dict:
    try:
        config = json.loads((root / CONFIG).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise ConfigError(f'cannot read {CONFIG}: {error}') from error
    if not isinstance(config.get('sources'), list) or not isinstance(config.get('rules'), list):
        raise ConfigError(f'{CONFIG} needs `sources` and `rules` lists')
    return config


def items(root: Path, source: dict) -> list[tuple[str, int, str]]:
    """Return (file, line number, text) for each rule a source holds."""
    path = root / source['file']
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError as error:
        raise ConfigError(f'source {source["file"]} cannot be read: {error}') from error
    found = []
    if 'heading' in source:
        inside = False
        for number, line in enumerate(lines, 1):
            if re.match(r'#{1,6} ', line):
                inside = line.lstrip('#').strip() == source['heading']
            elif inside and line.startswith('- '):
                found.append((source['file'], number, line[2:].strip()))
        if not found:
            raise ConfigError(f'{source["file"]} has no bullets under the heading {source["heading"]!r}')
    elif 'word' in source:
        pattern = re.compile(rf'\b{re.escape(source["word"])}\b')
        found = [(source['file'], n, line.strip()) for n, line in enumerate(lines, 1) if pattern.search(line)]
    else:
        raise ConfigError(f'source {source} needs `heading` or `word`')
    return found


def expand(root: Path, sources: list[dict]) -> list[dict]:
    """A `file` with `*` stands for every matching file, in path order."""
    out = []
    for source in sources:
        if '*' not in source.get('file', ''):
            out.append(source)
            continue
        matches = sorted(p.relative_to(root).as_posix() for p in root.glob(source['file']) if p.is_file())
        if not matches:
            raise ConfigError(f'source pattern {source["file"]} matches no file')
        out.extend(dict(source, file=match) for match in matches)
    return out


def sensor_problem(root: Path, sensor: str, policy_ids: set[str]) -> str | None:
    if sensor.startswith('policy:'):
        return None if sensor[7:] in policy_ids else f'no policy rule {sensor[7:]!r} in {POLICY}'
    path, _, symbol = sensor.partition('::')
    target = root / path
    if not target.is_file():
        return f'{path} does not exist'
    if symbol and symbol not in target.read_text(encoding='utf-8', errors='replace'):
        return f'{symbol!r} does not appear in {path}'
    return None


def check(root: Path) -> tuple[list[str], list[dict]]:
    config = load(root)
    try:
        policy_ids = {rule['id'] for rule in json.loads((root / POLICY).read_text(encoding='utf-8'))['rules']}
    except (OSError, ValueError, KeyError):
        policy_ids = set()
    rules = config['rules']
    findings, table = [], []
    for rule in rules:
        if not rule.get('match') or rule.get('coverage') not in COVERAGE:
            raise ConfigError(f'each rule needs `match` and `coverage` in {COVERAGE}: {rule}')
        sensors = rule.get('sensors', [])
        if (rule['coverage'] == 'none') != (not sensors):
            findings.append(f'{rule["match"]!r}: coverage `none` goes with an empty `sensors` list and only then')
        if not sensors and not rule.get('note'):
            findings.append(f'{rule["match"]!r}: a review-only rule needs a `note` saying why no sensor exists')
        for sensor in sensors:
            problem = sensor_problem(root, sensor, policy_ids)
            if problem:
                findings.append(f'{rule["match"]!r}: sensor {sensor}: {problem}')
    used = set()
    for source in expand(root, config['sources']):
        for file, number, text in items(root, source):
            hits = [i for i, rule in enumerate(rules) if rule['match'] in text]
            if not hits:
                findings.append(f'{file}:{number}: rule not mapped in {CONFIG}: {text[:100]}')
            used.update(hits)
            for i in hits:
                table.append(dict(where=f'{file}:{number}', match=rules[i]['match'],
                                  coverage=rules[i]['coverage'], sensors=rules[i].get('sensors', [])))
    for i, rule in enumerate(rules):
        if i not in used:
            findings.append(f'{rule["match"]!r} matches no rule in the sources; remove or fix it')
    return findings, table


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--report', action='store_true', help='print every rule with its coverage and sensors')
    args = parser.parse_args(argv)
    try:
        findings, table = check(args.root)
    except ConfigError as error:
        print(f'never-map: {error}', file=sys.stderr)
        return 2
    if args.report:
        for row in table:
            print(f'{row["coverage"]:<8} {row["where"]:<40} {row["match"][:50]:<50} {", ".join(row["sensors"]) or "review only"}')
    if findings:
        print('never-map: ' + str(len(findings)) + ' finding(s):', file=sys.stderr)
        print('\n'.join(f'  {line}' for line in findings), file=sys.stderr)
        return 1
    counts = {kind: sum(1 for row in table if row['coverage'] == kind) for kind in COVERAGE}
    print(f'never-map: ok, {len(table)} rules: {counts["full"]} enforced, {counts["partial"]} partly, '
          f'{counts["none"]} by review only.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
