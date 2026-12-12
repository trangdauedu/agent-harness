#!/usr/bin/env python3
"""Fail when harness files mention tools or models the harness no longer runs.

Core harness check: Python 3.10+ standard library only, no repository imports, so the same
file works in any stack. The repository supplies `harness/stale-refs.json`:

    {"scope": [globs], "exclude": [globs], "baseline": [{"path": p, "term": t, "count": n}]}

`scope` names the harness files (entry files, skills, protocol, workflows, templates);
historical records such as slice reviews and change logs stay out of scope. The baseline
lists findings that existed when the check was introduced. It may only shrink: a count above
the baseline is a new finding, a count below it means the baseline must be lowered with
`--shrink-baseline`.

Exit codes: 0 clean, 1 findings or stale baseline, 2 configuration error.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

TERMS = {
    'auggie': (re.compile(r'\bauggie\b', re.I),
               'Auggie is not configured for the harness; name the step tool-neutrally '
               '(search the repository, use an LSP if present, then read the file).'),
    'zep': (re.compile(r'\bzep(?:-arch)?\b', re.I),
            'zep-arch was retired on 2026-10-15; drop the reference.'),
    'superpowers': (re.compile(r'\bsuperpowers\b', re.I),
                    'The superpowers plugin is not part of the harness; link the SPDD workflow '
                    'instead, or move the material to docs/archive/.'),
    'model-name': (re.compile(r'\b(?:opus|sonnet|haiku)\b|\b(?:fable|gemini)[ -]?\d'
                              r'|\bclaude-(?:opus|sonnet|haiku|fable)\b|\bgpt[ -]?(?:\d|o\d|sol)\b', re.I),
                   'Name the role (lead, worker, reviewer), not a model; models per role belong '
                   'in harness.config.yaml.'),
    'legacy-spdd-command': (re.compile(r'(?<![\w./-])/spdd-[a-z]'),
                            'The /spdd-* commands were replaced by the spdd skill: `spdd <phase> <slice>`.'),
}
CONFIG = Path('harness') / 'stale-refs.json'


class ConfigError(Exception):
    pass


def glob_regex(glob):
    """Translate a repository glob (`*`, `**`, `?`) into an anchored regular expression."""
    out, i = '', 0
    while i < len(glob):
        if glob.startswith('**/', i):
            out, i = out + '(?:.*/)?', i + 3
        elif glob.startswith('**', i):
            out, i = out + '.*', i + 2
        elif glob[i] == '*':
            out, i = out + '[^/]*', i + 1
        elif glob[i] == '?':
            out, i = out + '[^/]', i + 1
        else:
            out, i = out + re.escape(glob[i]), i + 1
    return re.compile(f'^{out}$')


def tracked_files(root):
    result = subprocess.run(['git', 'ls-files', '-z'], cwd=root, capture_output=True, check=False)
    if result.returncode != 0:
        raise ConfigError(f'git ls-files failed in {root}: {result.stderr.decode().strip()}')
    return sorted(path for path in result.stdout.decode().split('\0') if path)


def load_config(root):
    path = root / CONFIG
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError as error:
        raise ConfigError(f'{CONFIG} not found; create it with "scope", "exclude" and "baseline".') from error
    except json.JSONDecodeError as error:
        raise ConfigError(f'{CONFIG} is not valid JSON: {error}') from error
    if not isinstance(config.get('scope'), list) or not config['scope']:
        raise ConfigError(f'{CONFIG} needs a non-empty "scope" list of globs.')
    for entry in config.get('baseline', []):
        if set(entry) != {'path', 'term', 'count'} or entry['term'] not in TERMS or entry['count'] < 1:
            raise ConfigError(f'{CONFIG} baseline entry {entry} needs path, a known term and count >= 1.')
    return config


def in_scope(files, config):
    scope = [glob_regex(glob) for glob in config['scope']]
    exclude = [glob_regex(glob) for glob in config.get('exclude', [])]
    return [path for path in files
            if any(rx.match(path) for rx in scope) and not any(rx.match(path) for rx in exclude)]


def scan(root, paths):
    findings = []
    for path in paths:
        try:
            text = (root / path).read_text(encoding='utf-8')
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for term, (pattern, _) in TERMS.items():
                findings.extend((path, term, number, line.strip()) for _ in pattern.finditer(line))
    return findings


def compare(findings, baseline):
    counts = {}
    for path, term, *_ in findings:
        counts[(path, term)] = counts.get((path, term), 0) + 1
    allowed = {(entry['path'], entry['term']): entry['count'] for entry in baseline}
    new = {key: count - allowed.get(key, 0) for key, count in counts.items() if count > allowed.get(key, 0)}
    stale = {key: (count, counts.get(key, 0)) for key, count in allowed.items() if counts.get(key, 0) < count}
    return counts, new, stale


def shrunk(baseline, counts):
    entries = []
    for entry in baseline:
        count = min(entry['count'], counts.get((entry['path'], entry['term']), 0))
        if count:
            entries.append(dict(entry, count=count))
    return entries


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--root', default='.', help='repository root (default: current directory)')
    parser.add_argument('--shrink-baseline', action='store_true',
                        help='lower baseline counts to what remains; never raises them')
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        config = load_config(root)
        paths = in_scope(tracked_files(root), config)
    except ConfigError as error:
        print(f'stale-refs: {error}', file=sys.stderr)
        return 2
    findings = scan(root, paths)
    baseline = config.get('baseline', [])
    counts, new, stale = compare(findings, baseline)
    if new:
        print(f'stale-refs: {sum(new.values())} new reference(s) to retired tools or model names '
              f'in {len(paths)} harness files:', file=sys.stderr)
        for path, term, number, line in findings:
            if (path, term) in new:
                print(f'  {path}:{number}: [{term}] {line[:120]}', file=sys.stderr)
        for term in sorted({term for _, term in new}):
            print(f'  fix [{term}]: {TERMS[term][1]}', file=sys.stderr)
        return 1
    if stale and args.shrink_baseline:
        config['baseline'] = shrunk(baseline, counts)
        (root / CONFIG).write_text(json.dumps(config, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        print(f'stale-refs: baseline lowered for {len(stale)} entr(y/ies) in {CONFIG}.')
        return 0
    if stale:
        print('stale-refs: the baseline is higher than what remains; run '
              '`python3 harness/checks/stale_refs.py --shrink-baseline` and commit the result:', file=sys.stderr)
        for (path, term), (was, now) in sorted(stale.items()):
            print(f'  {path} [{term}]: baseline {was}, found {now}', file=sys.stderr)
        return 1
    left = sum(entry['count'] for entry in baseline)
    print(f'stale-refs: ok, {len(paths)} harness files, {left} baselined reference(s) left.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
