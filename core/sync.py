#!/usr/bin/env python3
"""Pin this repository's harness core to a release of the shared harness repository.

The core under harness/ is copied from a tagged release of the shared repository
(`core/` there). harness/lock.json records where it came from (source, ref, commit),
the release's core_digest and the SHA-256 of every file that was copied. Repository
files (budget.json, context.json, lock.json, never-map.json, stale-refs.json) are never
touched.

    python3 harness/sync.py check                       # offline: files match the lock
    python3 harness/sync.py files [--json]              # paths the lock manages
    python3 harness/sync.py update --source SRC --ref TAG [--force] [--no-generate]

SRC is a git URL or a local checkout of the shared repository. `update` copies the
release's core into harness/, deletes core files the release no longer has, writes the
lock and regenerates .claude/ and .codex/ from the new core. It refuses to overwrite a
core file that was changed here unless that file is listed in `local_patches` or
--force is given.

`local_patches` holds {"path": ..., "reason": ...} entries for core files that were
changed here on purpose. The list only shrinks: an entry whose file matches the lock
again is a finding until it is removed. The real fix belongs in the shared repository.

Exit codes: 0 ok, 1 findings, 2 configuration error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
# In a project the script is harness/sync.py; run from the shared repository's core/, it
# works on the current directory, which is how a project takes its first release.
ROOT = HERE.parent if HERE.name == 'harness' else Path.cwd()
LOCK = Path('harness/lock.json')
MANIFEST = Path('harness/manifest.json')
RELEASE_CORE = Path('core')
GENERATORS = (('harness/agents/generate.py',), ('harness/policy/generate.py',))


class ConfigError(Exception):
    pass


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ConfigError(f'{path}: cannot read: {error}') from error
    if not isinstance(data, dict):
        raise ConfigError(f'{path}: expected a JSON object')
    return data


def load_lock(root: Path) -> dict:
    lock = read_json(root / LOCK)
    files = lock.get('files')
    patches = lock.get('local_patches', [])
    if (lock.get('schema_version') != 1 or not isinstance(files, dict) or not files
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in files.items())
            or not isinstance(lock.get('core_digest'), str) or not isinstance(patches, list)):
        raise ConfigError(f'{LOCK}: expected schema_version 1, core_digest, a non-empty files object '
                          'and a local_patches list')
    for name in files:
        if not name.startswith('harness/') or '..' in Path(name).parts:
            raise ConfigError(f'{LOCK}: {name} is not a path under harness/')
    for entry in patches:
        if (not isinstance(entry, dict) or entry.get('path') not in files
                or not isinstance(entry.get('reason'), str) or not entry['reason'].strip()):
            raise ConfigError(f'{LOCK}: each local_patches entry needs a locked path and a reason')
    return lock


def check(root: Path) -> list[str]:
    lock = load_lock(root)
    patched = {entry['path'] for entry in lock.get('local_patches', [])}
    found = []
    for name, value in sorted(lock['files'].items()):
        path = root / name
        if not path.is_file():
            found.append(f'{name}: missing; the lock pins {lock.get("ref")}. Run `python3 harness/sync.py update` '
                         'with the pinned ref, or restore the file from git.')
            continue
        same = sha256(path) == value
        if name in patched and same:
            found.append(f'{name}: matches the lock again; remove it from local_patches in {LOCK}.')
        elif not same and name not in patched:
            found.append(f'{name}: differs from {lock.get("ref")} of the shared harness. Change it in the shared '
                         f'repository and sync, or record it in local_patches with a reason.')
    try:
        manifest = read_json(root / MANIFEST)
    except ConfigError as error:
        found.append(str(error))
    else:
        if manifest.get('core_digest') != lock['core_digest']:
            found.append(f'{MANIFEST}: core_digest differs from {LOCK}; the core was not synced as a whole.')
    return found


def managed(root: Path) -> list[str]:
    return sorted([*load_lock(root)['files'], LOCK.as_posix()])


def fetch(source: str, ref: str, into: Path) -> tuple[Path, str]:
    local = Path(source)
    if local.is_dir():
        command = ['git', '-C', str(local), 'rev-parse', f'{ref}^{{commit}}']
        commit = subprocess.run(command, capture_output=True, text=True)
        if commit.returncode != 0:
            raise ConfigError(f'{source}: no commit for {ref}: {commit.stderr.strip()}')
        target = into / 'release'
        archive = subprocess.run(['git', '-C', str(local), 'archive', '--format=tar', ref, RELEASE_CORE.as_posix()],
                                 capture_output=True)
        if archive.returncode != 0:
            raise ConfigError(f'{source}: cannot export {RELEASE_CORE} at {ref}: {archive.stderr.decode().strip()}')
        target.mkdir()
        subprocess.run(['tar', '-x', '-C', str(target)], input=archive.stdout, check=True)
        return target, commit.stdout.strip()
    target = into / 'clone'
    clone = subprocess.run(['git', 'clone', '--quiet', '--depth', '1', '--branch', ref, source, str(target)],
                           capture_output=True, text=True)
    if clone.returncode != 0:
        raise ConfigError(f'cannot clone {ref} of {source}: {clone.stderr.strip()}')
    commit = subprocess.run(['git', '-C', str(target), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True)
    return target, commit.stdout.strip()


def recorded_source(source: str) -> str:
    if not Path(source).is_dir():
        return source
    remote = subprocess.run(['git', '-C', source, 'remote', 'get-url', 'origin'], capture_output=True, text=True)
    return remote.stdout.strip() if remote.returncode == 0 and remote.stdout.strip() else source


def release_files(release: Path) -> tuple[dict, dict]:
    manifest = read_json(release / RELEASE_CORE / 'manifest.json')
    files = manifest.get('files')
    if manifest.get('schema_version') != 1 or not isinstance(files, dict) or not isinstance(
            manifest.get('core_digest'), str):
        raise ConfigError('release manifest: expected schema_version 1, core_digest and files')
    for name, value in files.items():
        if not name.startswith('harness/') or '..' in Path(name).parts:
            raise ConfigError(f'release manifest: {name} is not a path under harness/')
        source = release / RELEASE_CORE / Path(name).relative_to('harness')
        if not source.is_file() or sha256(source) != value:
            raise ConfigError(f'release: {name} does not match the release manifest')
    return manifest, files


def first_sync(root: Path) -> dict:
    """Without a lock, the project's own manifest says what its core was, if it has one."""
    if not (root / MANIFEST).is_file():
        return {'files': {}, 'local_patches': []}
    manifest = read_json(root / MANIFEST)
    files = manifest.get('files') if isinstance(manifest, dict) else None
    if not isinstance(files, dict):
        raise ConfigError(f'{MANIFEST}: expected a files object')
    return {'files': files, 'local_patches': []}


def update(root: Path, source: str, ref: str, force: bool, generate: bool) -> list[str]:
    old = load_lock(root) if (root / LOCK).is_file() else first_sync(root)
    patched = {entry['path'] for entry in old.get('local_patches', [])}
    changed_here = [name for name, value in old['files'].items()
                    if (root / name).is_file() and sha256(root / name) != value and name not in patched]
    if changed_here and not force:
        return [f'{name}: changed here since the last sync; record it in local_patches or pass --force'
                for name in sorted(changed_here)]
    with tempfile.TemporaryDirectory() as temp:
        release, commit = fetch(source, ref, Path(temp))
        manifest, files = release_files(release)
        keep = {entry['path'] for entry in old.get('local_patches', []) if entry['path'] in files}
        report = []
        for name in sorted(set(old['files']) - set(files)):
            if (root / name).is_file():
                (root / name).unlink()
                report.append(f'removed {name}')
        for name in sorted(files):
            target = root / name
            if name in keep:
                report.append(f'kept local patch {name}')
                continue
            before = sha256(target) if target.is_file() else None
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(release / RELEASE_CORE / Path(name).relative_to('harness'), target)
            if before != files[name]:
                report.append(('updated ' if before else 'added ') + name)
        shutil.copyfile(release / RELEASE_CORE / 'manifest.json', root / MANIFEST)
    lock = {
        'schema_version': 1,
        'source': recorded_source(source),
        'ref': ref,
        'commit': commit,
        'core_digest': manifest['core_digest'],
        'files': {name: files[name] for name in sorted(files)},
        'local_patches': [entry for entry in old.get('local_patches', []) if entry['path'] in keep],
    }
    (root / LOCK).write_text(json.dumps(lock, indent=2) + '\n', encoding='utf-8')
    if generate:
        for script in GENERATORS:
            subprocess.run([sys.executable, str(root / script[0])], cwd=root, check=True)
    for line in report or ['no core file changed']:
        print(line)
    print(f'{LOCK}: pinned {ref} ({commit[:12]}), core_digest {manifest["core_digest"][:12]}')
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--root', type=Path, default=ROOT, help=f'project root (default: {ROOT})')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('check', help='offline: every locked file matches the lock')
    files = sub.add_parser('files', help='print the paths the lock manages')
    files.add_argument('--json', action='store_true')
    up = sub.add_parser('update', help='copy a release of the shared harness into harness/')
    up.add_argument('--source', required=True, help='git URL or local checkout of the shared repository')
    up.add_argument('--ref', required=True, help='release tag, for example v0.1.0')
    up.add_argument('--force', action='store_true', help='overwrite core files changed here')
    up.add_argument('--no-generate', action='store_true', help='do not regenerate .claude/ and .codex/')
    args = parser.parse_args(argv)
    try:
        if args.command == 'files':
            paths = managed(args.root)
            print(json.dumps(paths, indent=2) if args.json else '\n'.join(paths))
            return 0
        found = check(args.root) if args.command == 'check' else update(
            args.root, args.source, args.ref, args.force, not args.no_generate)
    except ConfigError as error:
        print(f'sync: {error}', file=sys.stderr)
        return 2
    for line in found:
        print(f'sync: {line}', file=sys.stderr)
    if found:
        return 1
    if args.command == 'check':
        lock = load_lock(args.root)
        print(f'sync: {len(lock["files"])} core files match {lock.get("ref")} ({lock["core_digest"][:12]}).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
