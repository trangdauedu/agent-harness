import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from harness.checks import never_map


class NeverMapTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / 'harness/policy').mkdir(parents=True)
        (self.root / 'harness/policy/commands.json').write_text(json.dumps({'rules': [{'id': 'force-push'}]}))
        (self.root / 'AGENTS.md').write_text('# Repo\n\n## Never\n\n- Force-push main.\n- Name events badly.\n\n'
                                             '## Always\n\n- Never mind this one.\n')
        (self.root / 'guide.md').write_text('Some text.\nNever skip the hook.\n')
        (self.root / 'check.py').write_text('def test_hook():\n    pass\n')
        self.config = {
            'sources': [{'file': 'AGENTS.md', 'heading': 'Never'}, {'file': 'guide.md', 'word': 'Never'}],
            'rules': [
                {'match': 'Force-push main', 'coverage': 'full', 'sensors': ['policy:force-push']},
                {'match': 'Name events', 'coverage': 'none', 'note': 'naming needs judgement'},
                {'match': 'skip the hook', 'coverage': 'partial', 'sensors': ['check.py::test_hook']},
            ],
        }

    def run_check(self, *args):
        (self.root / 'harness/never-map.json').write_text(json.dumps(self.config))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = never_map.main(['--root', str(self.root), *args])
        return code, out.getvalue() + err.getvalue()

    def test_mapped_rules_pass_and_are_counted(self):
        code, output = self.run_check()
        self.assertEqual(code, 0, output)
        self.assertIn('3 rules: 1 enforced, 1 partly, 1 by review only', output)

    def test_heading_source_reads_only_its_section(self):
        found = never_map.items(self.root, {'file': 'AGENTS.md', 'heading': 'Never'})
        self.assertEqual([text for _, _, text in found], ['Force-push main.', 'Name events badly.'])

    def test_unmapped_rule_fails(self):
        self.config['rules'].pop(1)
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('AGENTS.md:6: rule not mapped', output)

    def test_mapping_without_rule_fails(self):
        self.config['rules'].append({'match': 'Gone rule', 'coverage': 'none', 'note': 'x'})
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("'Gone rule' matches no rule", output)

    def test_unresolved_sensors_fail(self):
        self.config['rules'][0]['sensors'] = ['policy:missing']
        self.config['rules'][2]['sensors'] = ['check.py::test_other', 'nowhere.py']
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("no policy rule 'missing'", output)
        self.assertIn("'test_other' does not appear in check.py", output)
        self.assertIn('nowhere.py does not exist', output)

    def test_review_only_rule_needs_a_note_and_no_sensors(self):
        del self.config['rules'][1]['note']
        self.config['rules'][0]['coverage'] = 'none'
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('needs a `note`', output)
        self.assertIn('coverage `none` goes with an empty', output)

    def test_glob_source_covers_every_matching_file(self):
        (self.root / 'docs').mkdir()
        (self.root / 'docs/a.md').write_text('Never skip the hook.\n')
        (self.root / 'docs/b.md').write_text('Never do the new thing.\n')
        self.config['sources'].append({'file': 'docs/*.md', 'word': 'Never'})
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('docs/b.md:1: rule not mapped', output)
        self.assertNotIn('docs/a.md', output)

    def test_bad_config_exits_2(self):
        self.config = {'rules': []}
        self.assertEqual(self.run_check()[0], 2)


if __name__ == '__main__':
    unittest.main()
