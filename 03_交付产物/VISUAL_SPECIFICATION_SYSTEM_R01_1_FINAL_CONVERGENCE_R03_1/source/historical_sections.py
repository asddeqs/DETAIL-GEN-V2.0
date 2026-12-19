"""Run byte-identical historical observations in separate fixture lifetimes."""
from pathlib import Path
import sys
import subprocess
import json

prefix = [sys.executable, '-I', '-B', '-X', 'utf8'] + (['-O'] if sys.flags.optimize else [])
if len(sys.argv)==1:
    # Former sections 5.3, 5.4, 6, 7 and 9 keep their local books after reporting.
    # Run complete sections separately. Never deregister a book inside a scenario.
    cuts = [53, 89, 91, 99, 122, 128, 139, 148, 157, None]
    for start,stop in zip(cuts,cuts[1:]):
        subprocess.run(prefix+[__file__,str(start),str(stop)],check=True)
else:
    path = Path('probes.py')
    code = path.read_bytes().splitlines(True)
    start = int(sys.argv[1])-1
    end = int(sys.argv[2])-1 if sys.argv[2]!='None' else len(code)
    script = b''.join(code[:52])+b'\n'*(start-52)+b''.join(code[start:end])
    exec(compile(script,str(path),'exec'),{'__name__':'__main__'})
