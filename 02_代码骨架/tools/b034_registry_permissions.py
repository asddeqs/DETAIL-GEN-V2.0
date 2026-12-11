"""B03.4: M02-only diagnostics, isolated proposals and route candidate. No TaskPlan or execution."""
import argparse,base64,copy,csv,hashlib,html,io,json,re,subprocess,sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from ecommerce_visual.production.detail.m02_real_candidate_r01 import geometry

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text('utf-8-sig'))
def digest(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def save(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8',newline='\n') as f:json.dump(v,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
def pointer(v,p):
 if p=='':return v
 for k in p.lstrip('/').split('/'):v=v[int(k)] if isinstance(v,list) else v[k.replace('~1','/').replace('~0','~')]
 return v

def route_technical_check(route):
 if route['active'] is not False or route['production_authorized'] is not False or route['execution_allowed'] is not False:raise ValueError('ROUTE_EXECUTION_FORBIDDEN')
 if route['status']!='CANDIDATE_NOT_RELEASED' or route['module_id']!='M02_T01' or route['product_id']!='TMT_WARM_KNEE' or route['sku_id'] is not None:raise ValueError('ROUTE_SCOPE_INVALID')
 if [r['photo_id'] for r in route['photo_objects']]!=['scene-photo-1','scene-photo-2','scene-photo-3']:raise ValueError('ROUTE_PHOTO_ORDER_INVALID')
 if route['template']['sha256']!='d2a473a245205032fe453128fd8187d9f264125aa6e262565fde95f44b5bd623' or route['previous_template']['sha256']!='e52ee186bfb1078ef6c4bfed231177f4742030fba65f99e002f8721e0e0581c6':raise ValueError('ROUTE_TEMPLATE_PIN_INVALID')
 expected=[[0,536,556,808],[568,536,556,808],[0,1356,1124,588]]
 for photo,box in zip(route['photo_objects'],expected,strict=True):
  if photo['image_box']!=box or photo['clip_box']!=box or photo['preserve_aspect_ratio']!='xMidYMid slice':raise ValueError('ROUTE_R06_EXACT_GEOMETRY_INVALID')
  if photo['semantic_safe_area']!='UNVERIFIED_NO_NEW_TASK_IMAGE':raise ValueError('ROUTE_SEMANTIC_APPROVAL_NOT_PROVEN')
 return 'TECHNICAL_REFERENCE_MATCH_ONLY_NOT_RELEASED'
def eligible_for_phase5(registry_result,permissions_verified,route_released):
 return registry_result.get('native_valid') is True and registry_result.get('valid') is True and permissions_verified is True and route_released is True

def run(b033,b032,powershell,edge,out):
 b033,b032,out=map(lambda p:Path(p).resolve(),[b033,b032,out]);cfg=read(b033/'local/device.json');roots={k:Path(p).resolve() for k,p in cfg['roots'].items()};roots['B034_LOCAL']=out/'local';roots['B032_PUBLIC']=b032
 if (out/'errors_74.json').exists():raise ValueError('NEW_OUTPUT_REQUIRED')
 original_path=roots['V1_ORIGINAL']/'02-全局资产与数据/02-统一资产索引/asset_registry.json';schema_path=roots['V1_SCHEMA']/'02-全局资产与数据/02-统一资产索引/asset_registry_schema.json';route_path=roots['ROUTE_READBACK']/'当前显式任务执行入口_GLOBAL_R01.json';validator=roots['NATIVE']/'engine/registry_schema_check.ps1'
 pins={str(p):sha(p) for p in [original_path,schema_path,route_path,validator]};assert pins[str(original_path)]=='61ecf5213da3112b6348846b4a6234b09218597c5ec6dd05145a2bae6d5725c0';assert pins[str(schema_path)]=='07c9bbe55f97f9a47e3ba518c49025736f3c452609af8c554be019bca3fe9d25';assert pins[str(validator)]=='9394bd9b0c67259e782ea8ff71fa4f831517fd63dc81d181ef79e7ef4026cc61'
 reg,schema,route=read(original_path),read(schema_path),read(route_path);previous=read(b033/'local/registry_native_result.json');task=read(b033/'data/task.json');binding=read(b033/'data/binding.json');fixed=binding['fixed_reference_catalog'];uses=[(p['photo_id'],i,r) for p in task['photos'] for i,r in enumerate(p['references'],1)]
 ids={r['asset_id'] for _,_,r in uses if r['asset_id']}|{r['asset_id'] for r in fixed};hashes={r['source']['sha256'] for _,_,r in uses}|{r['source']['sha256'] for r in fixed};assets={r['asset_id']:r for r in reg['assets']}
 def ref(root,n):return dict(root=root,path=n,sha256=sha(roots[root]/n))
 regref=ref('V1_ORIGINAL','02-全局资产与数据/02-统一资产索引/asset_registry.json');schemaref=ref('V1_SCHEMA','02-全局资产与数据/02-统一资产索引/asset_registry_schema.json')
 source_schema_variants=[]
 recovery=roots['V1_ORIGINAL'].parents[1]
 for p in recovery.glob('*/**/asset_registry_schema.json'):source_schema_variants.append(dict(source_alias='RECOVERY_SCHEMA_SNAPSHOT_'+str(len(source_schema_variants)+1),sha256=sha(p),matches_locked_schema=sha(p)==schemaref['sha256']))
 errors=[]
 for i,e in enumerate(previous['errors'],1):
  match=re.match(r'^/assets/(\d+)(?:/|$)',e['instance']);idx=int(match[1]) if match else None;a=reg['assets'][idx] if idx is not None else None;actual=pointer(reg,e['instance']);constraint=pointer(schema,e['schema']) if e['schema'].startswith('/') else None
  related=bool(a and (a['asset_id'] in ids or a['sha256'] in hashes));category='RECORD_TYPED_CONTRACT_CONFLICT' if a else 'AMBIGUOUS_LEGACY_TIMESTAMP_FORMAT_AND_OFFSET'
  errors.append(dict(error_id='ERR-%02d'%i,instance=e['instance'],record_index=idx,asset_id=a['asset_id'] if a else None,product_id=a.get('product_id') if a else None,field=e['instance'].rsplit('/',1)[-1],actual_value=actual,error_type=e['keyword'],schema_location=e['schema'],required_constraint=constraint,reason=e['reason'],m02_direct_dependency=related,classification=category,handling='NO_AUTHORITY_CHANGE_OUTSIDE_M02_SCOPE' if a else 'SOURCE_TIME_UNCHANGED_NEW_DOCUMENT_TIMESTAMP_PROPOSAL_ONLY',owner_confirmation_required=True))
 assert len(errors)==74 and Counter(e['error_type'] for e in errors)==Counter(enum=48,const=18,type=6,format=1,calendar=1)
 records=[]
 for row in previous['records']:
  if row['valid']:continue
  a=reg['assets'][row['index']];err=[e['error_id'] for e in errors if e['record_index']==row['index']];kind='PRESENTATION_REFERENCE_ROLE_MODEL_CONFLICT' if a['asset_type']=='PRODUCT_PRESENTATION_REFERENCE' else 'GENERIC_TYPE_CONDITIONAL_ENUM_CONFLICT'
  records.append(dict(record_index=row['index'],asset_id=a['asset_id'],product_id=a.get('product_id'),asset_type=a['asset_type'],error_ids=err,current_record_digest=digest(a),m02_asset_id_overlap=a['asset_id'] in ids,m02_sha_overlap=a['sha256'] in hashes,classification=kind,version_mismatch_proven=False,historical_registration_evidence='Registration provenance exists in record; not a compatible-schema release approval',handling='PRESERVED_UNCHANGED_REFER_TO_DATA_MAINTAINER',recommended_decision='Verify original registration authority and correct role/status/evidence semantics in a separate approved version; do not auto-promote approval or null product identity'))
 assert len(records)==32 and not any(r['m02_asset_id_overlap'] or r['m02_sha_overlap'] for r in records)
 save(out/'errors_74.json',errors);save(out/'records_32.json',records);save(out/'schema_snapshot_comparison.json',source_schema_variants)
 with (out/'errors_74.csv').open('x',encoding='utf-8-sig',newline='') as f:
  fields=['error_id','instance','record_index','asset_id','product_id','field','actual_value','error_type','schema_location','m02_direct_dependency','handling'];w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore',lineterminator='\n');w.writeheader();w.writerows(errors)
 # An isolated new document, never a corrected historical timestamp or active authority.
 candidate=copy.deepcopy(reg);created=datetime.now(timezone.utc).isoformat();candidate['updated_at']=created;assert candidate['assets']==reg['assets'] and len(candidate['assets'])==577
 candidate_path=out/'local/registry_577_document_timestamp_candidate.json';save(candidate_path,candidate)
 native_results=[]
 for label,p in [('authority_original',original_path),('isolated_timestamp_candidate',candidate_path)]:
  r=subprocess.run([powershell,'-NoProfile','-NonInteractive','-File',str(validator),'-RegistryPath',str(p),'-SchemaPath',str(schema_path)],capture_output=True,text=True,encoding='utf8',timeout=50);raw=out/'local'/('native_'+label+'.json');raw.write_text(r.stdout,encoding='utf8',newline='\n');result=json.loads(r.stdout.lstrip('\ufeff'));native_results.append(dict(input_kind=label,registry_sha256=sha(p),schema=schemaref,validator_sha256=sha(validator),exit_code=r.returncode,native_valid=result['native_valid'],valid=result['valid'],error_count=len(result['errors']),invalid_records=sum(not x['valid'] for x in result['records']),keyword_counts=dict(Counter(x['keyword'] for x in result['errors'])),raw_log_sha256=sha(raw),authority_applied=False));
 save(out/'native_validation_results.json',native_results)
 save(out/'timestamp_candidate_proposal.json',dict(status='ISOLATED_PROPOSAL_NOT_APPLIED',source_registry=regref,source_schema=schemaref,source_updated_at=reg['updated_at'],candidate_updated_at=created,meaning='Creation time of this new isolated candidate document; not conversion/correction of the historical time',approval_required_for_adoption=True,asset_count=577,records_value_identical=candidate['assets']==reg['assets'],changed_fields=['/updated_at'],schema_unchanged=True,candidate_sha256=sha(candidate_path),current_authority_errors=74,candidate_errors=native_results[1]['error_count'],remaining_errors_outside_m02_scope=True))
 # Native read-only replay of the actual archived authority; no signing/activation API.
 sys.path.insert(0,str(roots['NATIVE']/'engine'));from approval_store import ApprovalStore
 import m02_m04_prepare as guard
 authority_path=roots['ROUTE_READBACK']/'素材职责与摄影审核来源.json';auth=read(authority_path);store=ApprovalStore(roots['ROUTE_READBACK']);state,current=store.snapshot();fixed_results=[]
 for f in fixed:
  matches=[r for r in auth['reference_decisions'] if r.get('asset_id')==f['asset_id']];assert len(matches)==1;d=matches[0];store.assert_record('reference_decisions',d);guard.effective(d);asset=assets[f['asset_id']]
  fixed_results.append(dict(asset_id=f['asset_id'],sha256=f['source']['sha256'],role=f['role'],current_registry_status=asset['status'],purpose=d['purpose'],approved_role=d['role'],approved_kind=d['kind'],record_digest_matches=guard.digest(asset)==d['record_digest'],decision_digest_in_route_pin=guard.digest(d) in route['review_authority']['record_digests']['reference_decisions'],test_permission='EXISTING_FIXED_PRODUCT_TEST_SCOPE_PRESERVED',new_production_permission=False,native_legacy_revoke_assert='PASS_IN_ARCHIVED_STATE',live_revocation_verified=False))
 policy_path=roots['ROUTE_READBACK']/'审批权限策略.json';state_path=roots['ROUTE_READBACK']/'审批当前状态.json';save(out/'authority_revocation_snapshot.json',dict(policy_sha256=sha(policy_path),state_sha256=sha(state_path),reference_authority_sha256=sha(authority_path),authority_matches_route_pin=sha(authority_path)==route['review_authority']['sha256'],environment=route['approval_management']['environment'],test_only=store.policy()['test_only'],approvers=len(store.policy()['approvers']),revision=state['revision'],events=len(state['events']),active_records=len(current),native_replay='PASS',meaning='No revoke/replace seen for four legacy reference decisions in this snapshot; no live freshness/production grant inferred',fixed_reference_results=fixed_results))
 permission_rows=[];requests=[]
 for photo,order,r in uses:
  found=[a for a in reg['assets'] if a['sha256']==r['source']['sha256'] and (r['asset_id'] is None or r['asset_id']==a['asset_id'])];a=found[0] if len(found)==1 else None;decisions=[d for d in auth['reference_decisions'] if a and d.get('asset_id')==a['asset_id']];missing=a is None;pending=a is not None and (a.get('status')=='CANDIDATE' or a.get('usage_permission')=='REVIEW_REQUIRED')
  row=dict(photo_id=photo,order=order,asset_id=a['asset_id'] if a else None,sha256=r['source']['sha256'],source=r['source'],role=r['role'],product_id='TMT_WARM_KNEE',sku_id=None,registry_status=a.get('status') if a else 'UNREGISTERED',usage_permission=a.get('usage_permission') if a else None,usage_scope=a.get('usage_scope') if a else [],registered_revoked_field=a.get('revoked','NOT_DECLARED') if a else 'NOT_REGISTERED',legacy_authority_decisions=len(decisions),test_use='Existing documented scope only; no new model request authorized by this assessment',requires_new_execution_scope_evidence=missing or pending or not decisions,execution_permission_verified=False,live_revocation_verified=False,processing_result='REGISTRATION_AND_SCOPE_REQUEST_PREPARED' if missing else ('CURRENT_SCOPE_REVIEW_REQUEST_PREPARED' if pending else ('FIXED_TEST_SCOPE_PRESERVED' if decisions else 'REGISTRY_SCOPE_EXISTS_FORMAL_DECISION_BINDING_MISSING')))
  permission_rows.append(row)
  if missing or pending:requests.append(dict(request_id=photo+'-ref-'+str(order),target_task_identity=task['identity'],source_ref=r['source'],selector_ref=binding['selector'],source_registry_record_digest=guard.digest(a) if a else None,grant_ready_for_signature=False,reason='Unregistered records need a real ID/digest; existing candidates need an authorized scope decision. This request cannot activate a grant.',asset_id=row['asset_id'],proposed_identity_if_unregistered='PROPOSED_ONLY_SHA256_'+row['sha256'][:16] if missing else None,sha256=row['sha256'],photo_id=photo,reference_order=order,role=row['role'],kind='REGISTRATION_WITHOUT_GRANT_REQUEST' if missing else 'EXISTING_CANDIDATE_SCOPE_REQUEST',purpose='Preserve R06 composition/action/lighting role only; never product facts',identity_status='NOT_REGISTERED' if missing else 'EXISTING_ID_UNCHANGED',target_product='TMT_WARM_KNEE',sku_id=None,task_scope='Future separately authorized M02 task; current batch read-only',decision='PENDING_NOT_APPROVED',production_authorized=False,needed_evidence=['source identity and SHA','authorized reference role/kind/purpose','task/selector scope','approval authority and current revocation state']))
 save(out/'permissions_15.json',permission_rows);save(out/'permission_requests_9.json',requests);save(out/'fixed_references_4.json',fixed_results)
 save(out/'permission_counts.json',dict(historical_occurrences=15,missing_registry_occurrences=sum(r['registry_status']=='UNREGISTERED' for r in permission_rows),missing_registry_unique_sha=len({r['sha256'] for r in permission_rows if r['registry_status']=='UNREGISTERED'}),candidate_occurrences=sum(r['registry_status']=='CANDIDATE' for r in permission_rows),request_occurrences=len(requests),request_unique_sha=len({r['sha256'] for r in requests}),fixed_refs=4,new_grants=0))
 # Fresh BBox verification for this new route candidate, using the prior exact measurement JS.
 template=roots['B032_TEMPLATES']/'R06.svg';js=Path(__file__).with_name('b033_bbox_measure.js');htmlpath=out/'local/route_bbox.html';assert sha(template)=='d2a473a245205032fe453128fd8187d9f264125aa6e262565fde95f44b5bd623';htmlpath.write_text('<!doctype html><meta charset="utf-8">'+template.read_text('utf-8-sig')+'<script>'+js.read_text('utf8')+'</script>',encoding='utf8',newline='\n')
 dom=out/'local/route_bbox_dom.txt';err=out/'local/route_bbox_stderr.txt'
 with dom.open('xb') as stdout,err.open('xb') as stderr:
  r=subprocess.run([edge,'--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-component-update','--host-resolver-rules=MAP * 0.0.0.0','--user-data-dir='+str(out/'local/edge_profile'),'--virtual-time-budget=8000','--dump-dom',htmlpath.as_uri()],stdout=stdout,stderr=stderr,timeout=40,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
 match=re.search(r'<pre id="result">(.*?)</pre>',dom.read_text('utf-8-sig'),re.S);assert match,'BBOX_MEASUREMENT_NOT_COMPLETE';measured=json.loads(html.unescape(match.group(1)));assert measured['moduleSansReady'] and measured['fontsStatus']=='loaded';bbox=out/'local/route_bbox_rows.json';save(bbox,measured['rows'])
 oldbbox=read(b033/'data/text_bbox_R01.json');bbox_equal=all(all(a[k]==b[k] for k in ('id','text','x','y','width','height')) for a,b in zip(measured['rows'],oldbbox,strict=True));photo_objects=[]
 for i in range(1,4):
  obj='scene-photo-'+str(i);g=geometry(template,bbox,obj);photo_objects.append(dict(photo_id=obj,image_box=g['image_box'],clip_id=g['clip_id'],clip_box=g['clip_box'],preserve_aspect_ratio=g['preserve_aspect_ratio'],text_exclusion=g['text_exclusion'],semantic_safe_area='UNVERIFIED_NO_NEW_TASK_IMAGE',crop_policy='xMidYMid slice only after new product ROI/quality verification; no reference role transfer'))
 candidate_route=dict(candidate_id='M02_R06_EXPLICIT_ROUTE_CANDIDATE_R01',version='R06-CANDIDATE-1.0',status='CANDIDATE_NOT_RELEASED',module_id='M02_T01',product_id='TMT_WARM_KNEE',sku_id=None,active=False,production_authorized=False,execution_allowed=False,parent_route=ref('ROUTE_READBACK','当前显式任务执行入口_GLOBAL_R01.json'),entry=ref('NATIVE','engine/compile_task.py'),prepare=ref('NATIVE','engine/m02_m04_prepare.py'),template=ref('B032_TEMPLATES','R06.svg'),previous_template=ref('B032_TEMPLATES','R04_blank.svg'),photo_objects=photo_objects,registry=regref,registry_compatibility='BLOCKED_NATIVE_INVALID',reference_permissions='BLOCKED_NEW_SCOPE_UNVERIFIED',release_requires=['compatible authoritative Registry/schema release','valid reference scopes/revocation evidence','semantic safe-area and crop acceptance','reviewed R06 route release'],scope='M02_ONLY_ROUTE_PROPOSAL_NOT_NATIVE_ENTRY_REPLACEMENT')
 technical=route_technical_check(candidate_route);save(out/'route_R06_candidate.json',candidate_route);save(out/'route_validation.json',dict(route_candidate_id=candidate_route['candidate_id'],technical_result=technical,template_sha256=sha(template),bbox_rows=measured['rows'],bbox_matches_b033=bbox_equal,fonts_loaded=True,browser=measured['userAgent'],edge_executable_sha256=sha(edge),measurement_js_sha256=sha(js),dom_sha256=sha(dom),geometry_exact=True,semantic_safe_area='UNVERIFIED',crop='NO_NEW_TASK_IMAGE_OR_PRODUCT_ROI',formal_release=False))
 eligible=eligible_for_phase5(native_results[0],all(p['execution_permission_verified'] for p in permission_rows),False);assert not eligible
 save(out/'phase5_gate.json',dict(registry_original_valid=native_results[0]['valid'],permissions_verified=False,route_formally_released=False,phase5_allowed=eligible,new_contract_created=False,new_binding_created=False,new_manifest_created=False,new_projection_created=False,new_taskplan_built=False,taskplan_status='NOT_REBUILT_PRECONDITIONS_FAILED',prior_b033_plan='BLOCKED_UNCHANGED',production_authorized=False,native_PRE_POST_executed=False))
 assert all(sha(Path(p))==pin for p,pin in pins.items()),'AUTHORITY_CHANGED'
 save(out/'source_protection.json',dict(registry=regref,schema=schemaref,route_sha256=pins[str(route_path)],validator_sha256=sha(validator),authority_files_unchanged=True,registry_records_unchanged=reg['assets']==candidate['assets'],authoritative_record_edits=0,authoritative_schema_edits=0,candidate_document_metadata_edits=1,native_results=native_results))
 save(out/'local/device.json',dict(roots={k:str(p) for k,p in roots.items()},b033=str(b033),b032=str(b032),edge=edge,powershell=powershell))
 print(json.dumps(dict(errors=74,records=32,m02_direct_overlap=0,authority_errors=native_results[0]['error_count'],isolated_candidate_errors=native_results[1]['error_count'],requests=len(requests),new_taskplan=False,production_authorized=False),ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser()
 for k in ['b033','b032','powershell','edge','out']:p.add_argument('--'+k,required=True)
 a=p.parse_args();run(a.b033,a.b032,a.powershell,a.edge,a.out)
