#!/usr/bin/env python3
"""Surgically patch only auth_results.py inside a downloaded live Lambda ZIP.

Refuses unknown source layouts. Keeps every other ZIP member and Lambda configuration.
Usage: python3 infra/patch-memory-books-v8-live-zip.py before.zip after.zip
"""
import ast
from copy import copy
import hashlib
import sys
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parent.parent
source_file = root/'infra/lambda/auth_results.py'
target = source_file.read_text()
assert 'def handle_rename_memory_book(event, owner):' in target
assert 'def memory_book_download_name(title):' in target


def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f'Expected exactly one occurrence of: {old[:65]!r}. Refusing to overwrite live code.')
    return s.replace(old, new)


def patch(s):
    # If all feature signatures exist, treat the already-installed version as current.
    checks = ("def handle_rename_memory_book(event, owner):", "def memory_book_download_name(title):",
              "if route == 'PATCH /memory-books/{book_id}':", "ResponseContentDisposition': download_name")
    if all(term in s for term in checks):
        return s, False
    if any(term in s for term in checks):
        raise RuntimeError('Live Lambda has a partially customized rename implementation. Review manually.')
    block = target.split('def handle_rename_memory_book(event, owner):', 1)[1].split('def save_journal_page_book(owner, book_id, body, template_items):',1)[0]
    s = once(s, 'from urllib.request import Request, urlopen', 'from urllib.request import Request, urlopen\nfrom urllib.parse import quote')
    s = once(s, 'def save_journal_page_book(owner, book_id, body, template_items):',
             'def handle_rename_memory_book(event, owner):'+block+'def save_journal_page_book(owner, book_id, body, template_items):')
    old = '''        result['download_url'] = s3.generate_presigned_url(
            'get_object', Params={**params, 'ResponseContentDisposition': 'attachment; filename="reverie-journal.pdf"'}, ExpiresIn=300)'''
    new = '''        book_row = table.get_item(Key={'uploadId': memory_book_key(owner, book_id)}, ConsistentRead=True).get('Item') or {}
        title = (book_row.get('book') or {}).get('title') if book_row.get('userId') == f'memory-book#{owner}' else None
        download_name = memory_book_download_name(title if isinstance(title, str) else 'reverie-memory-book')
        result['download_url'] = s3.generate_presigned_url(
            'get_object', Params={**params, 'ResponseContentDisposition': download_name}, ExpiresIn=300)'''
    s = once(s, old, new)
    old_route = "    if route == 'PUT /memory-books/{book_id}':\n        return handle_put_memory_book(event, owner)"
    s = once(s, old_route, old_route+"\n    if route == 'PATCH /memory-books/{book_id}':\n        return handle_rename_memory_book(event, owner)")
    return s, True


def main():
    if len(sys.argv) != 3:
        raise SystemExit('Usage: patch-memory-books-v8-live-zip.py before.zip after.zip')
    before, after = map(Path, sys.argv[1:])
    with zipfile.ZipFile(before, 'r') as src:
        if src.namelist().count('auth_results.py') != 1:
            raise RuntimeError('Live Lambda is missing its expected auth_results.py module')
        old = src.read('auth_results.py')
        if not old.decode('utf-8-sig').strip():
            raise RuntimeError('Empty deployed Lambda source')
        result, changed = patch(old.decode('utf-8-sig').replace('\r\n', '\n'))
        ast.parse(result)
        encoded = result.encode('utf-8')
        original_entries = [(copy(info), src.read(info.filename)) for info in src.infolist()]
        with zipfile.ZipFile(after, 'w') as dst:
            for info, original_data in original_entries:
                dst.writestr(info, encoded if info.filename == 'auth_results.py' else original_data)
        with zipfile.ZipFile(after) as dst:
            if dst.namelist() != src.namelist():
                raise RuntimeError('ZIP member list changed')
            for name in src.namelist():
                if name != 'auth_results.py' and dst.read(name) != src.read(name):
                    raise RuntimeError(f'Unrelated deployed file changed: {name}')
    print('live-results-source-sha256:', hashlib.sha256(old).hexdigest())
    print('patched-source-sha256:', hashlib.sha256(encoded).hexdigest())
    print('status:', 'patched' if changed else 'already-patched')


if __name__ == '__main__':
    main()
