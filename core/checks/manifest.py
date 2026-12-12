#!/usr/bin/env python3
"""Check the harness core against its manifest, and compare two repositories' cores.

harness/manifest.json lists every core file under harness/ with its SHA-256, and a
core_digest over the whole list. Comparison checks each repository against its manifest.
A detached manifest only establishes agreement with a snapshot. The check fails when
a core file differs from the manifest, is missing, or is not listed.
The repository files named in REPOSITORY_FILES are left out, since each
repository keeps its own.

After an agreed change to the core, apply it in every repository and run `--write` in
each; the manifests must then be identical.

    python3 harness/checks/manifest.py                    # check this repository
    python3 harness/checks/manifest.py --write            # rewrite the manifest
    python3 harness/checks/manifest.py --compare OTHER    # OTHER: a repository root or a manifest file

Exit codes: 0 ok, 1 findings or differences, 2 configuration error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
CORE = Path('harness')
MANIFEST = CORE / 'manifest.json'
REPOSITORY_FILES = {'budget.json', 'context.json', 'lock.json', 'never-map.json', 'stale-refs.json'}
SKIP_PARTS = {'__pycache__'}


class ConfigError(Exception):
    pass


def core_files(root: Path) -> list[str]:
    found = []
    for path in sorted((root / CORE).rglob('*')):
        relative = path.relative_to(root)
        if (not path.is_file() or relative == MANIFEST or SKIP_PARTS & set(relative.parts)
                or path.suffix == '.pyc' or (path.parent == root / CORE and path.name in REPOSITORY_FILES)):
            continue
        found.append(relative.as_posix())
    return found


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def core_digest(files: dict) -> str:
    entries = ''.join(f'{name}\0{value}\n' for name, value in sorted(files.items()))
    return hashlib.sha256(entries.encode()).hexdigest()


def build(root: Path) -> dict:
    files = {name: sha256(root / name) for name in core_files(root)}
    return {'schema_version': 1, 'core_digest': core_digest(files), 'files': files}


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ConfigError(f'{path}: cannot read: {error}') from error
    if (not isinstance(data, dict) or data.get('schema_version') != 1 or not isinstance(data.get('files'), dict)
            or not isinstance(data.get('core_digest'), str)):
        raise ConfigError(f'{path}: expected schema_version 1, core_digest and a files object')
    return data


def findings(root: Path, recorded: dict | None = None) -> list[str]:
    recorded = recorded if recorded is not None else load(root / MANIFEST)
    actual = build(root)
    found = []
    for name, value in actual['files'].items():
        if name not in recorded['files']:
            found.append(f'{name}: core file not in {MANIFEST}. If it belongs to the core, add it in every '
                         'repository and run `python3 harness/checks/manifest.py --write`; if it belongs to this '
                         'repository only, name it in REPOSITORY_FILES.')
        elif recorded['files'][name] != value:
            found.append(f'{name}: differs from {MANIFEST}. Core files are the same in every repository: make the '
                         'agreed change in each, then run `python3 harness/checks/manifest.py --write` in each.')
    for name in recorded['files']:
        if name not in actual['files']:
            found.append(f'{name}: listed in {MANIFEST} but missing. Restore it, or remove it in every repository '
                         'and run --write.')
    if not found and recorded['core_digest'] != actual['core_digest']:
        found.append(f'{MANIFEST}: core_digest is stale. Run `python3 harness/checks/manifest.py --write`.')
    return found


def compare(mine: dict, theirs: dict) -> list[str]:
    lines = []
    for name in sorted(set(mine['files']) | set(theirs['files'])):
        a, b = mine['files'].get(name), theirs['files'].get(name)
        if a is None:
            lines.append(f'only in the other repository: {name}')
        elif b is None:
            lines.append(f'only in this repository: {name}')
        elif a != b:
            lines.append(f'differs: {name}')
    return lines


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--write', action='store_true', help='rewrite harness/manifest.json from the files')
    mode.add_argument('--compare', metavar='OTHER', help='another repository root, or its manifest file')
    args = parser.parse_args(argv)
    try:
        if args.write:
            data = build(root)
            (root / MANIFEST).write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
            print(f'manifest: wrote {len(data["files"])} core files, core_digest {data["core_digest"][:12]}.')
            return 0
        if args.compare:
            other = Path(args.compare).absolute()
            path = other / MANIFEST if other.is_dir() else other
            mine, theirs = load(root / MANIFEST), load(path)
            lines = [f'{root}: {line}' for line in findings(root, mine)]
            if path.parts[-2:] == MANIFEST.parts:
                peer = path.parents[1]
                lines.extend(f'{peer}: {line}' for line in findings(peer, theirs))
                match = 'same core'
            else:
                if theirs['core_digest'] != core_digest(theirs['files']):
                    lines.append(f'{path}: core_digest is stale')
                match = 'snapshot matches (other tree not checked)'
            lines.extend(compare(mine, theirs))
            for line in lines:
                print(line)
            if lines:
                print(f'manifest: {len(lines)} finding(s).')
                return 1
            print(f'manifest: {match}, {len(mine["files"])} files, core_digest {mine["core_digest"][:12]}.')
            return 0
        found = findings(root)
    except ConfigError as error:
        print(f'manifest: {error}', file=sys.stderr)
        return 2
    for line in found:
        print(line)
    if found:
        print(f'manifest: {len(found)} finding(s).')
        return 1
    data = build(root)
    print(f'manifest: ok, {len(data["files"])} core files match, core_digest {data["core_digest"][:12]}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
