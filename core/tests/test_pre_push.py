import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from harness.hooks import pre_push

ZERO = '0' * 40


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


class PrePushTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        git(self.root, 'init', '-q', '-b', 'main')
        git(self.root, 'config', 'user.email', 't@example.com')
        git(self.root, 'config', 'user.name', 't')
        self.base = self.commit('a')
        self.ahead = self.commit('b')
        git(self.root, 'checkout', '-q', '-b', 'side', self.base)
        self.side = self.commit('c')

    def commit(self, name):
        (self.root / name).write_text(name)
        git(self.root, 'add', name)
        git(self.root, '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', name)
        return git(self.root, 'rev-parse', 'HEAD')

    def check(self, local, remote_ref, remote):
        return pre_push.refusals([f'refs/heads/x {local} {remote_ref} {remote}'], self.root)

    def test_bad_branch_list_cannot_drop_main(self):
        config = self.root / pre_push.SOURCE
        config.parent.mkdir(parents=True)
        config.write_text('{"protected_branches":"main"}')
        self.assertTrue(self.check(ZERO, 'refs/heads/main', self.ahead))

    def test_fast_forward_to_main_passes(self):
        self.assertEqual(self.check(self.ahead, 'refs/heads/main', self.base), [])

    def test_new_branch_and_feature_rewrite_pass(self):
        self.assertEqual(self.check(self.side, 'refs/heads/feature', ZERO), [])
        self.assertEqual(self.check(self.side, 'refs/heads/feature', self.ahead), [])

    def test_rewrite_of_main_is_refused(self):
        self.assertIn('not a fast-forward', self.check(self.side, 'refs/heads/main', self.ahead)[0])

    def test_delete_of_main_is_refused(self):
        self.assertIn('deletes', self.check(ZERO, 'refs/heads/main', self.ahead)[0])

    def test_unknown_remote_commit_is_refused(self):
        self.assertIn('fetch first', self.check(self.ahead, 'refs/heads/main', 'f' * 40)[0])


if __name__ == '__main__':
    unittest.main()
