import sys,json,hashlib,traceback
from pathlib import Path
from copy import deepcopy as cp
sys.path.insert(0,str(Path.cwd()))
import binding_rules as br,profile_rules as p,param_rules as pr,handoff_rules as ho,ref_rules as rr
from test_changes import before
from test_parameters import record,entry,document
from binding_rules import Ledger,digest
P='composition.product_occupancy';S='composition.subject_occupancy';Q='composition.subject_position';T='composition.shot_scale'
F='camera.focal_length';A='camera.camera_angle';I='camera.iso';E='camera.exposure_compensation';B='color.background_color'
K='lighting.key_light_direction';L='lighting.fill_light_direction';R='lighting.rim_light_direction';Y='lighting.rim_light_enabled'
J='lighting.key_light_intensity';W='lighting.fill_light_intensity';G='lighting.ambient_light'
X='composition.crop_boundary';H='composition.aspect_ratio'
M,C,U,D=p.LINES
def val(x):return [x,None]
def pc(x):return [x,'%']
def area(w,h):return val(dict(x=0,y=0,width=w,height=h))
def make(line=U,vals=None,slot=1,context=None,**kw):
 frame=p.line_case(line);scope=frame['scope'];scope.update(image_slot_id=line+'-%02d'%slot)
 if line==C:scope.update(carousel_task_id='SERIES',composition_id='SHOT-%02d'%slot)
 if line==D:scope.update(module_id='M%02d'%slot,screen_id='SCREEN')
 scope.update(context or {})
 values=frame['parameters']
 if line==U:values.update({P:pc(35),Q:val('居中'),B:val('暖棕')})
 values.update(vals or {})
 return Ledger(scope,values,facts=dict(frame['facts'],scope=scope),**kw)
def req(z,delta,**opts):return z.review(delta,reason='独审合成对照',**opts)
def run(id,expected,fn,z=None,data=None,verify=None):
 old=z.read() if z else None
 out=dict(test_id=id,expected=expected,input=data,scope=old and old['scope'],before=old,mode='SYNTHETIC_ONLY')
 try:
  result=fn();actual='ALLOW';out['result']=result if not isinstance(result,Ledger) else result.read()
 except ValueError as e:actual='BLOCK';out['error']=str(e)
 except Exception as e:actual=type(e).__name__;out['error']=traceback.format_exc()
 ok=actual==expected
 if z:
  new=z.read();out.update(after=new,history_intact=old==z.read(old['version']),effective=z.effective(),hashes=[digest(old),digest(new)])
  ok=ok and out['history_intact'] and old['facts']==new['facts'] and (actual=='ALLOW' or old==new)
  if old!=new:
   event=new['event'];delta={k for k in old['parameters'].keys()|new['parameters'].keys() if not p.same(old['parameters'].get(k),new['parameters'].get(k))}
   ok=ok and event['parent_version']==old['version'] and event['parent_sha256']==digest(old) and event['changed_keys']==sorted(delta) and new['approval_status']=='SIM_CONFIRMED' and new['version']==old['version']+1
   for k,bnd in new['bindings'].items():
    copy=cp(bnd);rh=copy.pop('record_sha256')
    ok=ok and rh==digest(copy) and bnd['current_value_ref']==[new['version'],k,digest(new['parameters'][k])] and (k not in delta or bnd['authorization_ref']==event['authorization_ref']) and bnd['parent_version']==old['version']
 if ok and verify and actual=='ALLOW':ok=bool(verify(result))
 out.update(actual=actual,status='PASS' if ok else 'FAIL')
 print(json.dumps(out,ensure_ascii=False),flush=True)
def edit(name,z,delta,expected='ALLOW',verify=None,**kw):
 run(name,expected,lambda:z.commit(req(z,delta,**kw)),z,dict(delta=delta,options=kw),verify)
def required(x):return {k:dict(requiredness='REQUIRED') for k in x}
def protect(k):return {k:dict(locked=True,level='HARD')}
def allsame(zs,old,exc):return all(z.read()==o for n,(z,o) in enumerate(zip(zs,old)) if n!=exc)
import change_rules as ch
for idx in [0,1]:
 rows=[dict(path=key,target='PRODUCT',level='VARIABLE',value=pct,unit='%') for key,pct in [(P,35),(S,85)]][::1-2*idx]
 run('change-check-'+str(idx),'BLOCK',lambda:ch.conflict_check(rows),data=rows)
 for alias in [True,False]:
  crop=X+'@frame' if alias else X
  routes={S:('PRODUCT',None,'INNER'),crop:('FRAME',None,'FULL')}
  z=make(M,{crop:area(640,800)},routes=routes,crops={'INNER':(0,0,640,800)})
  edit('alias-'+str(alias)+'-'+str(idx),z,dict([(P,pc(35)),(S,pc(85))][::1-2*idx]),'BLOCK')
z=make()
edit('record-v2',z,{P:pc(45)},verify=lambda a:'content_sha256' in a and a['content_sha256']==digest({k:v for k,v in a.items() if k!='content_sha256'}))
for k in ['bindings','authorization_ref','event']:
 a=z.read()
 if k=='authorization_ref':a['bindings'][P][k]='bad'
 else:del a[k]
 run('audit-'+k,'BLOCK',lambda:z.audit([z.read(1),a]),z,a)
 run('select-'+k,'BLOCK',lambda:br.select_current([a]),z,a)
t=ch.Sandbox()
for idx in range(2,8):
 run('history-'+str(idx),'ALLOW',lambda:t.commit(t.propose()),verify=lambda a:a['content_sha256']==digest({k:v for k,v in a.items() if k!='content_sha256'}))
for line in p.LINES:
 run('lights-'+line,'ALLOW',lambda:make(line,{Y:val(True),R:val('左后'),G:val('从右侧漫射'),J:pc(70),W:pc(30),'lighting.highlight_intensity@ambient':pc(12),'lighting.highlight_intensity@rim':pc(20)},routes={'lighting.highlight_intensity@ambient':('FRAME','A','FULL'),'lighting.highlight_intensity@rim':('FRAME','R','FULL')}))
for n in [1,2]:
 z=make(C,{P:pc(35)},slot=n,policy=protect(P))
 q=req(z,{P:pc(85)})
 run('HARD-no-renew-'+str(n),'BLOCK',lambda:z.commit(q),z,q)
 q=req(z,{P:pc(85)},renew=[P]);run('HARD-yes-'+str(n),'ALLOW',lambda:z.commit(q),z,q)
