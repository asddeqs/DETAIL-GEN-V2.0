"""Prepare only new M02 REAL_TASK read-only candidates. Reuses B03.1 originals by alias."""
import argparse,csv,hashlib,io,json,sys,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from ecommerce_visual.production.detail.m02_real_candidate_r01 import geometry

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text('utf-8-sig'))
def save(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8',newline='\n') as f:json.dump(v,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
def obj(**properties):return dict(type='object',properties=properties,required=list(properties),additionalProperties=False)
def arr(t,n=None):return dict(type='array',items=t,**(dict(minItems=n,maxItems=n) if n is not None else {}))
def const(v):return dict(const=v)
def schema():
 string=dict(type='string',minLength=1);nil=dict(type='null');boolean=dict(type='boolean');number=dict(type='number');box=arr(number,4)
 ref=obj(root=dict(enum=['B031_PUBLIC','B031_ORIGINAL','B032_DATA','TEMPLATES','B032_CONTRACT']),path=string,sha256=dict(type='string',pattern='^[a-f0-9]{64}$'))
 ident=obj(product_id=const('TMT_WARM_KNEE'),sku_id=nil,task_id=string,run_id=string,group_id=string,module_id=const('M02_T01'))
 asset=obj(asset_id=dict(type=['string','null']),source=ref,role=string,allowed_use=const('HISTORICAL_SCOPE_EVALUATION_ONLY'),permission_for_new_execution=const('UNVERIFIED_NOT_TRANSFERRED'))
 fixed=obj(asset_id=string,source=ref,role=string,permission_source=ref,allowed_use=const('EXISTING_FIXED_PRODUCT_TEST_REFERENCE_ONLY'))
 geom=obj(image_box=box,clip_id=string,clip_box=box,preserve_aspect_ratio=const('xMidYMid slice'),text_exclusion=box,safe_region=box,safe_region_excludes=arr(box,1),text_bbox_source=ref,text_metrics_status=const('HISTORICAL_PINNED_NOT_RERENDERED'),safe_area_status=const('CANDIDATE_NOT_APPROVED'))
 projection=obj(identity=ident,photo_id=dict(enum=['scene-photo-1','scene-photo-2','scene-photo-3']),task_ref=ref,template_ref=ref,geometry=geom)
 photo=obj(photo_id=string,sequence=dict(type='integer',minimum=1,maximum=3),history_input=ref,history_review=ref,scene_id=string,activity=string,actual_references=arr(asset,5),request_ref=nil,execution_records=nil,output_image=nil)
 task=obj(contract_id=const('M02_REAL_TASK_READ_ONLY_CONTRACT_R01_CANDIDATE'),mode=const('REAL_TASK'),scope=const('READ_ONLY_CANDIDATE'),identity=ident,primary_color=const('黑色'),specification_fields=const({}),approval_instructions=const([]),production_authorized=const(False),execution_allowed=const(False),photos=arr(photo,3))
 field=obj(target=string,source=ref,json_pointer=string,source_type=dict(enum=['JSON_MASTER','JSON_STRUCTURE','OWNER_OVERRIDE']),stages=arr(dict(enum=['STRUCTURE_PREPARATION','PRE_PLANNED','POST_PLANNED']),3))
 lineage=obj(identity=ident,fields=arr(field,5),prd_sources=const([]),stage_status=obj(STRUCTURE_PREPARATION=const('DECLARED_JSON_SOURCES_READ_ONLY'),PRE=const('NOT_EXECUTED_APPLICABILITY_UNVERIFIED'),POST=const('NOT_EXECUTED_APPLICABILITY_UNVERIFIED')),applicability=const('UNVERIFIED_FOR_REAL_EXECUTION'),not_applicable_verified=const(False))
 review=obj(photo_id=string,check=dict(enum=['PRODUCT_FIDELITY','PHOTOGRAPHY_QUALITY','facts','reference_roles','copy_separation','image_geometry']),task_ref=ref,template_ref=ref,status=const('PENDING_NEW_REAL_TASK_EVIDENCE'),evidence_ref=nil,reviewer=nil,output_image_sha256=nil,scope=const('PREPARATION_ONLY'))
 binding=obj(identity=ident,task_ref=ref,product_master=ref,fixed_test_permission=ref,selector=ref,override=ref,b031_source_index=ref,b031_history_index=ref,fixed_reference_catalog=arr(fixed,4),projections=arr(ref,3),lineage=ref,reviews=ref)
 manifest=obj(identity=ident,binding_ref=ref,template_ref=ref,contract_ref=ref,template_status=const('HISTORICAL_R06_CANDIDATE_NOT_CONFIRMED_FOR_EXECUTION'),production_authorized=const(False),execution_allowed=const(False))
 return dict(**{'$schema':'https://json-schema.org/draft/2020-12/schema','$id':'urn:detail-gen:m02:real-task-read-only:r01:candidate'},**obj(task=task,binding=binding,manifest=manifest,projections=arr(projection,3),lineage=lineage,reviews=arr(review,18)))

def run(b031,archive,out):
 b031=Path(b031).resolve();out=Path(out).resolve()
 if out.exists():raise ValueError('NEW_OUTPUT_REQUIRED')
 out.mkdir(parents=True);(out/'local/templates').mkdir(parents=True)
 records=read(b031/'sources.json')['records'];byid={r['source_id']:r for r in records}
 def src(sid):
  r=byid[sid];p=b031/'local'/r['archive_alias']/r['member']
  if sha(p)!=r['actual_sha256']:raise ValueError('B031_SOURCE_CHANGED')
  return dict(root='B031_ORIGINAL',path=r['archive_alias']+'/'+r['member'],sha256=r['actual_sha256'])
 def public(n):return dict(root='B031_PUBLIC',path=n,sha256=sha(b031/n))
 def data(n):return dict(root='B032_DATA',path=n,sha256=sha(out/'data'/n))
 templates=[]
 with zipfile.ZipFile(archive) as z:
  rows=list(csv.DictReader(io.StringIO(z.read('manifests/07_完整SHA清单_R01.csv').decode('utf-8-sig'))))
  tails=[('R06.svg','M02-T01_三场景测试_R06/M02_T01_R06候选.svg'),('R04_blank.svg','M02-T01_SVG设计还原_R04/空白模板.svg'),('R06_text_bbox.json','M02-T01_三场景测试_R06/实际文字BBox.json')]
  for filename,tail in tails:
   row=next(r for r in rows if r['package_relative_path'].endswith(tail));b=z.read(row['package_relative_path'])
   if row['copy_status']!='EXACT_COPY' or hashlib.sha256(b).hexdigest()!=row['sha256'] or row['sha256']!=row['package_sha256'] or len(b)!=int(row['bytes']):raise ValueError('TEMPLATE_ORIGINAL_MISMATCH')
   p=out/'local/templates'/filename
   with p.open('xb') as f:f.write(b)
   templates.append(dict(file=filename,archive=Path(archive).name,member=row['package_relative_path'],sha256=row['sha256'],bytes=len(b),role='HISTORICAL_CANDIDATE_READ_ONLY_NOT_EXECUTION_APPROVAL'))
 save(out/'template_sources.json',templates)
 template=dict(root='TEMPLATES',path='R06.svg',sha256=sha(out/'local/templates/R06.svg'));bbox=dict(root='TEMPLATES',path='R06_text_bbox.json',sha256=sha(out/'local/templates/R06_text_bbox.json'))
 contract=out/'M02_REAL_TASK_READ_ONLY_CONTRACT_R01_CANDIDATE.schema.json';save(contract,schema());contract_ref=dict(root='B032_CONTRACT',path=contract.name,sha256=sha(contract))
 identity=dict(product_id='TMT_WARM_KNEE',sku_id=None,task_id='TMT_M02_B032_CANDIDATE_R01',run_id='B032_READ_ONLY_RUN_R01',group_id='TMT_M02_B032_READ_ONLY_GROUP_R01',module_id='M02_T01')
 old=read(b031/'three_slot_binding_candidates.json');photos=[]
 for i,s in enumerate(old,1):
  original=read(b031/'local'/byid[s['latest_observed_source_id']]['archive_alias']/byid[s['latest_observed_source_id']]['member'])
  photos.append(dict(photo_id=s['photo_id'],sequence=i,history_input=src(s['latest_observed_source_id']),history_review=src(s['historical_review_source_id']),scene_id=original['scene_binding']['scene_id'],activity=original['scene_binding']['activity'],actual_references=[dict(asset_id=r['asset_id'],source=src(r['source_id']),role=r['role'],allowed_use='HISTORICAL_SCOPE_EVALUATION_ONLY',permission_for_new_execution='UNVERIFIED_NOT_TRANSFERRED') for r in s['historical_references']],request_ref=None,execution_records=None,output_image=None))
 task=dict(contract_id='M02_REAL_TASK_READ_ONLY_CONTRACT_R01_CANDIDATE',mode='REAL_TASK',scope='READ_ONLY_CANDIDATE',identity=identity,primary_color='黑色',specification_fields={},approval_instructions=[],production_authorized=False,execution_allowed=False,photos=photos);save(out/'data/task.json',task)
 projections=[]
 for p in photos:
  g=geometry(out/'local/templates/R06.svg',out/'local/templates/R06_text_bbox.json',p['photo_id']);g['text_bbox_source']=bbox
  n='projection_'+p['photo_id']+'.json';save(out/'data'/n,dict(identity=identity,photo_id=p['photo_id'],task_ref=data('task.json'),template_ref=template,geometry=g));projections.append(data(n))
 fields=[]
 for target,sid,pointer,kind in [('identity.product_id','S001','/product_id','JSON_MASTER'),('identity.sku_id','S001','/sku_id','JSON_MASTER'),('primary_color','S001','/primary_color','JSON_MASTER'),('structure_rules','S003','/rules','JSON_STRUCTURE'),('silicone_location','S004','/rule','OWNER_OVERRIDE')]:fields.append(dict(target=target,source=src(sid),json_pointer=pointer,source_type=kind,stages=['STRUCTURE_PREPARATION','PRE_PLANNED','POST_PLANNED']))
 save(out/'data/prd_lineage.json',dict(identity=identity,fields=fields,prd_sources=[],stage_status=dict(STRUCTURE_PREPARATION='DECLARED_JSON_SOURCES_READ_ONLY',PRE='NOT_EXECUTED_APPLICABILITY_UNVERIFIED',POST='NOT_EXECUTED_APPLICABILITY_UNVERIFIED'),applicability='UNVERIFIED_FOR_REAL_EXECUTION',not_applicable_verified=False))
 reviews=[dict(photo_id=p['photo_id'],check=k,task_ref=data('task.json'),template_ref=template,status='PENDING_NEW_REAL_TASK_EVIDENCE',evidence_ref=None,reviewer=None,output_image_sha256=None,scope='PREPARATION_ONLY') for p in photos for k in ['PRODUCT_FIDELITY','PHOTOGRAPHY_QUALITY','facts','reference_roles','copy_separation','image_geometry']];save(out/'data/review_todos.json',reviews)
 fixed=[dict(asset_id=p['asset_id'],source=src(p['source_id']),role=p['role'],permission_source=src('S002'),allowed_use='EXISTING_FIXED_PRODUCT_TEST_REFERENCE_ONLY') for p in read(b031/'real_photo_index.json')]
 save(out/'data/binding.json',dict(identity=identity,task_ref=data('task.json'),product_master=src('S001'),fixed_test_permission=src('S002'),selector=src('S003'),override=src('S004'),b031_source_index=public('sources.json'),b031_history_index=public('three_slot_binding_candidates.json'),fixed_reference_catalog=fixed,projections=projections,lineage=data('prd_lineage.json'),reviews=data('review_todos.json')))
 save(out/'data/manifest.json',dict(identity=identity,binding_ref=data('binding.json'),template_ref=template,contract_ref=contract_ref,template_status='HISTORICAL_R06_CANDIDATE_NOT_CONFIRMED_FOR_EXECUTION',production_authorized=False,execution_allowed=False))
 save(out/'data/packet.json',dict(contract_id=task['contract_id'],task=data('task.json'),binding=data('binding.json'),manifest=data('manifest.json')))
 save(out/'local/device.json',dict(roots=dict(B031_PUBLIC=str(b031),B031_ORIGINAL=str(b031/'local'),B032_DATA=str(out/'data'),TEMPLATES=str(out/'local/templates'),B032_CONTRACT=str(out)),packet=str(out/'data/packet.json')))
 print('CREATED_READ_ONLY_CANDIDATE; no native execution, requests or approvals')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--b031',required=True);p.add_argument('--archive',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.b031,a.archive,a.out)
