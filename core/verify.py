"""Coordinate local hand-back verification. Repository adapters supply fixed commands."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time


def output(root, *args):
    return subprocess.check_output(args, cwd=root, text=True, stderr=subprocess.PIPE).strip()


def snapshot(root):
    def git(*args):
        return output(root, 'git', *args)

    head = git('rev-parse', 'HEAD')
    main = git('show-ref', '--verify', '--hash', 'refs/remotes/origin/main')
    if git('status', '--porcelain=v1', '--untracked-files=normal', '--ignore-submodules=none'):
        raise ValueError('commit the intended changes before hand-back')
    if any(entry and (entry[0] == 'S' or entry[0].islower())
           for entry in git('ls-files', '-v', '-z').split('\0')):
        raise ValueError('hidden index entries prevent verification')
    return dict(head=head, main=main, base=git('merge-base', main, head))


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            result.update(chunk)
    return result.hexdigest()


def save(directory, record):
    tmp = directory / 'record.tmp'
    tmp.write_text(json.dumps(record, indent=2) + '\n')
    tmp.replace(directory / 'record.json')


def check_step(directory, name, step, command):
    if (not isinstance(step, dict) or step.get('command') != command or step.get('exit') != 0
            or step.get('sha256') != digest(directory / (name + '.log'))):
        raise ValueError(f'{name} evidence failed, incomplete or changed')


def execute(root, directory, record, name, command, lock):
    path = directory / (name + '.log')
    step = record['steps'][name] = dict(command=command, started=datetime.now(timezone.utc).isoformat())
    save(directory, record)
    start = time.monotonic()
    with path.open('xb') as log:
        status = subprocess.run(command, cwd=root, stdout=log, stderr=subprocess.STDOUT,
                                pass_fds=(lock.fileno(),)).returncode
    step.update(exit=status, seconds=round(time.monotonic() - start, 3), sha256=digest(path))
    save(directory, record)
    return status


def decide(root, host, profile, run, state, lock):
    snap = snapshot(root)
    plan = host.plan(root, snap)
    if snap != snapshot(root):
        raise ValueError('Git inputs changed during preview')
    result = dict(**snap, **plan, profile=profile, result='not-run')
    supplied = getattr(host, 'summary', None)
    if not profile:
        if run or supplied:
            raise ValueError('supply --profile to execute or reuse verified results')
        return result
    if not re.fullmatch('[a-zA-Z0-9_.-]{1,64}', profile):
        raise ValueError('invalid profile label')
    inputs = dict(snapshot=snap, profile=profile, plan=plan)
    key = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    directory = state / key
    result['directory'] = str(directory)
    record = dict(inputs=inputs, steps={})
    steps = record['steps']
    if directory.exists():
        record = json.loads((directory / 'record.json').read_text())
        if record['inputs'] != inputs or record.get('status') != 'pass':
            raise ValueError(f'failed or interrupted verification, inspect {directory}')
        steps = record['steps']
        if 'imported' in record:
            evidence = host.inspect(root, snap, plan, record['imported'])
        else:
            check_step(directory, 'gate', steps['gate'], plan['command'])
            evidence = host.validate(root, snap, plan, directory)
        if evidence != record['evidence']:
            raise ValueError(f'native gate evidence changed, inspect {directory}')
        if supplied and host.inspect(root, snap, plan, supplied) != evidence:
            raise ValueError('supplied receipt differs from recorded gate')
    elif supplied:
        record.update(imported=str(Path(supplied).resolve()), status='pass',
                      evidence=host.inspect(root, snap, plan, supplied))
        if run:
            directory.mkdir(mode=0o700)
            save(directory, record)
    if 'evidence' in record:
        if snap != snapshot(root):
            raise ValueError('Git inputs changed while checking evidence')
        result.update(evidence=record['evidence'], command=[])
        if plan['targeted'] and 'targeted' not in steps:
            result.update(decision='TARGETED', reason='only the supplemental check is missing')
        else:
            if plan['targeted']:
                check_step(directory, 'targeted', steps['targeted'], plan['targeted'])
            return dict(result, decision='REUSE', reason='matching local evidence', result='pass',
                        steps=steps, targeted=[])
    if not run:
        return result
    directory.mkdir(mode=0o700, exist_ok=True)
    result['steps'] = steps
    for name, command in [('gate', result['command']), ('targeted', plan['targeted'])]:
        if not command or name in steps:
            continue
        record['status'] = 'running'
        if execute(root, directory, record, name, command, lock):
            record['status'] = 'fail'
            save(directory, record)
            return dict(result, result='fail', failed=name)
        if snap != snapshot(root):
            raise ValueError(f'Git inputs changed during {name}, inspect {directory}')
        if name == 'gate':
            record['evidence'] = result['evidence'] = host.validate(root, snap, plan, directory)
        record['status'] = 'pass'
        save(directory, record)
    return dict(result, result='pass')


def worker(root, host, profile=None, run=False):
    try:
        import fcntl
        if any(name in os.environ for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE',
                                               'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY', 'GIT_NAMESPACE')):
            raise ValueError('remove Git checkout overrides before verification')
        if Path(output(root, 'git', 'rev-parse', '--show-toplevel')).resolve() != root.resolve():
            raise ValueError('unexpected Git checkout')
        state = Path(output(root, 'git', 'rev-parse', '--absolute-git-dir')) / 'worker-verification'
        state.mkdir(mode=0o700, exist_ok=True)
        with (state / 'runner.lock').open('a+') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return dict(decision='WAIT', result='not-run', reason='another worker owns this checkout')
            return decide(root, host, profile, run, state, lock)
    except subprocess.CalledProcessError as error:
        return dict(decision='BLOCKED', result='not-run', reason=str(error),
                    command=error.cmd, exit=error.returncode)
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return dict(decision='BLOCKED', result='not-run', reason=str(error))


def main(root, host):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--details', action='store_true', help='include native selection and log digests')
    parser.add_argument('--profile', help='non-secret name for the exact runtime and inputs')
    parser.add_argument('--run', action='store_true', help='execute only uncovered checks')
    if hasattr(host, 'summary'):
        parser.add_argument('--summary', type=Path, help='existing gate receipt with operator-confirmed profile')
    args = parser.parse_args()
    if hasattr(host, 'summary'):
        host.summary = args.summary
    result = worker(root, host, args.profile, args.run)
    if not args.details:
        for key in ('commands', 'selection', 'runtime'):
            result.pop(key, None)
        if result.get('evidence'):
            result['evidence'].pop('logs', None)
    print(json.dumps(result, indent=2))
    return int(result['decision'] in ('BLOCKED', 'WAIT') or result['result'] == 'fail')
