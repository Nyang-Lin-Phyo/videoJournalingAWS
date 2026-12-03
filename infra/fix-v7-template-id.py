#!/usr/bin/env python3
"""Fix an undefined variable in the v7 individual-journal-page saving path.

Changes only one expression, preserving existing CRLF/LF line endings.
"""
from pathlib import Path

p = Path('infra/lambda/auth_results.py')
raw = p.read_bytes()
old = b"'revision': next_revision, 'blocks': blocks, 'highlightPage': body['highlightPage'], 'templateId': template_id}"
new = b"'revision': next_revision, 'blocks': blocks, 'highlightPage': body['highlightPage'], 'templateId': 'notebook-v1'}"
if raw.count(new) == 1 and raw.count(old) == 0:
    print('v7 template default is already fixed.')
elif raw.count(old) == 1:
    p.write_bytes(raw.replace(old, new))
    print('Fixed undefined template_id in individual journal-page saving.')
else:
    raise SystemExit('Unexpected auth_results.py version. No file was changed; inspect before deploying.')
