"""Offline JR-01 / JR-02 cases. No assert statements or external services."""
import sys, json, traceback
from pathlib import Path
from copy import deepcopy
from hashlib import sha256
sys.path.insert(0,str(Path(__file__).resolve().parent))
import profile_rules as profiles
from binding_rules import Ledger, OCC, CROP, digest, same, FIELDS

S,P = OCC
X = CROP
H = 'composition.aspect_ratio'
INNER = (0,0,640,800)
A,B,C = ['crop_alias_%02d'%n for n in (1,2,3)]
LOCK = dict(level='HARD',locked=True)
def pc(n):
    return [n,'%']

def box(w=640,h=800,x=0,y=0):
    return [dict(x=x,y=y,width=w,height=h),None]

def asset(path,data=b'synthetic-A'):
    return dict(path=path,bytes=data,sha256=sha256(data).hexdigest())

def expect(ok):
    if not ok:
        raise AssertionError('Invariant failed')

def book(line='SKU',*,vals=None,hard=(),context=None,**kw):
    frame=profiles.line_case(line)
    scope=frame['scope']
    if line=='CAROUSEL':
        scope.update(carousel_task_id='SET',composition_id='SHOT')
    scope.update(context or {})
    values=frame['parameters']
    if line=='SKU':
        values.update({P:pc(35),H:['4:5',None],X:box(800,1000)})
    values.update(vals or {})
    facts=dict(frame['facts'],scope=scope)
    evidence['setup'].append(dict(scope=scope,values=values,hard=hard,plan=kw))
    z=Ledger(scope,values,facts=facts,policy={k:LOCK for k in hard},**kw)
    books.append(z)
    return z

def basis(row,k=P):
    return row['bindings'][k]['measurement_scope']['basis']

def conflict(n=2,reverse=False,delta=False):
    aliases={A:'FULL',B:A}
    if n==3:
        aliases[C]=B
    target=C if n==3 else B
    routes={S:('PRODUCT',None,target),P:('PRODUCT',None,A),X+'@frame':('FRAME',None,A)}
    z=book('MAIN',vals={X+'@frame':box()},routes=routes,aliases=aliases)
    if delta:
        return z
    changes=[(P,pc(35)),(S,pc(85))]
    return commit(z,dict(changes[::-1] if reverse else changes))

def grant(z,changes,**kw):
    req=z.review(changes,reason='JR synthetic review',**kw)
    evidence['issued'].append(deepcopy(req))
    return req

def commit(z,changes=None,req=None,**kw):
    q=grant(z,changes,**kw) if req is None else req
    evidence['submitted'].append(deepcopy(q))
    return z.commit(q)

def reliable(z,changes,**kw):
    impact=z.measurement_changes(changes)
    return grant(z,changes,reconfirm=impact,renew=sorted(impact),**kw)

def locked(**kw):
    return book(hard=[P],**kw)

def multiple(fixed=False):
    return book(hard=[S,P],vals={S:pc(65)},routes={S:('PERSON',None,'INNER' if fixed else 'FULL')},
                crops={'INNER':(0,0,400,500)})

def rejected(z,req,reason):
    old=z.read()
    try:
        commit(z,req=req)
    except ValueError as ex:
        expect(reason in str(ex) and z.read()==old)
        return
    raise AssertionError('Missing refusal')

def legal(restore=False,changed_value=False):
    z=locked()
    old=z.read()
    delta={X:box()}
    if changed_value:
        delta[P]=pc(45)
    refused=grant(z,delta)
    rejected(z,refused,'RECONFIRM')
    req=reliable(z,delta)
    draft=z.submit(req)
    expect(draft['approval_status']=='PENDING' and z.read()==old)
    row=commit(z,req=req)
    event=row['event']['measurement']
    check=deepcopy(event)
    h=check.pop('evidence_sha256')
    expect(h==digest(check) and event['affected_hard_parameters']==[P] and
           event['reconfirmation_status']=='SIM_RECONFIRMED' and row['version']==2 and
           basis(old)!=basis(row) and z.state(P,1)=='SUPERSEDED' and z.state(P,2)=='LOCKED' and
           row['bindings'][P]['authorization_ref']==req['authorization_ref'] and
           z.pairs(row)[P]==pc(45 if changed_value else 35) and z.read(1)==old)
    if restore:
        delta={X:box(800,1000)}
        rejected(z,grant(z,delta,restore=1),'RECONFIRM')
        back=commit(z,req=reliable(z,delta,restore=1))
        expect(back['version']==3 and basis(back)==basis(old) and
               z.audit([old,row,back]) and z.state(P,2)=='SUPERSEDED')
    return z

def run(i):
    delta={X:box()}
    if i in ('A01','A02','D01'):
        return conflict(3 if i=='A02' else 2,reverse=i=='D01')
    if i in ('A03','A04','A05'):
        first=asset('one')
        second=asset('two') if i!='A05' else asset('one',b'synthetic-B')
        left=book(asset=first).read()
        right=book(asset=second,**(dict(crops={'OTHER':(0,0,800,1000)},
                    routes={P:('PRODUCT',None,'OTHER')}) if i=='A04' else {})).read()
        expect((basis(left)==basis(right))==(i!='A05'))
        expect((basis(left)['canonical_crop_identity']==basis(right)['canonical_crop_identity'])==(i!='A05'))
        return
    if i in ('A06','C05'):
        z=book(vals={S:pc(85)},crops={'INNER':INNER},routes={S:('PRODUCT',None,'INNER')})
        row=z.read()
        expect(basis(row)['canonical_crop_identity']!=basis(row,S)['canonical_crop_identity'])
        return
    if i in ('A07','A08','A11','A12'):
        ref=dict(scope=profiles.line_case('SKU')['scope'],name='FULL',source_asset_sha256=None,
                 coordinate_frame='SIM-800x1000-px',transformation_chain=[])
        if i=='A07':
            ref['coordinate_frame']='other'
        elif i=='A08':
            ref['transformation_chain']=['FLIP']
        else:
            ref['scope']['product_id' if i=='A11' else 'task_id']='foreign'
        return book(aliases={A:ref},routes={P:('PRODUCT',None,A)})
    if i=='A13':
        z=locked()
        req=grant(z,delta)
        req['canonical_crop_identity']='0'*64
        return commit(z,req=req)
    if i=='A09':
        return book(aliases={A:B,B:A})
    if i=='A10':
        return book(aliases={A:'retired'})
    if i=='A14':
        return book(aliases={A:{'name':'FULL'}},routes={P:('PRODUCT',None,A)})
    if i=='A15':
        z=locked()
        a=z.measurement_changes(delta)
        a[P]['new_measurement_basis']['canonical_crop_identity']='f'*64
        return commit(z,delta,renew=[P],reconfirm=a)
    if i=='B01':
        z=locked()
        evidence['impact']=z.measurement_changes(delta)
        expect(list(evidence['impact'])==[P])
        return commit(z,delta)
    if i=='B02':
        return commit(locked(),delta)
    if i in ('B03','C08'):
        z=locked(routes={P:('PRODUCT',None,'INNER')},crops={'INNER':(0,0,400,500)}) if i=='B03' else book()
        old=z.read()
        row=commit(z,delta)
        expect(row['event']['measurement']['affected_hard_parameters']==[] and
               (basis(old)==basis(row))==(i=='B03'))
        return
    if i in ('B04','B05','B06','D08'):
        z=multiple(i=='B05')
        q=reliable(z,delta)
        expect(set(q['reconfirm'])==({P} if i=='B05' else {P,S}))
        if i=='D08':
            del q['reconfirm'][S]
            q['renew']=[P]
        if i=='B06':
            return commit(z,delta,renew=[P],reconfirm={P:q['reconfirm'][P]})
        row=commit(z,req=q)
        expect(row['event']['measurement']['affected_hard_parameters']==sorted(q['reconfirm']))
        return
    if 'B07'<=i<='B14' or i=='D03':
        z=locked()
        a=z.measurement_changes(delta)
        m=a[P]['new_measurement_basis']
        if i=='D03':
            del a[P]['original_measurement_basis']
        else:
            key,val={'B07':('denominator','canvas_area'),'B08':('measurement_unit','px'),
              'B09':('coordinate_frame','other'),'B10':('subject_id','PERSON'),
              'B11':('measurement_definition','bbox_area'),'B12':('measurement_version','old'),
              'B13':('measurement_basis_identity','0'*64),
              'B14':('measurement_basis_identity',basis(z.read())['measurement_basis_identity'])}[i]
            m[key]=val
            if i<'B13':
                m['measurement_basis_identity']=digest({k:v for k,v in m.items() if k!='measurement_basis_identity'})
        return commit(z,delta,renew=[P],reconfirm=a)
    if i=='B15':
        return commit(locked(),delta,renew=[P])
    if i=='C01':
        z=locked()
        old=z.read()
        row=commit(z,{P:pc(45)},renew=[P])
        expect(basis(old)==basis(row) and z.pairs(row)[P]==pc(45))
        return
    if i in ('C02','C03'):
        z=book()
        y=book(vals={P:pc(85)},context={'image_slot_id' if i=='C02' else 'product_id':'second'})
        expect(basis(z.read())!=basis(y.read()) and z.pairs(z.read())[P]==pc(35) and y.pairs(y.read())[P]==pc(85))
        return
    if i=='C04':
        z=book(vals={S:pc(85)},routes={S:('PERSON',None,'FULL')})
        expect(basis(z.read(),S)['subject_id']!=basis(z.read())['subject_id'])
        return
    if i in ('C06','C07','C10'):
        return legal(i=='C10',i=='C07')
    if i=='C09':
        rows=[book(line,vals={P:pc(35+n*10)},crops={'R':(0,0,400+80*n,500+100*n)},
                   routes={P:('PRODUCT',None,'R')}).read() for n,line in enumerate(profiles.LINES)]
        expect(len({basis(row)['measurement_basis_identity'] for row in rows})==4)
        return
    if i=='D02':
        z=locked(routes={X+'@frame':('FRAME',None,A)},aliases={A:'FULL'})
        return commit(z,{X:None,X+'@frame':box()})
    if i in ('D04','D05','D06','D07','D09'):
        z=locked()
        q=grant(z,delta)
        k,v={'D04':('confirmation_set',[]),'D05':('authorized',True),'D06':('approved',True),
             'D07':('changed_fields',[]),'D09':('renew',[P])}[i]
        q[k]=v
        return commit(z,req=q)
    if i=='D10':
        z=locked()
        q=grant(z,delta)
        rejected(z,q,'RECONFIRM')
        q['reconfirm']=reliable(z,delta)['reconfirm']
        return commit(z,req=q)
    if i=='D11':
        z=book(vals={S:pc(35)},hard=[S],routes={S:('PRODUCT',None,'FULL')})
        return commit(z,{S:None,P:pc(85)})
    if i=='D12':
        z=legal()
        old=z.read(1)
        old['bindings']=z.read()['bindings']
        evidence['forged']=old
        return z.audit([old,z.read()])
    if i=='D13':
        z=locked()
        q=reliable(z,delta)
        commit(z,req=q)
        return commit(z,req=q)
    if i=='D14':
        return commit(legal(),{X:box(800,1000)},restore=1)
    if i=='D15':
        z=conflict(delta=True)
        for pairs in [[(S,pc(85)),(P,pc(35))],[(P,pc(35)),(S,pc(85))]]:
            rejected(z,grant(z,dict(pairs)),'OCCUPANCY_CONFLICT')
        return
    raise AssertionError(i)

allows={'A03','A04','A05','A06','B03','B04','B05','D15'} | {'C%02d'%n for n in range(1,11)}
reasons={'A07':'CONTRACT_UNRESOLVED','A08':'CONTRACT_UNRESOLVED',
         'A11':'ALIAS_SCOPE','A12':'ALIAS_SCOPE','A01':'OCCUPANCY_CONFLICT','A02':'OCCUPANCY_CONFLICT','A09':'ALIAS_CYCLE',
         'A10':'INACTIVE_CROP','A14':'ALIAS_FIELDS','A15':'RECONFIRM_BASIS',
         'B01':'RECONFIRM:','B02':'RECONFIRM:','B06':'RECONFIRM:',
         'D01':'OCCUPANCY_CONFLICT','D02':'RECONFIRM:','D03':'RECONFIRM_BASIS',
         'D11':'RECONFIRM:','D12':'HISTORY_CHANGED','D13':'STALE','D14':'RECONFIRM:'}
reasons.update({'B%02d'%n:'RECONFIRM_BASIS' for n in range(7,16)})

def encode_bytes(x):
    if isinstance(x,bytes):
        return dict(synthetic_hex=x.hex())
    raise TypeError(type(x))

failed=0
for group,count in zip('ABCD',[15,15,10,15]):
    for number in range(1,count+1):
        i=group+'%02d'%number
        books=[]
        evidence=dict(setup=[],issued=[],submitted=[])
        expected='ALLOW' if i in allows else 'BLOCKED'
        reason=reasons.get(i,'UNISSUED_OR_CHANGED') if expected=='BLOCKED' else None
        message=''
        try:
            run(i)
            actual='ALLOW'
        except ValueError as exc:
            actual='BLOCKED'
            message=str(exc)
        except Exception:
            actual='ERROR'
            message=traceback.format_exc()
        evidence['ledgers']=[dict(history=[z.read(v) for v in range(1,z.read()['version']+1)],
                                 diagnostics=z.diagnostics) for z in books]
        ok=expected==actual and (not reason or reason in message)
        if expected=='BLOCKED':
            ok=ok and all(z.read()['version']==(2 if i in ('D12','D13','D14') else 1) for z in books)
        for z in books:
            ok=ok and all(set(param)==FIELDS and len(param)==11 for param in z.read()['parameters'].values())
        row=dict(test_id=i,expected_result=expected,expected_reason=reason,actual_result=actual,
                 execution_status='PASS' if ok else 'FAIL',message=message,evidence=evidence)
        print(json.dumps(row,ensure_ascii=False,default=encode_bytes),flush=True)
        failed+=int(not ok)
sys.exit(int(bool(failed)))
