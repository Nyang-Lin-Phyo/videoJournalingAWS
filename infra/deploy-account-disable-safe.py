#!/usr/bin/env python3
"""Dry-run-first, narrow update to the existing results Lambda; no user data changes."""
import io, json, os, tempfile
from copy import copy
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile
import boto3
from botocore.exceptions import ClientError
HERE = Path(__file__).resolve().parent

def stop(message):
    raise SystemExit('STOP: ' + message)

def merge(source, hunks):
    source = source.replace('\r\n', '\n')
    for h in hunks:
        if source.count(h['after']) == 1:
            continue
        if source.count(h['before']) != 1:
            stop('Live deletion code differs from the reviewed patch; no code overwritten.')
        source = source.replace(h['before'], h['after'], 1)
    compile(source, 'auth_results.py', 'exec')
    return source

def main():
    keys = ('AWS_ACCOUNT','AWS_REGION','RESULT_FUNC','RESULT_ROLE','UPLOAD_BUCKET','JOURNAL_TABLE','USER_POOL_ID')
    if any(not os.getenv(k) for k in keys): stop('Missing resource IDs')
    e = {k:os.environ[k] for k in keys}
    session = boto3.Session(region_name=e['AWS_REGION'])
    account = session.client('sts').get_caller_identity()['Account']
    if account != e['AWS_ACCOUNT'] or account != '456157355328': stop('Unexpected AWS account')
    api, iam = session.client('lambda'), session.client('iam')
    fn = e['RESULT_FUNC']
    live = api.get_function(FunctionName=fn)
    conf = live['Configuration']
    runtime = conf.get('Environment',{}).get('Variables',{})
    if conf.get('Handler') != 'auth_results.handler' or conf.get('PackageType','Zip') != 'Zip' or not conf['Role'].endswith('/'+e['RESULT_ROLE']): stop('Unexpected results handler/package/role')
    if any(runtime.get(k)!=e[k] for k in ('UPLOAD_BUCKET','JOURNAL_TABLE','USER_POOL_ID')): stop('Unexpected Lambda resources')
    queue = runtime.get('ACCOUNT_DELETE_QUEUE_ARN','')
    expected = f"arn:aws:sqs:{e['AWS_REGION']}:{account}:reverie-account-deletion-{account}"
    if queue != expected or not runtime.get('ACCOUNT_DELETE_QUEUE_URL','').endswith('/reverie-account-deletion-'+account): stop('Existing async deletion queue not configured as expected')
    mappings = api.list_event_source_mappings(FunctionName=fn,EventSourceArn=queue)['EventSourceMappings']
    if len(mappings)!=1 or mappings[0]['State']!='Enabled': stop('Deletion worker not enabled')
    with urlopen(live['Code']['Location'], timeout=40) as r: original=r.read()
    hunks=json.loads((HERE/'account-disable-live-hunks.json').read_text())
    output=io.BytesIO()
    with ZipFile(io.BytesIO(original)) as src:
        if src.testzip() or src.namelist().count('auth_results.py')!=1: stop('Unexpected live ZIP')
        old=src.read('auth_results.py')
        new=merge(old.decode(),hunks).encode()
        with ZipFile(output,'w') as dst:
            for entry in src.infolist(): dst.writestr(copy(entry),new if entry.filename=='auth_results.py' else src.read(entry))
        with ZipFile(io.BytesIO(output.getvalue())) as check:
            if check.testzip() or check.namelist()!=src.namelist() or any(check.read(n)!=src.read(n) for n in src.namelist() if n!='auth_results.py'): stop('ZIP verification failed')
    name='ReverieAccountDisableV1'
    policy={'Version':'2012-10-17','Statement':[{'Effect':'Allow','Action':'cognito-idp:AdminDisableUser','Resource':f"arn:aws:cognito-idp:{e['AWS_REGION']}:{account}:userpool/{e['USER_POOL_ID']}"}]}
    try: existing=iam.get_role_policy(RoleName=e['RESULT_ROLE'],PolicyName=name)['PolicyDocument']
    except ClientError as exc:
        if exc.response['Error']['Code']!='NoSuchEntity': raise
        existing=None
    if existing and existing!=policy: stop('Existing IAM policy differs; refusing override')
    print('Verified results Lambda, queue mapping, live patch regions and IAM scope. No user records will be modified.')
    if os.getenv('CONFIRM_REVERIE_ACCOUNT_DISABLE')!='YES':
        print('PREFLIGHT ONLY. Set CONFIRM_REVERIE_ACCOUNT_DISABLE=YES to deploy.')
        return
    backup=Path(tempfile.mkdtemp(prefix='reverie-account-disable-backup-',dir=Path.home()))
    backup.chmod(0o700)
    (backup/'results-before.zip').write_bytes(original)
    (backup/'disable-policy-before.json').write_text(json.dumps(existing))
    print('Rollback backup:',backup)
    if not existing: iam.put_role_policy(RoleName=e['RESULT_ROLE'],PolicyName=name,PolicyDocument=json.dumps(policy))
    if new!=old.replace(b'\r\n',b'\n'):
        api.update_function_code(FunctionName=fn,RevisionId=conf['RevisionId'],ZipFile=output.getvalue())
        api.get_waiter('function_updated_v2').wait(FunctionName=fn)
    print('SUCCESS. Deploy frontend separately; test with a disposable account.')

if __name__=='__main__': main()
