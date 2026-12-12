import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'harness/checks'))
import context_budget as budget  # noqa: E402


class ContextBudgetTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.write('AGENTS.md', 'word ' * 100)
        self.write('spdd/workflows/review.md', 'word ' * 100)
        self.skill('probe', 'Use it to probe.', 20)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def skill(self, name, description, lines):
        body = '\n'.join(f'line {n}' for n in range(lines))
        self.write(f'.agents/skills/{name}/SKILL.md', f'---\nname: {name}\ndescription: {description}\n---\n{body}\n')

    def exceptions(self, *entries):
        self.write('harness/budget.json', json.dumps({'exceptions': list(entries)}))

    def run_check(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = budget.main(list(args), root=self.root)
        return code, out.getvalue() + err.getvalue()

    def test_clean_repository_passes(self):
        self.assertEqual(self.run_check(), (0, 'context-budget: ok, 5 measurements within 5 budgets.\n'))

    def test_each_limit_fails_above_it(self):
        self.write('AGENTS.md', 'word ' * 901)
        self.write('spdd/workflows/review.md', 'word ' * 801)
        self.skill('long', 'x' * 1025, 501)
        code, out = self.run_check()
        self.assertEqual(code, 1)
        for text in ('AGENTS.md: entry-words is 901 words', 'review.md: workflow-words is 801 words',
                     'long/SKILL.md: skill-description is 1025 characters', 'long/SKILL.md: skill-lines is 50'):
            self.assertIn(text, out)

    def test_chain_adds_every_agents_file_down_to_the_directory(self):
        self.write('docs/AGENTS.md', 'x' * (32 * 1024 - 400))
        self.write('docs/api/AGENTS.md', 'y' * 10)
        sizes = budget.chains(self.root)
        root_size = (self.root / 'AGENTS.md').stat().st_size
        self.assertEqual(sizes['docs/AGENTS.md'], root_size + 32 * 1024 - 400)
        self.assertEqual(sizes['docs/api/AGENTS.md'], root_size + 32 * 1024 - 390)
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('docs/AGENTS.md: agents-chain is', out)
        self.assertIn('docs/api/AGENTS.md: agents-chain is', out)

    def test_git_quoted_paths_are_measured(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        with patch.dict(os.environ, env, clear=True):
            subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
            subprocess.run(['git', 'config', 'core.quotePath', 'true'], cwd=self.root, check=True)
            for path in ('tài-liệu/AGENTS.md', 'new\nline/AGENTS.override.md'):
                self.write(path, 'x' * 33000)
            code, out = self.run_check()
            self.assertEqual(code, 1)
            self.assertIn('tài-liệu/AGENTS.md: agents-chain is', out)
            self.assertIn('new\nline/AGENTS.override.md: agents-chain is', out)

    def test_override_replaces_agents_file_of_its_directory(self):
        self.write('docs/AGENTS.md', 'x' * 40000)
        self.write('docs/AGENTS.override.md', 'short')
        self.assertEqual(self.run_check()[0], 0)

    def test_folded_and_quoted_descriptions(self):
        self.write('.agents/skills/folded/SKILL.md', '---\nname: folded\ndescription: >\n  one\n  two\n---\nbody\n')
        self.write('.agents/skills/quoted/SKILL.md', '---\nname: quoted\ndescription: "say: hi"\n---\nbody\n')
        self.assertEqual(budget.description(self.root / '.agents/skills/folded/SKILL.md'), 'one two')
        self.assertEqual(budget.description(self.root / '.agents/skills/quoted/SKILL.md'), 'say: hi')

    def test_exception_only_shrinks(self):
        self.write('docs/AGENTS.md', 'x' * 33000)
        size = budget.chains(self.root)['docs/AGENTS.md']
        entry = {'budget': 'agents-chain', 'path': 'docs/AGENTS.md', 'max': size, 'reason': 'waiting'}
        self.exceptions(entry)
        self.assertEqual(self.run_check()[0], 0)
        self.write('docs/AGENTS.md', 'x' * 33001)
        self.assertIn('grew to', self.run_check()[1])
        self.write('docs/AGENTS.md', 'x' * 32900)
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('shrank to', out)
        self.assertEqual(self.run_check('--shrink')[0], 0)
        self.assertEqual(self.run_check()[0], 0)
        self.write('docs/AGENTS.md', 'x' * 10)
        self.assertIn('back within agents-chain', self.run_check()[1])

    def test_exception_must_match_a_file_and_be_complete(self):
        self.exceptions({'budget': 'skill-lines', 'path': 'gone/SKILL.md', 'max': 600, 'reason': 'old'})
        self.assertIn('matches no file', self.run_check()[1])
        self.exceptions({'budget': 'skill-lines', 'path': 'gone/SKILL.md', 'max': 600})
        self.assertEqual(self.run_check()[0], 2)


class RepositoryBudgetTest(unittest.TestCase):
    def test_this_repository_is_within_budget(self):
        self.assertEqual(budget.findings(ROOT), [])


if __name__ == '__main__':
    unittest.main()
