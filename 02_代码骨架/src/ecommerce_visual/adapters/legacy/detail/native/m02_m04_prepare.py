"""M02-M04 existing task/mapping preparation guard. No model calls or scheduling."""
import argparse,base64,copy,json,re,hashlib,mimetypes,importlib.util
from pathlib import Path
import xml.etree.ElementTree as ET
from m01_data_R02 import require,read,sha,checked_ref,digest,validate_registry_contract
HERE=Path(__file__).resolve().parent
V=HERE.parents[1]
DEFAULT=V/'04-排版布局组合/01-白底布局模板/M02-M03-M04_四套模板联合交付/M03_T01_摄影通过后排版预览_R01/商品出镜修正测试_R01/有效生产来源.json'
M04_REUSE=V/'03-商品生产任务/02-模块内容策划/M04_DIRECT_ASSET_REUSE_R01/有效生产来源.json'

ASSET_FIELDS = ('asset_id','relative_path','sha256','product_id','sku_id','applicable_product_ids',
                'status','usage_permission','usage_scope','usage_restrictions','asset_type',
                'evidence_level','revoked','is_mock')


def reference_decision(ctx, asset, use):
 """Use existing formal authority first; registered local source grants remain task-only."""
 from approval_store import ApprovalStore
 current=ApprovalStore(HERE).active()
 raw=read(HERE/'素材职责与摄影审核来源.json')['reference_decisions']
 rows=list(raw)+[v['record'] for v in current.values() if v['section']=='reference_decisions']
 same=lambda d: (d.get('asset_id')==asset['asset_id'] and d.get('product_id')==ctx['product']['product_id']
                  and d.get('sku_id')==ctx['product'].get('sku_id') and d.get('selector')==ctx['binding']['selector']
                  and all(d.get(k)==use[k] for k in ('role','kind','purpose')))
 formal=[d for d in rows if same(d)]
 if formal:
  require(len(formal)==1,'Conflicting formal reference decisions')
  d=formal[0]
  require(d['record_digest']==digest(asset),'Formal reference record changed')
  identity=next((i for i,v in current.items() if v['section']=='reference_decisions' and v['record']==d),None)
  ApprovalStore(HERE).assert_record('reference_decisions',d,identity)
  effective(d)
  return dict(d,**({'_managed_approval_id':identity} if identity else {}))
 refs=read(HERE/'当前显式任务执行入口_GLOBAL_R01.json').get('local_reference_reviews',[])
 matches=[]
 for ref in refs:
  policy=read(checked_ref(ref,{})['path'])
  for d in policy.get('reference_decisions',[]):
   if same(d):matches.append((ref,policy,d))
 if not matches:return None
 require(len(matches)==1,'Conflicting local reference decisions')
 ref,policy,d=matches[0];effective(policy);effective(d)
 require(policy.get('mode')=='LOCAL_OWNER_REFERENCE' and policy.get('formal_release') is False
         and policy.get('status')=='ACTIVE','Invalid local reference policy')
 # Each slot retains its own exact policy; selecting several policies grants no extra scope.
 selected=ctx['binding'].get('local_reference_reviews')
 legacy=ctx['binding'].get('local_reference_review')
 if selected is None:
  selected=[] if legacy is None else [legacy]
 require(isinstance(selected,list) and all(isinstance(x,dict) and set(x)=={'path','sha256'} for x in selected),
         'Invalid task local reference selections')
 require(len({(x['path'],x['sha256']) for x in selected})==len(selected),
         'Duplicate task local reference selection')
 require(legacy is None or legacy in selected,'Conflicting legacy local reference selection')
 require(ref in selected,'Local reference not selected by current task')
 require(d['record_digest']==digest(asset),'Local Registry dependency changed')
 require(asset.get('status') not in {'REVOKED','DENIED','DENY','FAIL'}
         and asset.get('usage_permission')!='DENY' and not asset.get('revoked'),
         'Explicit Registry denial cannot use local reference')
 scope=policy['scope']
 require(set(scope)=={'product_id','sku_id','group_id','task_id','run_id','module_id','photo_object_id'},
         'Incomplete local reference scope')
 require(scope['product_id']==ctx['product']['product_id'] and scope['sku_id']==ctx['product'].get('sku_id'),
         'Local reference product/SKU mismatch')
 taskref=ctx['binding']['task_refs'].get(scope['module_id'],{}).get(scope['photo_object_id'])
 require(taskref is not None and policy['task_ref']==taskref,'Local task reference mismatch')
 task=read(checked_ref(taskref,{})['path'])
 require(all(k in task and task[k]==v for k,v in scope.items()),'Local reference task scope mismatch')
 require(all(k in d and d[k]==v for k,v in scope.items()),'Local decision scope mismatch')
 req=ctx['binding']['request_refs'][scope['module_id']][scope['photo_object_id']]['request']
 require(policy['request_ref']==req and d['request_ref']==req,'Local reference request mismatch')
 checked_ref(req,{})
 require(d['image']=={'path':str((ctx['root']/asset['relative_path']).resolve()),'sha256':asset['sha256']},
         'Local reference image mismatch')
 checked_ref(d['image'],{})
 require(policy['selector']==ctx['binding']['selector'],'Local selector mismatch')
 checked_ref(policy['selector'],{})
 owner=read(checked_ref(policy['confirmation_ref'],{})['path']);effective(owner)
 require(d['source']==policy['confirmation_ref'] and owner.get('formal_release') is False
         and owner.get('raw_user_message') and owner.get('source') and owner.get('recorded_at')
         and owner.get('status')=='APPROVED_SCOPE','Missing actual local owner instruction')
 require(owner['product_id']==scope['product_id'] and owner['sku_id']==scope['sku_id'],
         'Owner instruction product mismatch')
 identity=read(checked_ref(owner['prior_identity_confirmation'],{})['path']);effective(identity)
 require(identity.get('answer') and identity.get('source') and identity.get('confirmed_color')==ctx['product'].get('primary_color')
         and identity.get('product_family_id')==scope['product_id'],'Owner identity evidence mismatch')
 require(policy['owner_statement_sha256']==__import__('hashlib').sha256(owner['raw_user_message'].encode('utf8')).hexdigest(),
         'Owner statement mismatch')
 return dict(d,_local_reference_policy=ref)


def selected_records(registry, root, references):
 """Resolve consumed files for freezing or validation. Never update a task's pinned rows."""
 selected = {}
 for item in references:
  path = Path(item['path']).resolve()
  digest = item['sha256']
  identity = item.get('asset_id')
  by_path = [a for a in registry.values() if a.get('relative_path') and (root/a['relative_path']).resolve()==path]
  if identity is not None:
   require(identity in registry and registry[identity] in by_path,'Asset ID/path mismatch')
   matches = [registry[identity]]
  else:
   matches = by_path or [a for a in registry.values() if a.get('sha256')==digest]
  for record in matches:
   require(record['sha256']==digest,'Registry asset bytes mismatch')
   selected[record['asset_id']] = record
 return list(selected.values())

def select_task_dependencies(registry,root,inputs,photo_uses=None):
 """Binding authoring interface. Return full records for a new snapshot without writing it."""
 references=[]
 for job in inputs:
  refs=job['task'].get('actual_references',[])
  references.extend(refs)
  request=job.get('request') or {}
  for path in request.get('referenced_image_paths',[]):
   if not any(Path(r['path']).resolve()==Path(path).resolve() for r in refs):
    references.append({'path':path,'sha256':sha(path)})
  for obj,photo in job.get('photos',{}).items():
   references.append(photo)
   policy=(photo_uses or {}).get(obj,{})
   if policy.get('kind')=='CURRENT_GENERATION':
    require(photo.get('execution_records')==policy['execution_records'],'Unbound dependency receipt')
    checked_ref(policy['execution_records'],{})
    references.extend(read(policy['execution_records']['path']).get('source_refs',[]))
  if job.get('continuity_reference'):references.append(job['continuity_reference'])
 return selected_records(registry,root,references)

def consumed(ctx, references):
 rows = selected_records(ctx['registry'],ctx['root'],references)
 for a in rows:
  require(ctx['frozen'].get(a['asset_id'])==a,'Unfrozen consumed asset: '+a['asset_id'])
  require(not a.get('revoked'),'Consumed asset revoked')
  approved=a.get('status') in {'APPROVED','APPROVED_SCOPE','APPROVED_FOR_M04_T01_USE'} and a.get('usage_permission') in {'APPROVED','ALLOW_SCOPE','USER_APPROVED_M04_T01_USE'}
  if not approved:
   uses=[u for u in ctx['binding'].get('asset_uses',[]) if u['asset_id']==a['asset_id']]
   require(bool(uses) and all((reference_decision(ctx,a,u) or {}).get('_local_reference_policy') for u in uses),'Consumed asset permission not granted')
  require(ctx['binding']['mode']=='MOCK_TEST' or not a.get('is_mock'),'MOCK asset in real task')
  path = (ctx['root']/a['relative_path']).resolve()
  for side in {path.with_suffix('.asset.json'),Path(str(path)+'.asset.json')}:
   if side.is_file():
    s=read(side)
    require(all(s.get(k)==a.get(k) for k in ASSET_FIELDS),'Registry/sidecar conflict')
 return rows

def task_context(manifest,technical):
 """Resolve the explicitly selected task's existing sources, never a product default."""
 require('binding_ref' in manifest,'Explicit current task binding required')
 checked_ref(manifest['binding_ref'],{});binding=read(manifest['binding_ref']['path'])
 require(binding.get('mode') in ['REAL_TASK','MOCK_TEST'],'Unknown task mode')
 require(binding['mode']!='MOCK_TEST' or technical,'MOCK requires isolated technical mode')
 for key in ['product_master','selector',*binding.get('required_sources',[])]:checked_ref(binding[key],{})
 require(bool(binding.get('source_refs')),'Global photography/permission source references required')
 for r in binding['source_refs']:checked_ref(r,{})
 product=read(binding['product_master']['path']);selector=read(binding['selector']['path'])
 require(binding['mode']=='MOCK_TEST' or not (product.get('is_mock') or str(product.get('product_id','')).startswith('MOCK_')),'MOCK master cannot become real by changing status')
 require(product['product_id']==selector['product_id']==binding['product_id'],'Product master/selector/task mismatch')
 require(product.get('sku_id')==binding.get('sku_id'),'Task/master SKU mismatch')
 root=Path(binding['project_root']).resolve()
 for key in ['baseline_release','mandatory_override']:
  if selector.get(key):
   r=selector[key];checked_ref({'path':str(root/r['relative_path']),'sha256':r['sha256']},{})
 if binding.get('fixed_product_lock'):
  checked_ref(binding['fixed_product_lock'],{});lock=read(binding['fixed_product_lock']['path'])
  require(lock['status']=='USER_CONFIRMED_LOCKED' and lock['product_id']==product['product_id'],'Fixed task lock mismatch')
  require(lock['product_master']['sha256']==binding['product_master']['sha256'] and lock['effective_structure']['sha256']==binding['selector']['sha256'],'Fixed task source mismatch')
 if binding['mode']=='REAL_TASK':
  registry_path=Path(read(HERE/'当前显式任务执行入口_GLOBAL_R01.json')['asset_source']['registry_path']).resolve()
  require(root==registry_path.parents[2],'Real task must use project root')
 if binding['mode']=='REAL_TASK':
  schema_ref=read(HERE/'当前显式任务执行入口_GLOBAL_R01.json')['asset_source']['schema_ref']
  validate_registry_contract(registry_path,schema_ref)
  if Path(binding['registry']['path']).resolve()!=registry_path:validate_registry_contract(binding['registry']['path'],schema_ref)
 registry=read(binding['registry']['path']);records={a['asset_id']:a for a in registry['assets']}
 require(len(records)==len(registry['assets']),'Duplicate asset identity')
 # The whole-library SHA remains provenance. Only consumed records and library rules are dependencies.
 require(registry_metadata(registry)==registry_metadata(binding['registry_metadata']),'Registry permission/rule metadata changed')
 frozen={a['asset_id']:a for a in binding['asset_records']}
 require(len(frozen)==len(binding['asset_records']),'Duplicate frozen asset')
 if binding['mode']=='REAL_TASK' and Path(binding['registry']['path']).resolve()!=registry_path:
  owner=read(registry_path)
  require(registry_metadata(owner)==registry_metadata(binding['registry_metadata']),'Registry mirror metadata mismatch')
  owner_rows={a['asset_id']:a for a in owner['assets']}
  require(all(owner_rows.get(k)==row for k,row in frozen.items()),'Frozen record differs from authoritative Registry')
  # A task-local mirror can expose drift, but cannot remove an authoritative consumed identity.
  for key,row in frozen.items():require(records.get(key)==row,'Consumed asset record changed/revoked: '+key)
  records=owner_rows
 for a in frozen.values():
  require(records.get(a['asset_id'])==a,'Consumed asset record changed/revoked: '+a['asset_id'])
  path=(root/a['relative_path']).resolve();require(path.is_relative_to(root),'Asset escapes project')
  checked_ref({'path':str(path),'sha256':a['sha256']},{})
 return {'binding':binding,'product':product,'selector':selector,'registry':records,'frozen':frozen,'root':root,'registry_observed_sha256':sha(binding['registry']['path']),'manifest':manifest}

SLOT_NAMES=dict(zip(['STYLE','VISUAL','PRODUCT','CHARACTER','COPY','IMAGE','TEXT','FINAL'],['STYLE_CONFIRMATION','VISUAL_PARAMETER','PRODUCT_CONSTRAINT','CHARACTER_ACTION_CONSTRAINT','COPY_LAYOUT_CONSTRAINT','IMAGE_GENERATION','TEXT_LAYER_GENERATION','FINAL_IMAGE_OUTPUT']))
def prompt_slots(prompt):
 matches=list(re.finditer(r'(?m)^(STYLE|VISUAL|PRODUCT|CHARACTER|COPY|IMAGE|TEXT|FINAL)(?: \[([^\]\r\n]+)\])?[ \t]*\r?\n',prompt))
 require(len(matches)==8 and {z[1] for z in matches}==set(SLOT_NAMES),'Missing or duplicated eight slots')
 slots={}
 for i,z in enumerate(matches):
  require(z[2] is None or z[2] in [SLOT_NAMES[z[1]],'SLOT-'+SLOT_NAMES[z[1]]],'Slot identity mismatch')
  body=prompt[z.end():matches[i+1].start() if i+1<len(matches) else len(prompt)].strip();require(bool(body),'Empty required slot: '+z[1]);slots[z[1]]=body
 return slots

def check_request(module,request,task,ctx,nodes,manifest):
 """Codex authors business meaning; this boundary checks the selected frozen transmission."""
 refs=ctx['binding'].get('request_refs',{}).get(module,{}).get(task['photo_object_id']);require(refs is not None,'Frozen task request binding missing')
 for r in refs.values():checked_ref(r,{})
 full=read(refs['slots']['path']);projection=read(refs['projection']['path']);scene_input=read(refs['scene_input']['path']);snapshot=read(refs['scene_snapshot']['path']);expected=read(refs['request']['path'])
 require(set(full)==set(SLOT_NAMES),'Full eight-slot archive incomplete')
 require(all(isinstance(s,str) and s.strip() for s in full.values()),'Empty archived slot')
 actual_slots=prompt_slots(request['prompt']);projected_slots=prompt_slots(scene_input['base_prompt'])
 require(projection['photography_slots']==projected_slots,'Photography projection differs from authorized task')
 require(projection['full_slots_ref']==refs['slots'],'Projection points at another slot archive')
 require(projection['task_data_ref']==manifest['task_data'] and projection['text_mapping_ref']==manifest['text_mapping'],'Slot/photo/text sources differ from current task')
 require(projection['product_id']==scene_input['product_id']==ctx['product']['product_id'],'Prompt source product mismatch')
 require(scene_input['task_id']==task['task_id'],'Frozen request task mismatch')
 obj=task['photo_object_id'];node=nodes[obj]
 require(projection['photo_object_id']==obj and projection['image_box']==[float(node.get(k)) for k in ['x','y','width','height']],'IMAGE geometry/object mismatch')
 require(projection['reference_roles']==[r['role'] for r in task.get('actual_references',[])],'Reference responsibilities lost')
 require(request.get('referenced_image_paths',[])==[r['path'] for r in task.get('actual_references',[])],'Actual reference order differs')
 review=read(refs['semantic_review']['path']);require(review['product_source']==ctx['binding']['product_master'] and review['selector_source']==ctx['binding']['selector'],'Business review belongs to other facts')
 require(review.get('reviewer') and review.get('evidence') and review['projection_ref']==refs['projection'],'Missing source/content review')
 require(set(review['checks'])=={'facts','reference_roles','copy_separation','image_geometry'} and all(v=='PASS' for v in review['checks'].values()),'Business/source review incomplete')
 checked_ref(ctx['binding']['scene_gate'],{});spec=importlib.util.spec_from_file_location('original_task_scene_gate',ctx['binding']['scene_gate']['path']);gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate)
 scene_root=Path(ctx['binding'].get('scene_root',ctx['root']));gate.verify(scene_root,scene_input,snapshot)
 require(request==expected and request['prompt']==snapshot['prompt'],'Actual request differs from reviewed frozen request')
 return {'slot_source':refs['slots'],'projection':refs['projection'],'scene_input':refs['scene_input'],'scene_snapshot':refs['scene_snapshot'],'actual_request':refs['request'],'slot_names':list(full),'sent':False}

def effective(record,mock=False):
 """Check explicit lifecycle information independently of a caller's expected decision."""
 from datetime import datetime,timezone
 # Declared machine states and permissions use positive sets. Missing state is
 # left to the consuming contract (Registry requires one; pinned legacy proofs
 # may have another explicit positive credential).
 if 'usage_permission' in record:
  require(record['usage_permission'] in {'APPROVED','ALLOW_SCOPE','USER_APPROVED_M04_T01_USE'},'Approval permission not granted')
 for key in ('decision','result','review'):
  if key in record:
   require(record[key] in {'PASS','APPROVED','APPROVED_SCOPE','PASS_FOR_DEPENDENTS','APPROVED_INSTRUCTION','PASS_FOR_CURRENT_TEST_COMPOSITE'},'Invalid approval decision: '+key)
 for key in ('status','approval_status','review_status','state'):
  if key in record:
   require(record[key] in {'PASS','APPROVED','APPROVED_SCOPE','PASS_FOR_DEPENDENTS','ACTIVE','VALID','USER_CONFIRMED_LOCKED'},'Invalid approval state: '+key)
 for key in ('revoked','revoked_at','expired','superseded','superseded_by','replaced_by','invalidated_at'):
  require(not record.get(key),'Approval withdrawn or replaced: '+key)
 require(mock or not record.get('is_mock'),'MOCK approval in real task')
 for key in ('expires_at','valid_until','valid_from'):
  if key in record:
   dt=datetime.fromisoformat(record[key].replace('Z','+00:00'))
   require(dt.tzinfo is not None,'Approval time needs timezone')
   now=datetime.now(timezone.utc)
   require(now>=dt if key=='valid_from' else now<dt,'Approval outside validity period')

def review_catalog(here=None):
 here=HERE if here is None else Path(here).resolve()
 entry=read(here/'当前显式任务执行入口_GLOBAL_R01.json')['review_authority']
 path=Path(entry['path']).resolve()
 require(path==here/'素材职责与摄影审核来源.json','Unexpected review authority path')
 catalog=read(path)
 # Library SHA is provenance. A consumed record must retain its individually authorized digest.
 from approval_store import ApprovalStore
 current=ApprovalStore(here).active()
 result={section:[dict(row,_authorized_digest=digest(row)) for row in rows
          if 'legacy:'+section+':'+digest(row) not in current] for section,rows in catalog.items()}
 for identity,item in current.items():
  if item['status']=='ACTIVE':
   result[item['section']].append(dict(item['record'],_authorized_digest=digest(item['record']),
                                      _managed_approval_id=identity))
 return result

def validate_reference_source(ctx,asset,use,decision):
 if decision.get('_local_reference_policy'):
  current=reference_decision(ctx,asset,use)
  require(current is not None and current==decision,'Local reference authority changed')
  return
 checked_ref(decision['source'],{})
 source=read(decision['source']['path']);effective(source)
 from approval_store import ApprovalStore
 record={k:v for k,v in decision.items() if not k.startswith('_')}
 identity=decision.get('_managed_approval_id')
 ApprovalStore(HERE).assert_record('reference_decisions',record,identity)
 if identity is not None:return
 root=ctx['root'];path=Path(decision['source']['path']).resolve()
 lock_path=root/'11-全局前置约束/12_固定测试产品.json'
 if path==lock_path.resolve():
  require(source.get('status')=='USER_CONFIRMED_LOCKED','Product lock not positively confirmed')
  require(source['product_id']==ctx['product']['product_id'] and source.get('sku_id')==ctx['product'].get('sku_id'),'Proof product/SKU mismatch')
  require(source['effective_structure']['sha256']==ctx['binding']['selector']['sha256'],'Proof selector replaced')
  refs=[r for r in source['references'] if r['asset_id']==asset['asset_id'] and r['sha256']==asset['sha256']]
  require(len(refs)==1 and refs[0]['role']==use['role'],'Proof reference responsibility mismatch')
  # The original reviewed mapping retains the semantic interpretation of the lock's prose.
  authorized=read(HERE/'当前显式任务执行入口_GLOBAL_R01.json')['review_authority']['record_digests']['reference_decisions']
  original={k:v for k,v in decision.items() if not k.startswith('_')}
  require(digest(original) in authorized,'Unreviewed interpretation of product lock')
 else:
  image=(root/asset['relative_path']).resolve()
  require(path in {image.with_suffix('.asset.json'),Path(str(image)+'.asset.json')},'Proof is not authoritative Registry sidecar')
  require(source==asset,'Proof sidecar differs from current Registry')
  require(source.get('status') in {'APPROVED','APPROVED_SCOPE'} and source.get('usage_permission') in {'APPROVED','ALLOW_SCOPE'},'Proof lacks positive permission')
  require(use['purpose'] in source['usage_scope'],'Proof purpose mismatch')
  require(asset['product_id']==ctx['product']['product_id'] and asset.get('sku_id')==ctx['product'].get('sku_id'),'Proof product/SKU mismatch')
  original={k:v for k,v in decision.items() if not k.startswith('_')}
  known=read(HERE/'当前显式任务执行入口_GLOBAL_R01.json')['review_authority']['record_digests']['reference_decisions']
  # New natural-language interpretations need an existing review, not caller-written PASS.
  require(digest(original) in known,'Scoped semantic role review required before registration')

def scoped_approval(section,context,*,here=None):
 here=HERE if here is None else Path(here).resolve()
 rows=review_catalog(here)[section]
 matches=[r for r in rows if all(k in r and r[k]==v for k,v in context.items())]
 require(len(matches)==1,'Missing authoritative scoped approval; supply current owner evidence')
 effective(matches[0])
 pin=read(here/'当前显式任务执行入口_GLOBAL_R01.json')['review_authority']['record_digests'][section]
 from approval_store import ApprovalStore
 record={k:v for k,v in matches[0].items() if not k.startswith('_')}
 identity=matches[0].get('_managed_approval_id')
 ApprovalStore(here).assert_record(section,record,identity)
 require(identity is not None or matches[0]['_authorized_digest'] in pin,'Review authority record changed without owner registration')
 return matches[0]

def approval_context(ctx,module,obj,task):
 return dict(product_id=ctx['product']['product_id'],sku_id=ctx['product'].get('sku_id'),
             template_id=module,photo_object_id=obj,**{k:task[k] for k in ('group_id','task_id','run_id')})

def approved_parent(approval,image,context):
 """Existing page approval applies only to the exact approved parent containing these bytes."""
 checked_ref(approval,{});event=read(approval['path']);require(bool(event.get('user_statement')),'Missing actual approval statement')
 effective(event)
 grant=scoped_approval('parent_uses',context)
 require(approval==grant['approval_event'] and image['sha256']==grant['image']['sha256'],'Historical approval source/image mismatch')
 checked_ref(grant['authority_receipt'],{})
 owner=read(grant['authority_receipt']['path']);effective(owner)
 source_ctx={k:owner.get(k) for k in ('product_id','sku_id','template_id','photo_object_id','group_id','task_id','run_id')}
 source_grant=scoped_approval('photo_approvals',source_ctx|dict(kind='APPROVED_REUSE'))
 require(source_grant['execution_records']==grant['authority_receipt'],'Historical owner authorization replaced')
 require(owner.get('review')=='PASS_FOR_DEPENDENTS' and owner['image']==grant['image'] and owner['approval_event']==approval,'Historical owner evidence mismatch')
 for r in event.get('files',[]):checked_ref(r,{})
 parents=[r for r in event.get('files',[]) if Path(r['path']).suffix=='.svg'];require(parents,'Approved parent missing')
 embedded=[]
 for r in parents:
  for n in ET.parse(r['path']).getroot().iter():
   if n.get('id')!=grant['parent_object']:continue
   for k,v in n.attrib.items():
    if k.split('}')[-1]=='href' and v.startswith('data:image/') and ';base64,' in v:embedded.append(hashlib.sha256(base64.b64decode(v.split(',',1)[1])).hexdigest())
 require(image['sha256'] in embedded,'Image is not in approved parent')

def check_responsibility(ctx,a,use):
 kind=use['kind']
 require(kind in {'STRUCTURE','COLOR','EVIDENCE','STYLE','COMPOSITION','ACTION'},'Unknown reference responsibility')
 mock=ctx['binding']['mode']=='MOCK_TEST' and a.get('is_mock') is True
 if kind in {'STRUCTURE','COLOR','EVIDENCE'}:
  require(a.get('evidence_level') in {'USER_CONFIRMED_SCOPE','DOCUMENTED_VISUAL'} or
          (mock and 'evidence_level' not in a),'Invalid fact evidence level')
  require(a['asset_type'] in {'REAL_PRODUCT_PHOTO','PRODUCT_STRUCTURE_REFERENCE','SKU_PRODUCT_IMAGE',
          'STYLE_REFERENCE','COLOR_REFERENCE','REAL_TEST_REPORT','REAL_EVIDENCE'},'Invalid fact source type')
 if mock and not a.get('usage_restrictions'):
  allowed={'REAL_PRODUCT_PHOTO':{'STRUCTURE','COLOR','EVIDENCE'},'STYLE_REFERENCE':{'STYLE'},
           'COMPOSITION_REFERENCE':{'COMPOSITION'},'ACTION_REFERENCE':{'ACTION'}}
  require(kind in allowed.get(a['asset_type'],set()),'MOCK reference responsibility mismatch')
  return
 local=reference_decision(ctx,a,use)
 if local and local.get('_local_reference_policy'):
  validate_reference_source(ctx,a,use,local)
  return
 # A reviewed role is specific to the complete Registry record, including natural-language limits.
 decisions=review_catalog()['reference_decisions']+ctx['binding'].get('reference_decisions',[])
 matches=[d for d in decisions if d['asset_id']==a['asset_id'] and d['record_digest']==digest(a)
          and d['product_id']==ctx['product']['product_id'] and d['sku_id']==ctx['product'].get('sku_id')
          and d['selector']==ctx['binding']['selector'] and all(d[k]==use[k] for k in ('role','kind','purpose'))]
 require(len(matches)==1,'Missing current scoped reference-role review')
 effective(matches[0])
 validate_reference_source(ctx,a,use,matches[0])

def check_reference(ctx,r,technical,module=None,task=None):
 checked_ref(r,{})
 registered=consumed(ctx,[r])
 require(not registered or r.get('asset_id') is not None,'Registry reference requires its actual Asset ID')
 uses=[u for u in ctx['binding'].get('asset_uses',[]) if u['asset_id']==r.get('asset_id') and u['role']==r.get('role')]
 if not uses and r.get('asset_id') is None:
  uses=[u for u in ctx['binding'].get('reference_approvals',[]) if u['sha256']==r['sha256'] and u['role']==r.get('role')]
  require(len(uses)==1,'Unregistered or unauthorized reference');u=uses[0]
  require(u['kind'] in ['STYLE','COMPOSITION','ACTION'],'Unregistered reference cannot define product facts')
  require(task and module,'Historical reference requires actual task context')
  approved_parent(u['approval_event'],r,approval_context(ctx,module,task['photo_object_id'],task)|dict(role=u['role'],purpose=u['kind']));return
 require(len(uses)==1,'Reference role/asset not authorized by task');u=uses[0];a=ctx['registry'].get(r.get('asset_id'));require(a is not None,'Unregistered asset')
 local=reference_decision(ctx,a,u)
 require((local is not None and local.get('_local_reference_policy')) or (a.get('status') in ['APPROVED','APPROVED_SCOPE','APPROVED_FOR_M04_T01_USE'] and a.get('usage_permission') in ['APPROVED','ALLOW_SCOPE','USER_APPROVED_M04_T01_USE']),'Asset permission not granted')
 require(not a.get('revoked') and a.get('status')!='REVOKED','Asset revoked')
 require((local is not None and local.get('_local_reference_policy')) or u['purpose'] in a.get('usage_scope',[]),'Reference purpose outside permission')
 require(u['kind'] in ['STRUCTURE','COLOR','STYLE','COMPOSITION','ACTION','EVIDENCE'],'Unknown reference responsibility')
 require(a.get('asset_type') not in ['FULL_DETAIL_PAGE','FULL_PAGE','DETAIL_PAGE'],'Full text page cannot be a photography reference')
 check_responsibility(ctx,a,u)
 if u['kind'] in ['STRUCTURE','COLOR','EVIDENCE']:
  lock=read(ctx['binding']['fixed_product_lock']['path']) if ctx['binding'].get('fixed_product_lock') else {}
  locked=lock.get('product_id')==ctx['product']['product_id'] and any(z['asset_id']==a['asset_id'] and z['sha256']==a['sha256'] for z in lock.get('references',[]))
  require(a.get('product_id')==ctx['product']['product_id'] or locked or ctx['product']['product_id'] in a.get('applicable_product_ids',[]),'Reference product applicability mismatch')
  require(a.get('sku_id') in [None,ctx['product'].get('sku_id')],'Reference SKU mismatch')
 if u['kind']=='EVIDENCE':require(a.get('asset_type') in ['REAL_PRODUCT_PHOTO','REAL_TEST_REPORT','REAL_EVIDENCE'],'Generated image cannot be real evidence')
 require(a.get('sha256')==r['sha256'] and (ctx['root']/a['relative_path']).resolve()==Path(r['path']).resolve(),'Asset file/identity mismatch')
 for k in ['status','usage_permission','product_id','sku_id','asset_type']:
  if k in r:require(r[k]==a.get(k),'Caller asset metadata conflicts with registry: '+k)
 require(ctx['binding']['mode']=='MOCK_TEST' or not (a.get('is_mock') or r.get('is_mock')),'MOCK asset in real task')
 side=Path(r['path']).with_suffix('.asset.json')
 if side.is_file():
  s=read(side);require(all(s.get(k)==a.get(k) for k in ['asset_id','product_id','sku_id','sha256','status','usage_permission','usage_scope','usage_restrictions']),'Registry/sidecar conflict')

def photo_authorization(context,use,receipt,ctx):
 """Reuse scoped formal approval first, then explicitly registered local owner evidence."""
 from approval_store import ApprovalStore
 current=ApprovalStore(HERE).active()
 catalog=read(HERE/'素材职责与摄影审核来源.json')
 records=list(catalog['photo_approvals'])
 records.extend(item['record'] for item in current.values() if item['section']=='photo_approvals')
 same_scope=lambda row: all(row.get(k)==v for k,v in context.items())
 if any(same_scope(row) for row in records):
  return scoped_approval('photo_approvals',context)
 # A withdrawal of this task or image cannot be bypassed by a new local record.
 for row in records:
  source=read(checked_ref(row['execution_records'],{})['path'])
  same_task=all(row.get(k)==context[k] for k in ('product_id','sku_id','template_id','photo_object_id','group_id','task_id','run_id'))
  require(not (same_task or source.get('image',{}).get('sha256')==use['image']['sha256']),
          'Local review conflicts with formal photography history')
 refs=read(HERE/'当前显式任务执行入口_GLOBAL_R01.json').get('local_owner_reviews',[])
 policies=[(ref,read(checked_ref(ref,{})['path'])) for ref in refs]
 matches=[(ref,p) for ref,p in policies if p.get('scope')==context]
 require(len(matches)==1,'Missing authoritative scoped approval; supply current owner evidence')
 policy_ref,policy=matches[0]
 effective(policy)
 require(policy.get('mode')=='LOCAL_OWNER_REVIEW' and policy.get('formal_release') is False
         and policy.get('status')=='ACTIVE' and use['kind']=='CURRENT_GENERATION','Invalid local review mode')
 require(policy['image']==use['image'] and policy['actual_request']==use['request_ref']
         and policy['execution_records']==use['execution_records']
         and policy['quality_review']==receipt['quality_review'],'Local evidence binding mismatch')
 template=ctx['manifest']['templates'][context['template_id']]
 require(policy['template']=={k:template[k] for k in ('path','sha256')},'Local template mismatch')
 checked_ref(policy['template'],{})
 confirmations=policy['confirmations']
 require(len(confirmations)==1,'Local owner confirmation missing or ambiguous')
 owner=read(checked_ref(confirmations[0],{})['path']);effective(owner)
 require(owner.get('formal_release') is False and owner['source_task']==use['source_task']
         and owner['image']==use['image'] and owner['actual_request']==use['request_ref']
         and owner['scope']==context,'Owner confirmation scope mismatch')
 raw=read(checked_ref(owner['source_ref'],{})['path'])
 require(raw.get('answer')==owner.get('owner_statement') and bool(raw.get('question'))
         and bool(raw.get('answer')) and raw.get('confirmed') is True
         and bool(raw.get('recorded_at')),'Missing original owner answer')
 effective(raw)
 qa=read(checked_ref(policy['quality_review'],{})['path']);effective(qa)
 require(qa['human_source_refs']==confirmations and qa['source_task']==owner['source_task']
         and qa['image']==owner['image'] and qa['actual_request']==owner['actual_request']
         and qa['formal_release'] is False,'Local QA scope mismatch')
 require(all(qa['qa'].get(k)=='PASS' for k in ('minimum_visual','visible_product_fidelity','hard_safety')),
         'Three owner QA checks required')
 return {'mode':'LOCAL_OWNER_REVIEW','owner_ref':confirmations[0],'policy_ref':policy_ref,
         'policy_revision':digest(policy),'execution_records':use['execution_records'],'formal_release':False}


def check_commercial_photos(module,photos,ctx,task,technical,anchor=None):
 """Consume task-selected existing approval records, never caller supplied PASS alone."""
 policies=ctx['binding'].get('photo_uses',{}).get(module,{ });rows=[]
 for obj,photo in photos.items():
  require(obj in policies,'Photography output has no task scope');u=policies[obj]
  checked_ref(photo,{});checked_ref(u['image'],{})
  require(photo['sha256']==u['image']['sha256'] and Path(photo['path']).resolve()==Path(u['image']['path']).resolve(),'Output differs from task-bound image')
  require(ctx['binding']['mode']=='MOCK_TEST' or not photo.get('is_mock'),'MOCK output in real task')
  matches=consumed(ctx,[photo])
  for a in matches:
   require(a.get('status') in ['APPROVED','APPROVED_SCOPE','APPROVED_FOR_M04_T01_USE'] and a.get('usage_permission') in ['ALLOW_SCOPE','APPROVED','USER_APPROVED_M04_T01_USE'],'Output asset revoked/unapproved')
   if not technical:
    require(a.get('product_id')==ctx['product']['product_id'] and a.get('sku_id')==ctx['product'].get('sku_id'),'Output asset product/SKU mismatch')
    require(u.get('asset_purpose',u.get('purpose')) in a.get('usage_scope',[]),'Output outside Registry usage scope')
   require(technical or a.get('asset_type') in ['AI_GENERATED_PRODUCT_DETAIL','AI_GENERATED_PRODUCT_PHOTO','COMMERCIAL_PHOTOGRAPHY'],'Original/reference image is not commercial photography')
  if u['kind']=='HISTORICAL_REPLAY':
   require(technical and ctx['binding']['mode']=='REAL_TASK','Historical replay cannot grant production permission')
   require(bool(u.get('records')),'Historical provenance missing')
   for r in u['records']:checked_ref(r,{})
   checked_ref(u['composition_ref'],{});old=read(u['composition_ref']['path']);prior=old['photos'][obj]
   require(old['module']==module and all(prior.get(k)==u['image'][k] for k in ['path','sha256']),'Historical image/object lineage mismatch')
   source=old['source_refs']['task_data'];checked_ref(source,{})
   require(any(t.get('product_id')==ctx['product']['product_id'] and t['binding']['template_id']==module and t['binding']['photo_object_id']==obj for t in read(source['path'])['photo_tasks']),'Historical product lineage mismatch')
  else:
   require(u['kind'] in ['CURRENT_GENERATION','APPROVED_REUSE','MOCK_TEST'],'Unknown photography scope')
   require(u['kind']!='MOCK_TEST' or (technical and ctx['binding']['mode']=='MOCK_TEST'),'MOCK review in real task')
   require(photo.get('execution_records')==u['execution_records'],'Unbound photography receipt')
   checked_ref(u['execution_records'],{});receipt=read(u['execution_records']['path'])
   require(u['source_task']['product_id']==ctx['product']['product_id'] and u['source_task'].get('sku_id')==ctx['product'].get('sku_id'),'Photography belongs to another product/SKU')
   require(u['source_task']['template_id']==module and u['source_task']['photo_object_id']==obj,'Photography source template/object mismatch')
   require(technical or not receipt.get('is_mock'),'MOCK receipt in real production')
   require(all(receipt.get(k)==u['source_task'].get(k) for k in ['product_id','sku_id','group_id','task_id','run_id','template_id','photo_object_id']),'Receipt source task/SKU mismatch')
   mock=technical and ctx['binding']['mode']=='MOCK_TEST' and u['kind']=='MOCK_TEST'
   effective(receipt,mock)
   require(mock or receipt.get('execution')!='MOCK_TEST_ONLY','MOCK photography proof')
   context=approval_context(ctx,module,obj,u['source_task'])
   require(receipt.get('review')=='PASS_FOR_DEPENDENTS' and not receipt.get('revoked') and receipt.get('status')!='REVOKED','Photography approval revoked/failed')
   require(receipt['image']==u['image'],'Receipt image mismatch')
   checked_ref(u['request_ref'],{});request=read(u['request_ref']['path'])
   if receipt.get('actual_request'):require(receipt['actual_request']==u['request_ref'],'Receipt request mismatch')
   if u['kind'] in ['CURRENT_GENERATION','MOCK_TEST']:
    current_request_check=check_current_photo_request(module,obj,u,receipt,ctx,task,technical,anchor)
   require(u.get('purpose')==ctx['binding']['module_purposes'][module],'Photography reuse purpose mismatch')
   if u['kind']=='APPROVED_REUSE':
    require(receipt.get('approval_event')==u['approval_event'],'Receipt approval event mismatch')
    approved_parent(u['approval_event'],photo,context|dict(role='COMMERCIAL_INSERT',purpose=u['purpose']))
   else:
    require(bool(u.get('reviews')),'Product/quality review files missing')
    require({r['role'] for r in u['reviews']}=={'PRODUCT_FIDELITY','PHOTOGRAPHY_QUALITY'},'Required review responsibilities missing')
    for rr in u['reviews']:
     checked_ref(rr['source'],{});review=read(rr['source']['path'])
     effective(review,mock)
     require(receipt.get('quality_review')==rr['source'],'Receipt quality source mismatch')
     roles={'PRODUCT_FIDELITY':'/product_fidelity','PHOTOGRAPHY_QUALITY':'/photography_quality'} if mock else {
         'PRODUCT_FIDELITY':'/items/product_structure','PHOTOGRAPHY_QUALITY':'/result'}
     direct_field={'PRODUCT_FIDELITY':'/product_fidelity','PHOTOGRAPHY_QUALITY':'/photography_quality'}[rr['role']]
     require(rr['decision_pointer'] in {roles[rr['role']],direct_field} and rr['image_pointer']=='/image/sha256','Wrong review responsibility')
     decision=pointer(review,rr['decision_pointer'])
     positive={'PASS_MOCK_ONLY'} if mock else {'PASS','PASS_WITHIN_VISIBLE_LOCAL_SCOPE','PASS_FOR_CURRENT_TEST_COMPOSITE'}
     require(isinstance(decision,str) and decision.split(':',1)[0] in positive,'Review lacks positive decision')
     if not mock:
      require(all(isinstance(v,str) and v.split(':',1)[0] in {'PASS','PASS_VISUAL_ONLY','PASS_WITHIN_VISIBLE_LOCAL_SCOPE','PASS_FOR_THIS_TEST_COMPOSITE'}
                  for k,v in review.get('items',{}).items() if k!='boundaries'),'Quality review item failed')
     require(pointer(review,rr['image_pointer'])==photo['sha256'],'Review belongs to another image')
     require(pointer(review,rr['decision_pointer'])==rr['accepted_decision'],'Review decision failed')
   if not mock:
    grant=photo_authorization(context|dict(kind=u['kind'],purpose=u['purpose']),u,receipt,ctx)
    require(grant['execution_records']==u['execution_records'],'Photography receipt outside authoritative approval')
   if u['kind']=='CURRENT_GENERATION':
    slot_task=bound_photo_task(ctx,module,obj)
    require(receipt.get('source_refs',[])==slot_task.get('actual_references',[]),'Receipt reference sources differ from frozen per-photo task')
    for source_path in request.get('referenced_image_paths',[]):
     consumed(ctx,[{'path':source_path,'sha256':sha(source_path)}])
   for r in u.get('records',[]):checked_ref(r,{})
  rows.append({'request_check':current_request_check if u['kind'] in ['CURRENT_GENERATION','MOCK_TEST'] else None,'source_task':u.get('source_task'),'object':obj,'scope':u['kind'],'image':u['image'],'approved_for_task_composition':not technical,'formal_listing_release':False})
  if u['kind']!='HISTORICAL_REPLAY' and not mock and grant.get('mode')=='LOCAL_OWNER_REVIEW':
   rows[-1]['local_confirmation']=grant
 return rows

def check_reuse(manifest,module,photos,nodes,technical):
 """Historical technical fixture only; commercial production uses prepare's normal request/receipt path."""
 require(technical,'Direct reuse branch is historical technical replay only; use the normal photography/receipt entry')
 from PIL import Image
 # task_context has checked the selected current records; historical whole-library hashes stay frozen.
 registry=read(manifest['registry_ref']['path']);records={a['asset_id']:a for a in registry['assets']}
 project=Path(manifest['project_root']).resolve();checks=[]
 require(bool(manifest.get('product_id')),'Missing reuse product')
 for obj,photo in photos.items():
  calls=[c for c in manifest['calls'] if c['template_id']==module and c['target_svg_object']==obj]
  require(len(calls)==1,'Missing or ambiguous direct binding');call=calls[0]
  require(photo.get('asset_id')==call.get('asset_id'),'Asset identity differs from selected binding')
  require(call['purpose']!='PERFORMANCE_EVIDENCE','Generated/photo visuals cannot supply performance evidence')
  if call.get('asset_id'):
   require(call['asset_id'] in records,'Unregistered asset');a=records[call['asset_id']]
   require(a.get('product_id')==manifest['product_id'],'Wrong asset product')
   require(a.get('sku_id')==manifest.get('sku_id'),'Unconfirmed or wrong SKU scope')
   require(a.get('status') in ['APPROVED','APPROVED_SCOPE','APPROVED_FOR_M04_T01_USE'] and a.get('usage_permission') in ['APPROVED','ALLOW_SCOPE','USER_APPROVED_M04_T01_USE'],'Asset permission not granted')
   require(a.get('asset_type') in ['REAL_PRODUCT_PHOTO','AI_GENERATED_PRODUCT_DETAIL'],'Reference/full-page asset is not an insert')
   require(call['purpose'] in a.get('usage_scope',[]),'Purpose outside original permission')
   require(a.get('usage_permission')!='USER_APPROVED_M04_T01_USE' or (module=='M04_T01' and obj=='feature-detail-photo'),'T01-only asset used outside target scope')
   require(a.get('usage_permission')!='USER_APPROVED_M04_T01_USE' or technical,'W01/W02-specific permission does not grant a new page release')
   p=(project/a['relative_path']).resolve();require(p.is_relative_to(project),'Asset escapes original project')
   require(Path(photo['path']).resolve()==p and photo['sha256']==a['sha256'],'Original asset path/SHA mismatch')
   side=p.with_suffix('.asset.json')
   if side.is_file():
    sidecar=read(side)
    require(all(sidecar.get(k)==a.get(k) for k in ['asset_id','product_id','sku_id','sha256','status','usage_permission','usage_scope','usage_restrictions']),'Registry/sidecar conflict')
   scope={k:a.get(k) for k in ['asset_id','product_id','sku_id','asset_type','source','provenance','version','usage_permission','usage_scope','usage_restrictions','evidence_level']}
  else:
   require(technical,'Historical page approval/candidate is restricted to technical replay')
   checked_ref(call['independent_asset_ref'],{});checked_ref(call['source_record_ref'],{})
   require(Path(photo['path']).resolve()==Path(call['independent_asset_ref']['path']).resolve() and photo['sha256']==call['independent_asset_ref']['sha256'],'Historical standalone source mismatch')
   require(call['kind']=='A2_GENERATED_STANDALONE' and call['purpose']=='HISTORICAL_SCENE_REPLAY','Full page/reference cannot be inserted')
   scope={'historical_review':call['approval_scope'],'source_record_ref':call['source_record_ref'],'not_performance_evidence':True}
  # Center crops are invariant under 180-degree EXIF orientation; other rotations need explicit handling.
  with Image.open(photo['path']) as im:
   orientation=im.getexif().get(274,1)
   require(orientation in [1,3],'EXIF orientation requires an explicit derived asset')
   sw,sh=im.size
  node=nodes[obj];box=[float(node.get(k)) for k in ['x','y','width','height']]
  require(node.get('preserveAspectRatio')=='xMidYMid slice','Unexpected crop policy')
  scale=max(box[2]/sw,box[3]/sh);cw,ch=box[2]/scale,box[3]/scale
  crop=[(sw-cw)/2,(sh-ch)/2,(sw+cw)/2,(sh+ch)/2]
  checks.append(dict(target_svg_object=obj,purpose=call['purpose'],source=photo,scope=scope,source_size=[sw,sh],exif_orientation=orientation,image_box=box,crop_source_xyxy=crop,crop_mode='xMidYMid slice',not_performance_evidence=True))
 return checks

def pointer(obj,p):
 for key in p.strip('/').split('/'):
  obj=obj[int(key)] if isinstance(obj,list) else obj[key.replace('~1','/').replace('~0','~')]
 return obj

def resolve(ref):
 require(ref.get('path_base')=='V2_ROOT','Unexpected source root')
 return (V/ref['relative_path']).resolve()

def registry_metadata(registry):
 """Only the library update timestamp is provenance, never a permission rule."""
 return {k:v for k,v in registry.items() if k not in {'assets','updated_at'}}

def bound_photo_task(ctx,module,obj):
 source=ctx['binding'].get('task_refs',{}).get(module,{}).get(obj)
 require(source is not None,'Frozen per-photo task binding missing: '+obj)
 checked_ref(source,{})
 task=read(source['path'])
 require(task.get('photo_object_id')==obj,'Frozen task photo object mismatch')
 return task

def photo_environment(ctx,module):
 manifest=ctx['manifest'];fixed=manifest['templates'][module];checked_ref(fixed,{})
 checked_ref(manifest['task_data'],{});checked_ref(manifest['text_mapping'],{})
 nodes={n.get('id'):n for n in ET.parse(fixed['path']).getroot().iter() if n.get('id')}
 data=read(manifest['task_data']['path'])
 return manifest,nodes,[t for t in data['photo_tasks'] if t['binding']['template_id']==module]

def check_task_prerequisites(module,request,task,ctx,nodes,manifest,tasks,technical,anchor=None):
 """Checks that already have inputs before photography. No result for this task is required."""
 for key in ['group_id','task_id','run_id']:
  require(isinstance(task.get(key),str) and bool(task[key].strip()),'Missing actual '+key)
 require(task.get('product_id')==ctx['product']['product_id'] and task.get('sku_id')==ctx['product'].get('sku_id'),'Product/SKU identity mismatch')
 require(task.get('module_id',module)==module,'Module identity mismatch')
 expected={t['binding']['photo_object_id'] for t in tasks}
 require(task.get('photo_object_id') in expected,'Actual task photo object mismatch')
 require(task==bound_photo_task(ctx,module,task['photo_object_id']),'Actual task differs from authorized task')
 current=next(t for t in tasks if t['binding']['photo_object_id']==task['photo_object_id'])
 require(task.get('depends_on_photo_index')==current.get('depends_on_photo_index'),'Dependency declaration differs from current task source')
 refs=task.get('actual_references',[]);reqpaths=[str(Path(p).resolve()) for p in request.get('referenced_image_paths',[])]
 require(reqpaths==[str(Path(r['path']).resolve()) for r in refs],'Actual request reference order mismatch')
 for r in refs:checked_ref(r,{})
 slots=prompt_slots(request['prompt'])
 visible=current.get('product_visible')
 if 'product_visible' in task or module=='M03_T01':
  require(task.get('product_visible') is visible,'Visibility differs from effective source')
 kinds={u['kind'] for r in refs for u in ctx['binding'].get('asset_uses',[]) if u['asset_id']==r.get('asset_id') and u['role']==r.get('role')}
 if visible is False:
  if module=='M01-A':
   # The existing brand-only branch archives its full negative PRODUCT
   # declaration, rather than M03's identity-only shorthand. Never infer
   # product facts from it or accept an unbound replacement declaration.
   archive=ctx['binding']['request_refs'][module][task['photo_object_id']]['slots'];checked_ref(archive,{})
   require(slots['PRODUCT']==read(archive['path'])['PRODUCT'],'Non-visible M01 declaration contamination')
  else:
   require(slots['PRODUCT'] in [ctx['product']['product_id'],'product_id: '+ctx['product']['product_id']],'Non-visible PRODUCT may contain identity metadata only')
   require(task.get('product_visible') is False,'Product visibility contamination')
  require(kinds<=set(['STYLE','COMPOSITION','ACTION']),'Non-visible product cannot consume product-fact references')
 if visible is True:
  require(slots['PRODUCT'] not in [ctx['product']['product_id'],'product_id: '+ctx['product']['product_id']],'Visible product requires actual facts')
  require(set(ctx['binding'].get('required_reference_kinds',{}).get(module,[]))<=kinds,'Required fact reference responsibilities missing')
 if task.get('depends_on_photo_index') is not None:
  require(module!='M03_T01' and anchor is not None,'Anchor receipt missing')
  receipt_ref=anchor['execution_records'];checked_ref(receipt_ref,{});receipt=read(receipt_ref['path'])
  effective(receipt,technical and ctx['binding']['mode']=='MOCK_TEST')
  parent_obj=receipt.get('photo_object_id');policy=ctx['binding'].get('photo_uses',{}).get(module,{}).get(parent_obj)
  require(policy is not None and policy.get('execution_records')==receipt_ref,'Anchor outside checked photo receipts')
  require(receipt.get('group_id')==task['group_id'],'Cross-group anchor')
  require(receipt.get('task_id')==anchor.get('task_id') and receipt.get('run_id')==anchor.get('run_id'),'Anchor task/run identity mismatch')
  require(receipt.get('product_id')==task['product_id'] and receipt.get('sku_id')==task.get('sku_id'),'Anchor product/SKU mismatch')
  require(parent_obj in ['scene-photo-1','feature-hero-photo'] and parent_obj!=task['photo_object_id'],'Anchor is not hero')
  source=next(t for t in tasks if t['binding']['photo_object_id']==parent_obj)
  if 'candidate_photo_index' in source:require(source['candidate_photo_index']==task['depends_on_photo_index'],'Anchor dependency index mismatch')
  checked_ref(receipt['image'],{});require(receipt['image']['sha256']==anchor['sha256'] and Path(receipt['image']['path']).resolve()==Path(anchor['path']).resolve(),'Anchor bytes mismatch')
  require(receipt['review']=='PASS_FOR_DEPENDENTS' or (technical and receipt['review']=='HISTORICAL_USER_APPROVED_TECH_REPLAY'),'Anchor review not passed')
  require(bool(anchor.get('allowed_features')) and set(anchor['allowed_features'])<=set(['light','color','skin','clothing','photographic_texture']),'Forbidden anchor inheritance role')
  require(reqpaths.count(str(Path(anchor['path']).resolve()))==1,'Actual request missing current anchor')
  parent_task=bound_photo_task(ctx,module,parent_obj) if policy['kind'] in ['CURRENT_GENERATION','MOCK_TEST'] else None
  require(parent_task is None or parent_task.get('depends_on_photo_index') is None,'Cyclic/non-hero photography dependency')
  # Same existing QA and current-approval consumer, not a second authorization path.
  check_commercial_photos(module,{parent_obj:dict(policy['image'],execution_records=receipt_ref)},ctx,task,technical)
 for r in refs:
  if anchor is not None and r.get('role')=='PHOTOGRAPHIC_CONTINUITY' and Path(r['path']).resolve()==Path(anchor['path']).resolve() and r['sha256']==anchor['sha256']:
   require(task.get('depends_on_photo_index') is not None,'Undeclared photographic dependency')
   continue
  check_reference(ctx,r,technical,module,task)

def check_current_photo_request(module,obj,use,receipt,ctx,page_task,technical,anchor=None):
 """Close each current image's task -> frozen request -> actual receipt graph."""
 task=bound_photo_task(ctx,module,obj)
 for key in ['product_id','sku_id','group_id','task_id','run_id']:
  require(use['source_task'].get(key)==task.get(key),'Current output differs from frozen per-photo task: '+key)
 require(task['group_id']==page_task.get('group_id'),'Current output belongs to another page group')
 current={k:v for k,v in ctx['binding']['photo_uses'][module].items() if v['kind'] in ['CURRENT_GENERATION','MOCK_TEST']}
 for key in ['task_id','run_id']:
  identities=[u['source_task'].get(key) for u in current.values()]
  require(all(isinstance(v,str) and v.strip() for v in identities) and len(set(identities))==len(identities),'Current photo identities must be independent: '+key)
 frozen=ctx['binding'].get('request_refs',{}).get(module,{}).get(obj)
 require(frozen is not None,'Frozen task request binding missing: '+obj)
 require(receipt.get('actual_request') is not None,'Current photography actual_request missing')
 require(receipt['actual_request']==use['request_ref'],'Receipt actual request differs from photography request')
 checked_ref(use['request_ref'],{});checked_ref(frozen['request'],{});request=read(use['request_ref']['path'])
 # Existing immutable archive copies can have different physical paths. They
 # must have identical checked bytes and content, then pass the full per-slot
 # task/geometry/reference/scene verification below; a digest alone is not enough.
 require(use['request_ref']['sha256']==frozen['request']['sha256'] and request==read(frozen['request']['path']),'Receipt/slot frozen request mismatch')
 if receipt.get('scene_snapshot'):
  checked_ref(receipt['scene_snapshot'],{});checked_ref(frozen['scene_snapshot'],{})
  require(receipt['scene_snapshot']['sha256']==frozen['scene_snapshot']['sha256'] and read(receipt['scene_snapshot']['path'])==read(frozen['scene_snapshot']['path']),'Receipt scene freeze mismatch')
 manifest,nodes,tasks=photo_environment(ctx,module)
 anchor=task.get('continuity_reference') or anchor
 check_task_prerequisites(module,request,task,ctx,nodes,manifest,tasks,technical,anchor)
 return check_request(module,request,task,ctx,nodes,manifest)


def prepare(module,photos,request=None,task=None,anchor=None,*,manifest_path=None,data_override=None,mapping_override=None,technical=False,omit_optional=False,stage='post'):
 """Only validated output may be consumed. Overrides are explicit task inputs, never repaired."""
 require(manifest_path is not None,'Explicit current task manifest required')
 manifest=read(manifest_path);ctx=task_context(manifest,technical);product=ctx['product']
 require(data_override is None and mapping_override is None,'Use explicit task-bound files, not unverified in-memory overrides')
 for key in ['task_data','text_mapping']:checked_ref(manifest[key],{})
 data=read(manifest['task_data']['path']) if data_override is None else copy.deepcopy(data_override)
 mapping=read(manifest['text_mapping']['path']) if mapping_override is None else copy.deepcopy(mapping_override)
 require(module in manifest['templates'],'Unknown module');fixed=manifest['templates'][module];checked_ref(fixed,{})
 path=Path(fixed['path']).resolve();source=path.read_text(encoding='utf-8-sig');root=ET.fromstring(source);nodes={n.get('id'):n for n in root.iter() if n.get('id')}
 if not module.startswith('M01-'):
  require(fixed['version'] in source[source.index('<metadata>'):source.index('</metadata>')],'Template metadata/version mismatch')
 tasks=[t for t in data['photo_tasks'] if t['binding']['template_id']==module];require(tasks,'Missing photography task')
 require(all(t.get('product_id')==product['product_id'] for t in tasks),'Business task product mismatch')
 require(isinstance(task,dict),'Explicit actual task required, including technical replay')
 require(task.get('product_id')==product['product_id'] and task.get('sku_id')==product.get('sku_id'),'Product/SKU identity mismatch')
 require(task.get('module_id',module)==module,'Module identity mismatch')
 require(technical or not (task.get('is_mock') or task.get('mode')=='MOCK_TEST'),'MOCK task in real production')
 auth=ctx['binding'].get('task_refs',{}).get(module,{}).get(task.get('photo_object_id'))
 require(auth is not None,'Task has no effective authorization');checked_ref(auth,{})
 require(task==read(auth['path']),'Actual task differs from authorized task')
 actual_job={'task':task,'request':request,'photos':photos,'continuity_reference':anchor}
 for row in select_task_dependencies(ctx['registry'],ctx['root'],[actual_job],ctx['binding'].get('photo_uses',{}).get(module)):
  require(ctx['frozen'].get(row['asset_id'])==row,'Unfrozen consumed asset: '+row['asset_id'])
 if request is None:
  for r in task.get('actual_references',[]):check_reference(ctx,r,technical,module,task)
 for t in tasks:
  b=t['binding'];require(b['template_version']==fixed['version'],'Template version mismatch');require(b['template_sha256']==fixed['sha256']==b['template_ref']['sha256'],'Template SHA mismatch');require(resolve(b['template_ref'])==path,'Template path mismatch');require(b['photo_object_id'] in nodes and nodes[b['photo_object_id']].tag.endswith('image'),'Invalid photography object')
 rows=[m for m in mapping['business_objects'] if m['template_ref']['template_id']==module];require(rows or module.startswith('M01-'),'Missing business mapping');values=[]
 for m in rows:
  ref=m['template_ref'];require(ref['version']==fixed['version'] and resolve(ref['file'])==path and ref['file']['sha256']==fixed['sha256'],'Mapping template mismatch')
  require(resolve(m['source'])==Path(manifest['task_data']['path']).resolve(),'Wrong business source')
  try:value=pointer(data,m['source']['json_pointer'])
  except (KeyError,IndexError,TypeError,ValueError) as e:raise ValueError('Missing business content: '+m['target_node_id']) from e
  require(isinstance(value,str),'Content must be a string, not null');require(value==m['value'],'Source/mapping value mismatch')
  if not value.strip():
   require(m.get('content_required') is False,'Required content is empty')
   require('INTENTIONALLY_EMPTY' in json.dumps(m,ensure_ascii=False),'Empty content not explicitly allowed')
  obj=m['target_node_id'];require(obj in nodes,'Missing text object');values.append((obj,value))
 expected={t['binding']['photo_object_id'] for t in tasks};missing=expected-set(photos)
 historical=ctx['binding'].get('photo_uses',{}).get(module,{})
 require(request is not None or (technical and stage=='post' and ctx['binding']['mode']=='REAL_TASK' and photos and all(historical.get(obj,{}).get('kind')=='HISTORICAL_REPLAY' for obj in photos)),'Current/mock photography requires its actual frozen request')
 require(stage in ['pre','post'],'Unknown execution stage')
 if request is not None:check_task_prerequisites(module,request,task,ctx,nodes,manifest,tasks,technical,task.get('continuity_reference') or anchor)
 request_check=check_request(module,request,task,ctx,nodes,manifest) if request is not None else None
 if stage=='pre':
  require(not photos,'Pre-photography does not consume output images')
  require(request is not None,'Actual unsent request required')
  return None,{'module':module,'stage':'PRE_PHOTOGRAPHY_NOT_SENT','task':task,'product_source':ctx['binding']['product_master'],'template':fixed,'request':request,'request_check':request_check,'registry_observed_sha256':ctx['registry_observed_sha256'],'model_calls':0,'photos':{},'png':None,'technical_only':technical,'status':'PASS_PREFLIGHT_NOT_SENT'}
 reuse='calls' in manifest and 'registry_ref' in manifest
 if omit_optional:
  require(reuse and module in ['M04_T01','M04_T02'],'Optional omission only applies to M04 direct reuse')
  optional={'feature-detail-photo'} if module=='M04_T01' else {'feature-secondary-photo'}
  require(missing==optional and set(photos)=={'feature-hero-photo'},'Only the optional auxiliary image may be omitted')
 else:require(set(photos)==expected,'Photography object set mismatch')
 for obj in photos:
  sibling=ctx['binding'].get('task_refs',{}).get(module,{}).get(obj)
  if sibling and historical.get(obj,{}).get('kind') not in ['CURRENT_GENERATION','MOCK_TEST']:
   checked_ref(sibling,{})
   sibling_task=read(sibling['path'])
   for item in sibling_task.get('actual_references',[]):check_reference(ctx,item,technical,module,sibling_task)
 if anchor:consumed(ctx,[anchor])
 if reuse:
  require(Path(manifest['project_root']).resolve()==ctx['root'],'Direct reuse Registry root mismatch')
  require(Path(manifest['registry_ref']['path']).resolve()==Path(ctx['binding']['registry']['path']).resolve(),'Direct reuse Registry differs from task')
 reuse_checks=check_reuse(manifest,module,photos,nodes,technical) if reuse else []
 for obj,ref in photos.items():checked_ref(ref,{})
 require(technical or request is not None,'Formal production requires actual request')
 commercial_checks=check_commercial_photos(module,photos,ctx,task,technical,anchor)
 # Original filling behavior: values only; no design attributes overwritten
 s=source
 for obj,value in values:
  node=nodes[obj];require(not list(node),'Business target must be a leaf text/tspan');node.text=value
  # Same node.text + ElementTree serialization as existing M01 fill_svg; preserve every other template byte.
  encoded=ET.tostring(node,encoding='unicode',short_empty_elements=False).split('>',1)[1].rsplit('</',1)[0]
  pat=r'(<(?:tspan|text)\b[^>]*id="'+re.escape(obj)+r'"[^>]*>).*?(</(?:tspan|text)>)';s,n=re.subn(pat,lambda m:m[1]+encoded+m[2],s,flags=re.S);require(n==1,'Text binding mismatch')
 for obj,ref in photos.items():
  payload=Path(ref['path']).read_bytes();require(hashlib.sha256(payload).hexdigest()==ref['sha256'],'Photo changed during composition')
  pat=r'<image\b[^>]*id="'+re.escape(obj)+r'"[^>]*>';tag=re.search(pat,s);require(tag is not None,'Photo object missing');new=re.sub(r'((?:xlink:)?href=")[^"]*(")',lambda m:m[1]+'data:'+(mimetypes.guess_type(ref['path'])[0] or 'image/png')+';base64,'+base64.b64encode(payload).decode()+m[2],tag[0]);s=s.replace(tag[0],new,1)
 s=re.sub(r'(<g\b[^>]*id="layout-preview-labels")',r'\1 display="none"',s)
 if omit_optional:
  # Task instance only: omit the lower auxiliary region; leave the original template intact.
  for obj in missing:s=re.sub(r'(<g\b[^>]*id="'+re.escape(obj)+'-layer")',r'\1 display="none"',s)
  hero=nodes['feature-hero-photo'];height=float(hero.get('y'))+float(hero.get('height'))
  s=re.sub(r'(<svg\b[^>]*\bheight=")[^"]+"',lambda m:m[1]+str(int(height))+'"',s,count=1)
  s=re.sub(r'viewBox="[^"]+"',f'viewBox="0 0 {root.get("width")} {int(height)}"',s,count=1)
 # Reopen the current selected Registry and sidecars before returning a composition.
 final_ctx=task_context(manifest,technical)
 if request is not None:check_task_prerequisites(module,request,task,final_ctx,nodes,manifest,tasks,technical,task.get('continuity_reference') or anchor)
 else:
  for item in task.get('actual_references',[]):check_reference(final_ctx,item,technical,module,task)
 check_commercial_photos(module,photos,final_ctx,task,technical,anchor)
 for item in [*task.get('actual_references',[]),*photos.values()]:
  consumed(final_ctx,[item])
 ET.fromstring(s)
 return s,{'module':module,'task':task,'request_check':request_check,'product_source':ctx['binding']['product_master'],'registry_observed_sha256':ctx['registry_observed_sha256'],'source_refs':{'task_data':manifest['task_data'],'text_mapping':manifest['text_mapping']},'template':fixed,'business_values':dict(values),'photos':photos,'direct_reuse_checks':reuse_checks,'commercial_photography_checks':commercial_checks,'omitted_optional_objects':sorted(missing),'layout_variant':'HERO_ONLY_INSTANCE' if omit_optional else 'EXISTING_FULL_LAYOUT','request_checked':request is not None,'technical_only':technical,'status':'PASS_PREPARE_NOT_VISUAL_APPROVAL'}
def selection_cli(args):
 """Prepare only the asset_records field for a *new* task binding, before freezing it."""
 parser=argparse.ArgumentParser(description=selection_cli.__doc__)
 parser.add_argument('binding');parser.add_argument('module');parser.add_argument('output')
 parser.add_argument('jobs',nargs='+')
 opts=parser.parse_args(args);binding=read(opts.binding)
 if binding['mode']=='REAL_TASK':
  schema_ref=read(HERE/'当前显式任务执行入口_GLOBAL_R01.json')['asset_source']['schema_ref']
  validate_registry_contract(binding['registry']['path'],schema_ref)
 registry=read(binding['registry']['path']);records={a['asset_id']:a for a in registry['assets']}
 require(len(records)==len(registry['assets']),'Duplicate Registry identity')
 rows=select_task_dependencies(records,Path(binding['project_root']).resolve(),
         [read(path) for path in opts.jobs],binding.get('photo_uses',{}).get(opts.module))
 for a in rows:checked_ref({'path':str(Path(binding['project_root'])/a['relative_path']),'sha256':a['sha256']},{})
 from m01_data_R02 import write
 write(Path(opts.output),{'asset_records':rows})

if __name__=='__main__':
 import sys
 if sys.argv[1:2]==['select-assets']:
  selection_cli(sys.argv[2:])
  sys.exit(0)
 p=argparse.ArgumentParser();p.add_argument('module');p.add_argument('input');p.add_argument('output');p.add_argument('--technical',action='store_true');p.add_argument('--direct-reuse',action='store_true');p.add_argument('--omit-optional',action='store_true');p.add_argument('--manifest',type=Path);p.add_argument('--stage',choices=['pre','post'],default='post');a=p.parse_args();inp=read(a.input)
 require(not a.direct_reuse or a.module in ['M04_T01','M04_T02'],'Direct reuse is M04-only')
 s,r=prepare(a.module,inp.get('photos',{}),inp.get('request'),inp.get('task'),inp.get('continuity_reference'),manifest_path=a.manifest or inp.get('manifest_path'),technical=a.technical,omit_optional=a.omit_optional,stage=a.stage)
 out=Path(a.output);receipt=out if a.stage=='pre' else out.with_suffix('.receipt.json');require(not out.exists() and not receipt.exists(),'Refuse overwrite')
 out.parent.mkdir(parents=True,exist_ok=True)
 if s is not None:
  ET.fromstring(s);out.write_text(s,encoding='utf-8');r['svg']={'path':str(out.resolve()),'sha256':sha(out)}
 r.update(task=inp['task'],stage=a.stage,model_calls=0,png=None,producer={'path':str(Path(__file__).resolve()),'sha256':sha(__file__)},formal_listing_release=False)
 receipt.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8')


