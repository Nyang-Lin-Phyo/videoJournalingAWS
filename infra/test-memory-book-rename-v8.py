"""Offline regressions for safe, owner-scoped collection rename and filename handling."""
import importlib.util
import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

os.environ.update({'AWS_EC2_METADATA_DISABLED': 'true', 'AWS_ACCESS_KEY_ID': 'test',
                   'AWS_SECRET_ACCESS_KEY': 'test', 'AWS_DEFAULT_REGION': 'us-east-1',
                   'UPLOAD_BUCKET': 'test', 'JOURNAL_TABLE': 'test'})
root = Path(__file__).parent/'lambda'
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location('test_memory_rename', root/'auth_results.py')
api = importlib.util.module_from_spec(spec); spec.loader.exec_module(api)
api.table = MagicMock()
owner = 'owner123'
book_id = '12345678-1234-1234-1234-123456789abc'
book = {'id': book_id, 'title': 'Old book', 'revision': 2, 'entries': []}
api.table.update_item.return_value = {'Attributes': {'book': {**book, 'title': 'My December Memories'}}}
event = {'pathParameters': {'book_id': book_id}, 'body': json.dumps({'title': '  My December Memories  '})}
response = api.handle_rename_memory_book(event, owner)
assert response['statusCode'] == 200, response
assert json.loads(response['body'])['title'] == 'My December Memories'
args = api.table.update_item.call_args.kwargs
assert args['Key']['uploadId'] == api.memory_book_key(owner, book_id)
assert args['ExpressionAttributeValues'][':owner'] == f'memory-book#{owner}'
assert args['ExpressionAttributeValues'][':title'] == 'My December Memories'
assert 'revision' not in args['UpdateExpression'] and 'entries' not in args['UpdateExpression']
assert ':owner' in args['ConditionExpression'] and 'attribute_exists(#book)' in args['ConditionExpression']
assert 'PATCH /memory-books/{book_id}' in (root/'auth_results.py').read_text()
for invalid in ({'title': ''}, {'title': ' '}, {'title': 'x'*121}, {'title': 'Oops\nHeader: injected'},
                {'title': 'Good', 'entries': []}):
    api.table.update_item.reset_mock()
    response = api.handle_rename_memory_book({'pathParameters': {'book_id': book_id}, 'body': json.dumps(invalid)}, owner)
    assert response['statusCode'] == 400 and not api.table.update_item.called, invalid
api.table.update_item.side_effect = api.ClientError({'Error': {'Code': 'ConditionalCheckFailedException'}}, 'UpdateItem')
assert api.handle_rename_memory_book(event, 'another-owner')['statusCode'] == 404
assert 'My%20December%20Memories.pdf' in api.memory_book_download_name('My December Memories')
assert 'filename*=UTF-8' in api.memory_book_download_name('日本語 メモリー')
assert '\r' not in api.memory_book_download_name('a\r\nb')
assert 'bad/path' not in api.memory_book_download_name('bad/path')

# A completed PDF is returned under the current collection name, without changing its S3 object key.
api.table = MagicMock()
api.s3 = MagicMock()
api.MEMORY_RENDERER_ARN = ''
job = {'userId': f'memory-book#{owner}', 'status': 'complete', 'revision': 2,
       'objectKey': f'exports/{owner}/{book_id}/2.pdf'}
api.table.get_item.side_effect = [
    {'Item': {'userId': f'memory-book#{owner}', 'recordType': 'memory-book', 'book': book}},
    {'Item': job},
    {'Item': {'userId': f'memory-book#{owner}', 'recordType': 'memory-book', 'book': {**book, 'title': 'Renamed story'}}},
]
api.s3.generate_presigned_url.return_value = 'https://example.invalid/private-url'
status = api.handle_memory_export_status({'pathParameters': {'book_id': book_id, 'revision': '2'}}, owner)
assert status['statusCode'] == 200, status
calls = api.s3.generate_presigned_url.call_args_list
assert len(calls) == 2
assert calls[-1].kwargs['Params']['Key'] == f'exports/{owner}/{book_id}/2.pdf'
assert 'Renamed%20story.pdf' in calls[-1].kwargs['Params']['ResponseContentDisposition']
print('PASS: rename validation, owner isolation, unchanged revisions/pages, safe dynamic PDF filename')
