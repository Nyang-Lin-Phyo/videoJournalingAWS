#!/usr/bin/env python3
"""Guarded deployment: results Lambda ZIP + private account-deletion SQS worker.

Does not touch the data in S3/DynamoDB/Cognito and does not deploy frontend.
Requires environment loaded from infra/.resource-ids.env by the .sh wrapper.
"""
import io
import json
import os
import stat
import sys
import tempfile
import time
from copy import copy
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / 'reverie-account-delete-async'


def die(message):
    raise SystemExit('STOP: ' + message)


def normhash(data):
    return sha256(data.replace(b'\r\n', b'\n')).hexdigest()


def backup_file(folder, filename, content):
    p = folder / filename
    if isinstance(content, (dict, list)):
        content = (json.dumps(content, indent=2, default=str) + '\n').encode()
    p.write_bytes(content)
    p.chmod(stat.S_IRUSR | stat.S_IWUSR)


def main():
    required = ['AWS_ACCOUNT', 'AWS_REGION', 'RESULT_FUNC', 'RESULT_ROLE',
                'UPLOAD_BUCKET', 'JOURNAL_TABLE', 'USER_POOL_ID']
    env = {k: os.environ.get(k, '') for k in required}
    if not all(env.values()):
        die('Missing resource IDs: ' + ', '.join(k for k,v in env.items() if not v))
    region, account = env['AWS_REGION'], env['AWS_ACCOUNT']
    session = boto3.Session(region_name=region)
    actual = session.client('sts').get_caller_identity()['Account']
    if actual != account or actual != '456157355328':
        die(f'Unexpected AWS account {actual}; no changes made')

    path = ROOT / 'infra/lambda/auth_results.py'
    meta = HERE / 'base_auth_results_sha256.json'
    if not meta.exists():
        die('Run python3 reverie-account-delete-async/apply.py first')
    baseline = json.loads(meta.read_text())['sha256']
    target = path.read_bytes()
    if b'run_account_cleanup_records(event)' not in target or b'ACCOUNT_DELETE_QUEUE_URL' not in target:
        die('Async account-deletion patch is not present in results source')
    targethash = normhash(target)
    if targethash == baseline:
        die('Source still appears unpatched')

    client = session.client('lambda')
    conf = client.get_function_configuration(FunctionName=env['RESULT_FUNC'])
    if conf.get('Handler') != 'auth_results.handler' or conf.get('PackageType', 'Zip') != 'Zip':
        die('Results Lambda is not the expected ZIP-based handler')
    role = conf.get('Role', '')
    if not role.endswith('/' + env['RESULT_ROLE']):
        die('Deployed Lambda role differs from expected role')
    runtime_env = conf.get('Environment', {}).get('Variables', {})
    for local,remote in [('UPLOAD_BUCKET','UPLOAD_BUCKET'),('JOURNAL_TABLE','JOURNAL_TABLE'),('USER_POOL_ID','USER_POOL_ID')]:
        if runtime_env.get(remote) != env[local]:
            die(f'Results Lambda {remote} differs from expected resource ID')

    obj = client.get_function(FunctionName=env['RESULT_FUNC'])
    with urlopen(obj['Code']['Location'], timeout=40) as h:
        original = h.read()
    with ZipFile(io.BytesIO(original)) as src:
        if src.testzip() is not None:
            die('Live Lambda ZIP failed CRC check')
        if 'auth_results.py' not in src.namelist():
            die('Expected auth_results.py at ZIP root')
        livehash = normhash(src.read('auth_results.py'))
        if livehash not in (baseline, targethash):
            die(f'Live results source differs from known preimage. live={livehash}, expected={baseline}; NO CHANGES')
        output = io.BytesIO()
        with ZipFile(output, 'w') as dst:
            for entry in src.infolist():
                dst.writestr(copy(entry), target if entry.filename == 'auth_results.py' else src.read(entry.filename))
        package = output.getvalue()
        with ZipFile(io.BytesIO(package)) as chk:
            if chk.testzip() is not None or chk.namelist() != src.namelist():
                die('Rebuilt results ZIP is invalid')
            if any(chk.read(name) != src.read(name) for name in src.namelist() if name!='auth_results.py'):
                die('An unrelated Lambda ZIP entry was modified')
            if chk.read('auth_results.py') != target:
                die('Rebuilt ZIP contains wrong results source')

    queue_name = f'reverie-account-deletion-{account}'
    queue_arn = f'arn:aws:sqs:{region}:{account}:{queue_name}'
    old_url = runtime_env.get('ACCOUNT_DELETE_QUEUE_URL')
    old_arn = runtime_env.get('ACCOUNT_DELETE_QUEUE_ARN')
    if old_arn and old_arn != queue_arn:
        die('Existing Lambda points to a different deletion queue')
    if old_url and not old_url.endswith('/' + queue_name):
        die('Existing Lambda has a different deletion queue URL')
    print('AWS account:', account)
    print('Results Lambda:', env['RESULT_FUNC'])
    print('Results live SHA256:', livehash)
    print('Results target SHA256:', targethash)
    print('Unrelated ZIP entries:', 'PRESERVED')
    print('New private queue:', queue_arn)
    print('No journal, video, PDF, or Cognito account data will be changed by this script.')

    if os.environ.get('CONFIRM_REVERIE_ASYNC_DELETE') != 'YES':
        print('PREFLIGHT ONLY. Set CONFIRM_REVERIE_ASYNC_DELETE=YES to deploy.')
        return

    backup = Path(tempfile.mkdtemp(prefix='reverie-account-deletion-backup-', dir=str(Path.home())))
    backup.chmod(0o700)
    backup_file(backup, 'results-before.zip', original)
    backup_file(backup, 'results-configuration-before.json', conf)
    backup_file(backup, 'results-deployment-plan.json', {
        'account': account, 'function': env['RESULT_FUNC'], 'queue_arn': queue_arn,
        'before': livehash, 'after': targethash,
    })
    print('Private rollback backup:', backup)

    sqs = session.client('sqs')
    iam = session.client('iam')
    dlq_name = queue_name+'-dlq'
    dlq_url = sqs.create_queue(QueueName=dlq_name, Attributes={
        'MessageRetentionPeriod': '1209600',
        'SqsManagedSseEnabled': 'true',
    })['QueueUrl']
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=['QueueArn'])['Attributes']['QueueArn']
    if dlq_arn != f'arn:aws:sqs:{region}:{account}:{dlq_name}':
        die('DLQ ARN mismatch')
    vt = max(180, min(43200, 6 * int(conf.get('Timeout', 30))))
    queue_url = sqs.create_queue(QueueName=queue_name, Attributes={
        'VisibilityTimeout': str(vt),
        'MessageRetentionPeriod': '1209600',
        'SqsManagedSseEnabled': 'true',
        'RedrivePolicy': json.dumps({'deadLetterTargetArn': dlq_arn, 'maxReceiveCount': '15'}),
    })['QueueUrl']
    actual_queue_arn = sqs.get_queue_attributes(QueueUrl=queue_url, AttributeNames=['QueueArn'])['Attributes']['QueueArn']
    if actual_queue_arn != queue_arn:
        die('Queue ARN mismatch')

    policy_name='ReverieAccountDeletionQueueV1'
    policy={'Version':'2012-10-17','Statement':[{'Effect':'Allow',
         'Action':['sqs:SendMessage','sqs:ReceiveMessage','sqs:DeleteMessage','sqs:GetQueueAttributes'],
         'Resource': queue_arn}]}
    try:
        existing = iam.get_role_policy(RoleName=env['RESULT_ROLE'], PolicyName=policy_name)['PolicyDocument']
    except ClientError as exc:
        if exc.response.get('Error', {}).get('Code') != 'NoSuchEntity':
            raise
        existing = None
    backup_file(backup,'account-deletion-queue-policy-before.json',existing or {'absent':True})
    if existing and existing != policy:
        die('Existing queue IAM policy differs; no override performed')
    if not existing:
        iam.put_role_policy(RoleName=env['RESULT_ROLE'], PolicyName=policy_name,
                            PolicyDocument=json.dumps(policy))

    expected_env={**runtime_env, 'ACCOUNT_DELETE_QUEUE_URL':queue_url,'ACCOUNT_DELETE_QUEUE_ARN':queue_arn}
    if runtime_env != expected_env:
        client.update_function_configuration(FunctionName=env['RESULT_FUNC'],
            RevisionId=conf['RevisionId'], Environment={'Variables':expected_env})
        client.get_waiter('function_updated_v2').wait(FunctionName=env['RESULT_FUNC'])
    if livehash != targethash:
        latest = client.get_function_configuration(FunctionName=env['RESULT_FUNC'])
        client.update_function_code(FunctionName=env['RESULT_FUNC'],
                 RevisionId=latest['RevisionId'],ZipFile=package)
        client.get_waiter('function_updated_v2').wait(FunctionName=env['RESULT_FUNC'])
    mappings=client.list_event_source_mappings(FunctionName=env['RESULT_FUNC'],EventSourceArn=queue_arn).get('EventSourceMappings',[])
    if len(mappings)>1:
        die('More than one event source mapping for account deletion')
    if not mappings:
        # IAM role-policy propagation can lag; user can safely rerun this script.
        client.create_event_source_mapping(FunctionName=env['RESULT_FUNC'],
              EventSourceArn=queue_arn, BatchSize=1, Enabled=True)
    elif mappings[0].get('State') in ('Disabled','Disabling'):
        die('Existing account-deletion event source mapping is disabled')
    final=client.get_function_configuration(FunctionName=env['RESULT_FUNC'])
    if final.get('Environment',{}).get('Variables',{}).get('ACCOUNT_DELETE_QUEUE_ARN')!=queue_arn:
        die('Lambda did not retain queue ARN')
    print('SUCCESS: Durable account deletion queue and results Lambda deployed.')
    print('Backend queue:',queue_name)
    print('Saved rollback backup:',backup)
    print('Deploy frontend separately, then use the read-only recovery check on the affected account.')

if __name__=='__main__':
    main()
