#!/usr/bin/env python3
"""Check that the instruction files an agent loads stay within the context budget.

Every agent session reads the entry file, the AGENTS.md chain down to its working
directory, the skill descriptions, and the workflow of the phase it is in. Each of these
has a limit, the same in every repository:

| Budget | Limit | Why |
| --- | --- | --- |
| entry-words | root AGENTS.md <= 900 words | loaded in every session |
| agents-chain | AGENTS.md files from the root down to any directory <= 32 KiB | Codex joins them and stops at 32 KiB |
| skill-description | description <= 1024 characters | Agent Skills specification limit |
| skill-lines | SKILL.md <= 500 lines | the body loads whole when the skill runs |
| workflow-words | each spdd/workflows/<phase>.md <= 800 words | read whole for the phase |

A repository that cannot meet a limit yet lists the file in harness/budget.json with the
size it has now and the reason. The listed size only goes down: a file above it fails, a
file below it fails until `--shrink` lowers it, and a file back within the limit fails
until its entry is removed.

    python3 harness/checks/context_budget.py [--report] [--shrink]

Exit codes: 0 ok, 1 findings, 2 configuration error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
CONFIG = Path('harness/budget.json')
ENTRY = Path('AGENTS.md')
WORKFLOWS = Path('spdd/workflows')
SKILL_DIRS = (Path('.agents/skills'), Path('.claude/skills'))
LIMITS = {
    'entry-words': 900,
    'agents-chain': 32 * 1024,
    'skill-description': 1024,
    'skill-lines': 500,
    'workflow-words': 800,
}
UNITS = {'entry-words': 'words', 'agents-chain': 'bytes', 'skill-description': 'characters',
         'skill-lines': 'lines', 'workflow-words': 'words'}
FIXES = {
    'entry-words': 'Move detail into the file it links to; the entry file is a map.',
    'agents-chain': 'Move reference sections of the nested AGENTS.md into files it links to, read on demand.',
    'skill-description': 'Say what the skill does and when to use it; move the rest into SKILL.md.',
    'skill-lines': 'Move reference material into files next to SKILL.md that it links to.',
    'workflow-words': 'Move examples and reference tables into files the workflow links to.',
}
SKIP = {'.git', 'node_modules', 'target', 'dist', 'build', '.turbo', '.next', 'coverage', '.venv', '__pycache__'}


class ConfigError(Exception):
    pass


def words(path: Path) -> int:
    return len(path.read_text(encoding='utf-8').split())


def instruction_files(root: Path, names: tuple[str, ...]) -> list[Path]:
    """Relative paths of files with one of the names, from git when the root is a repository."""
    try:
        raw = subprocess.run(['git', 'ls-files', '-z', '-co', '--exclude-standard'], cwd=root,
                             capture_output=True, check=True).stdout
        listed = [os.fsdecode(path) for path in raw.split(b'\0') if path]
    except (OSError, subprocess.CalledProcessError):
        listed = []
        for directory, subdirs, files in os.walk(root):
            subdirs[:] = [d for d in subdirs if d not in SKIP]
            listed += [str(Path(directory, f).relative_to(root)) for f in files]
    return sorted(Path(p) for p in listed if Path(p).name in names and (root / p).is_file())


def chains(root: Path) -> dict[str, int]:
    """Bytes Codex loads in each directory that has instructions: AGENTS.md (or the
    override) of the root and of every directory down to it."""
    per_dir = {}
    for path in instruction_files(root, ('AGENTS.md', 'AGENTS.override.md')):
        if path.name == 'AGENTS.md' and (root / path.parent / 'AGENTS.override.md').is_file():
            continue
        per_dir[path.parent] = path
    result = {}
    for directory, path in per_dir.items():
        result[str(path)] = sum((root / per_dir[part]).stat().st_size
                                for part in {directory, *directory.parents} if part in per_dir)
    return result


def description(path: Path) -> str:
    text = path.read_text(encoding='utf-8')
    match = re.match(r'---\n(.*?)\n---', text, re.S)
    if not match:
        return ''
    lines = match.group(1).splitlines()
    for index, line in enumerate(lines):
        found = re.match(r'description:\s*(.*)$', line)
        if not found:
            continue
        value = found.group(1).strip()
        rest = []
        for follow in lines[index + 1:]:
            if follow and not follow[0].isspace():
                break
            rest.append(follow.strip())
        if value in ('>', '>-', '|', '|-', '>+', '|+'):
            joiner = '\n' if value.startswith('|') else ' '
            return joiner.join(line for line in rest if line).strip()
        value = ' '.join([value, *[line for line in rest if line]]).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        return value
    return ''


def skills(root: Path) -> list[Path]:
    seen, found = set(), []
    for base in SKILL_DIRS:
        for path in sorted((root / base).glob('*/SKILL.md')):
            real = path.resolve()
            if real not in seen:
                seen.add(real)
                found.append(path.relative_to(root))
    return found


def measure(root: Path) -> list[tuple[str, str, int]]:
    """(budget, path, size) for every file the budgets cover."""
    sizes = []
    if (root / ENTRY).is_file():
        sizes.append(('entry-words', str(ENTRY), words(root / ENTRY)))
    for path, size in sorted(chains(root).items()):
        sizes.append(('agents-chain', path, size))
    for path in skills(root):
        sizes.append(('skill-description', str(path), len(description(root / path))))
        sizes.append(('skill-lines', str(path), len((root / path).read_text(encoding='utf-8').splitlines())))
    if (root / WORKFLOWS).is_dir():
        for path in sorted((root / WORKFLOWS).glob('*.md')):
            sizes.append(('workflow-words', str(path.relative_to(root)), words(path)))
    return sizes


def load_exceptions(root: Path) -> list[dict]:
    try:
        config = json.loads((root / CONFIG).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ConfigError(f'{CONFIG}: cannot read: {error}') from error
    entries = config.get('exceptions') if isinstance(config, dict) else None
    if not isinstance(entries, list):
        raise ConfigError(f'{CONFIG}: expected an object with an exceptions list')
    for entry in entries:
        if (not isinstance(entry, dict) or entry.get('budget') not in LIMITS
                or not isinstance(entry.get('path'), str) or not isinstance(entry.get('max'), int)
                or not isinstance(entry.get('reason'), str) or not entry['reason'].strip()):
            raise ConfigError(f'{CONFIG}: each exception needs budget (one of {sorted(LIMITS)}), '
                              f'path, an integer max and a reason; got {entry!r}')
    return entries


def findings(root: Path) -> list[str]:
    exceptions = {(e['budget'], e['path']): e for e in load_exceptions(root)}
    found = []
    measured = set()
    for budget, path, size in measure(root):
        measured.add((budget, path))
        limit, unit = LIMITS[budget], UNITS[budget]
        entry = exceptions.get((budget, path))
        if entry is None:
            if size > limit:
                found.append(f'{path}: {budget} is {size} {unit}, over the limit of {limit}. {FIXES[budget]}')
        elif size <= limit:
            found.append(f'{CONFIG}: {path} is back within {budget} ({size} <= {limit} {unit}). Remove its exception.')
        elif size > entry['max']:
            found.append(f'{path}: {budget} grew to {size} {unit}, above the {entry["max"]} listed in {CONFIG} '
                         f'(limit {limit}). {FIXES[budget]}')
        elif size < entry['max']:
            found.append(f'{CONFIG}: {path} shrank to {size} {unit} for {budget}. Lower its max with '
                         '`python3 harness/checks/context_budget.py --shrink`.')
    for key in exceptions:
        if key not in measured:
            found.append(f'{CONFIG}: exception for {key[1]} ({key[0]}) matches no file. Remove it.')
    return found


def shrink(root: Path) -> int:
    path = root / CONFIG
    config = json.loads(path.read_text(encoding='utf-8'))
    sizes = {(budget, file): size for budget, file, size in measure(root)}
    changed = 0
    for entry in config['exceptions']:
        size = sizes.get((entry['budget'], entry['path']))
        if size is not None and LIMITS[entry['budget']] < size < entry['max']:
            entry['max'] = size
            changed += 1
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return changed


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--report', action='store_true', help='print every measured file and its limit')
    parser.add_argument('--shrink', action='store_true', help='lower listed sizes to what the files have now')
    args = parser.parse_args(argv)
    try:
        if args.shrink:
            print(f'context-budget: lowered {shrink(root)} exception(s).')
            return 0
        if args.report:
            for budget, path, size in measure(root):
                print(f'{budget:18} {size:>7} / {LIMITS[budget]:<6} {path}')
        found = findings(root)
    except ConfigError as error:
        print(f'context-budget: {error}', file=sys.stderr)
        return 2
    for line in found:
        print(line)
    if found:
        print(f'context-budget: {len(found)} finding(s).')
        return 1
    print(f'context-budget: ok, {len(measure(root))} measurements within {len(LIMITS)} budgets.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
