"""Execute with -I -B -X utf8 and optionally -O. Output path must be new."""
from pathlib import Path
import sys, subprocess, json, re, hashlib, time
root=Path(__file__).resolve().parent
out=Path(sys.argv[1]).resolve()
out.mkdir(parents=True)
def sha(b):
    return hashlib.sha256(b).hexdigest()
def save(path, data):
    (out/path).write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
def hashes():
    return {f.relative_to(root).as_posix():sha(f.read_bytes()) for f in sorted(root.rglob('*')) if f.is_file()}
start=hashes()
save('source_sha.json',start)
prefix=[sys.executable,'-I','-B','-X','utf8']+(['-O'] if sys.flags.optimize else [])
receipt=dict(command=[*prefix,'suite.py',*sys.argv[1:]],version=sys.version,executable=sys.executable,
             mode=sys.flags.optimize,cwd=str(root),source_commit=sys.argv[2],
             source_sha256=sha((out/'source_sha.json').read_bytes()),suites={})
names=(root/'history/test_names.txt').read_text('utf8').splitlines()
coverage=json.loads((root/'history/coverage.json').read_bytes())
for name,args in [('history',['verify.py','history']),('special',['verify.py','special']),('joint',['joint.py'])]:
    command=prefix+args
    t=time.monotonic()
    run=subprocess.run(command,cwd=root,capture_output=True)
    unit=dict(command=command,seconds=time.monotonic()-t,exit=run.returncode)
    for stream in ['stdout','stderr']:
        data=getattr(run,stream)
        (out/(name+'.'+stream+'.log')).write_bytes(data)
        unit[stream+'_sha256']=sha(data)
    receipt['suites'][name]=unit
    if name=='history':
        ids=re.findall(rb'^OK (\S+)',run.stdout,re.M)
        unit.update(total=len(ids),passed=len(ids),failed=0,skipped=0,verified=len(set(ids))==68)
    if name=='special':
        results=re.findall(r'^(test_\w+) \(.*?\) \.\.\. (.+)$',run.stderr.decode().replace('\r',''),re.M)
        oks=[n for n,r in results if r=='ok']
        skip=sum(r.startswith('skipped') for n,r in results)
        unit.update(total=len(results),passed=len(oks),failed=len(results)-len(oks)-skip,skipped=skip,
                    verified=sorted(oks)==sorted(names) and len(set(names))==510)
        unit['historical_findings']={k:[x for x in v if x not in oks] for k,v in coverage.items()}
    if name=='joint':
        results=[json.loads(x) for x in run.stdout.splitlines()]
        save('branches.json',results)
        checks=results[:-1]
        good=sum(x['status']=='PASS' for x in checks)
        attacks=results[-1]['branches']
        unit.update(total=len(checks),passed=good,failed=len(checks)-good,skipped=0,
            historical_attacks=dict(total=len(attacks),passed=sum(x['status']=='PASS' for x in attacks)),
            verified=good==len(checks)==31 and len(attacks)==73 and results[-1]['status']=='PASS')
receipt['unchanged']=start==hashes()
ok=receipt['unchanged'] and all(x['verified'] and not x['exit'] for x in receipt['suites'].values())
receipt['status']='PASS' if ok else 'FAIL'
save('receipt.json',receipt)
print(receipt['status'],out)
sys.exit(0 if ok else 1)
