import copy
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from harness.policy import generate

CORE = Path(__file__).resolve().parents[1]


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / 'harness/policy').mkdir(parents=True)
        shutil.copy(CORE / 'policy/commands.json', self.root / 'harness/policy/commands.json')
        self.policy = json.loads((CORE / 'policy/commands.json').read_text())

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = generate.main(['--root', str(self.root), *args])
        return code, out.getvalue() + err.getvalue()

    def test_shipped_policy_is_valid(self):
        self.assertEqual(generate.problems(self.policy), [])

    def test_generate_then_check_passes(self):
        self.assertEqual(self.run_main()[0], 0)
        code, output = self.run_main('--check')
        self.assertEqual(code, 0, output)

    def test_check_fails_on_hand_edit(self):
        self.run_main()
        settings = self.root / '.claude/settings.json'
        data = json.loads(settings.read_text())
        data['permissions']['deny'].pop()
        settings.write_text(json.dumps(data))
        code, output = self.run_main('--check')
        self.assertEqual(code, 1)
        self.assertIn('.claude/settings.json', output)

    def test_generated_files_only_restrict(self):
        settings = json.loads(generate.claude_settings(self.policy))
        self.assertEqual(set(settings), {'permissions'})
        self.assertEqual(set(settings['permissions']), {'deny', 'ask'})
        rules = generate.codex_rules(self.policy)
        self.assertNotIn('"allow"', rules)
        self.assertIn('decision = "forbidden"', rules)

    def test_invalid_branch_list_is_rejected(self):
        for branches in ('main', [], [None], [' ']):
            with self.subTest(branches=branches):
                self.assertTrue(generate.problems(dict(self.policy, protected_branches=branches)))

    def test_allow_decision_is_rejected(self):
        policy = copy.deepcopy(self.policy)
        policy['rules'][0]['decision'] = 'allow'
        self.assertTrue(any('only restricts' in line for line in generate.problems(policy)))

    def test_every_example_is_blocked_and_allowed_commands_pass(self):
        for rule in self.policy['rules']:
            for example in rule['examples']:
                self.assertTrue(any(generate.claude_matches(p, example) for p in rule['claude']), example)
        for command in self.policy['allowed']:
            for rule in self.policy['rules']:
                self.assertFalse(any(generate.claude_matches(p, command) for p in rule['claude']), command)
                self.assertFalse(any(generate.codex_matches(p, command) for p in rule['codex']), command)

    def test_rule_that_blocks_an_allowed_command_is_reported(self):
        policy = copy.deepcopy(self.policy)
        policy['rules'][0]['claude'].append('git push *')
        self.assertTrue(any('blocks the allowed command' in line for line in generate.problems(policy)))

    def test_unmatched_example_is_reported(self):
        policy = copy.deepcopy(self.policy)
        policy['rules'][0]['examples'].append('git rebase --no-verify-nothing')
        found = generate.problems(policy)
        self.assertTrue(any('no Claude pattern matches' in line for line in found), found)

    def test_matchers(self):
        self.assertTrue(generate.claude_matches('git push *--force *', 'git push origin --force x'))
        self.assertFalse(generate.claude_matches('git push *--force *', 'git push --force-with-lease origin x'))
        self.assertTrue(generate.codex_matches(['git', 'push', ['-f', '--force']], 'git push -f origin'))
        self.assertFalse(generate.codex_matches(['git', 'push', '-f'], 'git push origin -f'))

    def test_unreadable_source_exits_2(self):
        (self.root / 'harness/policy/commands.json').write_text('{')
        self.assertEqual(self.run_main('--check')[0], 2)


if __name__ == '__main__':
    unittest.main()
