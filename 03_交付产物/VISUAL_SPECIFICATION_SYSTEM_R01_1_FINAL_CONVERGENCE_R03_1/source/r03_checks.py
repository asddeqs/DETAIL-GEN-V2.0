"""R03 synthetic regression cases. Run with -I -B -X utf8, with or without -O."""
import sys
import json
import traceback
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parent))
import binding_rules as br
import profile_rules as pf
import change_rules as change
import handoff_rules as handoff

S,P=br.OCC
X=br.CROP
Y=S+'@copy'
SOFT={'level':'SOFT','reference':'SIM-REF-35'}
HARD={'level':'HARD','locked':True}
stages=('PRECHECK','EXPANDED','CHANGE')
fail=0


def expect(test):
    if not test:
        raise AssertionError('R03 invariant')


def case(name, fn, why=None):
    global evidence, books, fail
    books=[]
    evidence={'test_id':name,'scope':'SYNTHETIC_ONLY','inputs':[],'checks':[],
              'expected':'BLOCK' if why else 'ALLOW','required_reason':why}
    try:
        fn()
        actual='ALLOW'
    except ValueError as exc:
        actual='BLOCK'
        evidence['reason']=str(exc)
    except Exception:
        actual='ERROR'
        evidence['reason']=traceback.format_exc()
    ok=evidence['expected']==actual and (not why or why in evidence.get('reason',''))
    evidence.update(actual=actual,status='PASS' if ok else 'FAIL',
                    histories=[[z.read(i) for i in range(1,z.read()['version']+1)] for z in books])
    print(json.dumps(evidence,ensure_ascii=False),flush=True)
    fail+=int(not ok)


def block(fn,code):
    try:
        fn()
    except ValueError as exc:
        expect(code in str(exc))
        evidence['checks'].append(str(exc))
        return
    raise AssertionError('expected '+code)


def box(w=640,h=800):
    return [dict(x=0,y=0,width=w,height=h),None]


def pc(n):
    return [n,'%']


def book(slot=1,mode='same',policy=None):
    f=pf.line_case('SKU')
    ctx=dict(f['scope'],image_slot_id='SIM-I'+str(slot))
    vals=dict(f['parameters'],**{X:box(800,1000),P:pc(35),Y:pc(35),'composition.aspect_ratio':['4:5',None]})
    a,b='crop_alias_01','crop_alias_02'
    routes={P:['PRODUCT',None,a],Y:['PERSON' if mode=='person' else 'PRODUCT',None,b]}
    args=dict(context=ctx,initial=vals,facts=dict(f['facts'],scope=ctx),
              routes=routes,crops={'inset':[0,0,400,500]},policy=policy,
              aliases={a:'inset' if mode=='fixed' else 'FULL',
                       b:'inset' if mode=='different' else 'FULL'})
    evidence['inputs'].append(deepcopy(args))
    z=br.Ledger(**args)
    books.append(z)
    return z


def propose(z,changes,**opts):
    q=z.review(changes,reason='SYNTHETIC_ONLY R03',**opts)
    evidence['inputs'].append(deepcopy(q))
    return q


def row(z,k,v,stage):
    binding=z.read()['bindings'][k]
    target=binding['subject_id']
    result=handoff.item(k,target,v,'%','variable','VARIABLE','DECLARED','SIM-'+k)
    if stage=='CHANGE':
        result=dict(path=k,target=target,value=v,unit='%',level='VARIABLE')
    result['measurement_ref']=z.measurement_ref(k)
    return result


def check_stage(stage,rows):
    evidence['inputs'].append(deepcopy(rows))
    if stage=='CHANGE':
        change.conflict_check(rows)
    else:
        handoff.check_claims(rows,stage)


def dual(stage,mode):
    z=book(mode=mode)
    other=book(2) if mode=='slot' else z
    rows=[row(z,P,35,stage),row(other,Y,85,stage)]
    if mode=='equal':
        rows[1]['value']='35.00'
    if mode=='reverse':
        rows.reverse()
    if mode=='state':
        rows[1]['approval_status']='SUPERSEDED'
    if mode=='missing':
        del rows[1]['measurement_ref']
    if mode=='fake':
        rows[1]['measurement_ref']['content_sha256']='0'*64
    if mode=='stale':
        z.commit(propose(z,{X:box()}))
    if mode=='alias':
        rows[1]['target']='crop_alias_02'
    if mode=='same-path':
        rows[1]=row(z,P,85,stage)
    if mode=='unknown':
        rows[1]['measurement_ref']['measurement_definition']='other'
    check_stage(stage,rows)


for stage in stages:
    for mode,why in [('same','CONFLICT'),('reverse','CONFLICT'),('same-path','CONFLICT'),
                     ('slot',None),('person',None),('different',None),('equal',None),
                     ('state','CLAIM'),('missing','AMBIGUOUS_MEASUREMENT'),
                     ('fake','STALE_MEASUREMENT'),('stale','STALE_MEASUREMENT'),
                     ('alias','MEASUREMENT_TARGET'),('unknown','MEASUREMENT_REF')]:
        case(stage+'-'+mode,lambda:dual(stage,mode),why)


def choose(mode):
    z=book(policy={P:HARD} if mode=='LOCKED' else None)
    r=z.read()
    if mode=='PENDING':
        r=z.submit(propose(z,{X:box()}))
    elif mode=='SUPERSEDED':
        z.commit(propose(z,{X:box()}))
    elif mode=='multiple':
        return br.select_current([r,r])
    elif mode=='missing':
        del r['approval_status']
    elif mode=='DRAFT':
        r['bindings'][P]['value_state']='DRAFT'
    elif mode=='unknown':
        r['approval_status']='SOMETHING'
    elif mode=='auth':
        r['bindings'][P]['authorization_ref']='OTHER'
    elif mode=='revoked':
        r=z.commit(propose(z,{X:box()}))
        z.revoked.add(r['event']['authorization_ref'])
    elif mode=='promote':
        r=z.submit(propose(z,{X:box()}))
        r['approval_status']='SIM_CONFIRMED'
        for b in r['bindings'].values():
            b['value_state']='CONFIRMED'
    r.pop('content_sha256')
    r['content_sha256']=br.digest(r)
    evidence['inputs'].append(r)
    selected=br.select_current([r])
    expect(selected==z.read() and selected['bindings'][P]['value_state']==mode)


for mode,why in [('PENDING','NOT_CONFIRMED'),('DRAFT','NOT_AUTHORITATIVE_HEAD'),
                 ('CONFIRMED',None),('LOCKED',None),('SUPERSEDED','SUPERSEDED'),
                 ('missing','NOT_CONFIRMED'),('unknown','NOT_CONFIRMED'),
                 ('auth','NOT_AUTHORITATIVE_HEAD'),('revoked','AUTHORIZATION'),
                 ('multiple','AMBIGUOUS_CURRENT'),('promote','SUPERSEDED')]:
    case('selector-'+mode,lambda:choose(mode),why)


def integrity(mode):
    z=book()
    old=z.read()
    r=z.commit(propose(z,{X:box()}))
    if mode=='historical':
        r=old
    if mode in ('one','many','reader','rehashed'):
        r['parameters'][P]['parameter_value']=37
    if mode=='many':
        r['event']['reason']='changed'
    if mode=='missing':
        del r['facts']
    if mode=='added':
        r['other']=1
    if mode=='order':
        r=dict(reversed(list(r.items())))
    if mode=='digest':
        r['content_sha256']='f'*64
    if mode=='unknown':
        r['content_algorithm']='SHA256-UNKNOWN'
    if mode=='legacy':
        del r['content_algorithm']
        del r['content_sha256']
    if mode=='mismatch':
        r['content_sha256']=br.digest(r)
    if mode=='rehashed':
        r.pop('content_sha256')
        r['content_sha256']=br.digest(r)
        expect(br.verify_snapshot(r))
        evidence['inputs'].append(r)
        return br.select_current([r])
    evidence['inputs'].append(r)
    if mode=='reader':
        # Corrupted detached copy of the log. Never change the original book.
        from copy import copy
        reader=copy(z)
        reader._log=(reader._log[0],br.encode(r))
        return reader.read()
    expect(br.verify_snapshot(r))
    expect(br.digest({k:v for k,v in r.items() if k!='content_sha256'})==r['content_sha256'])


for mode in ('normal','one','many','missing','added','order','digest','historical',
             'unknown','mismatch','legacy','reader','rehashed'):
    code={'normal':None,'historical':None,'order':None,'legacy':'SNAPSHOT_ALGORITHM',
          'unknown':'SNAPSHOT_ALGORITHM','rehashed':'NOT_AUTHORITATIVE_HEAD'}.get(mode,'SNAPSHOT_DIGEST')
    case('digest-'+mode,lambda:integrity(mode),code)


def soft(mode):
    policies={P:SOFT}
    if mode=='multiple':
        policies[Y]=dict(SOFT,reference='REF-Y')
    if mode=='mixed':
        policies[Y]=HARD
    z=book(mode=mode,policy=policies)
    first=z.read()
    changes={X:box()}
    if mode=='both':
        changes.update({P:pc(42),Y:pc(42)})
    if mode=='unchanged':
        changes={X:None}
    opts={}
    if mode=='mixed':
        block(lambda:z.commit(propose(z,changes)),'RECONFIRM')
        expect(z.read()==first)
        opts=dict(renew=[Y],reconfirm=z.measurement_changes(changes))
    req=propose(z,changes,**opts)
    if mode=='tamper':
        req['references'].clear()
        block(lambda:z.commit(req),'UNISSUED')
        expect(z.read()==first)
        return
    current=z.commit(req)
    event=current['event']
    if mode in ('fixed','unchanged'):
        expect(P not in event['changed_keys'] and P not in event['references'] and
               P not in event['soft_changes'] and first['parameters'][P]==current['parameters'][P])
        return
    if mode=='multiple':
        expect(event['references'][Y]=='REF-Y' and set(event['soft_changes'])=={P,Y})
    expect(event['references'][P]==SOFT['reference'])
    expect(current['bindings'][P]['constraint_level']=='SOFT')
    item=event['soft_changes'][P]
    expect(item['relationship']=='RETAINED' and item['original_reference']==item['new_reference']=='SIM-REF-35')
    expect(item['original_pair']==pc(35) and item['new_pair']==z.pairs(current)[P])
    expect(item['original_crop_identity']!=item['new_crop_identity'])
    expect(item['original_basis']==first['bindings'][P]['measurement_scope']['basis'])
    expect(item['new_basis']==current['bindings'][P]['measurement_scope']['basis'])
    expect(item['reason']==event['reason'] and not (P in req['renew']))


for mode in ('multiple','mixed','fixed','unchanged','both','tamper'):
    case('soft-'+mode,lambda:soft(mode))


def joint():
    z=book(policy={P:SOFT})
    old=z.read()
    def verify_all():
        for stage in stages:
            block(lambda:check_stage(stage,[row(z,P,35,stage),row(z,Y,85,stage)]),'CONFLICT')
        expect(br.select_current([z.read()])==z.read())
    verify_all()
    req=propose(z,{X:box()})
    draft=z.submit(req)
    block(lambda:br.select_current([draft]),'NOT_CONFIRMED')
    block(lambda:z.commit(req,precheck=False),'PRECHECK')
    expect(z.read()==old)
    mid=z.commit(req)
    expect(mid['event']['soft_changes'][P]['original_reference']=='SIM-REF-35')
    fake=deepcopy(mid)
    fake['event']['references'].clear()
    block(lambda:br.select_current([fake]),'SNAPSHOT_DIGEST')
    block(lambda:z.commit(propose(z,{P:pc(85)})),'OCCUPANCY_CONFLICT')
    expect(z.read()==mid)
    verify_all()
    restored=z.commit(propose(z,{X:box(800,1000)},restore=1))
    expect(restored['event']['soft_changes'][P]['new_basis']==old['bindings'][P]['measurement_scope']['basis'])
    expect(restored['bindings'][P]['soft_reference']==old['bindings'][P]['soft_reference']=='SIM-REF-35')
    expect(restored['event']['parent_sha256']==br.digest(mid) and z.audit([old,mid,restored]))
    block(lambda:br.select_current([mid]),'SUPERSEDED')
    verify_all()


def edge(mode):
    z=book()
    for stage in stages:
        a,b=row(z,P,35,stage),row(z,Y,85,stage)
        if mode=='wrong-instance':
            b['path']=S
            block(lambda:check_stage(stage,[a,b]),'MEASUREMENT_PATH')
        elif mode=='competing':
            b=row(book(),Y,85,stage)
            block(lambda:check_stage(stage,[a,b]),'AMBIGUOUS_CURRENT')
        else:
            a.pop('measurement_ref')
            b.pop('measurement_ref')
            b['path']=S
            if mode=='raw-equal':
                b['value']='35.0'
                check_stage(stage,[a,b])
            if mode=='raw-different':
                b['target']='PERSON'
                check_stage(stage,[a,b])
            if mode=='raw-mismatch':
                a['value']=41
                b['value']=72
                block(lambda:check_stage(stage,[b,a]),'CONFLICT')
            if mode=='raw-unknown':
                b['target']='alias'
                block(lambda:check_stage(stage,[a,b]),'UNBOUND_MEASUREMENT')


for mode in ('wrong-instance','competing','raw-equal','raw-different','raw-mismatch','raw-unknown'):
    case('extra-'+mode,lambda:edge(mode))


case('joint-four',joint)
sys.exit(int(bool(fail)))
