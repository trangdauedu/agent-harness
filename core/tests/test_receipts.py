import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from harness.checks import receipts

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / 'receipt-cases.json').read_text(encoding='utf-8'))


def fixture_root(directory):
    root = Path(directory)
    for name in CASES['files']:
        (root / name).write_text('collector log\n')
    for name in CASES['directories']:
        (root / name).mkdir()
    return root


class SharedCasesTest(unittest.TestCase):
    def test_every_shared_case(self):
        with tempfile.TemporaryDirectory() as directory:
            root = fixture_root(directory)
            for case in CASES['cases']:
                with self.subTest(case=case['name']):
                    consistent, errors, code = receipts.check_receipt(case['mode'], case['document'], root)
                    self.assertEqual(code, case['exit'], errors)
                    self.assertEqual(consistent, code == 0)
                    self.assertEqual(bool(errors), code != 0)


class PathTest(unittest.TestCase):
    def test_symlinks_inside_pass_and_escaping_ones_fail(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = fixture_root(directory)
            (Path(outside) / 'escape.txt').write_text('outside\n')
            os.symlink(outside, root / 'linked')
            os.symlink(root / 'log.txt', root / 'internal')
            for path, code in (('internal', 0), ('linked/escape.txt', 1), ('linked/missing.ts', 1)):
                document = dict(schema_version=1, stage='plan', entries=[
                    dict(path=path, owner='team', disposition='NEW', test_ref='new/test.ts', collector='unit',
                         reason='new')])
                with self.subTest(path=path):
                    self.assertEqual(receipts.check_receipt('reference', document, root)[2], code)

    def test_new_path_below_a_file_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = fixture_root(directory)
            document = dict(schema_version=1, stage='plan', entries=[
                dict(path='log.txt', owner='team', disposition='NEW', test_ref='log.txt/new.test.ts',
                     collector='unit', reason='new')])
            consistent, errors, code = receipts.check_receipt('reference', document, root)
            self.assertEqual(code, 1, errors)
            self.assertTrue(any('below a file' in error for error in errors), errors)


class CommandLineTest(unittest.TestCase):
    def run_cli(self, *args):
        script = HERE.parent / 'checks/receipts.py'
        return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, check=False)

    def test_exit_codes_and_no_execution(self):
        with tempfile.TemporaryDirectory() as outside:
            marker = Path(outside) / 'SHOULD_NOT_EXECUTE'
            document = dict(CASES['cases'][0]['document'], evidence_ref='harness/README.md',
                            command_or_procedure=f'touch {marker}')
            receipt = Path(outside) / 'receipt.json'
            receipt.write_text(json.dumps(document))
            result = self.run_cli('evidence', str(receipt))
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(json.loads(result.stdout), dict(consistent=True, errors=[]))
            self.assertFalse(marker.exists())
            receipt.write_text(json.dumps(dict(document, result='FAIL', limitation='failed')))
            self.assertEqual(self.run_cli('evidence', str(receipt)).returncode, 1)
            receipt.write_text('{bad')
            self.assertEqual(self.run_cli('evidence', str(receipt)).returncode, 2)
            self.assertEqual(self.run_cli('evidence', str(Path(outside) / 'missing.json')).returncode, 2)
            self.assertEqual(self.run_cli('unknown', str(receipt)).returncode, 2)
            self.assertEqual(self.run_cli().returncode, 2)


if __name__ == '__main__':
    unittest.main()
