"""Tests for harness/checks/stale_refs.py; standard library only, run with
`python3 -m unittest discover -s harness/tests -t .` from the repository root."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'checks'))
import stale_refs  # noqa: E402


class StaleRefsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        (self.root / 'harness').mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')
        subprocess.run(['git', 'add', path], cwd=self.root, check=True)

    def config(self, baseline=(), scope=('AGENTS.md', 'spdd/**'), exclude=('spdd/reviews/**',)):
        self.write('harness/stale-refs.json', json.dumps(
            dict(scope=list(scope), exclude=list(exclude), baseline=list(baseline))))

    def run_check(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = stale_refs.main(['--root', str(self.root), *args])
        return code, out.getvalue() + err.getvalue()

    def test_clean_repository_passes(self):
        self.config()
        self.write('AGENTS.md', 'Search the repository, then read the file.\n')
        self.assertEqual(self.run_check()[0], 0)

    def test_each_term_is_reported_with_its_fix(self):
        self.config()
        self.write('AGENTS.md', 'Use Auggie first.\nzep-arch graph\nsee docs/superpowers/x\n'
                                'a Sonnet 5.5 worker\nrun /spdd-generate\ngpt-5 reviewer\n')
        code, output = self.run_check()
        self.assertEqual(code, 1)
        for term in ('auggie', 'zep', 'superpowers', 'model-name', 'legacy-spdd-command'):
            self.assertIn(f'[{term}]', output)
            self.assertIn(f'fix [{term}]', output)
        self.assertIn('AGENTS.md:4:', output)

    def test_out_of_scope_and_excluded_files_are_ignored(self):
        self.config()
        self.write('docs/log.md', 'Auggie first\n')
        self.write('spdd/reviews/0001.review.md', 'Opus worker\n')
        self.write('AGENTS.md', 'clean\n')
        self.assertEqual(self.run_check()[0], 0)

    def test_skill_entry_and_paths_are_not_model_or_command_names(self):
        self.config()
        self.write('AGENTS.md', 'Enter with `spdd generate 0001`; see spdd/protocol.md and '
                                'scripts/spdd-context.py; a fable about sonnets.\n')
        self.assertEqual(self.run_check()[0], 0)

    def test_baseline_allows_existing_findings_only(self):
        self.config(baseline=[dict(path='AGENTS.md', term='auggie', count=1)])
        self.write('AGENTS.md', 'Auggie first\n')
        self.assertEqual(self.run_check()[0], 0)
        self.write('AGENTS.md', 'Auggie first\nauggie again\n')
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('1 new reference', output)

    def test_baseline_must_shrink_when_findings_are_removed(self):
        self.config(baseline=[dict(path='AGENTS.md', term='auggie', count=2)])
        self.write('AGENTS.md', 'Auggie first\n')
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('baseline 2, found 1', output)
        self.assertEqual(self.run_check('--shrink-baseline')[0], 0)
        saved = json.loads((self.root / 'harness/stale-refs.json').read_text())
        self.assertEqual(saved['baseline'], [dict(path='AGENTS.md', term='auggie', count=1)])
        self.write('AGENTS.md', 'clean\n')
        self.assertEqual(self.run_check('--shrink-baseline')[0], 0)
        saved = json.loads((self.root / 'harness/stale-refs.json').read_text())
        self.assertEqual(saved['baseline'], [])

    def test_shrink_never_hides_a_new_finding(self):
        self.config(baseline=[dict(path='AGENTS.md', term='auggie', count=1)])
        self.write('AGENTS.md', 'zep\n')
        self.assertEqual(self.run_check('--shrink-baseline')[0], 1)

    def test_configuration_errors_exit_2(self):
        self.assertEqual(self.run_check()[0], 2)
        self.write('harness/stale-refs.json', '{"scope": []}')
        self.assertEqual(self.run_check()[0], 2)
        self.config(baseline=[dict(path='AGENTS.md', term='kiro', count=1)])
        self.assertEqual(self.run_check()[0], 2)

    def test_glob_translation(self):
        rx = stale_refs.glob_regex('.agents/**')
        self.assertTrue(rx.match('.agents/skills/spdd/SKILL.md'))
        self.assertFalse(stale_refs.glob_regex('spdd/*.md').match('spdd/workflows/x.md'))
        self.assertTrue(stale_refs.glob_regex('spdd/**/*.md').match('spdd/x.md'))


if __name__ == '__main__':
    unittest.main()
