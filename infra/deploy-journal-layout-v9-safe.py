#!/usr/bin/env python3
"""Guarded, Docker-free update of only two modules inside existing production ZIP Lambdas.

Never provisions resources; never touches journal records, photos, or saved PDFs.
Requires CONFIRM_REVERIE_LAYOUT_V9=YES and AWS credentials for the expected account.
"""
import hashlib
import io
import json
import os
from pathlib import Path
from copy import copy
from shutil import copyfile
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

import boto3

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_ACCOUNT = '456157355328'
EXPECTED = {
    'results': {
        'module': 'auth_results.py', 'handler': 'auth_results.handler',
        'target': '855094f48dcd244d53ae6172697b742952e0071836ffb4643804a7af779d21a2',
        'baseline': {
            # User-confirmed v8 rename deployment (2026-12-04) and v8 patch source.
            'b34a5739b7d47c6451bdc56aa51df11d87ba0e9684a3bf52b3af844e75922d37',
            '0420ac66669e4e1ebc69a4d8255ebeeddf92f6621b6dfcd0c0ee09719abc59f8',
        },
    },
    'renderer': {
        'module': 'memory_export_worker.py', 'handler': 'memory_export_worker.handler',
        'target': '25d296c147951bce6a2fd0272f95f03e0236937cf2ed897f531393390a0a548c',
        'baseline': {
            # SHA256 of the exact user-extracted production module (2026-12-04).
            # Do not broaden this to historical Git versions: this merged source
            # intentionally preserves changes unique to that live module.
            '5d8d5f82de15b2b9aed46929ba42498ad6a086a056069d5ca4025370b2b085e0',
        },
    },
}


def digest(value):
    return hashlib.sha256(value.replace(b'\r\n', b'\n')).hexdigest()


def main():
    if os.getenv('CONFIRM_REVERIE_LAYOUT_V9') != 'YES':
        sys.exit('STOP: set CONFIRM_REVERIE_LAYOUT_V9=YES after tests pass')
    region = os.environ.get('AWS_REGION') or os.environ.get('AWS_DEFAULT_REGION') or 'us-east-1'
    session = boto3.Session(region_name=region)
    account = session.client('sts').get_caller_identity()['Account']
    if account != EXPECTED_ACCOUNT:
        sys.exit(f'STOP: wrong AWS account: {account}')
    config_account = os.getenv('AWS_ACCOUNT')
    if config_account and config_account != EXPECTED_ACCOUNT:
        sys.exit('STOP: project AWS_ACCOUNT does not match expected deployment account')
    renderer_name = os.getenv('MEMORY_RENDERER_ARN') or os.getenv('MEMORY_RENDERER_NAME') or f'reverie-memory-renderer-{account}'
    result_name = os.getenv('RESULT_FUNC')
    if not result_name:
        sys.exit('STOP: RESULT_FUNC not configured. Source infra/.resource-ids.env and auth environment first.')
    functions = {'renderer': renderer_name, 'results': result_name}
    # Refuse unexpected local source edits before even reading live Lambda code.
    for kind, spec in EXPECTED.items():
        source = ROOT / 'infra/lambda' / spec['module']
        if digest(source.read_bytes()) != spec['target']:
            sys.exit(f'STOP: {kind} local source changed; source SHA256 does not match reviewed merge')
    lambda_api = session.client('lambda')
    backup = Path(tempfile.mkdtemp(prefix='reverie-layout-v9-backup-', dir=Path.home()))
    backup.chmod(0o700)
    print('Private rollback backup:', backup, flush=True)
    planned = []
    # Preflight ALL target modules and save rollback ZIPs BEFORE touching either Lambda.
    for kind in ('renderer', 'results'):
        spec = EXPECTED[kind]
        name = functions[kind]
        metadata = lambda_api.get_function(FunctionName=name)
        cfg = metadata['Configuration']
        if cfg.get('PackageType') != 'Zip' or cfg.get('Handler') != spec['handler']:
            sys.exit(f'STOP: {kind} is not the expected ZIP Lambda/handler')
        location = metadata['Code'].get('Location')
        if not location or not location.startswith('https://'):
            sys.exit(f'STOP: missing signed download URL for {kind}')
        with urlopen(location, timeout=45) as response:
            old_zip = response.read()
        (backup / f'{kind}-before.zip').write_bytes(old_zip)
        with ZipFile(io.BytesIO(old_zip)) as src:
            if src.namelist().count(spec['module']) != 1:
                sys.exit(f'STOP: {kind} ZIP has an unexpected module layout')
            live = src.read(spec['module'])
            new = (ROOT / 'infra/lambda' / spec['module']).read_bytes()
            current_hash, target_hash = digest(live), digest(new)
            print(f'{kind}: live={current_hash}; target={target_hash}', flush=True)
            if current_hash not in spec['baseline'] | {target_hash}:
                sys.exit(f'STOP: {kind} live module differs from the individually approved baseline. No AWS code updated.')
            planned.append((kind, name, cfg['RevisionId'], old_zip, live, new, current_hash != target_hash))
        (backup / f'{kind}-metadata.json').write_text(json.dumps({
            'function': name, 'revisionId': cfg['RevisionId'],
            'runtime': cfg.get('Runtime'), 'handler': cfg['Handler'],
            'liveModuleSHA256Normalized': current_hash,
            'targetModuleSHA256Normalized': target_hash,
        }, indent=2))
    for kind, name, revision, old_zip, live, new, changed in planned:
        if not changed:
            print(f'{kind}: already at v9, skipping', flush=True)
            continue
        with ZipFile(io.BytesIO(old_zip)) as src:
            output = io.BytesIO()
            with ZipFile(output, 'w') as dst:
                for info in src.infolist():
                    dst.writestr(copy(info), new if info.filename == EXPECTED[kind]['module'] else src.read(info.filename))
            with ZipFile(io.BytesIO(output.getvalue())) as check:
                if check.namelist() != src.namelist():
                    sys.exit(f'STOP: {kind} ZIP contents changed unexpectedly')
                for item in src.namelist():
                    if item != EXPECTED[kind]['module'] and check.read(item) != src.read(item):
                        sys.exit(f'STOP: unrelated ZIP member changed: {item}')
            (backup / f'{kind}-after.zip').write_bytes(output.getvalue())
    print('Preflight passed for both Lambdas; updating only the named modules.', flush=True)
    for kind, name, revision, old_zip, live, new, changed in planned:
        if not changed:
            continue
        package = (backup / f'{kind}-after.zip').read_bytes()
        if len(package) > 50 * 1024 * 1024:
            sys.exit(f'STOP: {kind} ZIP is too large for direct Lambda code update')
        print('Updating', kind, 'with revision guard...', flush=True)
        lambda_api.update_function_code(FunctionName=name, RevisionId=revision, ZipFile=package)
        lambda_api.get_waiter('function_updated_v2').wait(FunctionName=name)
        print(kind, 'updated', flush=True)
    print('SUCCESS: v9 results and PDF renderer deployed. Deploy frontend separately.', flush=True)
    print('Keep rollback backups until you have verified PDF exports:', backup, flush=True)


if __name__ == '__main__':
    main()
