"""Tests for harness/context.py, shared by every repository that uses the core."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'harness'))
import context  # noqa: E402

SLICE = '0003-example'
CANVAS = '# Canvas\n\n## Safeguards\nKeep every invariant.\n\n## Checkpoint\nCanvas next action.\n'
REVIEW = '# Review\n\n## Evidence\nWORKER_VERDICT\n\n## Checkpoint\nReview next action.\n'
PROTOCOL = '# Protocol\n\nPreamble text.\n\n' + ''.join(
    f'## P{number:02d} — Section {number}\n\nRule {number}.\n\n' for number in range(1, 13))
FOLDER = dict(canvas='spdd/slices/{slice}/canvas.md', review='spdd/slices/{slice}/review.md',
              checkpoint=['Checkpoint'],
              phases=dict(generate=['Preamble', 'P01', 'P07'], review=['P09'], resume=['P11']))
FLAT = dict(FOLDER, canvas='spdd/prompts/{slice}.canvas.md', review='spdd/reviews/{slice}.review.md',
            checkpoint=['Current checkpoint (only if unfinished)', 'Checkpoint'])


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for path, text in (('spdd/protocol.md', PROTOCOL), ('spdd/workflows/generate.md', '# Generate\n\nDo it.\n'),
                           ('spdd/workflows/review.md', '# Review\n\nCheck it.\n')):
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text)
        self.layout(FOLDER)

    def layout(self, config):
        (self.root / 'harness').mkdir(exist_ok=True)
        (self.root / 'harness/context.json').write_text(json.dumps(config))
        self.canvas = self.root / config['canvas'].replace('{slice}', SLICE)
        self.review = self.root / config['review'].replace('{slice}', SLICE)
        for path, text in ((self.canvas, CANVAS), (self.review, REVIEW)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def build(self, phase='generate'):
        return context.build_context(self.root, SLICE, phase)

    def invoke(self, phase='generate', fmt='json', slice_id=SLICE):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = context.main([slice_id, '--phase', phase, '--format', fmt], root=self.root)
        return code, output.getvalue(), errors.getvalue()

    def test_phases_select_configured_sections_workflow_and_artifact(self):
        for config in (FOLDER, FLAT):
            with self.subTest(canvas=config['canvas']):
                self.layout(config)
                headings = lambda phase: [b['heading'] for b in self.build(phase)['blocks']]
                self.assertEqual(headings('generate'),
                                 ['Preamble', 'P01 — Section 1', 'P07 — Section 7', 'Workflow', 'Complete Canvas'])
                self.assertEqual(headings('review'), ['P09 — Section 9', 'Workflow', 'Complete Canvas'])
                self.assertEqual(headings('resume'), ['P11 — Section 11', 'Checkpoint'])
                self.assertIn('Review next action', self.build('resume')['blocks'][-1]['text'])

    def test_review_is_not_read_before_resume(self):
        original = Path.read_bytes

        def guarded(path):
            if path == self.review:
                raise AssertionError('the worker Review must stay unread')
            return original(path)
        with patch.object(Path, 'read_bytes', guarded):
            for phase in ('generate', 'review'):
                with self.subTest(phase=phase):
                    self.assertNotIn('WORKER_VERDICT', json.dumps(self.build(phase)))

    def test_resume_falls_back_to_canvas_checkpoint(self):
        self.review.unlink()
        self.assertIn('Canvas next action', self.build('resume')['blocks'][-1]['text'])
        self.canvas.write_text('# Canvas\n\n## Safeguards\nNone.\n')
        with self.assertRaisesRegex(context.SourceError, 'no checkpoint heading'):
            self.build('resume')

    def test_resume_refuses_competing_checkpoint_headings(self):
        self.layout(dict(FLAT, checkpoint=['Current checkpoint', 'Checkpoint']))
        for title in ('Current checkpoint (supersedes the one above)',
                      'Corrected frozen checkpoint — 2026-10-03 19:30 local',
                      'Independent review and user stop checkpoint — 2026-10-14',
                      'Checkpoint', 'Current checkpoint'):
            with self.subTest(title=title):
                self.review.write_text(f'## Current checkpoint\nold\n## {title}\nnew\n')
                code, out, error = self.invoke('resume')
                self.assertEqual((code, out), (1, ''))
                self.assertIn('ambiguous checkpoint', error)
                self.assertIn('lines 1, 3', error)

    def test_blocks_carry_lines_and_hash(self):
        block = self.build('review')['blocks'][0]
        lines = PROTOCOL.splitlines(keepends=True)
        self.assertEqual(''.join(lines[block['start_line'] - 1:block['end_line']]), block['text'])
        self.assertEqual(len(block['sha256']), 64)
        counts = self.build('review')['counts']
        self.assertLess(counts['selected_words'], counts['complete_source_words'])

    def test_missing_duplicate_or_empty_sources_fail(self):
        self.canvas.unlink()
        self.assertEqual(self.invoke()[0], 1)
        self.canvas.write_text(CANVAS)
        (self.root / 'spdd/protocol.md').write_text(PROTOCOL + '## P09 — again\n\nx\n')
        code, _, errors = self.invoke('review')
        self.assertEqual(code, 1)
        self.assertIn('expected one P09 heading; found 2', errors)
        (self.root / 'spdd/protocol.md').write_text('   \n')
        self.assertEqual(self.invoke()[0], 1)

    def test_symlinks_and_escapes_are_refused(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [p.unlink() for p in outside.iterdir()] and None or outside.rmdir())
        (outside / 'canvas.md').write_text(CANVAS)
        self.canvas.unlink()
        self.canvas.symlink_to(outside / 'canvas.md')
        with self.assertRaises(context.SourceError):
            self.build()

    def test_fences_hide_headings(self):
        self.canvas.write_text('# Canvas\n\n```md\n## Checkpoint\nfake\n```\n\n## Checkpoint\nreal\n')
        self.review.unlink()
        self.assertIn('real', self.build('resume')['blocks'][-1]['text'])

    def test_bad_arguments_and_config(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            context.main(['../x', '--phase', 'generate'], root=self.root)
        for bad in (dict(FOLDER, canvas='/etc/{slice}'), dict(FOLDER, canvas='spdd/../{slice}'),
                    dict(FOLDER, phases=dict(generate=['P13'], review=['P09'], resume=['P11'])),
                    dict(FOLDER, checkpoint=[])):
            with self.subTest(bad=bad):
                (self.root / 'harness/context.json').write_text(json.dumps(bad))
                self.assertEqual(self.invoke()[0], 2)

    def test_slice_ids_may_carry_a_lowercase_suffix(self):
        for good in ('0003-example', '0209b-forms-write-outcomes', '0360b2-workflow-definition-person-picker'):
            with self.subTest(good=good):
                self.assertTrue(context.SLUG.match(good))
        for bad in ('3-example', '0003', '0003B-example', '0003-Example', '../0003-example', '0003-example/x'):
            with self.subTest(bad=bad):
                self.assertFalse(context.SLUG.match(bad))

    def test_markdown_output_fences_source_text(self):
        self.canvas.write_text(CANVAS + '\n````\ninner\n````\n')
        code, output, _ = self.invoke(fmt='markdown')
        self.assertEqual(code, 0)
        self.assertIn('`````text\n', output)
        self.assertIn('not new user authority', output)


class RepositoryConfigTest(unittest.TestCase):
    def test_this_repository_config_loads_and_names_real_sections(self):
        config = context.load_config(ROOT)
        protocol = context.Source(ROOT, 'spdd/protocol.md', ROOT)
        for phase, keys in config['phases'].items():
            for key in keys:
                if key != 'Preamble':
                    with self.subTest(phase=phase, key=key):
                        protocol.section(key)
        for phase in ('generate', 'review'):
            self.assertTrue((ROOT / f'spdd/workflows/{phase}.md').is_file())


if __name__ == '__main__':
    unittest.main()
