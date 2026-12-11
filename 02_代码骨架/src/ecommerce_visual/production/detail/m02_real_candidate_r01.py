"""M02 real-product candidate R01: read-only validation, never an execution permit.

A separate candidate API; existing MOCK RuntimeProfile/TaskPlan and receipts stay unchanged.
Uses PowerShell's standard JSON Schema validator and existing receipt SHA/freeze helpers.
"""
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path,PurePosixPath
import json,subprocess,time,xml.etree.ElementTree as ET
from .receipt_integration_r01 import sha,digest
from .runtime_profile import _freeze,_plain

VERSION='M02_REAL_TASK_READ_ONLY_CONTRACT_R01_CANDIDATE'
PHOTOS=('scene-photo-1','scene-photo-2','scene-photo-3')
CHECKS=('PRODUCT_FIDELITY','PHOTOGRAPHY_QUALITY','facts','reference_roles','copy_separation','image_geometry')
CONTRACT_SCHEMA_SHA='f8d45e48aa6b0621f4b2960166b7ddc5387a01555384cc2197a34c94beb24e98'
B031_PUBLIC_PINS={'sources.json': '4377a93f0ed3594c68936394e0960bcd0d72fc0c348261c4ee17b43d7cad4da1', 'three_slot_binding_candidates.json': '523afe93864bc0706f05cae3ada5867e3f1a44c36080af20174b9a47bf7944e4'}
R06_SHA='d2a473a245205032fe453128fd8187d9f264125aa6e262565fde95f44b5bd623'
BLOCKERS=('PRDPREFILL_REAL_APPLICABILITY_UNVERIFIED','REAL_NATIVE_EXECUTION_CONTRACT_UNVERIFIED','REAL_REGISTRY_ROUTING_UNVERIFIED','TEMPLATE_EXECUTION_NOT_CONFIRMED','REAL_REVIEWS_PENDING_18','PRODUCTION_NOT_AUTHORIZED')
class CandidateError(ValueError):pass
def need(ok,code):
 if not ok:raise CandidateError(code)
def read(path):
 def pairs(rows):
  d={}
  for k,v in rows:
   need(k not in d,'DUPLICATE_JSON_KEY');d[k]=v
  return d
 def invalid(x):raise CandidateError('NON_FINITE_JSON')
 return json.loads(Path(path).read_text('utf-8-sig'),object_pairs_hook=pairs,parse_constant=invalid)
def geometry(template,bbox_source,photo):
 """Read source coordinates; do not alter SVG, render or add geometric tolerance."""
 r=ET.parse(template).getroot();nodes={n.get('id'):n for n in r.iter() if n.get('id')};parents={c:p for p in r.iter() for c in p};n=nodes[photo]
 for node in [n,parents[n],nodes[photo+'-clip']]:need('transform' not in node.attrib,'UNSUPPORTED_TRANSFORM')
 box=[float(Decimal(n.get(k))) for k in ('x','y','width','height')];clip=nodes[photo+'-clip'];rects=list(clip);need(len(rects)==1 and rects[0].tag.endswith('rect'),'CLIP_CONTRACT_UNSUPPORTED')
 clipbox=[float(Decimal(rects[0].get(k))) for k in ('x','y','width','height')]
 need(box==clipbox and parents[n].get('clip-path')=='url(#'+photo+'-clip)','IMAGE_CLIP_MISMATCH')
 caption='scene-caption-'+photo[-1];b=next(b for b in read(bbox_source) if b['id']==caption)
 need(''.join(nodes[caption].itertext())==b['text'],'HISTORICAL_TEXT_METRICS_MISMATCH')
 # Historical measured glyph box plus the SVG's 0.6px stroke (0.3px per side).
 # This is a proposed exclusion region, not a new measured/approved semantic safe area.
 ex=[float(Decimal(str(b['x']))-Decimal('.3')),float(Decimal(str(b['y']))-Decimal('.3')),float(Decimal(str(b['width']))+Decimal('.6')),float(Decimal(str(b['height']))+Decimal('.6'))]
 return dict(image_box=box,clip_id=photo+'-clip',clip_box=clipbox,preserve_aspect_ratio=n.get('preserveAspectRatio'),text_exclusion=ex,safe_region=clipbox,safe_region_excludes=[ex],text_metrics_status='HISTORICAL_PINNED_NOT_RERENDERED',safe_area_status='CANDIDATE_NOT_APPROVED')

@dataclass(frozen=True)
class RealCandidatePlanR01:
 status:str
 task_identity:object
 photo_order:tuple
 validated:object
 snapshots:object
 execution_blockers:tuple=BLOCKERS
 execution_allowed:bool=False
 production_authorized:bool=False
 def audit(self):return _plain(self.__dict__)

class CandidateSession:
 """Reports are local observations, not imported PASS/QA/production authorization.

 Freshness is checked by source SHA and a live registration with a 300-second maximum.
 No native compiler, prepare function, model, approval store or output renderer is called.
 """
 def __init__(self,roots,*,powershell,ttl_seconds=300):
  need(0<ttl_seconds<=300,'TTL_POLICY_INVALID');self.roots={k:Path(p).resolve() for k,p in roots.items()};self.powershell=Path(powershell).resolve();self.ttl=ttl_seconds;self._issued={}
  need(set(self.roots)=={'B031_PUBLIC','B031_ORIGINAL','B032_DATA','TEMPLATES','B032_CONTRACT'},'ROOT_SET_INVALID')
 def _validate(self,packet):
  observed={}
  def pin(p):p=Path(p).resolve();observed[str(p)]=sha(p);return p
  def source(ref):
   need(isinstance(ref,dict) and set(ref)=={'root','path','sha256'},'SOURCE_REF_INVALID');need(ref['root'] in self.roots,'SOURCE_ROOT_INVALID')
   q=PurePosixPath(ref['path']);need(not q.is_absolute() and '..' not in q.parts and '\\' not in ref['path'] and ':' not in ref['path'],'SOURCE_PATH_FORBIDDEN')
   p=(self.roots[ref['root']]/str(q)).resolve();need(p.is_relative_to(self.roots[ref['root']]),'SOURCE_PATH_ESCAPE');need(p.is_file() and sha(p)==ref['sha256'],'SOURCE_SHA_MISMATCH');pin(p);return p
  packet=Path(packet).resolve();need(packet.is_relative_to(self.roots['B032_DATA']),'PACKET_OUTSIDE_DATA');env=read(pin(packet));need(set(env)=={'contract_id','task','binding','manifest'} and env['contract_id']==VERSION,'ENVELOPE_INVALID')
  t,b,m=(read(source(env[k])) for k in ('task','binding','manifest'))
  need(b['task_ref']==env['task'] and m['binding_ref']==env['binding'],'DOCUMENT_REFERENCE_MISMATCH')
  ps=[read(source(ref)) for ref in b['projections']];lineage=read(source(b['lineage']));reviews=read(source(b['reviews']))
  schema_path=source(m['contract_ref']);need(m['contract_ref']['sha256']==CONTRACT_SCHEMA_SHA,'UNTRUSTED_CONTRACT_SCHEMA');need(schema_path==self.roots['B032_CONTRACT']/(VERSION+'.schema.json'),'SCHEMA_IDENTITY_MISMATCH')
  bundle=dict(task=t,binding=b,manifest=m,projections=ps,lineage=lineage,reviews=reviews)
  command="[Console]::InputEncoding=[System.Text.UTF8Encoding]::new($false);[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false);$ErrorActionPreference='Stop';$v=[Console]::In.ReadToEnd()|ConvertFrom-Json;$ok=Test-Json -Json ($v.data|ConvertTo-Json -Depth 80 -Compress) -SchemaFile $v.schema -ErrorAction SilentlyContinue; if(-not $ok){exit 2};[Console]::Out.Write('SCHEMA_VALID')"
  result=subprocess.run([str(self.powershell),'-NoProfile','-NonInteractive','-Command',command],input=json.dumps(dict(schema=str(schema_path),data=bundle),ensure_ascii=False,allow_nan=False),capture_output=True,text=True,encoding='utf8',timeout=45)
  need(result.returncode==0 and result.stdout=='SCHEMA_VALID','CANDIDATE_SCHEMA_REJECTED');pin(self.powershell)
  ident=t['identity'];need(all(d['identity']==ident for d in [b,m,lineage,*ps]),'TASK_RUN_GROUP_IDENTITY_MISMATCH')
  need(t['mode']=='REAL_TASK' and t['scope']=='READ_ONLY_CANDIDATE' and ident['sku_id'] is None,'REAL_SCOPE_OR_SKU_INVALID')
  master=read(source(b['product_master']));lock=read(source(b['fixed_test_permission']));selector=read(source(b['selector']));override=read(source(b['override']))
  need(all(d['product_id']==ident['product_id'] for d in [master,lock,selector,override]),'PRODUCT_IDENTITY_MISMATCH');need(master.get('sku_id') is None and lock.get('sku_id') is None,'SKU_CHANGED')
  need(lock['status']=='USER_CONFIRMED_LOCKED' and lock['product_master']['sha256']==b['product_master']['sha256'] and lock['effective_structure']['sha256']==b['selector']['sha256'] and lock['mandatory_override']['sha256']==b['override']['sha256'],'FIXED_PERMISSION_SCOPE_MISMATCH')
  need(master['primary_color']==t['primary_color'],'COLOR_SOURCE_MISMATCH')
  for name,ref in [('sources.json',b['b031_source_index']),('three_slot_binding_candidates.json',b['b031_history_index'])]:need(ref==dict(root='B031_PUBLIC',path=name,sha256=B031_PUBLIC_PINS[name]),'B031_BASELINE_INDEX_MISMATCH')
  index=read(source(b['b031_source_index']))['records'];history=read(source(b['b031_history_index']))
  def original(ref):
   p=source(ref);rows=[r for r in index if r['archive_alias']+'/'+r['member']==ref['path']];need(ref['root']=='B031_ORIGINAL' and len(rows)==1,'ORIGINAL_SOURCE_NOT_DECLARED');r=rows[0];need(r['exact_original'] and r['original_sha256']==ref['sha256'],'DERIVATIVE_NOT_ORIGINAL');return p
  for ref in (b['product_master'],b['fixed_test_permission'],b['selector'],b['override']):original(ref)
  need(len(b['fixed_reference_catalog'])==4,'FIXED_REFERENCE_COUNT')
  from PIL import Image
  for item,expected in zip(b['fixed_reference_catalog'],lock['references'],strict=True):
   need(item['asset_id']==expected['asset_id'] and item['source']['sha256']==expected['sha256'] and item['role']==expected['role'] and item['permission_source']==b['fixed_test_permission'],'FIXED_REFERENCE_ROLE_OR_SCOPE_MISMATCH')
   with Image.open(original(item['source'])) as image:image.verify()
  template=source(m['template_ref']);need(m['template_ref']['sha256']==R06_SHA,'TEMPLATE_VERSION_MISMATCH')
  need(tuple(p['photo_id'] for p in t['photos'])==PHOTOS and tuple(p['photo_id'] for p in ps)==PHOTOS,'PHOTO_ORDER_MISMATCH')
  for i,(photo,projection,old) in enumerate(zip(t['photos'],ps,history,strict=True),1):
   need(photo['sequence']==i and photo['photo_id']==old['photo_id'],'PHOTO_SEQUENCE_MISMATCH')
   
   for key,sid in [('history_input',old['latest_observed_source_id']),('history_review',old['historical_review_source_id'])]:
    row=next(r for r in index if r['source_id']==sid);need(photo[key]==dict(root='B031_ORIGINAL',path=row['archive_alias']+'/'+row['member'],sha256=row['actual_sha256']),'HISTORICAL_SOURCE_IDENTITY_MISMATCH')
   inp=read(original(photo['history_input']));rev=read(original(photo['history_review']))
   need(inp['task_id']==old['latest_observed_task_id'] and inp['product_id']==ident['product_id'],'HISTORICAL_TASK_MISMATCH')
   need(photo['scene_id']==inp['scene_binding']['scene_id'] and photo['activity']==inp['scene_binding']['activity'],'HISTORICAL_ACTION_CHANGED')
   need(rev['result']==old['historical_result'] and rev['human_review']==old['historical_human_review'],'HISTORICAL_REVIEW_UPGRADED')
   need(len(photo['actual_references'])==len(old['historical_references']),'REFERENCE_COUNT_MISMATCH')
   for ref,expected in zip(photo['actual_references'],old['historical_references'],strict=True):
    need(ref['source']['sha256']==expected['sha256'] and ref['role']==expected['role'] and ref['asset_id']==expected['asset_id'],'REFERENCE_ORDER_ROLE_MISMATCH');original(ref['source'])
   need(projection['task_ref']==env['task'] and projection['template_ref']==m['template_ref'],'PROJECTION_BINDING_MISMATCH')
   g=projection['geometry'];need(g['text_bbox_source']['root']=='TEMPLATES' and g['text_bbox_source']['path']=='R06_text_bbox.json' and g['text_bbox_source']['sha256']=='6a99524a6b2ab5e9d05d43231aa80c64dd6e83bbc504886f1a18ed6dc0fd2f03','TEXT_BBOX_SOURCE_MISMATCH');measured=geometry(template,source(g['text_bbox_source']),photo['photo_id']);need({k:v for k,v in g.items() if k!='text_bbox_source'}==measured,'EXACT_GEOMETRY_MISMATCH')
  expected_fields=[('identity.product_id',b['product_master'],'/product_id','JSON_MASTER'),('identity.sku_id',b['product_master'],'/sku_id','JSON_MASTER'),('primary_color',b['product_master'],'/primary_color','JSON_MASTER'),('structure_rules',b['selector'],'/rules','JSON_STRUCTURE'),('silicone_location',b['override'],'/rule','OWNER_OVERRIDE')]
  for f,expected in zip(lineage['fields'],expected_fields,strict=True):
   need((f['target'],f['source'],f['json_pointer'],f['source_type'])==expected and f['stages']==['STRUCTURE_PREPARATION','PRE_PLANNED','POST_PLANNED'],'PRD_LINEAGE_CHANGED');v=read(source(f['source']))
   for key in f['json_pointer'].strip('/').split('/'):need(key in v,'PRD_SOURCE_FIELD_MISSING');v=v[key]
  need([(r['photo_id'],r['check']) for r in reviews]==[(p,k) for p in PHOTOS for k in CHECKS],'REVIEW_TODOS_NOT_INDEPENDENT')
  need(all(r['task_ref']==env['task'] and r['template_ref']==m['template_ref'] for r in reviews),'REVIEW_INPUT_BINDING_MISMATCH')
  pin(__file__);pin(Path(__file__).with_name('receipt_integration_r01.py'));pin(Path(__file__).with_name('runtime_profile.py'))
  return RealCandidatePlanR01('READ_ONLY_VALIDATED_EXECUTION_BLOCKED',_freeze(ident),PHOTOS,_freeze(dict(schema='CANDIDATE_VALID',product='IDENTITY_MATCH',sku='NULL_PRESERVED',prd='JSON_FIELD_LINEAGE_DECLARED_EXECUTION_UNVERIFIED',fixed_references='4_SHA_AND_ROLE_MATCH',historical_references='15_ORDER_AND_ROLE_MATCH',geometry='3_EXACT_IMAGE_AND_CLIP_MATCH',reviews='18_PENDING_0_APPROVED',template_execution_approval='NOT_CONFIRMED')), _freeze(observed))
 def build(self,packet):
  try:plan=self._validate(packet)
  except CandidateError:raise
  except (KeyError,TypeError,IndexError,OSError,json.JSONDecodeError,ET.ParseError) as exc:raise CandidateError('INVALID_CANDIDATE_INPUT') from exc
  self._issued[id(plan)]=(plan,time.monotonic()+self.ttl);return plan
 def check_fresh(self,plan):
  issued=self._issued.get(id(plan));need(issued is not None and issued[0] is plan,'PLAN_NOT_LIVE_REGISTERED');need(time.monotonic()<=issued[1],'READ_ONLY_EVIDENCE_EXPIRED')
  for path,pin in plan.snapshots.items():need(Path(path).is_file() and sha(path)==pin,'INPUT_OR_DEPENDENCY_CHANGED')
  return plan
