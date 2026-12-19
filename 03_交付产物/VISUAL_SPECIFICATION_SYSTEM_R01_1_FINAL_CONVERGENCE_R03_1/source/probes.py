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
for letter,line,key,a,b in [('A',U,P,pc(35),pc(45)),('B',U,P,pc(45),pc(55)),('C',C,T,val('中景'),val('近景')),('D',C,T,val('近景'),val('特写')),('E',C,Q,val('居中'),val('靠右')),('F',C,Q,val('靠右'),val('靠左')),('G',M,K,val('左侧'),val('右侧')),('H',M,F,[35,'mm'],[85,'mm']),('I',M,I,val(100),val(800)),('J',M,E,['-1','EV'],['+1','EV']),('O',C,Q,val('居中'),val('偏右')),('P',D,T,val('远景'),val('微距'))]:
 policy=required([key])
 if letter=='O':policy[key].update(level='SOFT',reference='ORIG-DIR')
 z=make(line,{key:a},policy=policy,legacy=[I] if key!=I else [])
 edit('4.2-'+letter,z,{key:b},verify=lambda x:z.pairs(x)[key]==b and x['bindings'][key]['requiredness']=='REQUIRED' and (letter!='O' or x['event']['references'][key]=='ORIG-DIR'))
for letter,key,line,a,b in [('K',T,C,val('近景'),val('特写')),('L',P,C,pc(67),pc(88)),('M',A,C,val('俯拍'),val('侧拍')),('N',K,M,val('左侧'),val('后侧'))]:
 z1,z2=[make(line,{key:val('中景') if key==T else pc(40) if key==P else val('平视')},slot=n if letter!='N' else 1,context={'task_id':'TASK'+str(n)} if letter=='N' else {},policy=required([key])) for n in (1,2)]
 edit('4.2-'+letter+'1',z1,{key:a});old=z1.read()
 edit('4.2-'+letter+'2',z2,{key:b},verify=lambda x:z1.read()==old and z2.pairs(x)[key]==b and x['bindings'][key]['requiredness']=='REQUIRED')
for n,x in enumerate([None,[None,'%'],['','%'],[True,'%'],pc(101),[45,'mm']],1):edit('4.3-'+str(n),make(),{P:x},'BLOCK')
run('4.3-7','BLOCK',lambda:make(policy={P:dict(requiredness='OPTIONAL')}))
z=make(M,{P:pc(35)},policy={P:dict(requiredness='CONDITIONAL',condition=True)})
q=req(z,{P:None});q['condition']=False
run('4.3-8','BLOCK',lambda:z.commit(q),z,q)
z=make(policy=protect(P))
edit('4.4-1',z,{P:pc(45)},'BLOCK')
for n in range(2,13):
 q=req(z,{P:pc(45),Q:val('左')} if n==7 else {P:pc(45)},renew=[P])
 if n==2:q['confirmation_set']=[]
 if n==3:del q['confirmation_set']
 if n==4:q['authorized']=True
 if n==5:q['approved']=True
 if n==6:q['changed_fields']=[B]
 if n==7:del q['changes'][Q]
 if n==8:q['changes'][B]=val('黑')
 if n==9:q['changes']={Q:val('右')}
 if n==11:z.revoked.add(q['authorization_ref'])
 if n==12:del q['reason']
 run('4.4-'+str(n),'BLOCK',lambda:z.commit(q,tick=10 if n==10 else 2),z,q)
for n in (0,1):
 vals=[(P,pc(35)),(P+'@two',pc(85))]
 routes={P+'@two':('PRODUCT',None,'FULL')}
 run('5.2-init-'+str(n),'BLOCK',lambda:make(M,dict(vals[::1-2*n]),routes=routes),data=vals[::1-2*n])
 for other in (S,P+'@two'):
  z=make(M,routes={other:('PRODUCT',None,'FULL')})
  edit('5.2-'+other+str(n),z,dict([(P,pc(35)),(other,pc(85))][::1-2*n]),'BLOCK')
books=[make(line,{P:pc(pct)},slot) for line,slot,pct in [(M,1,35),(C,1,70),(C,2,85),(D,2,55)]]
run('5.3','ALLOW',lambda:[x.read() for x in books],verify=lambda rows:[a['parameters'][P]['parameter_value'] for a in rows]==[35,70,85,55])
shots=['中景','近景','特写','中近景','细节特写'];positions=['偏右','居中','偏左','偏右','居中'];rates=[55,70,85,65,90]
for reverse in [False,True]:
 zs=[make(C,{T:val(shots[n]),Q:val(positions[n]),P:pc(rates[n]),A:val('平视'),F:[35,'mm']},n+1,routes={P+'@bad':('PRODUCT',None,'FULL')}) for n in range(5)]
 for n in list(range(5))[::-1 if reverse else 1]:
  old=[x.read() for x in zs]
  edit(f'5.4-{reverse}-{n+1}',zs[n],{Q:val('右上'),T:val('远景'),P:pc(43+n),A:val('俯拍'),F:[60+n,'mm']},verify=lambda a:allsame(zs,old,n))
  edit(f'5.4-conflict-{reverse}-{n+1}',zs[n],{P+'@bad':pc(93)},'BLOCK')
 run('5.4-end-'+str(reverse),'ALLOW',lambda:[x.effective() for x in zs])
routes={S:('PERSON',None,'FULL'),S+'@a':('AUX',None,'FULL'),S+'@p':('PART',None,'FULL'),Q+'@a':('AUX',None,'FULL'),Q+'@g':('PRODUCT',None,'FULL'),Q+'@dup':('PERSON',None,'FULL')}
z=make(M,{S:pc(85),P:pc(35),Q:val('靠左')},routes=routes)
edit('5.5-roles',z,{S+'@a':pc(15),S+'@p':pc(9),Q+'@a':val('靠右'),Q+'@g':val('居中')})
edit('5.5-same',z,{Q+'@dup':val('偏右')},'BLOCK')
run('5.5-PROP','ALLOW',lambda:make(M,{S+'@prop':pc(12),P:pc(35)},routes={S+'@prop':('PROP',None,'FULL')}))
z=make(M,{K:val('左'),J:pc(70),L:val('右'),W:pc(40),Y:val(True),R:val('后侧'),G:val('上方弱光')},routes={L+'@dup':('FRAME','F','FULL'),L+'@2':('FRAME','F2','FULL')})
edit('5.6-fill',z,{L:val('左前'),W:pc(30),L+'@2':val('右前')})
edit('5.6-key',z,{K:val('后侧'),J:pc(75)})
edit('5.6-same',z,{L+'@dup':val('相反')},'BLOCK')
for key in ('lighting.rim_light_intensity','lighting.ambient_light_intensity','lighting.ambient_light_direction'):
 run('5.6-'+key,'ALLOW',lambda:make(M,{Y:val(True),key:val('右侧') if key.endswith('direction') else pc(25)}))
z=make(routes={S:('PRODUCT',None,'inner')},crops={'inner':(0,0,400,500)})
edit('5.7-7',z,{S:pc(85)})
edit('5.7-10',z,{'lighting.color_temperature':[4900,'K'],'color.color_temperature':[5800,'K']})
for n in [15,16,17,18]:
 z=make(C);q=req(z,{Q:val('偏左')})
 if n==15:del q['scope']['task_id']
 if n==16:q['scope']['image_slot_id']='CAROUSEL-02'
 if n==17:del q['targets']
 if n==18:q['targets'][Q]=['PRODUCT',None,'FULL']
 run('5.7-'+str(n),'BLOCK',lambda:z.commit(q),z,q)
z=make();edit('6-A',z,{P:pc(45)})
z=make(vals={S:pc(35)},routes={S:('PRODUCT',None,'FULL')});edit('6-B',z,{P:pc(85)},'BLOCK')
a,b=make(C,{P:pc(35)}),make(C,{P:pc(85)},2)
run('6-C','ALLOW',lambda:[a.read(),b.read()])
q=req(a,{P:pc(65)});q['changes'][P+'@CAROUSEL-02']=pc(55)
run('6-D','BLOCK',lambda:a.commit(q),a,q)
q=req(a,{P:pc(65)});q['scope']=b.read()['scope']
run('6-G','BLOCK',lambda:b.commit(q),b,q)
z=make(vals={K:val('左')},legacy=[Q]);q=req(z,{K:val('右')});q['confirmation_set']=[]
run('6-E','BLOCK',lambda:z.commit(q),z,q)
edit('6-F-create',z,{P:pc(45)})
fake=z.read(1);fake['parameters'][P]['parameter_value']=85
run('6-F','BLOCK',lambda:z.audit([fake,z.read()]),z,fake)
fake=z.read(1);fake['bindings'][P]['value_state']='CONFIRMED'
run('6-H','BLOCK',lambda:z.submit(fake),z,fake)
run('6-H-selector','BLOCK',lambda:br.select_current([fake]),z,fake)
draft=z.submit(req(z,{P:pc(67)}))
run('draft-selector','BLOCK',lambda:br.select_current([draft]),z,draft)
run('two-current','BLOCK',lambda:br.select_current([z.read(1),z.read()]),z)
lines=[make(line,{P:pc(35),Q:val('右'),T:val('中景'),K:val('左'),A:val('平视'),B:val('蓝色')}) for line in p.LINES]+[make(D,{P:pc(38),Q:val('左'),T:val('微距'),K:val('后')},2)]
for idx,z in enumerate(lines):
 prev=[x.read() for x in lines]
 edit('7-'+str(idx),z,{P:pc(56+idx),Q:val('中间'),T:val('近景'),K:val('右'),A:val('俯拍'),B:val('暖色')},verify=lambda x:allsame(lines,prev,idx))
for key in ['color','package_quantity','sku_spec','package_unit']:
 edit('7-fact-'+key,lines[2],{'facts.'+key:val('错')},'BLOCK')
for x in p.LINES:
 for y in p.LINES:
  if x!=y:run('7-'+x+'-'+y,'BLOCK',lambda:p.link(x,1,p.profile(y),*p.line_plan(x)))
z=make(policy={**protect(Q),B:dict(level='SOFT',reference='BG-REF')})
q=req(z,{P:pc(75)})
edit('9-variable',z,{P:pc(45)});edit('9-soft',z,{B:val('米白')});edit('9-hard-no',z,{Q:val('左')},'BLOCK');edit('9-hard-yes',z,{Q:val('左')},renew=[Q])
run('9-failure','BLOCK',lambda:z.commit(req(z,{P:pc(65)}),precheck=False),z)
run('9-stale','BLOCK',lambda:z.commit(q),z,q)
fake=z.read(1);fake['parameters'].clear()
run('9-readonly','BLOCK',lambda:z.audit([fake]+[z.read(x) for x in range(2,5)]),z)
edit('9-restore',z,{P:pc(35),Q:val('居中'),B:val('暖棕')},restore=1,renew=[Q],verify=lambda a:z.pairs(a)==z.pairs(z.read(1)) and z.audit([z.read(x) for x in range(1,6)]))
run('9-recheck','ALLOW',lambda:dict(view=z.effective(),versions=[z.read(x) for x in range(1,6)],validation=z._check(z.pairs(z.read()))),z)
# Independent comparison of effective geometry and permissions
z=make(U,{H:val('4:5'),X:area(800,1000)},policy=protect(P))
edit('X-locked-crop',z,{X:area(640,800)},'BLOCK')
for alias in [True,False]:
 crop=X+'@frame' if alias else X
 routes={S:('PRODUCT',None,'INNER'),crop:('FRAME',None,'FULL')}
 z=make(U,{H:val('4:5'),crop:area(640,800)},routes=routes,crops={'INNER':(0,0,640,800)})
 edit('X-alias-'+str(alias),z,{S:pc(85)},'BLOCK')
for stage in ['PRECHECK','EXPANDED']:
 for n in [1,-1]:
  rows=[ho.item(k,'PRODUCT',t,'%',orig,'VARIABLE','DECLARED',str(t)+'ref') for k,t,orig in [(P,35,'variable'),(S,85,'fixed')]][::n]
  run('X-stage-'+stage+str(n),'BLOCK',lambda:ho.check_claims(rows,stage),data=rows)
# disjoint subjects with equal short name and valid strong typing
for line in p.LINES:
 for ver in [True,1.0]:
  dec=dict(p.default_fixture(line),config_version=ver,source_ref='SIM-CONFIG-'+str(ver))
  run('VD-01-'+line+str(ver),'BLOCK',lambda:p.select_example(line,1,ver,[dec],{}),data=dec)
  run('VD-control-'+line+str(ver),'BLOCK',lambda:p.select_example(line,1,1,[dec],{}),data=dec)
for dec in ['no_iso',{'iso':False}]:
 run('VI-03-'+str(dec),'BLOCK',lambda:ho.option(C,I,dec,500,None),data=dec)
dist='camera.camera_distance';m=p.catalog('interface_routes.json')
tpl=dict(line=C,template_version='SIM-TPL-1',native_fields=m['required_fields'],targets={dist:'actor'},binding=m['bindings'][dist]['carrier'],unit='m',scope=p.line_plan(U)[0])
run('VI-03-unit','BLOCK',lambda:ho.carrier(C,dist,tpl,'actor',[1,'cm']),data=tpl)
for key,example in [(A,'４５deg'),('color.contrast_level','对比度１２０％'),(J,'８０lx')]:
 for kind,x in [('wide',example),('ascii',example.translate(str.maketrans('０１２３４５６７８９％','0123456789%'))),('word','柔和')]:
  label=('VP-03' if key==J else 'VP-01')+key+kind;exp='ALLOW' if kind=='word' else 'BLOCK'
  run(label+'-local',exp,lambda:pr.validate(key,x,None),data=x)
  for state in ['DECLARED','OBSERVED']:
   a=dict(record(key),value=x,unit=None,evidence_status=state,confirmed=True)
   run(label+state,'BLOCK' if state=='OBSERVED' and key not in pr._OBSERVABLE else exp,lambda:pr.check_input(a,required=True),data=a)
  a=entry(key,x,light='KEY_A' if key==J else None)
  run(label+'-scope',exp,lambda:pr.validate_scope([a],target_kinds={'PRODUCT':'PRODUCT'},light_roles={'KEY_A':'KEY'},canvas={'width':800,'height':1000}),data=a)
for lvl in ['SOFT','VARIABLE','HARD']:
 for eff in [False,True]:
  a=dict(rr.claim('A-LIGHT'),parameter_id='color_protection',parameter_value=None,parameter_unit=None,source_type=None,evidence_ref=None,evidence_status='UNSPECIFIED',constraint_level=lvl)
  a['applicability']['target_id']='PRODUCT'
  run('IR-REF-01-'+lvl+str(eff),'BLOCK',lambda:rr.verify_claim(p.PROTECT,a,['A'],effective=eff),data=a)
for need in [False,True]:
 a=dict(record(p.MAT),confirmed=False,value=None,unit=None,evidence_status='UNSPECIFIED')
 run('VPA-01-'+str(need),'BLOCK',lambda:pr.check_input(a,required=need),data=a)
t,q=before(3);q['snapshot']['confirmed_requirements']=json.loads('['*550+'0'+']'*550);pre=t.history()
run('VR-AUTH-01','BLOCK',lambda:t.commit(q),data='550 nested arrays')
run('VR-after','ALLOW',lambda:[pre==t.history(),len(t.diagnostics)],verify=lambda a:a==[True,1])
for key,other in [('file_sha256','B'),('original_path_or_uri','B')]:
 a=rr.manifest('A');a[key]=rr.manifest(other)[key]
 run('REF-'+key,'BLOCK',lambda:rr.verify_reference_change([a],[rr.manifest('B')],['A'],['B']),data=a)
run('UNIT','ALLOW',lambda:pr.visually_changed(*[document(entry('camera.camera_distance','1',u)) for u in ['m','cm']]),verify=lambda a:a is True)
