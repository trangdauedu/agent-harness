import copy
import datetime as dt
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
import maintenance  # noqa: E402

ENTRY = {
    'date': '2027-01-12',
    'trigger': 'monthly',
    'core_digest': 'e087a2da72e3',
    'hosts': {'claude-code': 'reported model'},
    'evals': {'result': 'pass', 'cases': ['C01', 'R01'], 'evidence': 'eval/2027-01-12/'},
    'ablation': {'component': 'skill probe', 'result': 'kept', 'reason': 'C01 failed without it'},
    'decision': 'No change.',
}


class MaintenanceTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.write('harness/evals/core-cases.json', {'cases': [{'id': 'C01'}]})
        self.write('spdd/harness/eval-cases.json', {'cases': [{'id': 'R01'}]})
        self.log([])

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def log(self, entries):
        self.write('spdd/harness/maintenance-log.json', {'schema_version': 1, 'entries': entries})

    def run_check(self, *args, today=dt.date(2027, 1, 20)):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = maintenance.main(list(args), root=self.root, today=today)
        return code, out.getvalue() + err.getvalue()

    def test_empty_log_passes_and_is_due(self):
        self.assertEqual(self.run_check(), (0, 'maintenance: ok, 0 entries.\n'))
        self.assertEqual(self.run_check('--due')[0], 1)

    def test_valid_entry_and_due_date(self):
        self.log([ENTRY])
        self.assertEqual(self.run_check()[0], 0)
        code, out = self.run_check('--due')
        self.assertEqual(code, 0)
        self.assertIn('next monthly review due 2027-02-12', out)
        self.assertEqual(self.run_check('--due', today=dt.date(2027, 2, 13))[0], 1)

    def test_not_run_needs_reason_and_no_cases(self):
        entry = copy.deepcopy(ENTRY)
        entry['hosts'] = {}
        entry['evals'] = {'result': 'not-run'}
        entry['ablation'] = {'result': 'not-tried', 'reason': 'no eval run'}
        self.log([entry])
        self.assertIn('evals not run needs a reason', self.run_check()[1])
        entry['evals']['reason'] = 'owner did not approve model runs'
        self.log([entry])
        self.assertEqual(self.run_check()[0], 0)

    def test_not_run_still_checks_named_cases(self):
        self.log([dict(ENTRY, evals=dict(result='not-run', reason='fixture issue', cases=['C99']))])
        self.assertIn('unknown eval case C99', self.run_check()[1])

    def test_bad_entries_fail(self):
        entry = copy.deepcopy(ENTRY)
        entry.update(trigger='weekly', core_digest='xyz', extra=1)
        entry['evals'] = {'result': 'pass', 'cases': ['C99'], 'evidence': ''}
        entry['ablation'] = {'result': 'removed', 'reason': 'not needed'}
        del entry['decision']
        later = copy.deepcopy(ENTRY)
        later['date'] = '2026-12-01'
        self.log([entry, later])
        code, out = self.run_check()
        self.assertEqual(code, 1)
        for text in ('missing decision', 'unknown field extra', 'trigger must be', 'core_digest must be',
                     'unknown eval case C99', 'evals.evidence', 'ablation needs the component', 'date order'):
            self.assertIn(text, out)

    def test_bad_log_is_a_configuration_error(self):
        self.write('spdd/harness/maintenance-log.json', {'entries': []})
        self.assertEqual(self.run_check()[0], 2)


class RepositoryMaintenanceTest(unittest.TestCase):
    def test_log_is_valid(self):
        self.assertEqual(maintenance.findings(ROOT), [])


if __name__ == '__main__':
    unittest.main()
