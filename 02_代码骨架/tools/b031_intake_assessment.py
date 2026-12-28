"""B03.1 read-only M02 intake assessment; never creates executable tasks or approvals."""
import argparse,csv,hashlib,io,json,platform,sys,zipfile
from pathlib import Path
from datetime import datetime,timezone
from PIL import Image

def digest(b): return hashlib.sha256(b).hexdigest()
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf-8',newline='\n') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def verify_member(blob,row):
 actual=digest(blob)
 if actual!=row['package_sha256'] or len(blob)!=int(row['package_bytes']):raise ValueError('PACKAGE_INTEGRITY_MISMATCH')
 exact=row['copy_status']=='EXACT_COPY' and actual==row['sha256'] and len(blob)==int(row['bytes'])
 return dict(actual_sha256=actual,bytes=len(blob),original_sha256=row['sha256'],original_bytes=int(row['bytes']),copy_status=row['copy_status'],exact_original=exact)
def match_reference(ref,record):
 if not record['exact_original'] or ref['sha256']!=record['actual_sha256']:raise ValueError('ORIGINAL_REFERENCE_MISMATCH')
 return True

def check_identity(master,lock,selector):
 if not (master['product_id']==lock['product_id']==selector['product_id'] and master.get('sku_id')==lock.get('sku_id')):raise ValueError('PRODUCT_OR_SKU_IDENTITY_MISMATCH')
 return True

def run(priority,history,evidence,out):
 out=Path(out).resolve();evidence=Path(evidence).resolve()
 if out.exists() and any(x.name!='local' for x in out.iterdir()):raise ValueError('NEW_OUTPUT_REQUIRED')
 out.mkdir(parents=True,exist_ok=True); local=out/'local';local.mkdir(exist_ok=True)
 records=[];docs={};index={}
 with zipfile.ZipFile(priority) as p,zipfile.ZipFile(history) as h:
  archives={'PRIORITY':p,'HISTORY':h}
  manifests={k:{r['package_relative_path']:r for r in csv.DictReader(io.StringIO(z.read('manifests/07_完整SHA清单_R01.csv').decode('utf-8-sig')))} for k,z in archives.items()}
  def take(k,n):
   key=(k,n)
   if key in index:return index[key],docs[key]
   z=archives[k];b=z.read(n);row=manifests[k][n];r=dict(source_id='S%03d'%(len(records)+1),archive_alias=k,member=n,source_root=row['source_root'],source_relative_path=row['relative_path'],**verify_member(b,row));records.append(r);index[key]=r
   target=local/k/n
   if not target.resolve().is_relative_to(local.resolve()):raise ValueError('ARCHIVE_PATH_ESCAPE')
   target.parent.mkdir(parents=True,exist_ok=True)
   if target.exists():
    if digest(target.read_bytes())!=digest(b):raise ValueError('EXISTING_LOCAL_COPY_CONFLICT')
   else:
    with target.open('xb') as f:f.write(b)
   v=json.loads(b.decode('utf-8-sig')) if n.endswith('.json') else None;docs[key]=v
   return r,v
  base='assets/V1_DATA/03-商品资料/TMT保暖护膝/'
  master_r,master=take('PRIORITY',base+'01_商品主档/product.json')
  lock_r,lock=take('PRIORITY','assets/V1_DATA/11-全局前置约束/12_固定测试产品.json')
  selector_r,selector=take('PRIORITY',base+'06_产品视觉约束/current/TMT_DETAIL_STRUCTURE_R01.json')
  override_r,override=take('PRIORITY',base+'06_产品视觉约束/overrides/SILICONE_UPPER_CUFF_R01.json')
  for n in ['04_规格与功能资料/商品规格.md','04_规格与功能资料/商品功能说明.md']:take('PRIORITY',base+n)
  release_n='portable_review/V1_DATA/'+selector['baseline_release']['relative_path'];release_r,release=take('PRIORITY',release_n)
  registry_r,registry=take('PRIORITY','portable_review/V1_DATA/03-商品资料/TMT保暖护膝/05_素材索引/asset_manifest.json')
  check_identity(master,lock,selector)
  if not all(r['exact_original'] for r in [master_r,lock_r,selector_r,override_r]):raise ValueError('AUTHORITY_NOT_ORIGINAL')
  links=[]
  for name,ref,r in [('lock.product_master',lock['product_master'],master_r),('lock.effective_structure',lock['effective_structure'],selector_r),('lock.mandatory_override',lock['mandatory_override'],override_r)]:
   links.append(dict(edge=name,source_id=r['source_id'],status='EXACT_SHA_MATCH' if match_reference(ref,r) else 'BLOCKED'))
  photos=[]
  for ref in lock['references']:
   r,_=take('PRIORITY','assets/V1_DATA/'+ref['relative_path']);match_reference(ref,r)
   with Image.open(io.BytesIO(p.read(r['member']))) as im:im.verify()
   with Image.open(io.BytesIO(p.read(r['member']))) as im:size=list(im.size);mode=im.mode
   photos.append(dict(source_id=r['source_id'],asset_id=ref['asset_id'],relative_path=ref['relative_path'],sha256=r['actual_sha256'],bytes=r['bytes'],dimensions=size,mode=mode,role=ref['role'],permission_source_id=lock_r['source_id'],permission_scope='EXISTING_FIXED_PRODUCT_TEST_ONLY',production_authorized=False,image_integrity='DECODED_NOT_PRODUCT_APPROVAL'))
   links.append(dict(edge='lock.references.'+ref['asset_id'],source_id=r['source_id'],status='EXACT_SHA_MATCH'))
  for name,ref in selector['structure_references'].items():
   r=next(r for r in records if r['source_relative_path']==ref['relative_path']);match_reference(ref,r);links.append(dict(edge='selector.'+name,source_id=r['source_id'],status='EXACT_SHA_MATCH'))
  links.append(dict(edge='selector.baseline_release',source_id=release_r['source_id'],status='BLOCKED_DERIVATIVE_NOT_ORIGINAL',required_sha256=selector['baseline_release']['sha256']))
  hist_root='04-排版布局组合/01-白底布局模板/M02-M03-M04_四套模板联合交付/M02-T01_三场景测试_R06/'
  slots=[]
  for i,letter in enumerate('ABC',1):
   card_root='portable_review/DETAIL_V1/03-商品生产任务/02-模块任务配置/TMT_WARM_KNEE_摄影双体系接入_R01/M02_T01_scene-photo-%d/'%i
   card_r,card=take('HISTORY',card_root+'L3摄影任务卡.json');refs_r,refs=take('HISTORY',card_root+'references_候选.json')
   input_r,job=take('HISTORY','assets/DETAIL_V1/'+hist_root+letter+'/输入.json')
   if job['product_id']!=master['product_id']:raise ValueError('HISTORICAL_TASK_PRODUCT_MISMATCH')
   review_r,review=take('HISTORY','assets/DETAIL_V1/'+hist_root+letter+'/最终初审.json')
   actual_r,actual=take('HISTORY','portable_review/DETAIL_V1/'+hist_root+letter+'/实际参考顺序与SHA.json')
   frozen_r,frozen=take('HISTORY','assets/DETAIL_V1/'+hist_root+letter+'/冻结快照.json')
   historical_refs=[{k:r.get(k) for k in ['order','asset_id','sha256','role','actual_passed']} for r in actual]
   # Resolve historical reference bytes by SHA in the archive manifest, without scanning unrelated files.
   for item in historical_refs:
    candidates=[(n,row) for n,row in manifests['HISTORY'].items() if row['sha256']==item['sha256'] and row['copy_status']=='EXACT_COPY']
    if candidates:
     n,row=candidates[0];rr,_=take('HISTORY',n);item.update(source_id=rr['source_id'],integrity='EXACT_COPY_SHA_VERIFIED')
    else:item['integrity']='NO_EXACT_COPY_IN_HISTORY_MANIFEST'
    item['permission_for_new_task']='NOT_TRANSFERRED'
   slots.append(dict(photo_id='scene-photo-%d'%i,module_id='M02_T01',product_id=master['product_id'],sku_id=master['sku_id'],candidate_task_id='B031_TMT_M02_INTAKE_R01',candidate_only=True,production_authorized=False,
    latest_observed_source_id=input_r['source_id'],latest_observed_task_id=job['task_id'],latest_observed_scene=job['scene_binding']['scene_id'],historical_review_source_id=review_r['source_id'],historical_result=review['result'],historical_human_review=review['human_review'],historical_references_source_id=actual_r['source_id'],historical_references=historical_refs,
    early_candidate_source_id=card_r['source_id'],early_candidate_pending=card['pending'],early_template_sha256=card['geometry']['svg_sha256'],geometry_candidate=card['geometry']['geometry'],geometry_status='HISTORICAL_CANDIDATE_NOT_NEW_TEMPLATE_APPROVAL',
    minimum_fixed_test_reference_set=[dict(asset_id=x['asset_id'],source_id=x['source_id'],sha256=x['sha256'],role=x['role']) for x in photos],reference_set_status='PROPOSAL_NOT_EXECUTABLE_DOES_NOT_REPLACE_R06_SELECTION',
    target_template=dict(identity='M02_T01_TEST_TEMPLATE.svg',sha256='e52ee186bfb1078ef6c4bfed231177f4742030fba65f99e002f8721e0e0581c6',use='B023_TEST_EXECUTION_BASELINE_ONLY',new_real_task_approval='PENDING'),
    post_plan=dict(status='NOT_EXECUTED',image=None,request_ref=None,execution_records=None,purpose='M02_T01/'+str(i)+'/COMPOSITE_ONLY_AFTER_NEW_TASK_BINDING_AND_REVIEWS',required_identity=['product_id','sku_id','task_id','run_id','group_id','module_id','photo_object_id','request_ref','image_sha256','template_sha256'],reuse_synthetic=False),
    task_binding_manifest=dict(status='BLOCKED_REAL_CONTRACT_NOT_CREATED',identity_conflicts_in_observed_product_ids=False,binding=None,manifest=None)))
  # Pin manifests, not multi-GB archive hashes. Selected uncompressed members are verified above.
  archive_index=[dict(alias=k,file_name=Path(path).name,bytes=Path(path).stat().st_size,manifest_sha256=digest(archives[k].read('manifests/07_完整SHA清单_R01.csv')),coverage='SELECTED_MEMBERS_ONLY_NOT_WHOLE_ARCHIVE_AUDIT') for k,path in [('PRIORITY',priority),('HISTORY',history)]]
 code=[]
 for rel in ['02_代码骨架/src/ecommerce_visual/adapters/legacy/detail/adapter.py','02_代码骨架/src/ecommerce_visual/adapters/legacy/detail/native_read_bridge.py','02_代码骨架/src/ecommerce_visual/production/detail/runtime_profile.py','02_代码骨架/src/ecommerce_visual/production/detail/receipt_integration_r01.py','02_代码骨架/tools/b023_execution.py','03_交付产物/B02_3_M02/M02_THREE_SLOT_TEST_ONLY_CONTRACT_R01.schema.json']:
  code.append(dict(path=rel,sha256=digest((evidence/rel).read_bytes()),reuse='READ_ONLY_COMPATIBILITY_REVIEW_NO_EXECUTION'))
 native_root=evidence/'03_交付产物/B02_3_M02/local/run_R07/local/runtime/runtime_v1';locks=json.loads((evidence/'03_交付产物/B02_3_M02/source_locks.json').read_text('utf-8-sig'))['core_files']
 native=[]
 for name in ['compile_task.py','m02_m04_prepare.py','m01_data_R02.py','m01_photography_R02.py','scene_gate.py','registry_schema_check.ps1','prd_field_reader.ps1','PrdPrefill.Common.ps1']:
  rel='engine/'+name;p=native_root/rel;actual=digest(p.read_bytes());native.append(dict(path_alias='B023_RUN_R07_RUNTIME/'+rel,sha256=actual,b023_pin=locks[rel],match=actual==locks[rel]))
  if actual!=locks[rel]:raise ValueError('NATIVE_SOURCE_PIN_MISMATCH')
 facts=dict(product_id=master['product_id'],product_master_source_id=master_r['source_id'],sku_id=master['sku_id'],master_status=master['product_status'],same_product_relationship=master['same_product_relationship'],primary_color=master['primary_color'],specifications=master['product_specifications'],function_claims=master['product_facts']['function_claims'],test_lock_source_id=lock_r['source_id'],test_lock_status=lock['status'],structure_rules=selector['rules'],override_source_id=override_r['source_id'],prd=dict(status='UNVERIFIED_FOR_REAL_M02',source_ref=None,reason='No real M02 PRD field/source mapping in assessed master, fixed lock or historical simplified input. No no-PRD exemption issued. Historical MCS PRDs are not DETAIL approval.'),production_authorized=False)
 qa=[]
 for slot in slots:
  for kind in ['PRODUCT_FIDELITY','PHOTOGRAPHY_QUALITY','facts','reference_roles','copy_separation','image_geometry']:
   qa.append(dict(photo_id=slot['photo_id'],check=kind,status='PENDING_NEW_REAL_TASK_EVIDENCE',source_product_sha256=master_r['actual_sha256'],source_selector_sha256=selector_r['actual_sha256'],reference_sha256=[x['sha256'] for x in photos],task_sha256=None,binding_sha256=None,manifest_sha256=None,image_sha256=None,template_sha256=slot['target_template']['sha256'],reviewer=None,evidence_ref=None,production_authorized=False,synthetic_result_inherited=False))
 write(out/'sources.json',dict(archives=archive_index,records=records));write(out/'source_relations.json',links);write(out/'product_facts.json',facts);write(out/'real_photo_index.json',photos);write(out/'three_slot_binding_candidates.json',slots);write(out/'review_readiness.json',qa);write(out/'code_native_locks.json',dict(code=code,native=native))
 write(out/'assessment_status.json',dict(batch='B03.1',version='M02_REAL_TMT_INTAKE_ASSESSMENT_R01',timestamp_utc=datetime.now(timezone.utc).isoformat(),environment=dict(python=sys.version,platform=platform.platform()),product_materials='FOUR_FIXED_TEST_REFERENCES_EXACT_AND_DECODABLE',new_real_task_contract='BLOCKED',new_real_taskplan='NOT_BUILT_UNSUPPORTED_BY_TEST_ONLY_PROFILE',native_PRE='NOT_EXECUTED',native_POST='NOT_EXECUTED',new_real_SVG='NOT_CREATED',new_real_PNG='NOT_CREATED',production_authorized=False,approval_status='NOT_AUTHORIZED',production_inputs=[],model_requests_sent=0,real_product_approvals_executed=0,source_mutation=False,original_registry='DERIVATIVE_ONLY_IN_ASSESSED_PACKAGE',original_release='DERIVATIVE_ONLY_IN_ASSESSED_PACKAGE'))
 print(json.dumps(dict(sources=len(records),photos=len(photos),slots=len(slots),pending_reviews=len(qa),exact=sum(r['exact_original'] for r in records)),ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--priority',required=True);p.add_argument('--history',required=True);p.add_argument('--evidence',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.priority,a.history,a.evidence,a.out)
