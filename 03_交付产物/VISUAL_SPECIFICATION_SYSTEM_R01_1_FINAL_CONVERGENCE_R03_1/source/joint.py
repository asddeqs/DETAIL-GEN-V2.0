"""Offline branch-by-branch checks linked to the unchanged approved Markdown."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from copy import deepcopy
import json, traceback, re, zipfile, hashlib
from concurrent.futures import ThreadPoolExecutor
import profile_rules as p
import param_rules as pr
from binding_rules import select_current
import change_rules as old
from binding_rules import (Ledger, Layout, obligation, VERSION, FIELDS, address, digest,
                           check_context, RIM, DIRECTION, OCC)
from test_changes import before
from test_parameters import document, entry, record

S,P = OCC
POS='composition.subject_position'
SHOT='composition.shot_scale'
BG='color.background_color'
KEY='lighting.key_light_direction'
FILL='lighting.fill_light_direction'
INT='lighting.key_light_intensity'
ISO=p.ISO
U=['35','%']
V=['45','%']
Z=['85','%']
L='MAIN'
C='CAROUSEL'
K='SKU'
D='DETAIL'
def txt(v):
    return [v,None]

def expect(condition,reason='unexpected result'):
    if not condition:
        raise AssertionError(reason)

def load(name):
    return json.loads((ROOT/name).read_bytes())

def book(line=K, vals=None, *, slot=1, ctx=None, drops=(), **kw):
    frame=p.line_case(line)
    scope=frame['scope']
    scope['image_slot_id']='SIM-I'+str(slot)
    if line==C:
        scope.update(carousel_task_id='SIM-SET',composition_id='SIM-PLAN-'+str(slot))
    scope.update(ctx or {})
    values=frame['parameters']
    if line==K:
        values.update({P:U,POS:txt('居中'),BG:txt('暖棕')})
    for k in drops:
        values.pop(k)
    values.update(vals or {})
    facts=dict(frame['facts'],scope=scope)
    if line==K:
        facts['sku_spec']=scope['sku_id']
    return Ledger(scope,values,facts=facts,**kw)

def grant(b,changes,**kw):
    return b.review(changes,reason='合成计划调整',**kw)

def change(b,changes,**kw):
    r=grant(b,changes,**kw)
    return b.commit(r)

def inspect_result(row):
    for key,inst in row['parameters'].items():
        item=deepcopy(row['bindings'][key])
        expect(set(inst)==FIELDS and len(FIELDS)==11)
        h=item.pop('record_sha256')
        expect(h==digest(item) and 'parameter_value' not in item)
        expect(item['current_value_ref']==[row['version'],key,digest(inst)])
        expect(item['parameter_id']==address(key))

cases=[]
def probe(title, fn, *, rejects=None, data=None, ledger=None, verify=None):
    oldrow=ledger.read() if ledger else None
    rec=dict(branch=title,input=data,expect=rejects or 'ALLOW',status='FAIL')
    if ledger:
        rec.update(scope=oldrow['scope'],before=digest(oldrow),parent=oldrow['version'])
    try:
        try:
            result=fn()
        except ValueError as exc:
            rec['actual']=str(exc)
            expect(rejects and (rejects=='*' or rejects in str(exc)),str(exc))
            if ledger:
                expect(p.same(ledger.read(),oldrow),'non-atomic rejection')
        else:
            rec['actual']='ALLOWED'
            expect(not rejects,'accepted invalid input')
            if verify:
                expect(verify(result),'postcondition: '+title)
            if type(result) is dict and 'bindings' in result:
                inspect_result(result)
        if ledger:
            row=ledger.read()
            rec.update(after=digest(row),version=row['version'])
            expect(p.same(ledger.read(oldrow['version']),oldrow),'history rewrite')
            if row['version']>oldrow['version']:
                expect(row['facts']==oldrow['facts'] and row['event']['parent_sha256']==digest(oldrow))
                rec['event']=row['event']
                rec['diff']={k:[ledger.pairs(oldrow).get(k),ledger.pairs(row).get(k)]
                             for k in row['event']['changed_keys']}
        rec['status']='PASS'
    except Exception:
        rec['failure']=traceback.format_exc()
    cases.append(rec)

def edit(b,changes,deny=None,*,name=None,verify=None,**kw):
    oldrow=b.read()
    wanted=b.pairs(oldrow)
    for k,v in changes.items():
        if v is None:
            wanted.pop(k,None)
        else:
            wanted[k]=v
    probe(name or ','.join(changes),lambda:change(b,changes,**kw),rejects=deny,
          data=dict(changes=changes,options=kw),ledger=b,
          verify=lambda r:p.same(b.pairs(r),wanted) and r['version']==oldrow['version']+1
          and (not verify or verify(r)))

def A01():
    b=book()
    edit(b,{P:V},verify=lambda r:r['bindings'][P]['requiredness']=='REQUIRED' and
          b.pairs(b.read(1))[P]==U and b.state(P,1)=='SUPERSEDED' and b.state(P,2)=='CONFIRMED')

def A02():
    edit(book(C),{SHOT:txt('特写')},verify=lambda r:r['bindings'][SHOT]['requiredness']=='REQUIRED')

def A03():
    b=book(C,{POS:txt('居中')},policy={POS:dict(level='SOFT',reference='SIM-CENTER')})
    edit(b,{POS:txt('靠右')},verify=lambda r:r['event']['references'][POS]=='SIM-CENTER'
         and r['bindings'][POS]['requiredness']=='REQUIRED')

def A04():
    b=book(L,{KEY:txt('左前'),FILL:txt('右侧'),INT:[80,'%'],'camera.camera_angle':[15,'deg']})
    edit(b,{KEY:txt('右前')},verify=lambda r:r['bindings'][KEY]['light_source_id']=='K'
          and r['bindings'][FILL]['light_role']=='FILL')
    edit(b,{FILL:txt('右后')})
    edit(b,{FILL+'@other':txt('左下')},'UNBOUND_INSTANCE')

def A05():
    slots=[]
    for i,shot,pos,amount in re.findall(r'^\|(0[1-5])\|([^|]+)\|([^|]+)\|(\d+)%\|',contract,re.M):
        slots.append(book(C,{SHOT:txt(shot),POS:txt(pos),P:[amount,'%']},slot=i,routes={S:('PERSON',None,'FULL')}))
    expect(len(slots)==5)
    refs=[digest(b.read()) for b in slots]
    edit(slots[0],{POS:txt('靠左')})
    for idx,b in enumerate(slots[1:],1):
        probe('isolated '+str(idx+1),b.read,ledger=b,verify=lambda r:digest(r)==refs[idx])
    request=grant(slots[1],{P:V})
    probe('slot replay',lambda:slots[0].commit(request),rejects='UNISSUED',ledger=slots[0])
    edit(slots[1],{S:['60','%'],'camera.focal_length':[80,'mm'],
                   'camera.exposure_compensation':['-1','EV'],KEY:txt('右上')})
    expect(digest(slots[0].read(1))==refs[0] and slots[0].read()['version']==2)

def A06():
    b=book(policy={P:dict(limits=[30,50,'%'])})
    for v,why in [(55,'OUTSIDE_GRANT'),(101,'MAX'),(30,None),(50,None)]:
        edit(b,{P:[v,'%']},why)

def A07():
    policy={BG:dict(level='SOFT',reference='SIM-WARM')}
    b=book(policy=policy)
    edit(b,{BG:txt('淡米色')},verify=lambda r:r['event']['references'][BG]=='SIM-WARM'
         and bool(r['event']['reason']) and b.pairs(b.read(1))[BG]==txt('暖棕'))
    req=grant(b,{BG:txt('粉色')})
    req['references'].clear()
    probe('removed direction',lambda:b.commit(req),rejects='UNISSUED',ledger=b)
    probe('no basis',lambda:book(policy={BG:dict(level='SOFT')}),rejects='SOFT_REFERENCE')

def A08():
    b=book(policy={P:dict(level='HARD',locked=True)})
    edit(b,{P:V},'RECONFIRM')
    edit(b,{P:V},renew=[P],verify=lambda r:b.state(P,2)=='LOCKED')
    edit(b,{P:Z},'RECONFIRM')

def A09():
    a=load('overlap.json')[1]
    for path in (P,S):
        rows=deepcopy(a['args'][0])
        rows[0]['path']=path
        for order in [rows,rows[::-1]]:
            probe('occupancy '+path,lambda:pr.validate_scope(order,**a['kwargs']),
                  rejects='CONFLICT',data=order)
    for other in [S,P+'@alias']:
        b=book(routes={other:('PRODUCT',None,'FULL')})
        edit(b,{other:Z},'CONFLICT')
        diag=b.diagnostics[-1]
        expect(diag['status']=='BLOCKED' and diag['proposal'] and diag['sources'][P]
               and all(x in diag['reason'] for x in ('35','85',other,P,'PRODUCT')))
    b=book(L,{FILL:txt('右侧')},routes={FILL+'@dup':('FRAME','F','FULL')})
    edit(b,{FILL+'@dup':txt('左侧')},'CONFLICT')

def A10():
    for lines in [[(C,1,35),(C,2,85)],[(L,1,35),(C,1,70),(C,2,85)]]:
        books=[book(line,{P:[val,'%']},slot=i) for line,i,val in lines]
        for b,(line,i,val) in zip(books,lines):
            probe(line+str(i),b.read,ledger=b,verify=lambda r:b.pairs(r)[P]==[val,'%'])
    for i in (1,2):
        b=book(L,ctx={'task_id':'SIM-T'+str(i)})
        edit(b,{P:[30*i,'%'],'camera.exposure_compensation':[str(i),'EV']})

def A11():
    b=book()
    edit(b,{p.PROTECT:txt('改成红色')},'READ_ONLY_FACT')
    edit(b,{'facts.color':txt('红')},'UNKNOWN_PARAMETER')
    edit(b,{BG:txt('雾蓝色')})
    frame=p.line_case(K)
    frame['facts']['color']='red'
    probe('changed fact',lambda:p.check_case(K,1,frame),rejects='FACT_BINDING')

def A12():
    b=book()
    for key in ['package_quantity','package_unit','sku_spec','material','structure','size']:
        row=p.line_case(K)
        row['facts'][key]='pair'
        probe(key,lambda:p.check_case(K,1,row),rejects='FACT_BINDING',data=row['facts'])
    edit(b,{'composition.subject_count':[2,None],'facts.package_quantity':[2,None]},'UNKNOWN_PARAMETER')
    edit(b,{'composition.foreground':txt('横向平铺展示'),'composition.negative_space':txt('右侧留白')})
    edit(b,{POS:txt('右侧')},verify=lambda r:r['facts']['package_quantity']==1)

def B01():
    probe('absent',lambda:book(drops=[P]),rejects='MISSING')
    b=book()
    for value,err in [(None,'MISSING'),([None,'%'],'NULL'),(['','%'],'DECIMAL_SYNTAX'),
                      ([False,'%'],'NUMBER'),(['UNSPECIFIED','%'],'DECIMAL_SYNTAX')]:
        edit(b,{P:value},err)
    probe('N/A',lambda:book(policy={P:dict(requiredness='NOT_APPLICABLE')}),rejects='PROFILE_REQUIRED')
    r=dict(record(P),evidence_status='UNSPECIFIED',confirmed=False,value=None,unit=None)
    probe('unspecified evidence',lambda:pr.check_input(r,required=True),rejects='UNSPECIFIED',data=r)

def B02():
    for mode in ['REQUIRED','OPTIONAL']:
        b=book(L,{P:U},policy={P:dict(requiredness=mode)})
        edit(b,{P:V},verify=lambda r:r['bindings'][P]['requiredness']==mode)
        edit(b,{P:None},'MISSING' if mode=='REQUIRED' else None)

def B03():
    b=book(L,{P:U},policy={P:dict(locked=True)})
    for value in (V,None):
        edit(b,{P:value},'RECONFIRM')

def B04():
    b=book(legacy=[POS])
    for value in (V,Z):
        edit(b,{P:value},verify=lambda r:r['bindings'][POS]['value_state']=='LOCKED')
    edit(b,{POS:txt('偏右')},'RECONFIRM')

def B05():
    b=book()
    r=grant(b,{P:V})
    probe('draft',lambda:b.submit(r),ledger=b,verify=lambda d:d['bindings'][P]['value_state']=='DRAFT'
          and b.read()['version']==1)
    probe('interrupted',lambda:b.commit(r,precheck=False),ledger=b,rejects='PRECHECK')
    probe('confirm',lambda:b.commit(r),ledger=b,verify=lambda d:b.state(P,1)=='SUPERSEDED')
    edit(b,{P:U},restore=1,verify=lambda r:b.pairs(r)==b.pairs(b.read(1)) and r['version']==3)
    rows=[b.read(i) for i in range(1,4)]
    probe('deleted history',lambda:b.audit(rows[1:]),rejects='HISTORY_CHANGED')
    rows[0]['facts'].clear()
    probe('rewrite',lambda:b.audit(rows),rejects='HISTORY_CHANGED')
def replay(group,count):
    rows=[x for x in load('replay.json') if x['group']==group]
    expect(len(rows)==count)
    for row in rows:
        args,kw=row['inputs']
        expect(row['expected']=='ACCEPT')
        routes={S:('PERSON',None,'FULL')} if group=='VP05-targets' else {}
        probe(row['id'],lambda:p.validate_task_plan(*args,**kw,routes=routes),
              data=dict(routes=routes,trace='replay.json#'+row['id'],before=row['observed'],reason=row['detail'],
                        scope=args[2]['scope'],changes=args[4]['values']),verify=lambda frame:p.same(frame,args[3]))
        line,i,base,draft,plan=args
        b=book(line,base['parameters'],slot=i,ctx=base['scope'],routes=routes)
        edit(b,plan['values'],name='independent/'+row['id'])

def C01():
    replay('VP05-task',40)

def C02():
    replay('VP05-targets',16)
    edit(book(),{S:[40,'%']},'AMBIGUOUS_SUBJECT')
    edit(book(routes={S:('PRODUCT',None,'FULL')}),{S:[40,'%']},'OCCUPANCY_CONFLICT')
    for line in p.LINES:
        for key,t,l,err in [('composition.subject_count','FRAME',None,'SUBJECT'),(S,'FRAME',None,'SUBJECT'),
                            (FILL,'FRAME','K','LIGHT_ROLE'),
                            ('material_presentation.texture_visibility','FRAME',None,'MATERIAL_TARGET'),
                            (S,None,None,'UNKNOWN_SCOPE')]:
            probe(line+'/'+key,lambda:book(line,{key:list(pr.sample(key))},routes={key:(t,l,'FULL')}),
                  rejects=err,data=[t,l])

def C03():
    for flag,err in [('INTACT',None),('CROPPED','HARD_CROP'),('UNKNOWN','PENDING_VISIBILITY')]:
        edit(book(L,{S:[65,'%']}),{S:[75,'%']},err,visibility=flag)

def C04():
    row=load('overlap.json')[0]
    probe('same PRODUCT',lambda:pr.validate_scope(*row['args'],**row['kwargs']),data=row)
    b=book(vals={S:[35,'%']},routes={S:('PRODUCT',None,'FULL')})
    edit(b,{P:V},'OCCUPANCY_CONFLICT')
    edit(b,{P:V,S:V},verify=lambda r:all(k in r['bindings'] for k in (P,S)))
    req=grant(b,{P:Z})
    req['changes'][S]=None
    probe('delete competing constraint',lambda:b.commit(req),rejects='UNISSUED',ledger=b)

def C05():
    b=book(L,{S:[70,'%'],P:U},routes={S:('PERSON',None,'FULL'),S+'@helper':('AUX',None,'FULL'),S+'@part':('PART',None,'FULL'),
                                    POS+'@goods':('PRODUCT',None,'FULL')})
    edit(b,{S+'@helper':Z,S+'@part':V,POS:txt('靠左'),POS+'@goods':txt('居中')})
    edit(b,{POS:txt('偏右')})
    edit(b,{S:[75,'%']})
    for crop,box,err in [('inset',(0,0,400,500),None),('renamed',(0,0,800,1000),'OCCUPANCY_CONFLICT')]:
        b=book(routes={S:('PRODUCT',None,crop)},crops={crop:box})
        edit(b,{S:Z},err)
    for key in ('camera.camera_angle','lighting.light_quality'):
        probe('missing scope '+key,lambda:book(L,ctx={'task_id':''}),rejects='SCOPE')
    probe('unknown crop',lambda:book(routes={S:('PRODUCT',None,None)}),rejects='UNKNOWN_SCOPE')
    b=book(C)
    req=grant(b,{POS:txt('右')})
    req['scope']['composition_id']='SIM-FAKE'
    probe('fake composition',lambda:b.commit(req),rejects='UNISSUED',ledger=b)
    probe('unknown slot',lambda:book(C,ctx={'image_slot_id':''}),rejects='SCOPE')

def C06():
    for line,key in [(D,'screen_id'),(D,'module_id'),(K,'sku_id')]:
        a,b=[book(line,ctx={key:'SIM-'+x}) for x in ['A','B']]
        saved=digest(b.read())
        args={SHOT:txt('整体'),KEY:txt('左侧')} if line==D else {POS:txt('偏左')}
        req=grant(a,args)
        probe(key,lambda:a.commit(req),ledger=a,verify=lambda r:digest(b.read())==saved)
        probe('wrong '+key,lambda:b.commit(req),ledger=b,rejects='UNISSUED')
        edit(b,{SHOT:txt('微距'),KEY:txt('右侧')} if line==D else {POS:txt('偏右')})

def C07():
    fl='camera.focal_length'
    ang='camera.camera_angle'
    b=book(L,{fl:[35,'mm'],ang:txt('平视'),FILL:txt('左侧')},routes={FILL+'@2':('FRAME','F2','FULL')})
    edit(b,{fl:[50,'mm'],ang:txt('俯拍'),FILL+'@2':txt('右侧')})
    edit(b,{fl:[50,'cm']},'UNSUPPORTED_UNIT')
    for light,basis,err in [('K','REF',None),('F','REF','LIGHT_ROLE'),('K',None,'MEASUREMENT_BASIS'),
                            ('K','OTHER','MEASUREMENT_BASIS')]:
        x=entry(INT,55,'%',light=light,basis=basis)
        probe('meter',lambda:pr.validate_scope([x],target_kinds={'PRODUCT':'PRODUCT'},
              light_roles={'K':'KEY','F':'FILL'},canvas={'width':800,'height':1000},
              references={'REF':['PRODUCT','K',INT,'%']}),data=x,rejects=err)

def C08():
    for condition,why in [(True,'MISSING'),(False,None),(None,'PENDING_CONDITION')]:
        probe('conditional '+str(condition),lambda:book(L,policy={P:dict(requiredness='CONDITIONAL',
               condition=condition)}),rejects=why)
    b=book(L,{RIM:txt(False)},policy={DIRECTION:dict(requiredness='NOT_APPLICABLE')})
    probe('false and N/A',b.read,verify=lambda r:r['parameters'][RIM]['parameter_value'] is False
          and DIRECTION not in r['bindings'])
    edit(b,{DIRECTION:txt('左后')},'NOT_APPLICABLE')
    probe('condition present',lambda:book(L,{P:U},policy={P:dict(requiredness='CONDITIONAL',condition=True)}))

def C09():
    b=book(legacy=[POS])
    req=grant(b,{P:V,POS:txt('左')},renew=[POS])
    del req['changes'][POS]
    probe('reduced diff',lambda:b.commit(req),ledger=b,rejects='UNISSUED')
    for field,new in [('confirmation_set',[]),('authorization_ref','SIM-FAKE'),('changes',{}),
                      ('parent_version',0),('policy_version','V2'),('targets',{}),
                      ('changes',{P:V,BG:txt('蓝色')})]:
        b=book(legacy=[POS])
        req=grant(b,{P:V})
        req[field]=new
        probe(field,lambda:b.commit(req),ledger=b,rejects='UNISSUED',data=req)
    for tick in (0,1,9,10,11):
        b=book()
        req=grant(b,{P:V})
        probe('tick '+str(tick),lambda:b.commit(req,tick=tick),ledger=b,
              rejects=None if 1<=tick<10 else 'AUTHORIZATION')
    b=book()
    req=grant(b,{P:V})
    b.revoked.add(req['authorization_ref'])
    probe('revoked',lambda:b.commit(req),ledger=b,rejects='AUTHORIZATION')
    probe('wrong actor',lambda:b.commit(grant(b,{P:Z}),actor='other'),ledger=b,rejects='AUTHORIZATION')

def C10():
    b=book()
    pending=[grant(b,{P:v}) for v in (V,Z)]
    def race(req):
        try:
            b.commit(req)
            return 'OK'
        except ValueError as e:
            if 'STALE' not in str(e):
                raise
            return 'STALE'
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(race,pending))
    probe('race',lambda:sorted(results),data=results,verify=lambda r:r==['OK','STALE'] and b.read()['version']==2)
    probe('competing effective versions',lambda:select_current([b.read(1),b.read()]),rejects='AMBIGUOUS')
    probe('single current',lambda:select_current([b.read()]),verify=lambda r:r['version']==2)
    b=book()
    edit(b,{P:V},verify=lambda r:b.pairs(b.read(1))[P]==U)

def C11():
    t,req=before(4)
    probe('style',lambda:t.commit(req),verify=lambda r:set(r['synthetic_evidence']['precheck']['groups'])==
          set(old.GROUPS) and r['snapshot']['confirmed_requirements']==t.read(1)['snapshot']['confirmed_requirements'])
    original=digest(t.read())
    for kind in ['asset','evidence','A+A']:
        req=t.propose()
        if kind=='asset':
            req['snapshot']['references'][0]['reference_role']='FORGED'
        elif kind=='A+A':
            req['snapshot']['references']=t.read()['snapshot']['references']*2
        else:
            req['snapshot']['parameters'][old.LIGHT]['evidence_status']='DECLARED'
        probe(kind,lambda:t.commit(req),rejects='DUPLICATE_ID' if kind=='A+A' else ('REFERENCE_MISMATCH' if kind=='asset' else 'REFERENCE_OBSERVATION'))
        expect(original==digest(t.read()))
    r=dict(record(ISO),evidence_status='INFERRED',confirmed=True)
    probe('inferred',lambda:pr.check_input(r,required=True),rejects='PENDING',data=r)
    probe('replace',lambda:t.commit(t.propose()),verify=lambda r:digest(t.read(4))==original and
          r['snapshot']['references']!=t.read(4)['snapshot']['references'] and
          old.lock_evidence(r['snapshot'])==old.lock_evidence(t.read(4)['snapshot']))

def C12():
    b=book()
    initial=b.effective()
    r=grant(b,{P:V})
    probe('draft isolation',lambda:b.submit(r),ledger=b,verify=lambda row:initial==b.effective())
    probe('effective handoff',lambda:b.commit(r),ledger=b,verify=lambda row:initial!=b.effective()
          and [(x['value'],x['unit']) for x in b.effective() if x['path']==P]==[('45','%')])
    def expanded(v,explicit,approval):
        pair,_=p.select_example(C,1,v,[p.default_fixture(C,1,v)],explicit)
        return dict(document(entry(ISO,*pair)),record_id=approval)
    base=expanded(1,{},'a')
    for v,explicit,approval,changed in [(1,{ISO:txt(800)},'a',False),(2,{ISO:txt(800)},'a',False),
                                       (2,{},'a',True),(1,{},'b',False)]:
        other=expanded(v,explicit,approval)
        probe('effect '+str([v,explicit,approval]),lambda:pr.visually_changed(base,other),
              data=[base,other],verify=lambda x:x is changed)
    probe('1m vs 1cm',lambda:pr.visually_changed(*[document(entry('camera.camera_distance','1',unit))
          for unit in ('m','cm')]),verify=lambda x:x is True)

def C13():
    for line in p.LINES:
        frame=p.line_case(line)
        for key,schema in pr.RULES.items():
            name=line+'/'+key
            if key in frame['profile']['readonly']:
                facts=frame['facts']
                probe(name+'/source',lambda:p.protect(line,1,facts,key,facts['source_ref']),data=facts['source_ref'])
                edit(book(line),{key:txt('OTHER')},'READ_ONLY_FACT',name=name+'/negative')
                continue
            pair=list(pr.sample(key))
            oldvalues={}
            if key in frame['parameters']:
                pair={ISO:[400,None],P:V,POS:txt('靠右'),SHOT:txt('近景'),
                      'composition.visual_center':txt('左上'),
                      'composition.text_safe_area':[dict(x=10,y=10,width=400,height=100),None],
                      'composition.visual_hierarchy':[['PERSON','PRODUCT'],None],
                      'composition.crop_boundary':[dict(x=0,y=0,width=640,height=800),None],
                      'composition.aspect_ratio':txt('8:10')}[key]
            if key in ('composition.crop_boundary','composition.text_safe_area'):
                oldvalues['composition.aspect_ratio']=txt('4:5')
            if key==DIRECTION:
                oldvalues[RIM]=txt(True)
            b=book(line,oldvalues,routes={S:('PERSON',None,'FULL')})
            if key in b.pairs(b.read()) and p.same(b.pairs(b.read())[key],pair):
                pair=txt('白色背景') if key==BG else txt('偏左')
            edit(b,{key:pair},name=name+'/positive')
            cases[-1]['contract']=dict(rule=schema['value_schema'],limits=schema['allowed_range'],
                    units=schema['unit'],binding=b.read()['bindings'].get(key))
            edit(b,{key:[pair[0],'BAD-UNIT']},'UNSUPPORTED_UNIT',name=name+'/negative')
        edit(book(line),{'lighting.color_temperature':[5100,'K'],'color.color_temperature':[5200,'K']})
    expect(len(pr.RULES)==60)

def C14():
    with zipfile.ZipFile(ROOT/'history/R01.zip') as z:
        history=json.loads(z.read('examples/history.json'))['versions']
    for row in history:
        probe(row['revision'],lambda:row,verify=lambda r:r['owner_confirmation']=='PENDING'
              and r['trusted'] is False and set(r['locked_user_requirements'])=={old.COUNT,old.POS})
    b=book(C,{old.COUNT:[1,None]},legacy=history[0]['locked_user_requirements'])
    edit(b,{POS:txt('不允许')},'RECONFIRM')
    probe('synthetic',b.read,verify=lambda r:r['synthetic_only'] and r['approval_status']=='SIM_CONFIRMED')
    probe('unknown policy',lambda:book(version='UNKNOWN'),rejects='POLICY_VERSION')
def historical_attacks():
    oldarrays=load('empty_arrays.json')
    expect(len(oldarrays)==58)
    for key,x in oldarrays.items():
        probe(key,lambda:pr.validate(key,x['parameter_value'],x['parameter_unit']),rejects='*',data=x)
    for line in p.LINES:
        for other in p.LINES:
            if line!=other:
                probe(line+' x '+other,lambda:p.link(line,1,p.profile(other),*p.line_plan(line)),
                      rejects='PROFILE_BINDING')
    t,r=before(3)
    r['snapshot']['confirmed_requirements']=[]
    probe('HARD',lambda:t.commit(r),rejects='PROTECTED:confirmed_requirements')
    t,r=before(5)
    r['snapshot']['references']=t.read()['snapshot']['references']*2
    probe('A+A',lambda:t.commit(r),rejects='DUPLICATE_ID')
    probe('units',lambda:pr.visually_changed(*[document(entry('camera.camera_distance','1',unit))
          for unit in ('m','cm')]),verify=lambda x:x is True)

contract=(ROOT/'contract/联合验收清单.md').read_text('utf8')
expect(hashlib.sha256(contract.encode()).hexdigest()=='7ecd7e63f2da22a38764d3879e1c745f19e90c37c1f905ab46d7d47c9e686da3')
groups=re.findall(r'^\|([ABC][0-9]{2})\|([^|]+)\|([^|]+)\|',contract,re.M)
expect(len(groups)==31)
fail=0
for name,description,expected in groups+[('historical_attacks','原始攻击回归','原预期')]:
    cases=[]
    try:
        globals()[name]()
        expect(cases)
    except Exception:
        cases.append(dict(branch=name,status='FAIL',failure=traceback.format_exc()))
    ok=all(x['status']=='PASS' for x in cases)
    fail+=int(not ok)
    print(json.dumps(dict(test_id=name,input=description,expected=expected,branches=cases,
              synthetic=True,status='PASS' if ok else 'FAIL'),ensure_ascii=False),flush=True)
sys.exit(int(bool(fail)))
