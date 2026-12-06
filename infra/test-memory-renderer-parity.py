"""Offline unit checks for the editor/PDF parity release (no AWS calls)."""
from pathlib import Path
import importlib.util
import io
import runpy
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from decimal import Decimal

HERE = Path(__file__).resolve().parent
worker = runpy.run_path(str(HERE / 'test-memory-renderer.py'))['worker']
spec = importlib.util.spec_from_file_location('parity_deploy', HERE / 'deploy-memory-renderer-parity-safe.py')
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)

BOOK = {'savedDaysOnly': True, 'timezone': 'UTC'}
BASE = {'date': '2026-12-05T00:00:00Z', 'title': 'Fixture', 'sources': [{'id': 'a', 'title': 'A recording'}, {'id': 'b', 'title': 'Later recording'}]}

class ParityTests(unittest.TestCase):
    def test_mixed_page_preserves_original_geometry_and_later_transcript(self):
        page = {**BASE, 'blocks': [
            {'kind': 'text', 'width': 'half', 'text': 'First text', 'source': True, 'sourceJournalId': 'a', 'topMm': Decimal('50'), 'x': 10, 'y': -3, 'rotation': 20, 'layer': 2},
            {'kind': 'text', 'width': 'full', 'text': 'Later text', 'source': True, 'sourceJournalId': 'b'},
        ]}
        result = worker.render_journal_pages_html(BOOK, [page], {})
        self.assertIn('fixed-layout', result)
        self.assertIn('legacy-layout continuation-layout', result)
        self.assertIn('top:50mm;left:0', result)
        self.assertIn('translate(10mm,-3mm) rotate(20deg)', result)
        self.assertEqual(result.count('Later text'), 1)
        self.assertEqual(result.count('First text'), 1)
        self.assertIn('Later recording', result)

    def test_caption_geometry_and_legacy_highlights_ignored(self):
        page = {**BASE, 'highlightPage': True, 'blocks': [
            {'kind': 'text', 'width': 'wide', 'text': 'One two', 'highlight': 'two', 'topMm': 20},
            {'kind': 'image', 'width': 'wide', 'photoId': 'p', 'topMm': 80, 'highlight': True},
        ]}
        result = worker.render_journal_pages_html(BOOK, [page], {'p': 'data:image/jpeg;base64,ZmFrZQ=='})
        self.assertIn('One two', result)
        self.assertNotIn('<mark>', result)
        self.assertIn('class="photo-figure"', result)
        self.assertNotIn('image-highlight', result)
        self.assertIn('<figcaption>&nbsp;</figcaption>', result)
        self.assertNotIn('Add a caption', result)
        self.assertIn('first-page fixed-layout', result)
        self.assertNotIn('page-highlight', result)
        # Even stale or invalid highlight data cannot break a new export.
        page['blocks'][0]['highlight'] = 'not present in text'
        self.assertEqual(worker.render_journal_pages_html({**BOOK, 'includeHighlights': True}, [page], {'p': 'data:image/jpeg;base64,ZmFrZQ=='}), result)
        self.assertIn('width:auto; height:auto; max-width:100%', result)
        self.assertIn('min-height:40px', result)

    def test_legacy_layout_preserves_authored_transforms_without_clamping(self):
        page = {**BASE, 'blocks': [{'kind': 'text', 'width': 'half', 'text': 'Legacy', 'x': 15, 'y': 7, 'rotation': -15}]}
        result = worker.render_journal_pages_html(BOOK, [page], {})
        self.assertIn('data-authored-transform="true"', result)
        self.assertIn('translate(15mm,7mm) rotate(-15deg)', result)

    def test_deployment_merge_is_scoped_and_preserves_other_bytes(self):
        old = b'# old baseline\n'
        target = (HERE / 'lambda' / deploy.MODULE).read_bytes()
        archive = io.BytesIO()
        with ZipFile(archive, 'w') as z:
            z.writestr(deploy.MODULE, old)
            z.writestr('unrelated.txt', b'preserve exactly')
        fonts = deploy.font_payloads()
        with patch.object(deploy, 'BASE', deploy.digest(old)):
            result = deploy.merge_renderer(archive.getvalue(), target, fonts)
        with ZipFile(io.BytesIO(result)) as z:
            self.assertEqual(z.read('unrelated.txt'), b'preserve exactly')
            self.assertEqual(z.read(deploy.MODULE), target)
            for name, data in fonts.items():
                self.assertEqual(z.read(name), data)
        self.assertEqual(deploy.merge_renderer(result, target, fonts), result)
        with self.assertRaises(SystemExit):
            deploy.merge_renderer(archive.getvalue(), target, fonts)

if __name__ == '__main__':
    unittest.main()
