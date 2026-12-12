#!/usr/bin/env python3
"""Run the core's tests and checks in a throwaway project built from this repository.

The core expects to live in `harness/` at a project root, and a few of its tests read the
host project's files. This script copies fixtures/sample-project to a temporary directory,
puts core/ in its harness/, makes it a git repository, generates the agent and policy
files, then runs every test and check there.

    python3 scripts/selftest.py                  # test the core
    python3 scripts/selftest.py --write-manifest # also rewrite core/manifest.json first

Exit codes: 0 ok, 1 a test or check failed.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / 'core'
FIXTURE = REPO / 'fixtures' / 'sample-project'
STEPS = (
    ['python3', 'harness/agents/generate.py'],
    ['python3', 'harness/policy/generate.py'],
)
CHECKS = (
    ['python3', '-m', 'unittest', 'discover', '-s', 'harness/tests', '-t', '.'],
    ['python3', 'harness/checks/manifest.py'],
    ['python3', 'harness/checks/stale_refs.py'],
    ['python3', 'harness/checks/never_map.py'],
    ['python3', 'harness/checks/protocol_shape.py'],
    ['python3', 'harness/checks/evals.py'],
    ['python3', 'harness/checks/maintenance.py'],
    ['python3', 'harness/checks/context_budget.py'],
    ['python3', 'harness/agents/generate.py', '--check'],
    ['python3', 'harness/policy/generate.py', '--check'],
)


def run(cmd: list[str], cwd: Path, env: dict) -> int:
    print(f'$ {" ".join(cmd)}', flush=True)
    return subprocess.run(cmd, cwd=cwd, env=env).returncode


def build(into: Path) -> None:
    shutil.copytree(FIXTURE, into, dirs_exist_ok=True)
    shutil.copytree(CORE, into / 'harness', dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('__pycache__'))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--write-manifest', action='store_true')
    parser.add_argument('--keep', action='store_true', help='print and keep the temporary project')
    args = parser.parse_args(argv)
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    temp = Path(tempfile.mkdtemp(prefix='harness-selftest-'))
    try:
        project = temp / 'project'
        build(project)
        for cmd in (['git', 'init', '-q'], ['git', 'add', '-A']):
            subprocess.run(cmd, cwd=project, env=env, check=True)
        for cmd in STEPS:
            if run(cmd, project, env):
                return 1
        if args.write_manifest:
            if run(['python3', 'harness/checks/manifest.py', '--write'], project, env):
                return 1
            shutil.copy(project / 'harness/manifest.json', CORE / 'manifest.json')
        subprocess.run(['git', 'add', '-A'], cwd=project, env=env, check=True)
        subprocess.run(['git', '-c', 'user.name=selftest', '-c', 'user.email=selftest@example.invalid',
                        'commit', '-qm', 'fixture'], cwd=project, env=env, check=True)
        failed = [' '.join(cmd) for cmd in CHECKS if run(cmd, project, env)]
        if failed:
            print('selftest: failed: ' + '; '.join(failed), file=sys.stderr)
            return 1
        print(f'selftest: ok, {len(CHECKS)} checks')
        return 0
    finally:
        if args.keep:
            print(f'selftest: kept {temp}')
        else:
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
