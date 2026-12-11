"""B03.3 M02 readiness only. Never calls native PRE/POST, a model or an approval API."""
import argparse,base64,hashlib,html,importlib.util,json,re,sys,time
from collections import Counter
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from ecommerce_visual.production.detail.m02_real_candidate_r01 import CandidateSession,RealCandidatePlanR01,read,need,geometry
from ecommerce_visual.production.detail.runtime_profile import _freeze

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8',newline='\n') as f:json.dump(v,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
def registry_pass(result):return result.get('valid') is True and result.get('native_valid') is True

def permission(a):
 if a is None:return 'BLOCKED_UNREGISTERED'
 if a.get('revoked') is True:return 'BLOCKED_REVOKED'
 if a.get('status') not in ('APPROVED_SCOPE','APPROVED') or a.get('usage_permission') not in ('ALLOW_SCOPE','APPROVED'):return 'BLOCKED_PERMISSION_REVIEW_REQUIRED'
 return 'TEST_SCOPE_ONLY_NOT_PRODUCTION'

@dataclass(frozen=True)
class M02ReadinessPlanR02(RealCandidatePlanR01):
 contract_id:str='M02_REAL_TASK_READINESS_R02_CANDIDATE'

class ReadinessSessionR02(CandidateSession):
 """Reuse B03.2 build/check_fresh, adding a different non-executing readiness scope."""
 def __init__(self,roots):
  self.roots={k:Path(p).resolve() for k,p in roots.items()};self.ttl=300;self._issued={}
 def _validate(self,packet):
  observed={}
  def walk(v):
   if isinstance(v,dict):
    if set(v)=={'root','path','sha256'}:
     need(v['root'] in self.roots,'ROOT_UNKNOWN');relative=Path(v['path']);need(not relative.is_absolute() and '..' not in relative.parts and ':' not in v['path'],'PATH_FORBIDDEN');p=(self.roots[v['root']]/relative).resolve();need(p.is_relative_to(self.roots[v['root']]) and p.is_file() and sha(p)==v['sha256'],'REFERENCE_SHA_MISMATCH');observed[str(p)]=v['sha256']
     if p.suffix=='.json':walk(read(p))
    else:
     for x in v.values():walk(x)
   elif isinstance(v,list):
    for x in v:walk(x)
  packet=Path(packet).resolve();need(packet.is_relative_to(self.roots['B033_DATA']),'PACKET_ROOT_INVALID');env=read(packet);observed[str(packet)]=sha(packet);walk(env)
  task=read(self.roots['B033_DATA']/env['task']['path']);binding=read(self.roots['B033_DATA']/env['binding']['path']);manifest=read(self.roots['B033_DATA']/env['manifest']['path'])
  need(set(env)=={'contract_id','task','binding','manifest'} and env['contract_id']=='M02_REAL_TASK_READINESS_R02_CANDIDATE','CONTRACT_ID_MISMATCH')
  need(task['identity']==binding['identity']==manifest['identity'] and task['identity']['product_id']=='TMT_WARM_KNEE' and task['identity']['sku_id'] is None and task['identity']['module_id']=='M02_T01','TASK_IDENTITY_MISMATCH')
  need(binding['task_ref']==env['task'] and manifest['binding_ref']==env['binding'],'TASK_BINDING_MANIFEST_MISMATCH');need(task['production_authorized'] is False and task['execution_allowed'] is False,'PERMISSION_FORBIDDEN')
  need([p['photo_id'] for p in task['photos']]==['scene-photo-1','scene-photo-2','scene-photo-3'],'PHOTO_ORDER_MISMATCH')
  # No cached PASS imports or execution permit: recompute the actual unresolved conditions.
  regpath=self.roots['B033_LOCAL']/'registry_native_result.json';observed[str(regpath)]=sha(regpath);reg=read(regpath);route=read(self.roots['ROUTE_READBACK']/'当前显式任务执行入口_GLOBAL_R01.json')
  blockers=[]
  if not registry_pass(reg):blockers.append('V1_REAL_REGISTRY_NATIVE_INVALID')
  if route['asset_source']['registry_ref']['sha256']!=manifest['registry_ref']['sha256']:
   previous=self.roots['ROUTE_REGISTRY_SNAPSHOT']/'asset_registry.json';need(sha(previous)==route['asset_source']['registry_ref']['sha256'],'HISTORICAL_REGISTRY_PIN_MISMATCH');observed[str(previous)]=sha(previous)
   sys.path.insert(0,str(self.roots['NATIVE']/'engine'));import m02_m04_prepare as native_guard
   observed[str(Path(native_guard.__file__).resolve())]=sha(native_guard.__file__)
   before=read(previous);after=read(self.roots['V1_ORIGINAL']/'02-全局资产与数据/02-统一资产索引/asset_registry.json');left={r['asset_id']:r for r in before['assets']};right={r['asset_id']:r for r in after['assets']}
   ids={r['asset_id'] for p in task['photos'] for r in p['references'] if r['asset_id']}|{r['asset_id'] for r in binding['fixed_reference_catalog']}
   equal=native_guard.registry_metadata(before)==native_guard.registry_metadata(after) and all(i in left and i in right and all(left[i].get(k)==right[i].get(k) for k in native_guard.ASSET_FIELDS) for i in ids)
   if not equal:blockers.append('ROUTE_REGISTRY_CONSUMED_DEPENDENCY_CHANGED')
  if route['production_routing']['modules']['M02_T01']['template']['sha256']!=manifest['template_ref']['sha256']:blockers.append('NATIVE_ROUTE_R04_VS_REQUESTED_R06_NOT_RELEASED')
  blockers+=['REFERENCE_RIGHTS_UNVERIFIED_FOR_NEW_TASK','PRODUCT_SEMANTIC_SAFE_AREA_UNVERIFIED','REAL_NATIVE_TASK_CONTRACT_UNVERIFIED','PRDPREFILL_REAL_PRE_POST_UNVERIFIED','REAL_REVIEWS_NOT_COMPLETE','PRODUCTION_NOT_AUTHORIZED']
  for p in [Path(__file__),Path(__file__).resolve().parents[1]/'src/ecommerce_visual/production/detail/m02_real_candidate_r01.py']:
   observed[str(p)]=sha(p)
  return M02ReadinessPlanR02('BLOCKED',_freeze(task['identity']),tuple(p['photo_id'] for p in task['photos']),_freeze(dict(scope='REAL_TASK_READ_ONLY_READINESS',registry_native_valid=registry_pass(reg),task_binding_manifest='SHA_LINKS_VALID',semantic_safe_area='UNVERIFIED',full_native_contract='UNVERIFIED',reviews='18_EVIDENCE_RECORDS_0_FULL_PASS',production_authorized=False)),_freeze(observed),tuple(blockers))

def run(recovery,b031,b032,native,out):
 recovery,b031,b032,native,out=map(lambda p:Path(p).resolve(),[recovery,b031,b032,native,out]);need(not (out/'data').exists(),'NEW_DATA_REQUIRED')
 raw=recovery/'home_r05_source_recovery_readback/关联证据/C/Users/admin';v1=recovery/'home_r05_original_inputs/整理副本-V1.0';code=raw/'Documents/ChatGPT/自动化生图/DETAIL-GEN_V2.0'
 roots=dict(B033_DATA=out/'data',B033_LOCAL=out/'local',B033_PUBLIC=out,B031_PUBLIC=b031,B031_ORIGINAL=b031/'local',B032_PUBLIC=b032,B032_TEMPLATES=b032/'local/templates',V1_ORIGINAL=v1,ROUTE_READBACK=code/'05-Codex生成执行文档/04-数据交接',ROUTE_REGISTRY_SNAPSHOT=code/'06-测试与质量审核/R04_04_S02_FINAL/candidate',V1_SCHEMA=recovery/'r06_r07_recovered/整理副本-V1.0',NATIVE=native)
 def ref(k,n):p=roots[k]/n;return dict(root=k,path=n,sha256=sha(p))
 def path(r):return roots[r['root']]/r['path']
 def data(n,v):save(out/'data'/n,v);return ref('B033_DATA',n)
 route_ref=ref('ROUTE_READBACK','当前显式任务执行入口_GLOBAL_R01.json');need(route_ref['sha256']=='4c64633d56ce337cb635e815e0d459778adbdaf8818cc45d0b95683608aa72fc','ROUTE_ORIGINAL_SHA_MISMATCH')
 registry_ref=ref('V1_ORIGINAL','02-全局资产与数据/02-统一资产索引/asset_registry.json');need(registry_ref['sha256']=='61ecf5213da3112b6348846b4a6234b09218597c5ec6dd05145a2bae6d5725c0','REGISTRY_ORIGINAL_SHA_MISMATCH')
 release_ref=ref('V1_ORIGINAL','03-商品资料/TMT保暖护膝/06_产品视觉约束/releases/TMT_DETAIL_12P_VISUAL/1.2.1/constraint.json');need(release_ref['sha256']=='a3e2395ca469fc54cadacbaca07bbfbe87ec5172c998db73dc7d2434ca0493e6','STRUCTURE_ORIGINAL_SHA_MISMATCH')
 schema_ref=ref('V1_SCHEMA','02-全局资产与数据/02-统一资产索引/asset_registry_schema.json');need(schema_ref['sha256']=='07c9bbe55f97f9a47e3ba518c49025736f3c452609af8c554be019bca3fe9d25','SCHEMA_ORIGINAL_SHA_MISMATCH')
 template_ref=ref('B032_TEMPLATES','R06.svg');need(template_ref['sha256']=='d2a473a245205032fe453128fd8187d9f264125aa6e262565fde95f44b5bd623','TEMPLATE_ORIGINAL_SHA_MISMATCH')
 record_index=read(b031/'sources.json')['records'];byid={r['source_id']:r for r in record_index}
 def original(sid):
  r=byid[sid];v=ref('B031_ORIGINAL',r['archive_alias']+'/'+r['member']);need(v['sha256']==r['actual_sha256'] and r['exact_original'],'B031_ORIGINAL_CHANGED');return v
 bm=read(b032/'data/binding.json');master=read(path(original('S001')));selector=read(path(original('S003')));override=read(path(original('S004')));need(master['product_id']==selector['product_id']==override['product_id']=='TMT_WARM_KNEE' and master.get('sku_id') is None,'PRODUCT_SKU_CONFLICT');base=read(b032/'data/task.json');registry=read(path(registry_ref));regrows=registry['assets'];route=read(path(route_ref));regresult=read(out/'local/registry_native_result.json')
 need(sha(native/'engine/registry_schema_check.ps1')=='9394bd9b0c67259e782ea8ff71fa4f831517fd63dc81d181ef79e7ef4026cc61','VALIDATOR_SHA_CHANGED')
 save(out/'authority_sources.json',dict(route=route_ref,registry=registry_ref,registry_schema=schema_ref,structure_121=release_ref,route_registry_historical_pin=route['asset_source']['registry_ref']['sha256'],current_registry_transition='UNVERIFIED_NOT_REWRITTEN',scope='Exact restored snapshots; not a claim of a live upstream release'))
 save(out/'registry_validation.json',dict(registry=registry_ref,schema=schema_ref,validator=ref('NATIVE','engine/registry_schema_check.ps1'),exit_code=0,native_valid=regresult['native_valid'],valid=regresult['valid'],error_count=len(regresult['errors']),invalid_record_count=sum(not r['valid'] for r in regresult['records']),keyword_counts=dict(Counter(e['keyword'] for e in regresult['errors'])),raw_log_sha256=sha(out/'local/registry_native_result.json'),decision='BLOCKED',note='Exit zero is not validator success; no record filtering or source edits'))
 rawdom=(out/'local/bbox_dom.txt').read_text('utf-8-sig');match=re.search(r'<pre id="result">(.*?)</pre>',rawdom,re.S);need(match is not None,'BBOX_NOT_MEASURED');measure=json.loads(html.unescape(match.group(1)));need(measure['moduleSansReady'] and measure['fontsStatus']=='loaded','FONT_NOT_LOADED')
 bbox_ref=data('text_bbox_R01.json',measure['rows']);save(out/'bbox_measurement.json',dict(template=template_ref,bbox=bbox_ref,method='Local Edge headless DOM getBBox after document.fonts.ready; no external resources',browser=measure['userAgent'],font_loaded=True,raw_dom_sha256=sha(out/'local/bbox_dom.txt'),measurement_html_sha256=sha(out/'local/bbox_measure.html'),status='REMEASURED',semantic_safe_area='UNVERIFIED_NO_NEW_TASK_IMAGE'))
 sys.path.insert(0,str(native/'engine'));import m02_m04_prepare as guard;import scene_gate
 need(sha(native/'engine/m02_m04_prepare.py')=='b7c3d3aed62c088c393b985679df6f6027a4c70b8fe69d0e538d4f87d9a24cc0','NATIVE_GUARD_CHANGED')
 need(sha(native/'engine/scene_gate.py')=='d32361051731e052dd29afdd173dfb644c8a655abb3abe726e879415b04842e4','SCENE_GATE_CHANGED')
 ident=dict(product_id='TMT_WARM_KNEE',sku_id=None,task_id='TMT_M02_B033_READINESS_R02',run_id='B033_READ_ONLY_RUN_R02',group_id='TMT_M02_B033_GROUP_R02',module_id='M02_T01');photos=[];native_calls=[];rights=[]
 for i,(p,old) in enumerate(zip(base['photos'],read(b031/'three_slot_binding_candidates.json'),strict=True),1):
  raw_input=read(path(p['history_input']));slots=guard.prompt_slots(raw_input['base_prompt']);slots_ref=data('slots_'+p['photo_id']+'.json',slots);native_calls.append(dict(function='m02_m04_prepare.prompt_slots',photo_id=p['photo_id'],input=p['history_input'],result='EIGHT_SLOTS_PARSED',output=slots_ref))
  scene_input=dict(raw_input,task_id=ident['task_id']+'_'+p['photo_id']);scene_input_ref=data('scene_input_'+p['photo_id']+'.json',scene_input)
  try:scene=scene_gate.expand(native,scene_input);scene_ref=data('scene_snapshot_'+p['photo_id']+'.json',scene);scene_status=scene['scene_preflight']
  except Exception as exc:scene_ref=data('scene_snapshot_'+p['photo_id']+'.json',dict(status='BLOCKED',reason=str(exc)));scene_status='BLOCKED'
  native_calls.append(dict(function='scene_gate.expand',photo_id=p['photo_id'],input=scene_input_ref,result=scene_status,output=scene_ref,generation_authorized=False))
  photos.append(dict(photo_id=p['photo_id'],sequence=i,scene_id=p['scene_id'],activity=p['activity'],history_input=p['history_input'],history_review=p['history_review'],references=p['actual_references'],slots_ref=slots_ref,scene_input_ref=scene_input_ref,scene_snapshot_ref=scene_ref,request_ref=None,output_image=None,execution_records=None))
  for order,r in enumerate(p['actual_references'],1):
   rows=[a for a in regrows if a['sha256']==r['source']['sha256'] and (r['asset_id'] is None or a['asset_id']==r['asset_id'])];a=rows[0] if len(rows)==1 else None;rights.append(dict(photo_id=p['photo_id'],order=order,source=r['source'],role=r['role'],asset_id=r['asset_id'],matched_asset_id=a['asset_id'] if a else None,status=a.get('status') if a else None,usage_permission=a.get('usage_permission') if a else None,revoked_field=a.get('revoked','NOT_DECLARED') if a else None,decision=permission(a),raw_registry_record_sha256=hashlib.sha256(json.dumps(a,ensure_ascii=False,sort_keys=True).encode()).hexdigest() if a else None,scope='Source snapshot only; no new production grant'))
 task_ref=data('task.json',dict(contract_id='M02_REAL_TASK_READINESS_R02_CANDIDATE',identity=ident,mode='REAL_TASK',scope='READ_ONLY_READINESS',specification_fields={},approval_instructions=[],production_authorized=False,execution_allowed=False,photos=photos))
 projections=[]
 for p in photos:
  g=geometry(path(template_ref),path(bbox_ref),p['photo_id']);g.update(text_metrics_status='REMEASURED_EDGE_DOM',safe_area_status='UNVERIFIED_NO_NEW_TASK_IMAGE',text_bbox_source=bbox_ref,reference_crop_status='Full original reference bytes retained; no new request preprocessing or new POST output exists')
  projections.append(data('projection_'+p['photo_id']+'.json',dict(identity=ident,photo_id=p['photo_id'],task_ref=task_ref,template_ref=template_ref,geometry=g)))
 rights_ref=data('reference_permissions.json',rights);save(out/'native_readonly_calls.json',native_calls)
 reviews=[]
 for p in photos:
  photo_rights=[r for r in rights if r['photo_id']==p['photo_id']]
  for check in ('PRODUCT_FIDELITY','PHOTOGRAPHY_QUALITY','facts','reference_roles','copy_separation','image_geometry'):
   reason={'PRODUCT_FIDELITY':'NO_NEW_TASK_IMAGE_TO_COMPARE_WITH_REAL_PRODUCT','PHOTOGRAPHY_QUALITY':'NO_NEW_TASK_IMAGE_TO_MEASURE','facts':'DECLARED_JSON_FACTS_TRACEABLE_BUT_FULL_PROMPT_FACT_REVIEW_NOT_CERTIFIED','reference_roles':'UNREGISTERED_AND_CANDIDATE_REFERENCES_NOT_APPROVED_FOR_NEW_TASK','copy_separation':'EIGHT_SLOTS_PARSED_BUT_NO_NEW_IMAGE_OR_TEXT_COMPOSITE_REVIEW','image_geometry':'EXACT_TEMPLATE_GEOMETRY_PASSED_BUT_PRODUCT_SEMANTIC_SAFE_AREA_UNVERIFIED'}[check]
   inputs=[task_ref,template_ref,original('S001'),original('S003'),release_ref,original('S004'),registry_ref,rights_ref,p['history_input'],p['slots_ref'],p['scene_snapshot_ref'],*([r['source'] for r in p['references']])]
   evidence=dict(validator_id='B033_READINESS_EVIDENCE_R02',validator_source_sha256=sha(__file__),timestamp_utc=datetime.now(timezone.utc).isoformat(),evidence_id='B033_'+p['photo_id']+'_'+check,reviewer='DETERMINISTIC_MACHINE_PREFLIGHT_B033_R02',human_review=False,production_approval=False,identity=ident,photo_id=p['photo_id'],check=check,inputs=inputs,input_digest=hashlib.sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest(),input_precheck='PASS_LIMITED_INPUT_SCOPE' if check in ('facts','copy_separation','image_geometry') else 'BLOCKED',result='BLOCKED',reason=reason,output_image_sha256=None,scope='NEW_TASK_READINESS_ONLY',invalidates_on='Any referenced SHA/task/template change; live plan expiry <=300 seconds')
   ev_ref=data('evidence_'+p['photo_id']+'_'+check+'.json',evidence);reviews.append(dict(photo_id=p['photo_id'],check=check,result='BLOCKED',approved=False,evidence=ev_ref))
 reviews_ref=data('review_results.json',reviews)
 lineage_ref=data('prd_stages.json',dict(identity=ident,selected_fact_sources=[original('S001'),original('S003'),release_ref,original('S004')],fields=[dict(target=f['target'],source=f['source'],json_pointer=f['json_pointer']) for f in read(b032/'data/prd_lineage.json')['fields']],STRUCTURE_PREPARATION='VERIFIED_JSON_SOURCE_READ_ONLY_NOT_PRD_GRANT',PRE='UNVERIFIED_NOT_EXECUTED',POST='UNVERIFIED_NOT_EXECUTED',not_applicable_verified=False,generic_prdprefill_check_preserved=True,m09_scope_expanded=False))
 binding_ref=data('binding.json',dict(identity=ident,task_ref=task_ref,product_master=original('S001'),fixed_test_permission=original('S002'),selector=original('S003'),structure_121=release_ref,override=original('S004'),fixed_reference_catalog=bm['fixed_reference_catalog'],registry_ref=registry_ref,route_ref=route_ref,rights_ref=rights_ref,projections=projections,review_results=reviews_ref,prd_stages=lineage_ref))
 manifest_ref=data('manifest.json',dict(identity=ident,binding_ref=binding_ref,template_ref=template_ref,registry_ref=registry_ref,route_ref=route_ref,contract_status='READINESS_EXTENSION_CANDIDATE_NOT_FULL_NATIVE_EXECUTION_CONTRACT',production_authorized=False,execution_allowed=False))
 data('packet.json',dict(contract_id='M02_REAL_TASK_READINESS_R02_CANDIDATE',task=task_ref,binding=binding_ref,manifest=manifest_ref))
 cfg=dict(roots={k:str(p) for k,p in roots.items()},packet=str(out/'data/packet.json'));save(out/'local/device.json',cfg)
 session=ReadinessSessionR02(roots);plan=session.build(out/'data/packet.json');session.check_fresh(plan);audit=plan.audit();audit['snapshots']=[dict(source=k+'/'+Path(n).relative_to(p).as_posix(),sha256=s) for n,s in plan.snapshots.items() for k,p in roots.items() if Path(n).is_relative_to(p)];audit['validator_source_sha256']=sha(__file__);audit['validator_dependencies']=[dict(file=Path(n).name,sha256=pin) for n,pin in plan.snapshots.items() if not any(Path(n).is_relative_to(root) for root in roots.values())];audit['audit_not_execution_permit']=True;save(out/'readiness_plan.audit.json',audit)
 print(json.dumps(dict(status=plan.status,blockers=plan.execution_blockers,evidence_records=len(reviews),full_review_pass=0,production_authorized=False),ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser()
 for name in ['recovery','b031','b032','native','out']:p.add_argument('--'+name,required=True)
 a=p.parse_args();run(a.recovery,a.b031,a.b032,a.native,a.out)
