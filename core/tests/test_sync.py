"""Tests for harness/sync.py: pinning the core to a release of the shared harness."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sync  # noqa: E402


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def git(cwd: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false',
                    '-c', 'tag.gpgsign=false', *args], cwd=cwd, check=True, capture_output=True)


def release(repo: Path, tag: str, files: dict[str, str]) -> None:
    core = repo / 'core'
    if core.exists():
        for path in sorted(core.rglob('*'), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
    entries = {}
    for name, text in files.items():
        path = core / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        entries[f'harness/{name}'] = sha(text)
    digest = hashlib.sha256(''.join(f'{k}\0{v}\n' for k, v in sorted(entries.items())).encode()).hexdigest()
    (core / 'manifest.json').write_text(json.dumps({'schema_version': 1, 'core_digest': digest, 'files': entries}))
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', tag)
    git(repo, 'tag', tag)


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.shared = base / 'shared'
        self.project = base / 'project'
        self.shared.mkdir()
        (self.project / 'harness').mkdir(parents=True)
        (self.project / 'harness' / 'context.json').write_text('{"mine": true}\n')
        git(self.shared, 'init', '-q')
        release(self.shared, 'v0.1.0', {'a.py': 'a1\n', 'checks/b.py': 'b1\n', 'old.md': 'old\n'})
        release(self.shared, 'v0.2.0', {'a.py': 'a2\n', 'checks/b.py': 'b1\n', 'new.md': 'new\n'})

    def tearDown(self):
        self.temp.cleanup()

    def update(self, ref: str, force: bool = False) -> list[str]:
        with contextlib.redirect_stdout(io.StringIO()):
            return sync.update(self.project, str(self.shared), ref, force, generate=False)

    def lock(self) -> dict:
        return json.loads((self.project / 'harness' / 'lock.json').read_text())

    def test_update_pins_release_and_check_passes(self):
        self.assertEqual(self.update('v0.1.0'), [])
        self.assertEqual(sync.check(self.project), [])
        lock = self.lock()
        self.assertEqual(lock['ref'], 'v0.1.0')
        self.assertEqual(sorted(lock['files']), ['harness/a.py', 'harness/checks/b.py', 'harness/old.md'])
        self.assertEqual((self.project / 'harness' / 'context.json').read_text(), '{"mine": true}\n')

    def test_upgrade_adds_updates_and_removes(self):
        self.update('v0.1.0')
        self.assertEqual(self.update('v0.2.0'), [])
        self.assertFalse((self.project / 'harness' / 'old.md').exists())
        self.assertEqual((self.project / 'harness' / 'a.py').read_text(), 'a2\n')
        self.assertTrue((self.project / 'harness' / 'new.md').is_file())
        self.assertEqual(sync.check(self.project), [])

    def test_local_edit_is_a_finding_and_blocks_update(self):
        self.update('v0.1.0')
        (self.project / 'harness' / 'a.py').write_text('edited\n')
        self.assertTrue(any('harness/a.py: differs' in f for f in sync.check(self.project)))
        self.assertTrue(any('harness/a.py' in f for f in self.update('v0.2.0')))
        self.assertEqual(self.update('v0.2.0', force=True), [])
        self.assertEqual(sync.check(self.project), [])

    def test_local_patch_is_allowed_and_only_shrinks(self):
        self.update('v0.1.0')
        lock = self.lock()
        lock['local_patches'] = [{'path': 'harness/a.py', 'reason': 'hotfix until v0.1.1'}]
        (self.project / 'harness' / 'lock.json').write_text(json.dumps(lock))
        (self.project / 'harness' / 'a.py').write_text('hotfix\n')
        self.assertEqual(sync.check(self.project), [])
        (self.project / 'harness' / 'a.py').write_text('a1\n')
        self.assertTrue(any('remove it from local_patches' in f for f in sync.check(self.project)))

    def test_manifest_digest_must_match_lock(self):
        self.update('v0.1.0')
        manifest = self.project / 'harness' / 'manifest.json'
        data = json.loads(manifest.read_text())
        data['core_digest'] = '0' * 64
        manifest.write_text(json.dumps(data))
        self.assertTrue(any('core_digest differs' in f for f in sync.check(self.project)))

    def test_tampered_release_is_refused(self):
        (self.shared / 'core' / 'a.py').write_text('tampered\n')
        git(self.shared, 'commit', '-q', '-am', 'tamper')
        git(self.shared, 'tag', 'v0.3.0')
        with self.assertRaises(sync.ConfigError):
            self.update('v0.3.0')

    def test_bad_lock_is_a_configuration_error(self):
        (self.project / 'harness' / 'lock.json').write_text('{"schema_version": 1, "files": {"../x": "y"}, '
                                                            '"core_digest": "z", "local_patches": []}')
        with self.assertRaises(sync.ConfigError):
            sync.check(self.project)

    def test_first_sync_uses_the_project_manifest(self):
        manifest = {'schema_version': 1, 'core_digest': 'x',
                    'files': {'harness/a.py': sha('a0\n'), 'harness/gone.md': sha('gone\n')}}
        (self.project / 'harness' / 'manifest.json').write_text(json.dumps(manifest))
        (self.project / 'harness' / 'a.py').write_text('a0\n')
        (self.project / 'harness' / 'gone.md').write_text('gone\n')
        self.assertEqual(self.update('v0.1.0'), [])
        self.assertFalse((self.project / 'harness' / 'gone.md').exists())
        self.assertEqual(sync.check(self.project), [])

    def test_first_sync_refuses_a_core_file_changed_here(self):
        manifest = {'schema_version': 1, 'core_digest': 'x', 'files': {'harness/a.py': sha('a0\n')}}
        (self.project / 'harness' / 'manifest.json').write_text(json.dumps(manifest))
        (self.project / 'harness' / 'a.py').write_text('edited\n')
        self.assertEqual(len(self.update('v0.1.0')), 1)
        self.assertEqual((self.project / 'harness' / 'a.py').read_text(), 'edited\n')

    def test_files_lists_locked_paths_and_the_lock(self):
        self.update('v0.1.0')
        self.assertEqual(sync.managed(self.project),
                         ['harness/a.py', 'harness/checks/b.py', 'harness/lock.json', 'harness/old.md'])


class RepositoryLockTest(unittest.TestCase):
    def test_this_repository_matches_its_lock(self):
        if not (sync.ROOT / sync.LOCK).is_file():
            self.skipTest('no harness/lock.json in this repository')
        self.assertEqual(sync.check(sync.ROOT), [])


if __name__ == '__main__':
    unittest.main()
