import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from harness.checks import protocol_shape


class ProtocolShapeTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / 'spdd/workflows').mkdir(parents=True)
        self.sections = list(protocol_shape.SECTIONS)
        self.table = '| Phase | Workflow |\n|---|---|\n| canvas | [canvas](./workflows/canvas.md) |\n'
        (self.root / 'spdd/workflows/canvas.md').write_text('# Canvas\n\nRead [protocol](../protocol.md) P05.\n')
        self.table += '| interview | [interview](./workflows/interview.md) |\n'
        (self.root / 'spdd/workflows/interview.md').write_text('# Interview\n\nRead [protocol](../protocol.md) P01.\n')
        self.items = list(protocol_shape.PROFILE_ITEMS)
        self.shared = {'P03': '### Direct entry\n\nShared Direct text.\n',
                       'P09': '### Review by size\n\nShared review text.\n'}
        self.addCleanup(setattr, protocol_shape, 'SHARED', dict(protocol_shape.SHARED))
        protocol_shape.SHARED = {
            'spdd/workflows/interview.md': protocol_shape.digest('# Interview\n\nRead [protocol](../protocol.md) P01.\n'),
            'spdd/protocol.md#Direct entry': protocol_shape.digest(self.shared['P03']),
            'spdd/protocol.md#Review by size': protocol_shape.digest(self.shared['P09']),
        }

    def run_check(self):
        parts = []
        for title in self.sections:
            parts.append(f'## {title}\n\nText.\n')
            if title.startswith('P04'):
                parts.append(self.table)
            if title[:3] in self.shared:
                parts.append(self.shared[title[:3]])
        (self.root / 'spdd/protocol.md').write_text('# Protocol\n\n' + '\n'.join(parts))
        rows = ''.join(f'| {item} | value |\n' for item in self.items)
        (self.root / 'spdd/profile.md').write_text('# Profile\n\n| Item | Here |\n|---|---|\n' + rows)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = protocol_shape.main(['--root', str(self.root)])
        return code, out.getvalue() + err.getvalue()

    def test_shared_shape_passes(self):
        code, output = self.run_check()
        self.assertEqual(code, 0, output)
        self.assertIn('ok, 12 sections', output)
        self.assertIn('11 profile items, 3 shared texts', output)

    def test_renamed_section_fails(self):
        self.sections[2] = 'P03 — Choose a track'
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('missing P03 — Track and slice size', output)

    def test_out_of_order_sections_fail(self):
        self.sections[0], self.sections[1] = self.sections[1], self.sections[0]
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('out of order', output)

    def test_broken_route_fails(self):
        self.table += '| verify | [verify](./workflows/verify.md) |\n'
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('workflows/verify.md, which does not exist', output)

    def test_unrouted_workflow_fails(self):
        (self.root / 'spdd/workflows/sync.md').write_text('Read [protocol](../protocol.md).\n')
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('sync.md: not linked from P04', output)

    def test_workflow_without_protocol_link_fails(self):
        (self.root / 'spdd/workflows/canvas.md').write_text('# Canvas\n')
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('does not link to ../protocol.md', output)

    def test_profile_with_a_missing_item_fails(self):
        self.items.remove('Risk zones')
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('differ from the shared list', output)

    def test_edited_shared_text_fails(self):
        self.shared['P09'] = '### Review by size\n\nEdited here only.\n'
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('spdd/protocol.md#Review by size: differs from the shared text', output)

    def test_missing_shared_subsection_fails(self):
        del self.shared['P03']
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn('spdd/protocol.md#Direct entry: missing', output)

    def test_missing_protocol_is_a_configuration_error(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = protocol_shape.main(['--root', str(self.root)])
        self.assertEqual(code, 2)


if __name__ == '__main__':
    unittest.main()
