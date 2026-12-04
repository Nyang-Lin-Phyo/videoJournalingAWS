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
        html = worker.render_journal_pages_html(BOOK, [record], {})
        assert 'November 20, 2026' in html and 'Original title' in html
        assert '<h2>Recording title</h2>' not in html
        assert 'treatment-notebook' not in html and 'repeating-linear-gradient(' not in html
        assert 'journal-source-heading' in html
        assert 'fixed-layout' in html if fixed else 'legacy-layout' in html
        if fixed:
            assert 'top:65mm' in html and 'position:absolute' in html
            assert 'id="journal-block-0-0"' not in html
        else:
            assert 'id="journal-block-0-0"' in html
            assert 'transform:translate(7mm,5mm)' not in html

        html_instances = []
        class FakeHTML:
            def __init__(self, string, url_fetcher):
                self.string = string
                html_instances.append(self)
            def write_pdf(self):
                return b'%PDF mocked\n'
            def render(self):
                class Page:
                    width, height = 793.7, 1122.5
                    anchors = {
                        'journal-block-0-0': (200, 250, 370, 300),
                        'journal-heading-0': (64, 64, 310, 110),
                    }
                class Document:
                    pages = [Page()]
                    def write_pdf(self):
                        return b'%PDF mocked\n'
                return Document()
        with patch.object(worker, 'HTML', FakeHTML):
            pdf = worker.write_journal_pages_pdf(BOOK, [record], {})
        assert pdf.startswith(b'%PDF')
        if fixed:
            assert len(html_instances) == 1, 'Absolute page must not apply legacy transform pass'
        else:
            assert len(html_instances) == 2, 'Legacy layout correction pass was lost'
            assert '#journal-block-0-0' in html_instances[1].string, 'Missing measured legacy correction'

    assert callable(worker.journal_print_transforms)
    assert callable(worker.write_journal_pages_pdf)
    print('PASS: fixed pages use absolute A4 geometry once; legacy pages retain measured safe transforms')

if __name__ == '__main__':
    check()
