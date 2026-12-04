"""Offline regression tests for durable account deletion. Never connects to AWS."""
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock, patch
import os
import sys

from botocore.exceptions import ClientError

os.environ.update(AWS_EC2_METADATA_DISABLED='true', AWS_ACCESS_KEY_ID='fake',
                  AWS_SECRET_ACCESS_KEY='fake', AWS_DEFAULT_REGION='us-east-1',
                  UPLOAD_BUCKET='test-private-videos', JOURNAL_TABLE='test-journals',
                  USER_POOL_ID='test-pool')
ROOT=Path(__file__).parent
sys.path.insert(0,str(ROOT/'lambda'))
spec=importlib.util.spec_from_file_location('deletion_fake',ROOT/'test-account-deletion.py')
fake=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fake)
api=fake.results

class LeaseFakeTable(fake.FakeTable):
    def update_item(self, Key, **kwargs):
        if kwargs['UpdateExpression'].startswith('REMOVE #lease'):
            self.rows[Key['uploadId']].pop('cleanupLeaseUntil', None)
            return {}
        return super().update_item(Key, **kwargs)
api.ACCOUNT_DELETE_QUEUE_URL='https://sqs.us-east-1.amazonaws.com/000000000000/reverie-test'
api.ACCOUNT_DELETE_QUEUE_ARN='arn:aws:sqs:us-east-1:000000000000:reverie-test'
api.sqs_client=Mock()

owner='userA'
uid='e56a9a91-2650-4d7f-9f4d-6cecb4b7f511'
row={
  'uploadId':uid, 'userId':owner,'createdAt':'2026-11-16T00:00:00Z',
  'userCreatedAt':'2026-11-16T00:00:00Z#'+uid,'status':'completed',
  'videoKey':f'uploads/{owner}/{uid}.mp4',
  'transcriptKey':f'transcripts/{owner}/{uid}.txt',
}
api.table=LeaseFakeTable([row,{'uploadId':'streak#userA','recordType':'streak','points':10},
                             {'uploadId':'streak#another','recordType':'streak','points':30}])
api.s3=fake.FakeS3({f'uploads/{owner}/{uid}.mp4':['v1'],f'transcripts/{owner}/{uid}.txt':['v1']})
api.cognito=fake.FakeCognito(owner)
api.users_table=None

# First HTTP DELETE returns immediately, no destructive work; it persists marker
# and queues continuation immediately; the worker waits for the safety window.
response=api.handler(fake.event(),None)
assert response['statusCode']==202,response
assert json.loads(response['body'])['accepted'] is True
assert api.table.rows[f'account#{owner}']['accountStatus']=='deleting'
assert not api.s3.deleted and not api.cognito.deleted
assert api.cognito.disabled
call=api.sqs_client.send_message.call_args.kwargs
assert call['DelaySeconds']==0
assert json.loads(call['MessageBody'])=={'kind':'reverie-account-delete-v1','owner':owner}
assert api.handler({**fake.event(),'routeKey':'GET /journals'},None)['statusCode']==409
print('PASS immediate acceptance and blocked private data')

sqs_event={'Records':[{'eventSource':'aws:sqs','eventSourceARN':api.ACCOUNT_DELETE_QUEUE_ARN,
 'body':json.dumps({'kind':'reverie-account-delete-v1','owner':owner})}]}
api.handler(sqs_event,None)
assert not api.s3.deleted and not api.cognito.deleted
assert api.sqs_client.send_message.call_args.kwargs['DelaySeconds'] > 0
with patch.object(api.time,'time',return_value=api.table.rows[f'account#{owner}']['deleteNotBefore']+1):
    for n in range(24):
        api.handler(sqs_event,None)
        if api.table.rows[f'account#{owner}']['accountStatus']=='deleted':
            break
    else: raise AssertionError('Worker did not finish by step 24')
assert api.cognito.deleted
assert not api.s3.versions[f'uploads/{owner}/{uid}.mp4']
assert api.table.rows['streak#another']['points']==30
assert api.table.rows[f'account#{owner}']['accountStatus']=='deleted'
assert api.sqs_client.send_message.call_count>=2
assert api.handler(sqs_event,None)=={'batchItemFailures': []}
print('PASS background worker finishes cleanup and leaves other account untouched')

try:
    api.handler({'Records':[{'eventSource':'aws:sqs','eventSourceARN':'arn:aws:sqs:us-east-1:000000000000:wrong',
      'body':json.dumps({'kind':'reverie-account-delete-v1','owner':owner})}]},None)
except RuntimeError as e:
    assert 'event source' in str(e)
else: raise AssertionError('Forged queue event accepted')
print('PASS rejects untrusted queue source')

# Failed initial enqueue must not sign out the user falsely. A retry can requeue
# the same account marker without verifying a different Cognito identity.
api.table=LeaseFakeTable([])
api.s3=fake.FakeS3({})
api.cognito=fake.FakeCognito(owner)
api.sqs_client=Mock()
api.sqs_client.send_message.side_effect=ClientError({'Error':{'Code':'AccessDenied','Message':'Denied'}},'SendMessage')
response=api.handler(fake.event(),None)
assert response['statusCode']==503
assert api.table.rows[f'account#{owner}']['accountStatus']=='deleting'
assert not api.cognito.disabled
api.sqs_client.send_message.side_effect=None
response=api.handler(fake.event(),None)
assert response['statusCode']==202
assert json.loads(response['body'])['accepted'] is True
print('PASS failed queue write stays retryable')

assert api.cognito.disabled

# If Cognito is temporarily unavailable after enqueue, the worker retries the
# account lock without requiring the deleted user's browser session.
api.table=LeaseFakeTable([])
api.cognito=fake.FakeCognito(owner)
api.sqs_client=Mock()
with patch.object(api.cognito, 'admin_disable_user', side_effect=ClientError({'Error': {'Code': 'AccessDeniedException', 'Message': 'Denied'}}, 'AdminDisableUser')):
    response=api.handler(fake.event(),None)
    assert response['statusCode']==503
    assert api.sqs_client.send_message.call_count==1
    assert not api.cognito.disabled
api.handler(sqs_event,None)
assert api.cognito.disabled
print('PASS background worker retries failed Cognito disable')

# A different subject reusing the old federated username is never disabled
# or deleted by a stale job.
api.table=LeaseFakeTable([{'uploadId':f'account#{owner}', 'accountStatus':'deleting', 'cleanupPhase':'cognito_delete', 'deleteNotBefore':0, 'cognitoUsername':'Google_123'}])
api.cognito=fake.FakeCognito('new-subject')
api.handler(sqs_event,None)
assert not api.cognito.disabled and not api.cognito.deleted
assert api.table.rows[f'account#{owner}']['accountStatus']=='deleted'
print('PASS stale cleanup does not disable or delete a replacement identity')

print('ALL ACCOUNT DELETE ASYNC TESTS PASSED')
