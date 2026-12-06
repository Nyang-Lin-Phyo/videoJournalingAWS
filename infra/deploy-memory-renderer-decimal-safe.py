#!/usr/bin/env python3
"""Patch only the reviewed renderer module in the live ZIP. Default: read-only."""
from copy import copy
import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile
import boto3

MODULE = 'memory_export_worker.py'
BASE = '25d296c147951bce6a2fd0272f95f03e0236937cf2ed897f531393390a0a548c'
TARGET = '574554225817db2ae5d63cf8ec1fcde6883b55df6afcc056d7a19fe97d9728c2'
ACCOUNT = '456157355328'

def digest(data):
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()

def stop(message):
    sys.exit('STOP: ' + message)

def main():
    target = (Path(__file__).resolve().parent / 'lambda' / MODULE).read_bytes()
    if digest(target) != TARGET:
        stop('Local renderer does not match the reviewed fix.')
    session = boto3.Session()
    if session.client('sts').get_caller_identity()['Account'] != ACCOUNT:
        stop('Wrong AWS account.')
    client = session.client('lambda')
    result = os.getenv('RESULT_FUNC')
    if not result:
        stop('Missing RESULT_FUNC.')
    arn = client.get_function_configuration(FunctionName=result).get('Environment', {}).get('Variables', {}).get('MEMORY_RENDERER_ARN')
    if not arn or arn.split(':')[-1] != 'reverie-memory-renderer-' + ACCOUNT:
        stop('Unexpected renderer ARN; no update performed.')
    info = client.get_function(FunctionName=arn)
    cfg = info['Configuration']
    if cfg.get('FunctionArn') != arn or cfg.get('PackageType') != 'Zip' or cfg.get('Handler') != 'memory_export_worker.handler':
        stop('Unexpected renderer function or handler.')
    if cfg.get('State') != 'Active' or cfg.get('LastUpdateStatus') != 'Successful':
        stop('Renderer is not ready for an update.')
    with urlopen(info['Code']['Location'], timeout=60) as response:
        original = response.read()
    with ZipFile(io.BytesIO(original)) as src:
        if src.namelist().count(MODULE) != 1:
            stop('Unexpected live ZIP layout.')
        live_hash = digest(src.read(MODULE))
        if live_hash == TARGET:
            print('Renderer already contains the reviewed fix. Nothing to deploy.')
            return
        if live_hash != BASE:
            stop('Live renderer differs from the approved v9 baseline: ' + live_hash)
        out = io.BytesIO()
        with ZipFile(out, 'w') as dst:
            dst.comment = src.comment
            for member in src.infolist():
                dst.writestr(copy(member), target if member.filename == MODULE else src.read(member))
        updated = out.getvalue()
        with ZipFile(io.BytesIO(updated)) as check:
            if check.namelist() != src.namelist() or check.testzip() is not None or digest(check.read(MODULE)) != TARGET:
                stop('Updated ZIP verification failed.')
            for a, b in zip(src.infolist(), check.infolist()):
                if a.filename != MODULE and src.read(a) != check.read(b):
                    stop('Unrelated file changed: ' + a.filename)
    if len(updated) > 50 * 1024 * 1024:
        stop('ZIP exceeds direct upload limit.')
    print('Verified renderer ARN, v9 source baseline and ZIP contents. Only memory_export_worker.py changes.')
    if os.getenv('CONFIRM_REVERIE_RENDERER_DECIMAL') != 'YES':
        print('PREFLIGHT ONLY. Set CONFIRM_REVERIE_RENDERER_DECIMAL=YES to deploy.')
        return
    with tempfile.TemporaryDirectory(prefix='reverie-renderer-decimal-') as tmp:
        backup = Path(tmp) / 'renderer-before.zip'
        backup.write_bytes(original)
        try:
            client.update_function_code(FunctionName=arn, RevisionId=cfg['RevisionId'], ZipFile=updated)
            client.get_waiter('function_updated_v2').wait(FunctionName=arn)
            after = client.get_function(FunctionName=arn)
            with urlopen(after['Code']['Location'], timeout=60) as response:
                with ZipFile(io.BytesIO(response.read())) as deployed:
                    if digest(deployed.read(MODULE)) != TARGET:
                        stop('Deployed code verification failed.')
        except BaseException:
            # Retain rollback package only when deployment outcome is uncertain.
            import shutil
            fd, path = tempfile.mkstemp(prefix='reverie-renderer-rollback-', suffix='.zip', dir=Path.home())
            os.close(fd)
            shutil.copyfile(backup, path)
            print('Rollback ZIP retained at:', path, file=sys.stderr)
            raise
    print('SUCCESS: decimal position fix deployed and verified. No user data or Lambda configuration modified.')

if __name__ == '__main__':
    main()
