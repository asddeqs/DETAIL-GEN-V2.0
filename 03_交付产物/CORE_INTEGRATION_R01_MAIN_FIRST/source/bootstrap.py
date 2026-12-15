from pathlib import Path
import hashlib, sys, json
ROOT=Path(__file__).resolve().parent
DEPS=ROOT/'deps'
for name, row in json.loads((ROOT/'dependency_sha256.json').read_bytes()).items():
    if hashlib.sha256((DEPS/name).read_bytes()).hexdigest()!=row['sha256']:
        raise RuntimeError('DEPENDENCY_DRIFT '+name)
live=DEPS/'live'
reviewed='--historical-control' in sys.argv
paths=[ROOT,live/'src',live/'tests/unit',live/'tests/adapter',DEPS/'compiler',DEPS/'visual']
if reviewed:
    paths.insert(0,DEPS/'reviewed/src')
sys.path[:0]=list(map(str,paths))
