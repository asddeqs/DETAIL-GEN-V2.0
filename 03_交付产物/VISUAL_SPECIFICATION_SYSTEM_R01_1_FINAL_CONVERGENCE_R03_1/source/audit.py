"""Independent offline contract checks. Run only against an isolated source tree."""
import json,sys,hashlib,subprocess,random,inspect,gc,os
from pathlib import Path
from copy import deepcopy as cp
sys.path.insert(0,str(Path.cwd()))
import binding_rules as b, profile_rules as p, handoff_rules as h, change_rules as c
def canon(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def sha(x):return hashlib.sha256(x).hexdigest()
def seal(x):return sha(canon({k:v for k,v in x.items() if k!='content_sha256'}))
def log(k,expected,actual,**kw):print(json.dumps(dict(test_id=k,scope='SYNTHETIC_ONLY',expected=expected,actual=actual,status='PASS' if expected==actual else 'FAIL',**kw),ensure_ascii=False,default=lambda x:dict(hex=x.hex())),flush=True)
def test(k,expected,fn,**kw):
 try: v=fn();actual='ALLOW';reason=''
 except ValueError as ex:actual='BLOCK';reason=str(ex);v=None
 except Exception as ex:actual=type(ex).__name__;reason=str(ex);v=None
 log(k,expected,actual,reason=reason,result=v,**kw)
 return reason
if 'restart' in sys.argv:
 for n,x in json.load(sys.stdin).items():
  test(n+'/digest','BLOCK' if n=='tamper' else 'ALLOW',lambda:b.verify_snapshot(x))
  test(n+'/select','BLOCK',lambda:b.select_current([x]))
 sys.exit()
S,P=b.OCC;X=b.CROP;Y=S+'@alias';I='camera.iso'
def pc(x):return [x,'%']
def box(w=640,t=800):return [dict(x=0,y=0,width=w,height=t),None]
def book(tag='A',line='SKU',slot=1,values=None,**opts):
 f=p.line_case(line);ctx=dict(f['scope'],image_slot_id=line+'-'+str(slot),task_id='SIM-'+tag)
 if line=='CAROUSEL':ctx.update(composition_id='SHOT-'+str(slot),carousel_task_id='SIM-SERIES')
 if line=='DETAIL':ctx.update(module_id='MODULE-'+str(slot),screen_id='PAGE-'+str(slot))
 vals=dict(f['parameters'],**{P:pc(35)})
 if line=='SKU':vals.update({X:box(800,1000),'composition.aspect_ratio':['4:5',None]})
 vals.update(values or {})
 return b.Ledger(ctx,vals,facts=dict(f['facts'],scope=ctx),**opts)
def proposal(z,delta,**kw):return z.review(delta,reason='SYNTHETIC_ONLY measured revision',**kw)
def apply(z,delta,**kw):return z.commit(proposal(z,delta,**kw))
def m(x,k=P):return x['bindings'][k]['measurement_scope']['basis']
def asset(path):
 d=b'SYNTHETIC_ONLY canvas pixels'
 return dict(path=path,bytes=d,sha256=sha(d))
def claim(z,k,v,stage,bind=True):
 target=z.read()['bindings'][k]['subject_id']
 row=h.item(k,target,v,'%','variable','VARIABLE','DECLARED','SIM-'+str(v)) if stage!='CHANGE' else dict(path=k,target=target,value=v,unit='%',level='VARIABLE')
 if bind:row['measurement_ref']=z.measurement_ref(k)
 return row
def run3(key,parts,expected,bound=True,order=None):
 for stage in ['PRECHECK','EXPANDED','CHANGE']:
  rows=[claim(*t,stage,bound) for t in parts]
  if order is not None:rows=[rows[i] for i in order]
  check=lambda:c.conflict_check(rows) if stage=='CHANGE' else h.check_claims(rows,stage)
  reason=test(key+'/'+stage,expected,check,inputs=rows)
  if key.startswith('same-') or key.startswith('alias-'):
   basis=m(parts[0][0].read())
   log('diagnostic/'+key+'/'+stage,True,all(x in reason for x in ['CONFLICT','35','85','PRODUCT',basis['canonical_crop_identity'],basis['measurement_basis_identity']]),basis=basis,reason=reason)
z=book('same',aliases={'a':'FULL','b':'a','c':'b'},routes={P:['PRODUCT',None,'a'],Y:['PRODUCT',None,'c']},values={Y:pc(35)},asset=asset('one'))
w=book('same',asset=asset('two'))
log('paths',True,m(z.read())==m(w.read())==m(z.read(),Y),first=m(z.read()),second=m(w.read()),alias=m(z.read(),Y))
for mode,key in [('same',P),('alias',Y)]:
 for label,order in [('forward',[0,1]),('reverse',[1,0]),('random',random.Random(42).sample(range(4),4))]:
  run3(mode+'-'+label,[(z,P,35),(z,key,85),(z,key,35),(z,P,85)],'BLOCK',order=order)
run3('legacy',[(z,P,35),(z,P,85)],'BLOCK',False)
run3('two-sources',[(z,P,35),(w,P,85)],'BLOCK')
for label,kwargs in [('duplicate',dict(aliases={'FULL':'FULL'})),('invalid',dict(aliases={'A':'MISSING'})),('cycle',dict(aliases={'A':'B','B':'A'}))]:
 test('plan/'+label,'BLOCK',lambda:book(label,**kwargs),inputs=kwargs)
run3('line-slot',[(book('M','MAIN'),P,35),(book('C','CAROUSEL',1,{P:pc(70)}),P,70),(book('C','CAROUSEL',2,{P:pc(85)}),P,85)],'ALLOW')
run3('tasks',[(book('task-1'),P,35),(book('task-2',values={P:pc(85)}),P,85)],'ALLOW')
for tag,crop,t in [('subject','FULL','PERSON'),('basis','inset','PRODUCT')]:
 y=book(tag,values={Y:pc(85)},routes={Y:[t,None,crop]},crops={'inset':[0,0,400,500]})
 run3(tag,[(y,P,35),(y,Y,85)],'ALLOW')
run3('empty',[],'BLOCK')
hard=book('hard',policy={P:{'level':'HARD','locked':True}})
log('hard-head',35,hard.read()['parameters'][P]['parameter_value'],row=hard.read())
run3('hard-head-other-value',[(hard,P,85)],'BLOCK')
test('hard-crop','BLOCK',lambda:apply(hard,{X:box()}))
test('hard-reconfirm','ALLOW',lambda:apply(hard,{X:box()},renew=[P],reconfirm=hard.measurement_changes({X:box()})))
ref='SIM-REFERENCE-A'
soft={P:{'level':'SOFT','reference':ref}}
refbytes=b'P3\n1 1\n255\n123 45 67\n'
refsha=sha(refbytes)
z=book('soft',policy=soft,asset=asset('source'))
v1=z.read();v2=apply(z,{X:box()});v3=apply(z,{P:pc(45)});v4=apply(z,{P:pc(35),X:box(800,1000)},restore=1)
ev=v2['event'];s=ev['soft_changes'][P]
checks=dict(old=s['original_pair']==pc(35),new=s['new_pair']==pc(35),ref=s['original_reference']==s['new_reference']==ref==ev['references'][P],
 reference_sha=refsha.encode() in canon(ev),original_basis=s['original_basis']==m(v1),new_basis=s['new_basis']==m(v2),old_crop=s['original_crop_identity']==m(v1)['canonical_crop_identity'],new_crop=s['new_crop_identity']==m(v2)['canonical_crop_identity'],reason=s['reason']==ev['reason'],time=bool(ev['created_at']),parent=ev['parent_version']==1,version=ev['measurement']['new_specification_version']==2,affected=set(ev['changed_keys'])=={X,P},relation=s['relationship']=='RETAINED' and s['original_evidence']==v1['parameters'][P]['evidence_ref'],direct=v3['parameters'][P]['parameter_value']==45 and v3['bindings'][P]['constraint_level']=='SOFT',restore=m(v4)==m(v1) and v4['bindings'][P]['soft_reference']==ref and b.Ledger.pairs(v4)==b.Ledger.pairs(v1),restore_ref_sha=refsha.encode() in canon(v4),history=z.audit([v1,v2,v3,v4]))
log('soft/14+restore',True,all(checks.values()),checks=checks,external_reference=dict(id=ref,bytes=refbytes,sha256=refsha),policy=soft,canvas=asset('source'),versions=[v1,v2,v3,v4])
test('soft/explicit-sha','ALLOW',lambda:book('soft-sha',policy={P:dict(soft[P],reference_sha256=refsha)}).read())
fixed=book('fixed',policy=soft,crops={'mini':[0,0,400,500]},routes={P:['PRODUCT',None,'mini']})
f=apply(fixed,{X:box()})
log('soft/unaffected',True,P not in f['event']['changed_keys'] and not f['event']['soft_changes'],snapshot=f)
def choose(label,rows,expected='BLOCK'):
 test('choose/'+label,expected,lambda:b.select_current(rows),inputs=rows)
choose('confirmed',[v4],'ALLOW');choose('locked',[hard.read()],'ALLOW')
draft=z.submit(proposal(z,{P:pc(50)}))
choose('draft-pending',[draft]);choose('superseded',[v2])
for label,status in [('missing',None),('unknown','MAYBE'),('draft','DRAFT'),('superseded','SUPERSEDED'),('pending','PENDING'),('auth','SIM-OTHER'),('incomplete','VERSION')]:
 x=cp(v4)
 if label=='auth':x['bindings'][P]['authorization_ref']=status
 elif label=='missing':del x['bindings'][P]['value_state']
 elif label=='incomplete':del x['version']
 else:x['bindings'][P]['value_state']=status
 x['content_sha256']=seal(x)
 choose(label,[x])
other=book('soft',values={P:pc(85)},policy={P:dict(soft[P],reference='SIM-REFERENCE-B')},asset=asset('source'))
for label,rows in [('current+draft',[v4,draft]),('two-versions',[v1,v4]),('locked+old',[hard.read(),hard.read(1)]),('conflicting',[v4,other.read()]),('different-ref',[v4,other.read()]),('different-auth',[v4,hard.read()]),('missing-version',[v4,x]),('bad-digest',[v4,dict(v4,content_sha256='a'*64)])]:
 choose(label,rows);choose(label+'-reverse',rows[::-1])
choose('same-scope-A-alone',[v4]);choose('same-scope-B-alone',[other.read()])
timed=book('time')
r2=timed.commit(proposal(timed,{P:pc(45)},start=1,end=3),tick=2)
r3=timed.commit(proposal(timed,{I:[200,None]},start=3,end=8),tick=4)
test('time/window-control','BLOCK',lambda:timed.commit(proposal(timed,{P:pc(55)},start=1,end=3),tick=4))
choose('expired-grant-after-tick4',[r3])
test('effective-after-tick4','BLOCK',timed.effective,old=r2,head=r3,tick=4)
timed.revoked.add(r2['event']['authorization_ref'])
choose('revoked-inherited',[r3])
timed.revoked.add(r3['event']['authorization_ref'])
choose('revoked-direct',[r3])
old_v2=json.loads(Path(sys.argv[1]).read_bytes()) if len(sys.argv)>1 else None
if old_v2:
 test('snapshot/R02','BLOCK',lambda:b.verify_snapshot(old_v2),input=old_v2)
 choose('R02',[old_v2])
log('snapshot/recompute',True,all(seal(x)==x['content_sha256'] and b.verify_snapshot(x) for x in [v1,v2,v3,v4,draft]),values=[seal(x) for x in [v1,v2,v3,v4,draft]])
def rev(x):return {k:rev(x[k]) for k in reversed(x)} if type(x)==dict else [rev(t) for t in x] if type(x)==list else x
log('snapshot/order',True,all(seal(rev(z.read(i)))==z.read(i)['content_sha256'] and b.verify_snapshot(rev(z.read(i))) for i in [3,4,1,2,4]),ignored=seal(dict(v2,content_sha256='bad'))==seal(v2))
for tag in ['one','several','delete','add','status','scope','crop','basis','parent','reference_sha','asset_sha','digest','algorithm','missing_digest','missing_algorithm']:
 x=cp(v2)
 if tag in ('one','several'):x['parameters'][P]['parameter_value']=85
 if tag=='several':x['parameters'][I]['parameter_value']=800
 if tag=='delete':del x['synthetic_only']
 if tag=='add':x['extra']='x'
 if tag=='status':x['bindings'][P]['value_state']='DRAFT'
 if tag=='scope':x['scope']['task_id']='fake'
 if tag=='crop':m(x)['canonical_crop_identity']='f'*64
 if tag=='basis':m(x)['denominator']='full'
 if tag=='parent':x['event']['parent_version']=0
 if tag=='reference_sha':x['event']['soft_changes'][P]['original_reference_sha256']='f'*64
 if tag=='asset_sha':m(x)['source_asset_sha256']='d'*64
 if tag=='digest':x['content_sha256']='0'*64
 if tag=='algorithm':x['content_algorithm']='OTHER'
 if tag=='missing_digest':del x['content_sha256']
 if tag=='missing_algorithm':del x['content_algorithm']
 test('snapshot/'+tag,'BLOCK',lambda:b.verify_snapshot(x),input=x,recomputed=seal(x))
 if tag=='one':
  x['content_sha256']=seal(x)
  test('snapshot/rehashed','ALLOW',lambda:b.verify_snapshot(x))
  choose('rehashed',[x])
  test('snapshot/history-rehashed','BLOCK',lambda:z.audit([v1,x,v3,v4]))
# Independent digest coverage on extension only. The production schema does not define this field.
x=cp(v4);x['event']['soft_changes'][P]['original_reference_sha256']=refsha;x['content_sha256']=seal(x)
test('snapshot/reference-extension','ALLOW',lambda:b.verify_snapshot(x),input=x)
x['event']['soft_changes'][P]['original_reference_sha256']='0'*64
test('snapshot/reference-extension-change','BLOCK',lambda:b.verify_snapshot(x),input=x)
candidates=dict(old=v2,current=v4,pending=draft,revoked=r3,tamper=x)
cmd=[sys.executable,'-I','-B','-X','utf8']+(['-O'] if sys.flags.optimize else [])+[__file__,'restart']
proc=subprocess.run(cmd,input=canon(candidates),capture_output=True)
reports=[json.loads(l) for l in proc.stdout.splitlines()]
log('restart',True,proc.returncode==0 and len(reports)==10 and all(r['status']=='PASS' or r['test_id']=='tamper/digest' and r['actual']=='BLOCK' for r in reports),cmd=cmd,exit=proc.returncode,stderr=proc.stderr.decode(),inputs=candidates,outputs=reports,methods=[m for m in dir(b.Ledger) if not m.startswith('_')],selection_signature=str(inspect.signature(b.select_current)))
t=book('GC');orphan=t.read();del t;gc.collect();choose('orphan',[orphan])
# Parent process consumes archived bytes after the issuing process exits.
birth='import sys,json,os;sys.path.insert(0,os.getcwd());import profile_rules as p,binding_rules as b;f=p.line_case("SKU");z=b.Ledger(f["scope"],f["parameters"],facts=f["facts"]);print(json.dumps(z.read()))'
pp=subprocess.run(cmd[:-2]+['-c',birth],capture_output=True)
child=json.loads(pp.stdout)
test('restart/expired-process-digest','ALLOW',lambda:b.verify_snapshot(child),child_exit=pp.returncode)
choose('expired-process',[child])
for line,count in [('MAIN',1),('CAROUSEL',5),('DETAIL',3),('SKU',1)]:
 T='composition.shot_scale';B='color.background_color';F='camera.focal_length';A='camera.camera_angle';K='lighting.key_light_direction';L='composition.subject_position';E='camera.exposure_compensation'
 ini={T:['远景',None],B:['白色',None],P:pc(30),F:[35,'mm'],A:['平视',None],K:['左侧',None],L:['画面右侧',None],E:['-2','EV']}
 books=[book('art-'+line,line,i+1,ini) for i in range(count)]
 for i,g in enumerate(books):
  before=[w.read() for w in books]
  changes={T:[['中景','近景','微距','中近景','特写'][i],None],L:[['靠左','居中','靠右','左上','右下'][i],None],P:pc([35,70,85,65,90][i]),F:[40+10*i,'mm'],A:['俯拍',None],B:['暖棕',None],K:[['左前','右前','左后','右后','正面'][i],None],E:[['-1','0','+1','+2','+3'][i],'EV']}
  r=apply(g,changes)
  log('art/'+line+'/'+str(i+1),True,all(g.pairs(r)[k]==v for k,v in changes.items()) and r['facts']==before[i]['facts'] and all(w.read()==before[j] for j,w in enumerate(books) if i!=j) and b.select_current([r])==r,before=before[i],after=r,changes=changes)
 for key in ['facts.'+k for k in ['structure','size','material','color','sku_spec','package_quantity']]+['material_presentation.material_type','color.color_protection']:
  test('facts/'+line+'/'+key,'BLOCK',lambda:apply(g,{key:['替换',None]}),change=key)
 log('facts/'+line,True,g.read()==r)

