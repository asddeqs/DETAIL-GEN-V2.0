"""Independent tests for exact candidate only. No production connections."""
import sys,json,hashlib,traceback
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path.cwd()))
import binding_rules as br
import profile_rules as pf
import param_rules as prm
P='composition.product_occupancy'; S='composition.subject_occupancy'; X='composition.crop_boundary'; H='composition.aspect_ratio'
T='composition.shot_scale'; Q='composition.subject_position'; F='camera.focal_length'; E='camera.exposure_compensation'; K='lighting.key_light_direction'; A='camera.camera_angle'; B='color.background_color'
a,b,d=['crop_alias_0'+str(n) for n in [1,2,3]]
hard={'level':'HARD','locked':True}
def ok(x):
 if not x: raise AssertionError('independent invariant')
def pc(n):return [n,'%']
def val(x):return [x,None]
def box(w=640,h=800,x=0,y=0):return val(dict(x=x,y=y,width=w,height=h))
def sha(x):return hashlib.sha256(x).hexdigest()
def asset(path='left',data=b'FIXTURE.01'):return dict(path=path,bytes=data,sha256=sha(data))
def route(name,target='PRODUCT'):return [target,None,name]
def digest(x):return sha(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode())
def proof(row,k=P):
 m=row['bindings'][k]['measurement_scope']; basis=deepcopy(m['basis']); k1=basis.pop('measurement_basis_identity')
 ok(digest(basis)==k1)
 fields=['source_asset_sha256','coordinate_frame','transformation_chain','measurement_geometry']
 ok(digest({x:basis[x] for x in fields})==m['canonical_crop_identity']==basis['canonical_crop_identity'])
 ok(basis['scope']==row['scope'] and basis['measurement_definition']=='visible_union_area/crop_area' and basis['denominator']=='crop_area' and basis['measurement_unit']=='%' and basis['measurement_version']=='JR-R02/1')
 return k1
def audit(z):
 rows=[z.read(i) for i in range(1,z.read()['version']+1)]
 for n,row in enumerate(rows):
  ok(row['version']==n+1 and row['approval_status']=='SIM_CONFIRMED' and row['synthetic_only'] is True)
  for k,inst in row['parameters'].items():
   info=deepcopy(row['bindings'][k]); expected=info.pop('record_sha256')
   ok(expected==digest(info) and info['current_value_ref']==[n+1,k,digest(inst)] and info['parent_version']==(n or None) and len(inst)==11)
   if k.split('@')[0] in (P,S):proof(row,k)
  if n:
   e=row['event'];m=deepcopy(e['measurement']);h=m.pop('evidence_sha256')
   ok(digest(m)==h and e['parent_version']==n and e['parent_sha256']==digest(rows[n-1]) and m['authorization_ref']==e['authorization_ref'])
   ok(m['new_specification_version']==n+1 and m['original_specification_version']==m['parent_version']==n)
   ok(row['facts']==rows[n-1]['facts'])
 ok(z.audit(rows));return rows
def test(name,expected,fn,why=''):
 global data,books
 data={'scope':'SYNTHETIC_ONLY','test_id':name,'expected':expected,'why':why,'inputs':[],'requests':[]};books=[]
 try:fn();actual='ALLOW'
 except ValueError as ex:actual='BLOCK';data['error']=str(ex)
 except Exception as ex:actual=type(ex).__name__;data['error']=traceback.format_exc()
 try:data['versions']=[audit(z) for z in books];data['effective']=[z.effective() for z in books]
 except Exception:data['audit_error']=traceback.format_exc()
 data['actual']=actual;data['status']='PASS' if actual==expected and why in data.get('error','') and 'audit_error' not in data and not data.get('mutated_after_failure') else 'FAIL'
 print(json.dumps(data,ensure_ascii=False,default=lambda x:{'hex':x.hex()}))
def make(line='SKU',slot=1,values=None,**kwargs):
 f=pf.line_case(line);ctx=f['scope'];ctx['image_slot_id']=f'IMG-{slot}'
 if line=='CAROUSEL':ctx.update(composition_id=f'SHOT-{slot}',carousel_task_id='SEQ')
 if line=='DETAIL':ctx.update(module_id=f'M-{slot}',screen_id=f'PAGE-{slot}')
 vals=f['parameters']
 if line=='SKU':vals.update({P:pc(35),H:val('4:5'),X:box(800,1000)})
 vals.update(values or {})
 kwargs.setdefault('asset',asset())
 args=dict(context=ctx,initial=vals,facts=dict(f['facts'],scope=ctx),**kwargs)
 data['inputs'].append(deepcopy(args))
 z=br.Ledger(**args);books.append(z);return z
def req(z,delta,**kwargs):
 q=z.review(delta,reason='SYNTHETIC_ONLY · independent',**kwargs)
 data['requests'].append(deepcopy(q));return q
def send(z,q):
 old=z.read()
 try:return z.commit(q)
 except ValueError:
  if z.read()!=old:data['mutated_after_failure']=True
  raise
def reject(z,q,why):
 try:send(z,q)
 except ValueError as ex:
  ok(why in str(ex));data.setdefault('rejections',[]).append(str(ex));return
 raise AssertionError('missing refusal')
def confirm(z,delta,**kw):
 impact=z.measurement_changes(delta)
 return req(z,delta,renew=sorted(impact),reconfirm=impact,**kw)
def alias(count=2,reverse=False):
 aliases={a:'FULL',b:a}
 if count==3:aliases[d]=b
 z=make('MAIN',values={X+'@frame':box()},aliases=aliases,routes={X+'@frame':route(a,'FRAME'),P:route(a),S:route(d if count==3 else b)})
 return send(z,req(z,dict([(P,pc(35)),(S,pc(85))][::-1 if reverse else 1])))
for name,n in [('A',2),('B',3),('H',3)]:
 test(name,'BLOCK',lambda:alias(n,name=='H'),'OCCUPANCY_CONFLICT')
def paths():
 x=make(asset=asset('left'));y=make(asset=asset('right'));v=make(asset=asset('right',b'SYNTH-B'))
 ok(proof(x.read())==proof(y.read())!=proof(v.read()))
test('C','ALLOW',paths)
def rectangle(w,h):
 z=make(values={S:pc(85)},routes={S:route('inner')},crops={'inner':[0,0,w,h]})
 ok(proof(z.read(),S)!=proof(z.read()) and len([it for it in z.effective() if it['path'] in (P,S)])==2)
test('D','BLOCK',lambda:rectangle(800,1000),'OCCUPANCY_CONFLICT')
test('E','ALLOW',lambda:rectangle(400,500))
def ref(k,v):
 ctx=pf.line_case('SKU')['scope'];ctx['image_slot_id']='IMG-1'
 x=dict(scope=ctx,name='FULL',coordinate_frame='SIM-800x1000-px',transformation_chain=[],source_asset_sha256=asset()['sha256'])
 if k in ('product_id','task_id'):ctx[k]=v
 elif v is None:del x[k]
 else:x[k]=v
 make(aliases={a:x},routes={P:route(a)})
for n,k,v,why in [('F','coordinate_frame','other','CONTRACT_UNRESOLVED'),('G','transformation_chain',['rotate'],'CONTRACT_UNRESOLVED'),('I','name','missing','INACTIVE_CROP'),('J','product_id','other','ALIAS_SCOPE'),('K','task_id','other','ALIAS_SCOPE'),('L','source_asset_sha256',None,'ALIAS_FIELDS'),('M2','source_asset_sha256','1'*64,'ALIAS_SOURCE')]:
 test(n,'BLOCK',lambda:ref(k,v),why)
test('M','BLOCK',lambda:make(asset=dict(asset(),sha256='1'*64)),'ASSET_SHA')
def locked():return make(policy={P:hard},aliases={a:b,b:'FULL'},routes={P:route(a),X:route(b,'FRAME')})
delta={X:box()}
def forge():
 z=locked();i=z.measurement_changes(delta);i[P]['new_measurement_basis']['canonical_crop_identity']='2'*64
 send(z,req(z,delta,renew=[P],reconfirm=i))
test('N','BLOCK',forge,'RECONFIRM_BASIS')
def stale():
 z=locked();q=confirm(z,delta);send(z,q);send(z,q)
test('O','BLOCK',stale,'STALE')
def change():
 z=locked();data['impact']=z.measurement_changes(delta);ok(list(data['impact'])==[P]);send(z,req(z,delta))
test('JR02','BLOCK',change,'RECONFIRM:')
def normal(t):
 routes={P:route('inner')} if t=='A' else {}
 policy={P:hard if t in 'ADE' else {'level':'SOFT','reference':'SIM-REF-35'} if t=='B' else {'level':'VARIABLE'}}
 vals={}
 if t in 'DE':
  policy[S]=hard;routes[S]=route('inner' if t=='E' else 'FULL','PERSON');vals[S]=pc(56)
 z=make(policy=policy,values=vals,routes=routes,crops={'inner':[0,0,400,500]})
 impact=z.measurement_changes(delta);data['impact']=impact
 ok(set(impact)==({P,S} if t=='D' else {P} if t=='E' else set()))
 if t=='D':reject(z,req(z,delta,renew=[P],reconfirm={P:impact[P]}),'RECONFIRM')
 old=z.read();row=send(z,confirm(z,delta))
 ok((proof(row)!=proof(old))==(t!='A') and row['event']['measurement']['affected_hard_parameters']==sorted(impact))
 if t=='E':ok(proof(row,S)==proof(old,S))
 if t=='B':data['soft_reference_retained']=row['event']['references'].get(P)=='SIM-REF-35'
for t in 'ABCDE':test('4.2-'+t,'ALLOW',lambda:normal(t))
def restore():
 z=locked();base=z.read();old=proof(base)
 reject(z,req(z,delta),'RECONFIRM')
 reject(z,req(z,delta,renew=[P]),'RECONFIRM_BASIS')
 two={X:box(),P:pc(45)};q=confirm(z,two);wait=z.submit(q)
 ok(wait['approval_status']=='PENDING' and z.read()==base)
 row=send(z,q);ok(proof(row)!=old and z.pairs(row)[P]==pc(45) and z.state(P,2)=='LOCKED')
 reject(z,q,'STALE');reject(z,req(z,{P:pc(103)},renew=[P]),'MAX')
 reverse={X:box(800,1000),P:pc(35)}
 reject(z,req(z,reverse,restore=1),'RECONFIRM')
 back=send(z,confirm(z,reverse,restore=1))
 ok(z.read(2)==row and z.read(1)==base and back['version']==3 and proof(back)==old and z.state(P,3)=='LOCKED' and z.pairs(back)==z.pairs(base))
 reject(z,req(z,delta),'RECONFIRM');reject(z,q,'STALE')
 fake=z.read(1);fake['parameters'][P]['parameter_value']=12
 ok(z.read(1)==base)
 try:z.audit([fake,row,back])
 except ValueError:pass
 else:raise AssertionError('audit')
 data['history_sha256']=list(map(digest,[base,row,back]))
test('v1-v2-v3','ALLOW',restore)
def merge():
 z=make(values={S:pc(85)},routes={S:route('inner')},crops={'inner':[0,0,640,800]},policy={P:hard})
 send(z,req(z,delta))
test('merge','BLOCK',merge,'OCCUPANCY_CONFLICT')
def diverge():
 z=make(values={S:pc(35)},routes={S:route('inner')},crops={'inner':[0,0,800,1000]},policy={P:hard,S:hard})
 ok(proof(z.read())==proof(z.read(),S))
 ch={X:box(),P:pc(85)}
 reject(z,req(z,ch),'RECONFIRM')
 row=send(z,confirm(z,ch));ok(proof(row)!=proof(row,S) and z.pairs(row)[S]==pc(35))
test('split','ALLOW',diverge)
def multi(line,count):
 zz=[make(line,n+1,values={T:val('远景'),P:pc(30),Q:val('原位'),A:val('平视'),F:[35,'mm'],K:val('左前'),B:val('米白'),E:['-2','EV']}) for n in range(count)]
 for n,z in enumerate(zz):
  before=[v.read() for v in zz]
  changes={T:val(['中景','近景','特写','中近景','微距'][n]),P:pc([55,70,85,65,90][n]),Q:val(['右上','居中','靠左','右下','左下'][n]),A:val('俯拍'),F:[45+5*n,'mm'],K:val('右后' if n%2==0 else '左后'),B:val('暖棕'),E:[['-1','0','+1','+2','+3'][n],'EV']}
  row=send(z,req(z,changes))
  ok(all(i==n or before[i]==v.read() for i,v in enumerate(zz)))
  ok(all(z.pairs(row)[k]==v for k,v in changes.items()))
 ok(len({proof(z.read()) for z in zz})==count)
for line,num in [('MAIN',1),('SKU',1),('DETAIL',3),('CAROUSEL',5)]:test(line,'ALLOW',lambda:multi(line,num))
for key in ['color','package_quantity','sku_spec']:
 test('facts-'+key,'BLOCK',lambda:req(make(),{'facts.'+key:val('替换')}),'UNKNOWN_PARAMETER')
def lamps():
 L='lighting.fill_light_direction'; R=L+'@second'
 z=make('MAIN',values={L:val('左前'),R:val('右后')},routes={R:['FRAME','F2','FULL']})
 send(z,req(z,{L:val('右前'),R:val('左后')}))
test('lamps','ALLOW',lamps)
def ambig():
 z=make('MAIN',values={P:pc(35)},routes={S:route('FULL','PERSON')})
 send(z,req(z,{S:pc(85)}))
test('subjects','ALLOW',ambig)
def large():
 z=locked();impact=z.measurement_changes(delta)
 m=impact[P]['new_measurement_basis'];m['measurement_definition']='bounding_box/crop_area'
 m['measurement_basis_identity']=digest({k:v for k,v in m.items() if k!='measurement_basis_identity'})
 send(z,req(z,delta,reconfirm=impact,renew=[P]))
test('method','BLOCK',large,'RECONFIRM_BASIS')
def local_stage():
 import handoff_rules as ho
 claims=[ho.item(path,'PRODUCT',pct,'%',src,'VARIABLE','DECLARED','SIM-'+str(pct)) for path,pct,src in [(P,35,'variable'),(S,85,'fixed')]]
 data['inputs'].append(claims)
 ho.check_claims(claims,'PRECHECK')
test('stage-conflict','BLOCK',local_stage)
def selection():
 z=locked(); draft=z.submit(confirm(z,delta));data['draft']=draft
 data['selection']=br.select_current([draft])
test('selection','BLOCK',selection)
def soft(direct):
 z=make(policy={P:{'level':'SOFT','reference':'SIM-REF-35'}})
 q=req(z,{P:pc(45)} if direct else delta)
 row=send(z,q)
 ok(P in row['event']['changed_keys'])
 data['reference_check']={'expected':'SIM-REF-35','actual':row['event']['references'].get(P),'value':z.pairs(row)[P],'binding':row['bindings'][P]['authorization_ref'],'issued_keys':list(q['changes'])}
 ok(row['event']['references'].get(P)=='SIM-REF-35')
test('soft-direct','ALLOW',lambda:soft(True))
test('soft-indirect','ALLOW',lambda:soft(False))
def crop_unchanged():
 z=locked(); original=z.read()
 r=send(z,req(z,{X:None}))
 ok(proof(original)==proof(r) and not r['event']['measurement']['affected_hard_parameters'])
test('same-geometry','ALLOW',crop_unchanged)
def offset():
 z=make(values={X:box()},policy={P:hard})
 ch={X:box(x=40,y=50)}
 reject(z,req(z,ch),'RECONFIRM')
 r=send(z,confirm(z,ch));ok(proof(z.read(1))!=proof(r))
test('same-area-moved','ALLOW',offset)
def full_dual():
 z=make(values={S:pc(35)},routes={S:route('FULL')},policy={S:hard,P:hard})
 reject(z,req(z,delta),'RECONFIRM')
 q=confirm(z,delta);ok(sorted(q['renew'])==sorted([P,S]));send(z,q)
test('dual-full','ALLOW',full_dual)
def bad_scope():
 z=make(values={S:pc(35)},routes={S:route('FULL')},policy={P:hard})
 send(z,req(z,{S:pc(85)}))
test('single-changed','BLOCK',bad_scope,'OCCUPANCY_CONFLICT')
def staged(how):
 import handoff_rules as ho
 f=ho.envelope('MAIN');q=ho.proof('MAIN')
 p=[ho.item(path,'PRODUCT',pct,'%',src,'VARIABLE','DECLARED','SIM-'+str(pct)) for path,pct,src in [(P,35,'variable'),(S,85,'fixed')]]
 data['inputs'].append([f,q,p])
 if how==1:
  f['values']+=p;ho.accept('MAIN',f,q)
 else:ho.compare_expanded('MAIN',f,q,ho.expansion_fixture('MAIN')+p,ho.PAIR)
test('accept-bound','BLOCK',lambda:staged(1),'UNREVIEWED_CONTENT')
test('expand-bound','BLOCK',lambda:staged(2),'RENDER_TRACE')
