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
from zipfile import ZipFile, ZIP_DEFLATED
import boto3

MODULE = 'memory_export_worker.py'
BASE = '6f88d7c280e6dbd9089cc691b56f92b03091846fb676222d676dfbb6f1edec49'
TARGET = 'f00effe0020082dcd0fea3006fa8dc24cf26afc657dff926075226c0a2c0e51d'
FONTS = ('DejaVuSerif.ttf', 'DejaVuSerif-Bold.ttf', 'DejaVuSerif-Italic.ttf')
ACCOUNT = '456157355328'

def digest(data):
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()

def stop(message):
    sys.exit('STOP: ' + message)

def font_payloads():
    repo = Path(__file__).resolve().parent.parent
    result = {}
    for name in FONTS:
        local = repo / 'infra' / 'lambda' / 'journal-fonts' / name
        web = repo / 'apps' / 'web' / 'public' / 'journal-fonts' / name
        if not local.is_file() or not web.is_file() or local.read_bytes() != web.read_bytes():
            stop('Missing or mismatched journal fonts. Run bash infra/prepare-journal-fonts.sh.')
        data = local.read_bytes()
        if not (1024 < len(data) < 2 * 1024 * 1024 and data[:4] == b'\x00\x01\x00\x00'):
            stop('Invalid TrueType font: ' + name)
        result['journal-fonts/' + name] = data
    license_path = repo / 'infra' / 'lambda' / 'journal-fonts' / 'LICENSE.txt'
    if license_path.is_file():
        result['journal-fonts/LICENSE.txt'] = license_path.read_bytes()
    return result


def merge_renderer(original, target, fonts):
    """Only change the reviewed worker and add matching journal assets."""
    with ZipFile(io.BytesIO(original)) as src:
        names = src.namelist()
        if len(names) != len(set(names)) or names.count(MODULE) != 1:
            stop('Unexpected live ZIP layout.')
        live_hash = digest(src.read(MODULE))
        if live_hash not in (BASE, TARGET):
            stop('Live renderer differs from the approved parity baseline: ' + live_hash)
        for name in fonts:
            if name in names and src.read(name) != fonts[name]:
                stop('Live font asset differs from the locally prepared font: ' + name)
        if live_hash == TARGET and all(name in names for name in fonts):
            return original
        out = io.BytesIO()
        with ZipFile(out, 'w', compression=ZIP_DEFLATED) as dst:
            dst.comment = src.comment
            for member in src.infolist():
                dst.writestr(copy(member), target if member.filename == MODULE else src.read(member))
            for name, data in fonts.items():
                if name not in names:
                    dst.writestr(name, data)
        updated = out.getvalue()
        with ZipFile(io.BytesIO(updated)) as check:
            if set(check.namelist()) != set(names) | set(fonts) or check.testzip() is not None or digest(check.read(MODULE)) != TARGET:
                stop('Updated ZIP verification failed.')
            for name in names:
                if name != MODULE and src.read(name) != check.read(name):
                    stop('Unrelated file changed: ' + name)
            for name, data in fonts.items():
                if check.read(name) != data:
                    stop('Font verification failed: ' + name)
    return updated


def main():
    target = (Path(__file__).resolve().parent / 'lambda' / MODULE).read_bytes()
    if digest(target) != TARGET:
        stop('Local renderer does not match the reviewed fix.')
    fonts = font_payloads()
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
    updated = merge_renderer(original, target, fonts)
    if updated == original:
        print('Renderer already contains the reviewed highlight removal update and matching fonts. Nothing to deploy.')
        return
    if len(updated) > 50 * 1024 * 1024:
        stop('ZIP exceeds direct upload limit.')
    print('Verified renderer ARN, parity source baseline and ZIP contents. Only the renderer module and journal font assets change.')
    if os.getenv('CONFIRM_REVERIE_RENDERER_PARITY') != 'YES':
        print('PREFLIGHT ONLY. Set CONFIRM_REVERIE_RENDERER_PARITY=YES to deploy.')
        return
    with tempfile.TemporaryDirectory(prefix='reverie-renderer-parity-') as tmp:
        backup = Path(tmp) / 'renderer-before.zip'
        backup.write_bytes(original)
        try:
            client.update_function_code(FunctionName=arn, RevisionId=cfg['RevisionId'], ZipFile=updated)
            client.get_waiter('function_updated_v2').wait(FunctionName=arn)
            after = client.get_function(FunctionName=arn)
            with urlopen(after['Code']['Location'], timeout=60) as response:
                with ZipFile(io.BytesIO(response.read())) as deployed:
                    if digest(deployed.read(MODULE)) != TARGET or any(deployed.read(name) != data for name, data in fonts.items()):
                        stop('Deployed code verification failed.')
        except BaseException:
            # Retain rollback package only when deployment outcome is uncertain.
            import shutil
            fd, path = tempfile.mkstemp(prefix='reverie-renderer-rollback-', suffix='.zip', dir=Path.home())
            os.close(fd)
            shutil.copyfile(backup, path)
            print('Rollback ZIP retained at:', path, file=sys.stderr)
            raise
    print('SUCCESS: editor/PDF highlight removal update deployed and verified. No user data or Lambda configuration modified.')

if __name__ == '__main__':
    main()
