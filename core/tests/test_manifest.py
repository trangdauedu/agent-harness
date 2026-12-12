import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'harness/checks'))
import manifest  # noqa: E402


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        for name, text in (('harness/README.md', 'core'), ('harness/checks/a.py', 'a'),
                           ('harness/context.json', '{"repo": 1}'), ('harness/checks/__pycache__/a.pyc', 'x')):
            self.write(name, text)
        self.assertEqual(self.run_check('--write')[0], 0)

    def write(self, name, text, root=None):
        path = (root or self.root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_check(self, *args, root=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = manifest.main(list(args), root=root or self.root)
        return code, out.getvalue() + err.getvalue()

    def test_lists_core_files_only(self):
        data = manifest.load(self.root / 'harness/manifest.json')
        self.assertEqual(sorted(data['files']), ['harness/README.md', 'harness/checks/a.py'])
        self.assertEqual(self.run_check()[0], 0)

    def test_repository_file_may_change(self):
        self.write('harness/context.json', '{"repo": 2}')
        self.assertEqual(self.run_check()[0], 0)

    def test_changed_missing_and_unlisted_core_files_fail(self):
        self.write('harness/checks/a.py', 'changed')
        self.write('harness/checks/b.py', 'new')
        (self.root / 'harness/README.md').unlink()
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('harness/checks/a.py: differs from', out)
        self.assertIn('harness/checks/b.py: core file not in', out)
        self.assertIn('harness/README.md: listed in', out)

    def test_hand_edited_digest_fails(self):
        path = self.root / 'harness/manifest.json'
        path.write_text(path.read_text().replace('"core_digest": "', '"core_digest": "0'))
        self.assertIn('core_digest is stale', self.run_check()[1])

    def test_compare_two_repositories(self):
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other)
        shutil.copytree(self.root / 'harness', other / 'harness')
        self.write('harness/context.json', '{"other": true}', root=other)
        self.assertEqual(self.run_check('--compare', str(other))[0], 0)
        self.write('harness/checks/a.py', 'drifted', root=other)
        self.write('harness/checks/c.py', 'extra', root=other)
        self.assertEqual(self.run_check('--write', root=other)[0], 0)
        code, out = self.run_check('--compare', str(other / 'harness/manifest.json'))
        self.assertEqual(code, 1)
        self.assertIn('differs: harness/checks/a.py', out)
        self.assertIn('only in the other repository: harness/checks/c.py', out)

    def test_compare_checks_both_trees_even_with_identical_manifests(self):
        other = self.root / 'peer'
        shutil.copytree(self.root / 'harness', other / 'harness')
        self.write('harness/checks/a.py', 'drifted', root=other)
        for target in (other, other / manifest.MANIFEST):
            with self.subTest(target=target):
                code, out = self.run_check('--compare', str(target))
                self.assertEqual(code, 1)
                self.assertIn('harness/checks/a.py', out)
        self.write('harness/checks/a.py', 'a', root=other)
        (self.root / 'harness/README.md').unlink()
        code, out = self.run_check('--compare', str(other))
        self.assertEqual(code, 1)
        self.assertIn('harness/README.md', out)

    def test_compare_checks_digest_even_for_a_detached_snapshot(self):
        other = self.root / 'peer'
        shutil.copytree(self.root / 'harness', other / 'harness')
        snapshot = self.root / 'snapshot.json'
        shutil.copy(other / manifest.MANIFEST, snapshot)
        code, out = self.run_check('--compare', str(snapshot))
        self.assertEqual(code, 0)
        self.assertIn('snapshot', out)
        data = json.loads(snapshot.read_text())
        data['core_digest'] = '0' * 64
        for target in (snapshot, other / manifest.MANIFEST):
            with self.subTest(target=target):
                target.write_text(json.dumps(data))
                code, out = self.run_check('--compare', str(target))
                self.assertEqual(code, 1)
                self.assertIn('core_digest', out)

    def test_unreadable_manifest_is_a_configuration_error(self):
        (self.root / 'harness/manifest.json').write_text('{}')
        self.assertEqual(self.run_check()[0], 2)


class RepositoryManifestTest(unittest.TestCase):
    def test_core_matches_manifest(self):
        self.assertEqual(manifest.findings(ROOT), [])


if __name__ == '__main__':
    unittest.main()
