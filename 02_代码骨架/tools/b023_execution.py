"""Owner R02 bounded M02 execution. Original executors remain byte-identical."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

MOD='M02_T01';OBJS=['scene-photo-1','scene-photo-2','scene-photo-3']
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def raw(v):return (json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf8')
def read(p):return json.loads(Path(p).read_text('utf-8-sig'))
def save(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('xb') as f:f.write(raw(v))
def need(ok,why):
 if not ok:raise ValueError(why)
def module(n,p):
 s=importlib.util.spec_from_file_location(n,p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
def closed(v):
 # Contract shape compilation: all fields required, explicit null, closed objects.
 if isinstance(v,dict):return dict(type='object',properties={k:closed(x) for k,x in sorted(v.items())},required=sorted(v),additionalProperties=False)
 if isinstance(v,list):
  return dict(type='array',prefixItems=[closed(x) for x in v],minItems=len(v),maxItems=len(v),items=False) if v else dict(type='array',maxItems=0,items=False)
 return dict(type='null' if v is None else 'boolean' if type(v)is bool else 'integer' if type(v)is int else 'number' if type(v)is float else 'string')

def run(project,out,pwsh):
 project,out=Path(project).resolve(),Path(out).resolve();need(not out.exists() and out.is_relative_to(project),'NEW_OUTPUT_REQUIRED')
 out.mkdir(parents=True);local=out/'local';local.mkdir()
 sys.path.insert(0,str(project/'02_代码骨架/src'))
 from ecommerce_visual.production.detail.runtime_profile import load_runtime_profile,build_task_plan,_freeze
 from ecommerce_visual.production.detail.receipt_integration_r01 import ReceiptSession,ReceiptProfileR01,ReceiptTaskPlanR01,KINDS
 from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBridge
 from PIL import Image,ImageDraw,PngImagePlugin
 source=project/'03_交付产物/B02_M02/local/run_R02/local/three_slot'
 source_cfg=read(source/'device.json')
 need(sha(source/'device.json')==read(project/'03_交付产物/B02_M02/packet_index.json')['config_sha256'],'B02_CONFIG_SHA_CHANGED')
 for n,pin in {**source_cfg['core_files'],**source_cfg['fixture_files']}.items():need(sha(source/'runtime_v1'/n)==pin,'B02_SOURCE_INPUT_SHA_CHANGED')
 baseline={p.as_posix():sha(p) for p in source.rglob('*') if p.is_file()}
 helper=module('b023_overlay',project/'02_代码骨架/tools/b021_receipt_trial.py')
 base=local/'runtime';helper.overlay(source,base);root=base/'runtime_v1'
 cfg=read(base/'device.json');names=set(cfg['fixture_files']);values={n:read(root/n) for n in names if n.endswith('.json')}
 for n,pin in cfg['core_files'].items():need(sha(root/n)==pin,'ORIGINAL_CORE_SHA_MISMATCH')
 prefix='fixtures/b02';binding=values[prefix+'/binding.json'];manifest=values[prefix+'/manifest.json']
 template=Path(manifest['templates'][MOD]['path']);nodes={n.get('id'):n for n in ET.parse(template).getroot().iter() if n.get('id')}
 native_bridge=NativeReadBridge(root/'engine');native_bridge.read_native(root/(prefix+'/inputs/1.json'))
 sys.path.insert(0,str(root/'engine'));import m02_m04_prepare as guard
 def dual(ref):return dict(ref,path_base='V2_ROOT',relative_path=str(Path(ref['path']).relative_to(guard.V)))
 for photo in values[prefix+'/task_data.json']['photo_tasks']:
  photo['binding']['template_ref']=dual(photo['binding']['template_ref'])
 for row in values[prefix+'/text_mapping.json']['business_objects']:
  row['source']=dual(row['source']);row['template_ref']['file']=dual(row['template_ref']['file'])
 b02=module('b023_auditor',project/'02_代码骨架/tools/b02_m02_stage1.py')
 # Update independent run identities, invalidating and rechecking semantic proofs.
 for i,obj in enumerate(OBJS,1):
  values[f'{prefix}/tasks/{i}.json']['run_id']=f'B023_SYNTHETIC_RUN_{i}'
  values[f'{prefix}/inputs/{i}.json']['task']['run_id']=f'B023_SYNTHETIC_RUN_{i}'
  for k in b02.CHECKS:values[f'{prefix}/slots/{i}/evidence/{k}.json']['task_identity']['run_id']=f'B023_SYNTHETIC_RUN_{i}'
 binding['module_purposes']={MOD:'GENERATED_TEST_ONLY_COMPOSITE'}
 blobs={};quality=[]
 def ref(n):return dict(path=str(root/n),sha256=hashlib.sha256(blobs[n]).hexdigest() if n in blobs else sha(root/n))
 def add(n,v):values[n]=v
 for i,obj in enumerate(OBJS,1):
  task=values[f'{prefix}/tasks/{i}.json'];ident={k:task[k] for k in ('product_id','sku_id','group_id','task_id','run_id','photo_object_id')};ident['template_id']=MOD
  w,h=[int(float(nodes[obj].get(k))) for k in ('width','height')]
  image=Image.new('RGB',(w,h),[(205,225,245),(225,245,205),(245,205,225)][i-1]);draw=ImageDraw.Draw(image)
  draw.text((20,20),f'GENERATED_TEST_ONLY {obj} RUN {i}',fill='black');draw.rectangle((10,10,w-11,h-11),outline='black',width=3)
  meta=PngImagePlugin.PngInfo();meta.add_text('TEST_ONLY_IDENTITY',json.dumps(ident,sort_keys=True))
  n=f'{prefix}/post/{i}/synthetic.png';p=root/n;p.parent.mkdir(parents=True,exist_ok=True);image.save(p,pnginfo=meta)
  img=ref(n)
  with Image.open(p) as im:
   fidelity=json.loads(im.info['TEST_ONLY_IDENTITY'])==ident;im.load();quality_ok=im.mode=='RGB' and im.size==(w,h)
  records={}
  for role,ok in [('PRODUCT_FIDELITY',fidelity),('PHOTOGRAPHY_QUALITY',quality_ok)]:
   n=f'{prefix}/post/{i}/{role}.json';record=dict(role=role,task_identity=ident,image=img,machine_test=True,
    result='PASS_MOCK_ONLY' if ok else 'BLOCKED',scope='SYNTHETIC_PATTERN_IDENTITY_AND_FILE_QUALITY_ONLY',production_authorized=False)
   add(n,record);records[role]=n;quality.append(record)
  n=f'{prefix}/post/{i}/quality.json'
  # Native contract uses one bundle source but two independently computed leaves.
  add(n,dict(image=img,is_mock=True,status='ACTIVE',product_fidelity='PASS_MOCK_ONLY' if fidelity else 'BLOCKED',
   photography_quality='PASS_MOCK_ONLY' if quality_ok else 'BLOCKED',independent_checks=[dict(role=k,path=str(root/v),sha256='PENDING') for k,v in records.items()],production_authorized=False))
  quality_ref=dict(path=str(root/n),sha256='PENDING')
  req=binding['request_refs'][MOD][obj]['request'];execution=f'{prefix}/post/{i}/execution.json'
  add(execution,dict(**ident,is_mock=True,execution='MOCK_TEST_ONLY',review='PASS_FOR_DEPENDENTS',image=img,
   actual_request=req,quality_review=quality_ref,production_authorized=False))
  binding['photo_uses'][MOD][obj]=dict(kind='MOCK_TEST',purpose='GENERATED_TEST_ONLY_COMPOSITE',image=img,
   source_task=ident,request_ref=req,execution_records=dict(path=str(root/execution),sha256='PENDING'),
   reviews=[dict(role=k,source=quality_ref,decision_pointer='/product_fidelity' if k=='PRODUCT_FIDELITY' else '/photography_quality',image_pointer='/image/sha256',accepted_decision='PASS_MOCK_ONLY') for k in records])
 # Materialize DAG in a fresh subtree through cascading SHA; never old data.
 cache={};active=set()
 def materialize(n):
  if n in cache:return cache[n]
  if n not in values:return (root/n).read_bytes()
  need(n not in active,'CYCLIC_REFERENCE');active.add(n)
  def walk(v):
   if isinstance(v,dict):
    v={k:walk(x) for k,x in v.items()}
    if 'path' in v and 'sha256' in v:
     p=Path(v['path']);p=p if p.is_absolute() else root/p;need(p.is_relative_to(root),'REFERENCE_ESCAPE')
     v['sha256']=hashlib.sha256(materialize(p.relative_to(root).as_posix())).hexdigest()
    return v
   if isinstance(v,list):return [walk(x) for x in v]
   return v
  result=raw(walk(values[n]));cache[n]=result;active.remove(n);return result
 # New version is copied to a NEW root, absolute paths remapped by tested overlay below.
 for n in values:materialize(n)
 for n,data in cache.items():(root/n).write_bytes(data)
 # Recompute source pins after explicit new version edits in this isolated copy.
 cfg['fixture_files']={p.relative_to(root).as_posix():sha(p) for p in root.rglob('*') if p.is_file() and p.relative_to(root).as_posix() not in cfg['core_files']}
 evidence=dict(status='TEST_ONLY',fixture_model=dict(mode='MOCK_TEST'),files=[dict(path=n,sha256=s) for n,s in cfg['fixture_files'].items()])
 save(base/'evidence.B023.json',evidence);cfg['fixture_evidence']=dict(path='evidence.B023.json',sha256=sha(base/'evidence.B023.json'))
 # PRE input contains no images; POST uses same task and separately bound outputs.
 jobs=[];postjobs=[]
 for i in (1,2,3):
  job=read(root/f'{prefix}/inputs/{i}.json');jobs.append(job)
  post=copy.deepcopy(job);post['photos']={obj:dict(**u['image'],execution_records=u['execution_records'],is_mock=True) for obj,u in read(root/(prefix+'/binding.json'))['photo_uses'][MOD].items()};postjobs.append(post)
 packet=dict(PRE=jobs,POST=postjobs,documents={n:read(root/n) for n in cache})
 schema=dict(title='M02_THREE_SLOT_TEST_ONLY_CONTRACT_R01',**closed(packet));schema['$schema']='https://json-schema.org/draft/2020-12/schema'
 contract=out/'M02_THREE_SLOT_TEST_ONLY_CONTRACT_R01.schema.json';save(contract,schema)
 # Schema is a closed, registered execution-packet contract, not general production data.
 def scope_check(data):
  for stage in ('PRE','POST'):
   need(len(data[stage])==3,'THREE_SLOTS_REQUIRED')
   for obj,job in zip(OBJS,data[stage]):
    t=job['task'];need(t['module_id']==MOD and t['is_mock'] is True and t['photo_object_id']==obj,'SCOPE_MISMATCH')
    need(job['approval_instructions']==[],'APPROVAL_INSTRUCTIONS_FORBIDDEN')
    need(t['actual_references']==[] and t['product_visible'] is False,'NO_EXTERNAL_FACT_SOURCES')
    need((not job['photos']) if stage=='PRE' else set(job['photos'])==set(OBJS),'STAGE_PHOTO_SET')
  def scan(v):
   if isinstance(v,dict):
    need(not any('prd' in k.lower() for k in v),'PRD_FIELD_FORBIDDEN')
    if isinstance(v.get('path'),str):need(not any(s in Path(v['path']).name.lower() for s in ('prd','prefill')),'PRD_SOURCE_FORBIDDEN')
    for x in v.values():scan(x)
   elif isinstance(v,list):
    for x in v:scan(x)
  scan(data)
  active_binding=data['documents'][prefix+'/binding.json']
  need(active_binding['mode']=='MOCK_TEST' and active_binding['asset_uses']==[] and active_binding['asset_records']==[],'MODE_OR_ASSET_SCOPE_FORBIDDEN')
  need([p['binding']['photo_object_id'] for p in data['documents'][prefix+'/task_data.json']['photo_tasks']]==OBJS,'PHOTO_ORDER')
  need(data['documents'][prefix+'/manifest.json']['templates'][MOD]['version']=='R04','TEMPLATE_VERSION')
  def permissions(v):
   if isinstance(v,dict):
    if 'production_authorized' in v:need(v['production_authorized'] is False,'PRODUCTION_FORBIDDEN')
    if 'is_mock' in v:need(v['is_mock'] is True,'REAL_DATA_FORBIDDEN')
    if 'module_id' in v:need(v['module_id']==MOD,'MODULE_FORBIDDEN')
    for x in v.values():permissions(x)
   elif isinstance(v,list):
    for x in v:permissions(x)
  permissions(data)
 def validate(data):
  scope_check(data)
  f=local/('schema_case_'+str(validate.counter)+'.json');validate.counter+=1
  save(f,[dict(name='packet',expected=True,data=data)])
  r=subprocess.run([pwsh,'-NoProfile','-NonInteractive','-File',str(project/'02_代码骨架/tools/b015_schema_cases.ps1'),'-SchemaPath',str(contract),'-CasesPath',str(f)],capture_output=True,text=True,encoding='utf8',timeout=60)
  save(local/(f.stem+'.result.json'),dict(exit_code=r.returncode,stdout=r.stdout,stderr=r.stderr))
  need(r.returncode==0,'CLOSED_SCHEMA_REJECTED')
 validate.counter=0;validate(packet)
 postfile=root/(prefix+'/POST_input.json');save(postfile,postjobs[0]);cfg['fixture_files'][postfile.relative_to(root).as_posix()]=sha(postfile)
 save(base/'evidence.B023.POSTPIN.json',dict(status='TEST_ONLY',fixture_model=dict(mode='MOCK_TEST'),files=[dict(path=n,sha256=s) for n,s in cfg['fixture_files'].items()]))
 cfg['fixture_evidence']=dict(path='evidence.B023.POSTPIN.json',sha256=sha(base/'evidence.B023.POSTPIN.json'))
 # Freeze owner and schema pins into the new Profile.
 owner=project/'03_交付产物/B02_3_M02/负责人正式决议_R02.md'
 for p,n in [(owner,'contract/owner_R02.md'),(contract,'contract/M02_THREE_SLOT_TEST_ONLY_CONTRACT_R01.schema.json')]:
  q=root/n;q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes(p.read_bytes());cfg['core_files'][n]=sha(q)
 save(base/'device.B023.json',cfg)
 profile=load_runtime_profile(base/'device.B023.json',sha256=sha(base/'device.B023.json'),preparation_root=base,routing_root=base)
 plan=build_task_plan(profile,[f'{prefix}/inputs/{i}.json' for i in (1,2,3)])
 class ContractSession(ReceiptSession):
  def _execute(self,kind):
   if kind not in ('prdprefill','task_contract'):return super()._execute(kind)
   validate(packet)
   ctx=guard.task_context(read(root/(prefix+'/manifest.json')),True)
   for photo in read(root/(prefix+'/task_data.json'))['photo_tasks']:
    need(guard.resolve(photo['binding']['template_ref'])==template,'DUAL_TEMPLATE_ROOT_MISMATCH')
   for row in read(root/(prefix+'/text_mapping.json'))['business_objects']:
    need(guard.resolve(row['source'])==root/(prefix+'/task_data.json'),'DUAL_TEXT_SOURCE_MISMATCH')
   for job in jobs:
    guard.check_task_prerequisites(MOD,job['request'],job['task'],ctx,nodes,read(root/(prefix+'/manifest.json')),read(root/(prefix+'/task_data.json'))['photo_tasks'],True)
    guard.check_request(MOD,job['request'],job['task'],ctx,nodes,read(root/(prefix+'/manifest.json')))
   guard.check_commercial_photos(MOD,postjobs[0]['photos'],ctx,jobs[0]['task'],True)
   return Path(__file__),'Owner R02 closed three-slot contract verifier R01','NOT_APPLICABLE_VERIFIED' if kind=='prdprefill' else 'PASS',dict(contract_sha256=sha(contract),owner_sha256=sha(owner),scope='M02_T01/MOCK_TEST/no_PRD/three_slots_only')
 session=ContractSession(profile,plan,powershell=pwsh,b02_auditor=project/'02_代码骨架/tools/b02_m02_stage1.py')
 receipts=[session.issue(k) for k in KINDS];accepted=[session.accept(r,profile,plan) for r in receipts]
 satisfied={KINDS[o['kind']] for o in accepted if o['native_result']=='PASS' or (o['kind']=='prdprefill' and o['native_result']=='NOT_APPLICABLE_VERIFIED')}
 unresolved=[x.code for x in plan.blockers if x.code not in satisfied]
 new_profile=ReceiptProfileR01(profile,_freeze({o['kind']:o for o in accepted}),tuple(plan.blockers),tuple(x for x in plan.blockers if x.code not in satisfied))
 scoped_plan=ReceiptTaskPlanR01(plan,new_profile,not unresolved,'TEST_ONLY_CONDITIONS_MET' if not unresolved else 'BLOCKED')
 need(not scoped_plan.production_authorized and scoped_plan.approval_status=='NOT_AUTHORIZED','PRODUCTION_GATE_CHANGED')
 save(out/'gate.json',dict(transport='Unchanged R01 live receipt registration/acceptance',policy='Owner R02 contract R01',observations=accepted,unresolved=unresolved,base_status=plan.status,original_blockers=[x.code for x in plan.blockers],execution_ready=not unresolved,scope_status='TEST_ONLY_CONDITIONS_MET' if not unresolved else 'BLOCKED',production_authorized=False,contract_sha256=sha(contract),owner_sha256=sha(owner)))
 for r in receipts:save(local/'receipts'/(r.document['kind']+'.json'),r.export())
 need(not unresolved,'EXECUTION_GATE_BLOCKED')
 compiler=module('b023_original_compiler',root/'engine/compile_task.py')
 calls=[];phase='PRE'
 def trace(frame,event,arg):
  if event=='call' and frame.f_code.co_name in ('compile_task','prepare','prd_source'):
   calls.append(dict(phase=phase,function=frame.f_code.co_name,source_sha256=sha(frame.f_code.co_filename)))
 sys.setprofile(trace)
 pre=[]
 for i in (1,2,3):
  for r in receipts:session.accept(r,profile,plan)
  output=compiler.compile_task(MOD,root/f'{prefix}/inputs/{i}.json',local/f'PRE_{i}',technical=True,stage='pre')
  pre.append(dict(input_sha256=sha(root/f'{prefix}/inputs/{i}.json'),receipt=read(output.parent/'preflight.json'),receipt_sha256=sha(output.parent/'preflight.json')))
 save(out/'PRE.json',pre)
 phase='POST'
 for r in receipts:session.accept(r,profile,plan)
 post=compiler.compile_task(MOD,postfile,local/'POST',technical=True,stage='post')
 svg=post.parent/'composite.svg';ET.parse(svg);save(out/'POST.json',dict(receipt=read(post.parent/'post.json'),receipt_sha256=sha(post.parent/'post.json'),SVG_sha256=sha(svg)))
 sys.setprofile(None);need(not any(c['function']=='prd_source' for c in calls),'UNEXPECTED_PRD_CONSUMPTION');save(out/'native_calls.json',calls)
 # Render via the existing installed browser, never a model.
 edge=Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
 render=dict(status='BLOCKED_RENDERER_NOT_FOUND',SVG_sha256=sha(svg))
 renderer=project/'03_交付产物/B02_3_M02/local/render_deps_R01/node_modules/@resvg/resvg-js'
 if renderer.is_dir():
  dest=local/'POST/output.png'
  js="const fs=require('fs');const {Resvg}=require(process.argv[1]);fs.writeFileSync(process.argv[3],new Resvg(fs.readFileSync(process.argv[2]),{font:{loadSystemFonts:true}}).render().asPng());"
  proc=subprocess.run(['node','-e',js,str(renderer),str(svg),str(dest)],capture_output=True,timeout=60)
  need(proc.returncode==0,'SVG_RENDERER_FAILED')
  with Image.open(dest) as im:
   im.load();need(im.size==(int(float(ET.parse(svg).getroot().get('width'))),int(float(ET.parse(svg).getroot().get('height')))),'PNG_DIMENSIONS')
   pixels=[im.convert('RGB').getpixel((int(float(nodes[o].get('x'))+float(nodes[o].get('width'))/2),int(float(nodes[o].get('y'))+float(nodes[o].get('height'))/2))) for o in OBJS]
   need(pixels==[(205,225,245),(225,245,205),(245,205,225)],'RENDERED_PHOTO_PANELS_MISSING')
  render=dict(status='PASS_TECHNICAL_RENDER_ONLY',renderer='resvg 2.6.2',PNG_sha256=sha(dest),SVG_sha256=sha(svg),three_slot_center_pixels=pixels)
 if render['status'].startswith('BLOCKED') and edge.is_file():
  dest=local/'POST/output.png';size=ET.parse(svg).getroot();w=int(float(size.get('width')));h=int(float(size.get('height')))
  proc=subprocess.run([str(edge),'--headless','--disable-gpu','--no-first-run','--disable-background-networking','--hide-scrollbars',f'--user-data-dir={local/"render_profile"}',f'--screenshot={dest}',f'--window-size={w},{h}',svg.as_uri()],capture_output=True,timeout=90)
  if dest.is_file():
   with Image.open(dest) as im:im.load();need(im.size==(w,h),'PNG_SIZE_MISMATCH')
   render=dict(status='PASS_TECHNICAL_RENDER_ONLY',PNG_sha256=sha(dest),SVG_sha256=sha(svg),dimensions=[w,h])
 save(out/'render.json',render)
 negative=[]
 for name,mutate in [('unknown',lambda d:d['PRE'][0].update(extra=True)),('missing',lambda d:d['PRE'][0]['task'].pop('task_id')),('null',lambda d:d['PRE'][0]['task'].update(task_id=None)),('type',lambda d:d['PRE'][0]['task'].update(is_mock='true')),('authorization',lambda d:d['PRE'][0].update(approval_instructions=[{}])),('production',lambda d:d['documents'][prefix+'/post/1/execution.json'].update(production_authorized=True)),('PRD',lambda d:d['PRE'][0].update(prd_field='ILLEGAL'))]:
  altered=copy.deepcopy(packet);mutate(altered);blocked=False
  try:validate(altered)
  except ValueError:blocked=True
  negative.append(dict(case=name,blocked=blocked))
 def native_negative(name,fn):
  try:fn();negative.append(dict(case=name,blocked=False))
  except ValueError as e:negative.append(dict(case=name,blocked=True,reason=str(e)))
 selected_manifest=root/(prefix+'/manifest.json')
 def native_post(photos,mp=selected_manifest):return guard.prepare(MOD,photos,jobs[0]['request'],jobs[0]['task'],manifest_path=mp,technical=True,stage='post')
 photos=postjobs[0]['photos'];missing=copy.deepcopy(photos);missing.pop(OBJS[2]);native_negative('native_missing_photo',lambda:native_post(missing))
 wrong=copy.deepcopy(photos);wrong[OBJS[0]]=photos[OBJS[1]];native_negative('native_wrong_binding',lambda:native_post(wrong))
 stale=copy.deepcopy(photos);stale[OBJS[0]]['execution_records']=dict(stale[OBJS[0]]['execution_records'],sha256='0'*64);native_negative('native_stale_receipt',lambda:native_post(stale))
 wrongmanifest=read(selected_manifest);wrongmanifest['templates'][MOD]['version']='INVALID_VERSION';save(local/'negative/wrong_manifest.json',wrongmanifest)
 native_negative('native_wrong_template',lambda:native_post(photos,local/'negative/wrong_manifest.json'))
 ctx=guard.task_context(read(selected_manifest),True);badctx=copy.deepcopy(ctx);u=badctx['binding']['photo_uses'][MOD][OBJS[0]]
 q=read(u['reviews'][0]['source']['path']);q['photography_quality']='BLOCKED';save(local/'negative/bad_quality.json',q);qref=dict(path=str(local/'negative/bad_quality.json'),sha256=sha(local/'negative/bad_quality.json'))
 rec=read(u['execution_records']['path']);rec['quality_review']=qref;save(local/'negative/bad_execution.json',rec);eref=dict(path=str(local/'negative/bad_execution.json'),sha256=sha(local/'negative/bad_execution.json'))
 u['execution_records']=eref
 for rr in u['reviews']:rr['source']=qref
 badphoto=dict(photos[OBJS[0]],execution_records=eref)
 native_negative('native_quality_failed',lambda:guard.check_commercial_photos(MOD,{OBJS[0]:badphoto},badctx,jobs[0]['task'],True))
 short=ContractSession(profile,plan,powershell=pwsh,b02_auditor=project/'02_代码骨架/tools/b02_m02_stage1.py',ttl_seconds=.01)
 expired=short.issue('output');time.sleep(.03)
 native_negative('expired_live_receipt',lambda:short.accept(expired,profile,plan))
 need(all(x['blocked'] for x in negative),'NEGATIVE_TEST_NOT_BLOCKED')
 save(out/'negative.json',negative)
 for p,s in baseline.items():need(sha(p)==s,'HISTORICAL_DATA_CHANGED')
 save(out/'quality.json',quality)
 return dict(PRE=len(pre),POST=1,render=render['status'],production_authorized=False)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--project',required=True);p.add_argument('--output',required=True);p.add_argument('--powershell',required=True);a=p.parse_args();print(json.dumps(run(a.project,a.output,a.powershell)))
