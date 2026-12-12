"""Tests for harness/agents/generate.py and the shared SPDD subagents."""
import contextlib
import io
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10; the README supports 3.10+
    tomllib = None

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'harness/agents'))
import generate as agents  # noqa: E402

GOOD = '---\nname: spdd-probe\ndescription: Finds things.\ntools: Read, Grep\n---\n\nBody line.\n'


class GeneratorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'harness/agents').mkdir(parents=True)
        self.source = self.root / 'harness/agents/spdd-probe.md'
        self.source.write_text(GOOD)

    def run_main(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
            code = agents.main(list(args), root=self.root)
        return code, errors.getvalue()

    @unittest.skipIf(tomllib is None, 'reading TOML needs Python 3.11+')
    def test_writes_claude_and_codex_files_then_check_passes(self):
        self.assertEqual(self.run_main('--check')[0], 1)
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(self.run_main('--check')[0], 0)
        claude = (self.root / '.claude/agents/spdd-probe.md').read_text()
        self.assertTrue(claude.startswith('---\nname: spdd-probe\n'))
        self.assertIn('Do not edit', claude)
        codex = tomllib.loads((self.root / '.codex/agents/spdd-probe.toml').read_text())
        self.assertEqual(set(codex), {'name', 'description', 'developer_instructions'})
        self.assertTrue(codex['developer_instructions'].startswith('Do not edit, create or delete files.'))
        self.assertIn('Body line.', codex['developer_instructions'])

    def test_hand_edits_and_orphans_fail_the_check(self):
        self.run_main()
        output = self.root / '.codex/agents/spdd-probe.toml'
        output.write_text(output.read_text().replace('Body line.', 'Edited.'))
        self.assertEqual(self.run_main('--check')[0], 1)
        self.run_main()
        orphan = self.source.with_name('spdd-old.md')
        orphan.write_text(GOOD.replace('spdd-probe', 'spdd-old'))
        self.run_main()
        orphan.unlink()
        self.assertEqual(self.run_main('--check')[0], 1)
        self.run_main()
        self.assertFalse((self.root / '.claude/agents/spdd-old.md').exists())
        self.assertFalse((self.root / '.codex/agents/spdd-old.toml').exists())
        self.assertEqual(self.run_main('--check')[0], 0)

    def test_generation_preserves_personal_files_and_backups(self):
        self.run_main()
        for folder, extension in (('.claude/agents', '.md'), ('.codex/agents', '.toml')):
            directory = self.root / folder
            generated = directory / ('spdd-probe' + extension)
            for stem in ('personal', 'spdd-personal'):
                (directory / (stem + extension)).write_text('kept')
            for filename in (generated.name + '.bak', 'spdd-copy' + extension):
                shutil.copyfile(generated, directory / filename)
            alias = directory / ('spdd-alias' + extension)
            alias.symlink_to(generated)
            self.assertEqual(self.run_main('--check')[0], 0)
            self.assertEqual(self.run_main()[0], 0)
            self.assertTrue(alias.is_symlink())
            for stem in ('personal', 'spdd-personal'):
                self.assertEqual((directory / (stem + extension)).read_text(), 'kept')
            for filename in (generated.name + '.bak', 'spdd-copy' + extension):
                self.assertEqual((directory / filename).read_bytes(), generated.read_bytes())

    def test_refuses_unsafe_outputs_before_writing_or_pruning(self):
        for folder, extension in (('.claude/agents', '.md'), ('.codex/agents', '.toml')):
            for kind in ('private', 'symlink', 'hardlink', 'parent', 'ancestor'):
                with self.subTest(folder=folder, kind=kind), tempfile.TemporaryDirectory() as temp:
                    self.root = Path(temp)
                    source = self.root / 'harness/agents/spdd-probe.md'
                    source.parent.mkdir(parents=True)
                    source.write_text(GOOD)
                    orphan = source.with_name('spdd-old.md')
                    orphan.write_text(GOOD.replace('spdd-probe', 'spdd-old'))
                    self.assertEqual(self.run_main()[0], 0)
                    output = self.root / folder / ('spdd-probe' + extension)
                    if kind == 'private':
                        output.write_text('personal')
                    else:
                        target = {'parent': output.parent, 'ancestor': output.parent.parent}.get(kind, output)
                        backup = self.root / 'backup'
                        target.rename(backup)
                        if kind == 'hardlink':
                            target.hardlink_to(backup)
                        else:
                            target.symlink_to(backup)
                    expected = output.read_bytes()
                    check_code, _ = self.run_main('--check')
                    orphan.unlink()
                    source.write_text(GOOD.replace('Body line.', 'New body.'))
                    write_code, _ = self.run_main()
                    self.assertEqual(output.read_bytes(), expected)
                    self.assertEqual((check_code, write_code), (2, 2))
                    self.assertTrue((self.root / folder / ('spdd-old' + extension)).exists())
                    self.assertNotIn('New body.', (self.root / '.claude/agents/spdd-probe.md').read_text())

    @unittest.skipIf(tomllib is None, 'reading TOML needs Python 3.11+')
    def test_awkward_text_still_makes_valid_toml(self):
        self.source.write_text(GOOD.replace('Body line.', "Quote ''' and \\ backslash and \"x\"."))
        self.run_main()
        codex = tomllib.loads((self.root / '.codex/agents/spdd-probe.toml').read_text())
        self.assertIn("''' and \\ backslash", codex['developer_instructions'])

    def test_invalid_sources_are_refused(self):
        bad = {
            'unknown field': GOOD.replace('tools:', 'model: opus\ntools:'),
            'write tool': GOOD.replace('Read, Grep', 'Read, Edit'),
            'unknown tool': GOOD.replace('Read, Grep', 'Read, Grepp'),
            'name mismatch': GOOD.replace('spdd-probe', 'spdd-other'),
            'yaml colon': GOOD.replace('Finds things.', 'Finds: things.'),
            'no frontmatter': 'Body only.\n',
            'long description': GOOD.replace('Finds things.', 'x' * 1025),
            'long body': GOOD + 'line\n' * 151,
        }
        for label, text in bad.items():
            with self.subTest(label):
                self.source.write_text(text)
                self.assertEqual(self.run_main('--check')[0], 2)


class RepositoryAgentsTest(unittest.TestCase):
    def test_generated_agents_are_up_to_date(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
            code = agents.main(['--check'], root=ROOT)
        self.assertEqual(code, 0, errors.getvalue())

    def test_initial_reviewer_diff_excludes_both_worker_review_layouts(self):
        body = agents.parse(ROOT / 'harness/agents/spdd-reviewer.md')['body']
        command = re.search(r'`git diff <base>\.\.\.<head> -- ([^`]+)`', body)
        self.assertIsNotNone(command)
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(['git', 'init', '-q'], cwd=temp, env=env, check=True)
            for name in ('spdd/slices/0001-test/review.md', 'spdd/reviews/0001-test.review.md',
                         'spdd/workflows/review.md', 'src/main.py'):
                path = Path(temp) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
                subprocess.run(['git', 'add', '--', name], cwd=temp, env=env, check=True)
            result = subprocess.run(['git', 'diff', '--cached', '--name-only', '--', *shlex.split(command[1])],
                                    cwd=temp, env=env, capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout.splitlines(), ['spdd/workflows/review.md', 'src/main.py'])

    def test_shared_agents_are_read_only_and_pin_no_model(self):
        names = sorted(p.stem for p in (ROOT / 'harness/agents').glob('*.md'))
        self.assertEqual(names, ['spdd-explorer', 'spdd-reviewer'])
        for name in names:
            agent = agents.parse(ROOT / f'harness/agents/{name}.md')
            self.assertNotIn('model', agent['fields'])
            self.assertFalse(set(agent['tools']) & agents.WRITE_TOOLS)
        reviewer = agents.parse(ROOT / 'harness/agents/spdd-reviewer.md')
        self.assertEqual(set(reviewer['fields']['disallowedTools'].split(', ')), agents.WRITE_TOOLS)
        self.assertIn('harness/context.py', reviewer['body'])


if __name__ == '__main__':
    unittest.main()
