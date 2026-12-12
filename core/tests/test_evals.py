"""Tests for harness/checks/evals.py and the shared core eval set."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'harness/checks'))
import evals  # noqa: E402

CASE = dict(id='R01', scenario='s', priority='P0', prompt='p', expected='e', applicability='required',
            fixture='f', assertion_method='a')


class EvalsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'harness/evals').mkdir(parents=True)
        shutil.copy(ROOT / evals.CORE, self.root / evals.CORE)
        (self.root / 'spdd/harness').mkdir(parents=True)
        self.write(dict(schema_version=1, set='repository', core=str(evals.CORE), profile={}, cases=[CASE]))

    def write(self, data):
        (self.root / evals.REPOSITORY).write_text(json.dumps(data))

    def code(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return evals.main([], root=self.root)

    def test_valid_files_pass(self):
        self.assertEqual(self.code(), 0)

    def test_bad_repository_cases_fail(self):
        for change in ({'priority': 'P9'}, {'applicability': 'maybe'}, {'prompt': ''}, {'id': 'C01'},
                       {'from': 'EV01'}, {'id': {}}, {'priority': []}, {'applicability': {}}):
            with self.subTest(change=change):
                self.write(dict(schema_version=1, set='repository', core=str(evals.CORE), profile={},
                                cases=[dict(CASE, **change)]))
                self.assertEqual(self.code(), 1)
        self.write(dict(schema_version=1, set='repository', core='elsewhere.json', profile={}, cases=[]))
        self.assertEqual(self.code(), 1)
        (self.root / evals.REPOSITORY).write_text('{')
        self.assertEqual(self.code(), 2)

    def test_core_case_naming_a_stack_tool_fails(self):
        core = json.loads((self.root / evals.CORE).read_text())
        core['cases'][0]['prompt'] += ' Run cargo test.'
        (self.root / evals.CORE).write_text(json.dumps(core))
        self.assertEqual(self.code(), 1)

    def test_core_entry_that_is_not_an_object_fails_without_crashing(self):
        core = json.loads((self.root / evals.CORE).read_text())
        core['cases'].append('not an object')
        (self.root / evals.CORE).write_text(json.dumps(core))
        self.assertEqual(self.code(), 1)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertIn(evals.main(['--list'], root=self.root), (0, 1))


class CoreSetTest(unittest.TestCase):
    def test_this_repository_passes(self):
        found, core, _ = evals.problems(ROOT)
        self.assertEqual(found, [])
        self.assertGreaterEqual(len(core['cases']), 20)

    def test_every_earlier_case_is_traced_once(self):
        _, core, _ = evals.problems(ROOT)
        earlier = [x for case in core['cases'] for x in case.get('from', [])]
        self.assertEqual(len(earlier), len(set(earlier)))
        self.assertEqual(set(earlier) | {'EV27', 'EV29'}, {f'EV{n:02d}' for n in range(1, 30)})


if __name__ == '__main__':
    unittest.main()
