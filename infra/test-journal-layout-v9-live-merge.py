"""Offline regression checks for preserving live layout safety with v9 fixed pages.

WeasyPrint and AWS are mocked: this test works in the existing project .venv.
"""
import importlib.util
import os
from pathlib import Path
import sys
from types import ModuleType
from unittest.mock import MagicMock, patch

os.environ.update(AWS_EC2_METADATA_DISABLED='true', AWS_ACCESS_KEY_ID='fake',
                  AWS_SECRET_ACCESS_KEY='fake', AWS_DEFAULT_REGION='us-east-1',
                  JOURNAL_TABLE='test-journals', UPLOAD_BUCKET='test-bucket')
ROOT = Path(__file__).resolve().parent / 'lambda'
sys.path.insert(0, str(ROOT))

urls = ModuleType('weasyprint.urls')
urls.URLFetcher = type('URLFetcher', (), {'__init__': lambda self, **kw: None})
urls.URLFetcherResponse = type('URLFetcherResponse', (), {'__init__': lambda self, **kw: self.__dict__.update(kw)})
with patch.dict(sys.modules, {'weasyprint': MagicMock(), 'weasyprint.urls': urls}):
    spec = importlib.util.spec_from_file_location('merged_journal_renderer', ROOT / 'memory_export_worker.py')
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)

BOOK = {'savedDaysOnly': True, 'timezone': 'America/New_York'}
BASE = {'date': '2026-11-20T00:00:00-05:00', 'title': 'Recording title',
        'highlightPage': False, 'sources': [{'id': 'source-1', 'title': 'Original title'}]}


def page(absolute):
    block = {'kind': 'text', 'id': 'source-block-1', 'width': 'wide',
             'widthPercent': 75, 'fontSize': 16, 'text': 'Remember this',
             'source': True, 'sourceJournalId': 'source-1',
             'x': 7, 'y': 5, 'rotation': 12, 'layer': 1, 'heightMm': 25}
    if absolute:
        block['topMm'] = 65
    return {**BASE, 'blocks': [block]}


def check():
    for fixed in (True, False):
        record = page(fixed)
        source = worker.render_journal_pages_html(BOOK, [record], {})
        assert 'November 20, 2026' in source and 'Original title' in source
        assert '<h2>Recording title</h2>' not in source
        assert 'treatment-notebook' not in source and 'repeating-linear-gradient(' not in source
        assert 'journal-source-heading' in source
        assert 'fixed-layout' in source if fixed else 'legacy-layout' in source
        assert 'id="parity-block-0-0"' in source
        assert 'transform:translate(7mm,5mm) rotate(12deg)' in source
        if fixed:
            assert 'top:65mm' in source and 'data-fixed-block="true"' in source
        else:
            assert 'data-authored-transform="true"' in source
        # Both layouts render once, then validate the actual geometry before writing.
        with patch.object(worker, 'HTML') as html, patch.object(worker, 'verify_journal_geometry') as verify:
            document = html.return_value.render.return_value
            document.write_pdf.return_value = b'%PDF mocked\n'
            assert worker.write_journal_pages_pdf(BOOK, [record], {}).startswith(b'%PDF')
            html.assert_called_once()
            verify.assert_called_once_with(document, source)
            document.write_pdf.assert_called_once()
    print('PASS: fixed and legacy transforms are retained; geometry verification runs before writing')

if __name__ == '__main__':
    check()
