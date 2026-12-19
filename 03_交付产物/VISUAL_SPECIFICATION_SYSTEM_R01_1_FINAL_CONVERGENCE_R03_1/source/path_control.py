"""SYNTHETIC_ONLY. Supplemental path equivalence control, separate hosts."""
import sys, json, subprocess
from pathlib import Path

if len(sys.argv)>1:
    env = dict(data={'inputs':[]},books=[])
    raw = Path('independent.py').read_bytes().split(b'for name,n in ')[0]
    exec(compile(raw,'independent.py','exec'),env)
    args = [('left',),('right',),('right',b'SYNTH-B')][int(sys.argv[1])]
    book = env['make'](asset=env['asset'](*args))
    print(json.dumps(dict(proof=env['proof'](book.read()),view=book.effective(),history=env['audit'](book))))
else:
    prefix = [sys.executable,'-I','-B','-X','utf8'] + (['-O'] if sys.flags.optimize else [])
    runs = [json.loads(subprocess.check_output(prefix+[__file__,str(i)])) for i in range(3)]
    x,y,z = [r['proof'] for r in runs]
    ok = x==y!=z and all(r['view'] for r in runs)
    print(json.dumps(dict(scope='SYNTHETIC_ONLY',test_id='C-independent-hosts',runs=runs,
                          expected='left==right!=other_bytes',status='PASS' if ok else 'FAIL')))
    sys.exit(0 if ok else 1)
