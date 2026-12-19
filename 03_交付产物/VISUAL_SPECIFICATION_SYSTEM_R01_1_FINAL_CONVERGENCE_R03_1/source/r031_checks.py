"""R03.1 isolated SYNTHETIC_ONLY checks. No assert statements or external services."""
import sys
import json
import traceback
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from hashlib import sha256
sys.path.insert(0,str(Path(__file__).resolve().parent))
import binding_rules as br
import profile_rules as pf
import change_rules as changes
import handoff_rules as handoff

P = br.OCC[1]
Y = br.OCC[0]+'@alias'
C = br.CROP
fail = 0


def expect(ok):
    if not ok:
        raise AssertionError('invariant')


def reject(fn, text):
    try:
        fn()
    except ValueError as exc:
        events.append(str(exc))
        expect(text in str(exc))
        return
    raise AssertionError('expected '+text)


def case(name, fn):
    global events,fail,scope
    scope,events = name,[]
    try:
        fn()
        result = 'PASS'
    except Exception:
        result = 'FAIL'
        fail += 1
        events.append(traceback.format_exc())
    print(json.dumps(dict(scope='SYNTHETIC_ONLY',test_id=name,status=result,evidence=events)))


def box(w=640,h=800):
    return [dict(x=0,y=0,width=w,height=h),None]


def make(value=35, slot='1', policy=None, **kw):
    f=pf.line_case('SKU')
    ctx=dict(f['scope'],task_id=scope,image_slot_id=slot)
    vals=dict(f['parameters'],**{P:[value,'%'], C:box(800,1000),'composition.aspect_ratio':['4:5',None]})
    if kw.pop('alias',False):
        vals[Y]=[value,'%']
        kw.update(routes={Y:['PRODUCT',None,'alias']},aliases={'alias':'FULL'})
    return br.Ledger(ctx,vals,facts=dict(f['facts'],scope=ctx),policy=policy,**kw)


def claim(book, stage, key, n):
    row=handoff.item(key,'PRODUCT',n,'%','fixed','VARIABLE','DECLARED','SIM')
    if stage=='CHANGE':
        row=dict(path=key,target='PRODUCT',unit='%',level='VARIABLE',value=n)
    row['measurement_ref']=book.measurement_ref(key)
    events.append(row)
    return row


def check(stage,rows):
    if stage=='CHANGE':
        changes.conflict_check(rows)
    else:
        handoff.check_claims(rows,stage)


def protect(stage,level,locked):
    z=make(policy={P:dict(level=level,locked=locked)},alias=True)
    prior=z.read()
    for k in [P,Y]:
        a=claim(z,stage,k,'35.00')
        b=claim(z,stage,k,85)
        check(stage,[a])
        reject(lambda:check(stage,[b]),'LOCKED_VALUE_CONFLICT')
        for rows in [[a,b],[b,a]]:
            reject(lambda:check(stage,rows),':CONFLICT:')
    w=make(85,slot='2')
    check(stage,[a,claim(w,stage,P,85)])
    reject(lambda:check(stage,[]),'STAGE')
    expect(z.read()==prior)


for stage in ['PRECHECK','EXPANDED','CHANGE']:
    for level,locked in [('HARD',True),('HARD',False),('VARIABLE',True)]:
        case(stage+level+str(locked),lambda:protect(stage,level,locked))


def request(z,delta,**kw):
    return z.review(delta,reason='SYNTHETIC_ONLY',**kw)


def soft(mode):
    data=('reference-'+mode).encode()
    pin=sha256(data).hexdigest()
    src=b'canvas'
    label='independent-'+mode
    assets={label:data}
    rule=dict(level='SOFT',reference=label,reference_sha256=pin)
    params=dict(reference_assets=assets,policy={P:rule},
                asset=dict(bytes=src,path='canvas',sha256=sha256(src).hexdigest()))
    if mode=='missing':
        assets.clear()
        rule.pop('reference_sha256')
        return reject(lambda:make(**params),'REFERENCE_BYTES_REQUIRED')
    if mode=='wrong':
        assets[label]=src
        return reject(lambda:make(**params),'REFERENCE_SHA_MISMATCH')
    if mode=='implicit':
        rule.pop('reference_sha256')
    if mode=='fixed':
        params.update(routes={P:['PRODUCT',None,'inner']},crops={'inner':[0,0,400,500]})
    z=make(**params)
    assets[label]=src
    r=z.read()
    req=request(z,{C:box()})
    if mode=='changed':
        req['soft_sources'][P]['reference_sha256']='0'*64
        reject(lambda:z.commit(req),'UNISSUED_OR_CHANGED')
        return expect(z.read()==r)
    first=z.commit(req)
    if mode=='fixed':
        return expect(first['event']['soft_changes']=={} and P not in first['event']['changed_keys'])
    v=z.commit(request(z,{P:[45,'%']}))
    last=z.commit(request(z,{C:box(800,1000),P:[35,'%']},restore=1))
    history=[r,first,v,last]
    events.extend(history)
    for pre,post in zip(history,history[1:]):
        e=post['event']['soft_changes'][P]
        expect(e['original_version']==pre['version'] and e['new_version']==post['version'])
        expect(e['original_reference']==e['new_reference']==label)
        expect(e['original_reference_sha256']==e['new_reference_sha256']==pin)
        for key,version in [('original',pre),('new',post)]:
            expect(e[key+'_basis']==version['bindings'][P]['measurement_scope']['basis'])
            expect(e[key+'_pair']==z.pairs(version)[P])
            expect(len(version['parameters'][P])==11 and version['bindings'][P]['constraint_level']=='SOFT')
    expect(z.audit(history) and br.select_current([last])==last)
    expect(last['bindings'][P]['soft_reference_sha256']==pin and last['event']['restore']==1)


for mode in ['explicit','implicit','missing','wrong','fixed','changed']:
    case('reference-'+mode,lambda:soft(mode))


def compete(equal=False):
    gate=threading.Barrier(2)
    def publish(n):
        z=make(n)
        gate.wait(timeout=10)
        reject(lambda:br.select_current([z.read()]),'AMBIGUOUS_CURRENT')
        reject(z.effective,'AMBIGUOUS_CURRENT')
        if not equal:
            reject(lambda:z.measurement_ref(P),'AMBIGUOUS_CURRENT')
        return z
    with ThreadPoolExecutor(2) as pool:
        x,y=pool.map(publish,[35,35 if equal else 85])
    events.extend([x.read(),y.read()])
    if equal:
        for stage in ('CHANGE','PRECHECK','EXPANDED'):
            reject(lambda:check(stage,[claim(x,stage,P,35)]),'AMBIGUOUS_CURRENT')
    expect(make(85,slot='2').effective())


case('two-host-threads',compete)
case('equal-head-threads',lambda:compete(True))


def expired(mode):
    z=make()
    current=z.commit(request(z,{P:[45,'%']},end=3))
    expect(br.select_current([current])==current)
    claims={st:claim(z,st,P,45) for st in ['PRECHECK','EXPANDED','CHANGE']}
    if mode=='failed':
        reject(lambda:z.commit(request(z,{P:[50,'%']},end=3),tick=3),'AUTHORIZATION')
    elif mode=='inherit':
        current=z.commit(request(z,{'camera.iso':[200,None]},start=3),tick=3)
    else:
        z.advance_tick(3)
    reject(lambda:z.advance_tick(2),'AUTHORIZATION_CLOCK')
    reject(lambda:br.select_current([current]),'AUTHORIZATION_EXPIRED')
    reject(z.effective,'AUTHORIZATION_EXPIRED')
    reject(lambda:z.measurement_ref(P),'AUTHORIZATION_EXPIRED')
    for st,row in claims.items():
        reject(lambda:check(st,[row]),'AUTHORIZATION_EXPIRED')
    expect(z.read()==current)
    new=z.commit(request(z,{P:[55,'%']},start=3),tick=4)
    expect(br.select_current([new])==new)
    events.extend([current,new])


for mode in ['advance','failed','inherit']:
    case('tick-'+mode,lambda:expired(mode))
sys.exit(1 if fail else 0)
