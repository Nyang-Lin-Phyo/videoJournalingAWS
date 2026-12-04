"""Offline tests: the saved editor's print geometry survives API normalization."""
import importlib.util
import os
from pathlib import Path

os.environ.update(AWS_EC2_METADATA_DISABLED='true', AWS_ACCESS_KEY_ID='test',
                  AWS_SECRET_ACCESS_KEY='test', AWS_DEFAULT_REGION='us-east-1',
                  UPLOAD_BUCKET='unit-test', JOURNAL_TABLE='unit-test')
root = Path(__file__).resolve().parent / 'lambda'
import sys
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location('layout_v9_api', root / 'auth_results.py')
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


def check():
    original = 'The transcript stays locked.'
    block = {**api.default_journal_page_blocks(original)[0], 'source': True,
             'topMm': 91, 'widthPercent': 70, 'heightMm': 30,
             'x': -10, 'y': 11, 'rotation': 14, 'layer': 2}
    normalized, error = api.validate_journal_page_blocks([block], 'owner', original)
    assert error is None, error
    for k in ('topMm', 'widthPercent', 'heightMm', 'x', 'y', 'rotation', 'layer'):
        assert normalized[0].get(k) == block[k], (k, normalized)
    for bad in (-1, 251, True, 1.5, '100'):
        broken, err = api.validate_journal_page_blocks([{**block, 'topMm': bad}], 'owner', original)
        assert broken is None and err, (bad, broken)
    legacy, error = api.validate_journal_page_blocks([{k: v for k, v in block.items() if k != 'topMm'}], 'owner', original)
    assert error is None and 'topMm' not in legacy[0]
    print('PASS: fixed positions round-trip, validation rejects invalid coordinates, legacy supported')


if __name__ == '__main__':
    check()
