"""Offline runner. Python -I -B -X utf8 [-O] verify.py [history|special]."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def ensure(check, detail):
    if not check:
        raise ValueError(detail)


def historical():
    # Do not patch the old assertions or import current modules in the old process.
    path = ROOT / 'history/R01.zip'
    expected = 'b1ac18ee9d7b29fe543151e2871929c2b84129cac0bc3be3c01f5df75c30baa7'
    ensure(hashlib.sha256(path.read_bytes()).hexdigest() == expected, 'R01_DIGEST')
    with tempfile.TemporaryDirectory(prefix='visHist-') as tmp, zipfile.ZipFile(path) as z:
        ensure(len(z.namelist()) == len(set(z.namelist())) == 17 and z.testzip() is None, 'ARCHIVE')
        z.extractall(tmp)
        root = Path(tmp)
        for row in (root / 'SHA256SUMS.txt').read_text(encoding='utf-8-sig').splitlines():
            ensure(hashlib.sha256((root / row[66:]).read_bytes()).hexdigest() == row[:64],row)
        opt = sys.flags.optimize
        command = [sys.executable,'-I','-B','-X','utf8'] + (['-O'] if opt else []) + ['verify_examples.py']
        run = subprocess.run(command, cwd=root, capture_output=True)
        sys.stdout.buffer.write(run.stdout)
        sys.stderr.buffer.write(run.stderr)
        sys.stdout.flush()
        lines = run.stdout.decode('utf-8').splitlines()
        actual = [row for row in lines if row.startswith('OK ')]
        log = 'optimized' if opt else 'normal'
        before = (root / f'verification/{log}.log').read_text(encoding='utf-8-sig').splitlines()
        ensure(run.returncode == 0 and len(actual) == len(set(r.split()[1] for r in actual)) == 68
               and actual == [r for r in before if r.startswith('OK ')]
               and lines[-1] == before[-2] and before[-1] == 'exit=0','R01_EXPECTATIONS')
        print('HISTORY_RECEIPT',json.dumps(dict(command=command,cwd=tmp,exit_code=run.returncode,
              stdout_sha256=hashlib.sha256(run.stdout).hexdigest(),
              stderr_sha256=hashlib.sha256(run.stderr).hexdigest(),pass_count=len(actual))))


def special():
    suite = unittest.defaultTestLoader.discover(str(ROOT),pattern='test_*.py')
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return (result.testsRun > 0 and result.wasSuccessful() and not result.skipped
            and not result.expectedFailures and not result.unexpectedSuccesses)


if __name__ == '__main__':
    mode = sys.argv[1:] or ['all']
    ensure(mode in (['history'],['special'],['all']),'suite')
    if mode != ['special']:
        historical()
    if mode != ['history']:
        sys.exit(0 if special() else 1)
