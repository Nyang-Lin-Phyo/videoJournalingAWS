"""Regression for DynamoDB round-trip of absolute journal block positions."""
import runpy
from pathlib import Path
from decimal import Decimal
from boto3.dynamodb.types import TypeSerializer, TypeDeserializer
import unittest

worker = runpy.run_path(str(Path(__file__).with_name('test-memory-renderer.py')))['worker']

class DecimalPositionTests(unittest.TestCase):
    book = {'contentMode': 'journal-pages', 'savedDaysOnly': True, 'timezone': 'America/New_York'}
    photos = {'photo-id': 'data:image/jpeg;base64,ZmFrZQ=='}

    def pages(self, position):
        return [
            {'journalId': 'nov', 'title': 'November', 'date': '2026-11-20T12:00:00Z',
             'blocks': [{'id': 'old', 'kind': 'text', 'width': 'full', 'text': 'Legacy page'}]},
            {'journalId': 'dec', 'title': 'December', 'date': '2026-12-05T12:00:00Z',
             'blocks': [{'id': 'text', 'kind': 'text', 'width': 'wide', 'topMm': position,
                         'text': 'New page', 'x': 14, 'y': 7, 'rotation': -12},
                        {'id': 'photo', 'kind': 'image', 'width': 'half', 'topMm': 92,
                         'photoId': 'photo-id', 'caption': 'Picture'}]}
        ]

    def test_real_dynamodb_round_trip_mixed_pages(self):
        pages = self.pages(20)
        stored = TypeDeserializer().deserialize(TypeSerializer().serialize(pages))
        self.assertIsInstance(stored[1]['blocks'][0]['topMm'], Decimal)
        rendered = worker.render_journal_pages_html(self.book, stored, self.photos)
        self.assertEqual(rendered, worker.render_journal_pages_html(self.book, pages, self.photos))
        for value in ['legacy-layout', 'fixed-layout', 'top:20mm;left:0', 'top:92mm;left:0', 'Legacy page', 'New page', 'Picture']:
            self.assertIn(value, rendered)

    def test_integer_bounds_and_canonical_css(self):
        for value in [0, 250, Decimal('0'), Decimal('250'), Decimal('20.00'), Decimal('2E+1')]:
            with self.subTest(value=value):
                rendered = worker.render_journal_pages_html(self.book, self.pages(value), self.photos)
                self.assertIn(f'top:{int(value)}mm;left:0', rendered)

    def test_invalid_positions_still_rejected(self):
        for value in [True, '20', 20.0, -1, 251, Decimal('20.5'), Decimal('-1'), Decimal('251'), Decimal('NaN'), Decimal('Infinity'), Decimal('-Infinity')]:
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, 'absolute block position'):
                    worker.render_journal_pages_html(self.book, self.pages(value), self.photos)

if __name__ == '__main__':
    unittest.main()
