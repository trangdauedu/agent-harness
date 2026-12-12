"""Worker decisions against local Git snapshots and one real subprocess per step."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify


class Fake:
    runtime = 'v1'
    main = [sys.executable, '-c', 'print("gate passed")']
    extra = []

    def plan(self, root, snapshot):
        return dict(decision='STANDARD', reason='test', command=self.main, targeted=self.extra,
                    runtime=self.runtime, rows=['unit'])

    def validate(self, root, snapshot, plan, directory):
        if 'gate passed' not in (directory / 'gate.log').read_text():
            raise ValueError('missing gate result')


@unittest.skipUnless(os.name == 'posix', 'local worker locks require POSIX')
class WorkerTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in list(os.environ):
            if name.startswith('GIT_'):
                del os.environ[name]
        os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.host = Fake()
        self.git('init', '-q')
        (self.root / 'file').write_text('base')
        self.git('add', 'file')
        self.git('commit', '-qm', 'base')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git('commit', '--allow-empty', '-qm', 'candidate')

    def git(self, *args):
        return subprocess.check_output(['git', '-c', 'user.name=test', '-c', 'user.email=t@t', *args],
                                       cwd=self.root, text=True).strip()

    def decide(self, run=False, profile='unit'):
        return verify.worker(self.root, self.host, profile, run)

    def test_reuse_needs_matching_inputs_and_intact_log(self):
        self.assertEqual(self.decide()['decision'], 'STANDARD')
        result = self.decide(True)
        self.assertEqual(result['decision'], 'STANDARD')
        self.assertEqual(result['result'], 'pass')
        self.assertEqual(self.decide(True)['decision'], 'REUSE')
        self.assertEqual(self.decide(profile='other')['decision'], 'STANDARD')
        self.host.runtime = 'v2'
        self.assertNotEqual(self.decide()['decision'], 'REUSE')
        self.host.runtime = 'v1'
        (Path(result['directory']) / 'gate.log').write_text('gate passed plus edit')
        self.assertEqual(self.decide()['decision'], 'BLOCKED')

    def test_unknown_runtime_never_reuses_or_launches(self):
        self.decide(True)
        self.assertEqual(self.decide(profile=None)['decision'], 'STANDARD')
        self.assertEqual(self.decide(True, None)['decision'], 'BLOCKED')

    def test_targeted_only_after_verified_gate(self):
        self.host.extra = [sys.executable, '-c', 'print("target")']
        result = self.decide(True)
        folder = Path(result['directory'])
        self.assertEqual((folder / 'targeted.log').read_text().strip(), 'target')
        self.assertEqual(self.decide()['decision'], 'REUSE')
        data = json.loads((folder / 'record.json').read_text())
        del data['steps']['targeted']
        (folder / 'targeted.log').unlink()
        (folder / 'record.json').write_text(json.dumps(data))
        self.assertEqual(self.decide()['decision'], 'TARGETED')
        old = (folder / 'gate.log').stat().st_mtime_ns
        self.assertEqual(self.decide(True)['decision'], 'TARGETED')
        self.assertEqual(old, (folder / 'gate.log').stat().st_mtime_ns)

    def test_dirty_hidden_and_changed_base_never_reuse(self):
        self.decide(True)
        self.git('update-index', '--assume-unchanged', 'file')
        self.assertEqual(self.decide()['decision'], 'BLOCKED')
        self.git('update-index', '--no-assume-unchanged', 'file')
        (self.root / 'new').touch()
        self.assertEqual(self.decide()['decision'], 'BLOCKED')
        (self.root / 'new').unlink()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.assertNotEqual(self.decide()['decision'], 'REUSE')

    def test_failure_is_not_retried_on_same_snapshot(self):
        self.host.main = [sys.executable, '-c', 'raise SystemExit(4)']
        self.assertEqual(self.decide(True)['result'], 'fail')
        self.assertEqual(self.decide(True)['decision'], 'BLOCKED')

    def test_changed_tree_during_execution(self):
        self.host.main = [sys.executable, '-c', 'open("file","w").write("other");print("gate passed")']
        self.assertEqual(self.decide(True)['decision'], 'BLOCKED')
        (self.root / 'file').write_text('base')
        self.assertEqual(self.decide()['decision'], 'BLOCKED')

    def test_git_override_and_shadow_remote(self):
        with patch.dict(os.environ, GIT_DIR=str(self.root / '.git')):
            self.assertEqual(self.decide()['decision'], 'BLOCKED')
        self.git('update-ref', '-d', 'refs/remotes/origin/main')
        self.git('tag', 'refs/remotes/origin/main')
        self.assertEqual(self.decide()['decision'], 'BLOCKED')

    def test_supplied_gate_and_normal_invocation_share_targeted_evidence(self):
        self.host.extra = [sys.executable, '-c', 'print("target")']
        self.host.summary = 'external'
        self.host.inspect = lambda *args: {'digest': 'ok'}
        self.assertEqual(self.decide()['decision'], 'TARGETED')
        result = self.decide(True)
        self.assertEqual(result['decision'], 'TARGETED')
        self.assertFalse((Path(result['directory']) / 'gate.log').exists())
        self.host.summary = None
        self.assertEqual(self.decide(True)['decision'], 'REUSE')
        self.host.inspect = lambda *args: {'digest': 'changed'}
        self.assertEqual(self.decide()['decision'], 'BLOCKED')

    def test_wait_while_another_runner_holds_checkout(self):
        with patch.object(self.host, 'validate', side_effect=lambda *a:
                          self.assertEqual(self.decide(True)['decision'], 'WAIT')):
            self.assertEqual(self.decide(True)['result'], 'pass')
        self.assertEqual(self.decide()['decision'], 'REUSE')


if __name__ == '__main__':
    unittest.main()
