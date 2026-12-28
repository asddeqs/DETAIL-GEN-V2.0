"""B03.2 independent positive, tamper, permission and freshness tests. No native execution."""
import copy,dataclasses,hashlib,json,subprocess,sys,tempfile,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'02_代码骨架/src'))
from ecommerce_visual.production.detail.m02_real_candidate_r01 import CandidateSession,CandidateError,read,PHOTOS
OUT=ROOT/'03_交付产物/B03_2_M02';DEVICE=read(OUT/'local/device.json');PWSH=subprocess.check_output(['where.exe','pwsh'],text=True).splitlines()[0]

def mutated_case(change):
 folder=Path(tempfile.mkdtemp(prefix='negative_',dir=OUT/'local')).resolve();assert folder.is_relative_to((OUT/'local').resolve())
 values={p.name:read(p) for p in Path(DEVICE['roots']['B032_DATA']).glob('*.json')};change(values);done={}
 def materialize(n):
  if n in done:return done[n]
  def walk(x):
   if isinstance(x,dict):
    x={k:walk(v) for k,v in x.items()}
    if set(x)=={'root','path','sha256'} and x['root']=='B032_DATA':x['sha256']=materialize(x['path'])
    return x
   if isinstance(x,list):return [walk(v) for v in x]
   return x
  data=(json.dumps(walk(values[n]),ensure_ascii=False,indent=2)+'\n').encode('utf8');p=folder/n;p.write_bytes(data);done[n]=hashlib.sha256(data).hexdigest();return done[n]
 materialize('packet.json');roots=dict(DEVICE['roots'],B032_DATA=str(folder));return roots,folder/'packet.json'

def alter(doc,fn):return lambda v:fn(v[doc])
NEGATIVES={
 'wrong_product':(alter('task.json',lambda d:d['identity'].update(product_id='OTHER_PRODUCT')),'SCHEMA'),
 'invented_sku':(alter('task.json',lambda d:d['identity'].update(sku_id='INVENTED_SKU')),'SCHEMA'),
 'missing_required_binding':(alter('binding.json',lambda d:d.pop('selector')),'SCHEMA'),
 'historical_permission_promoted':(alter('task.json',lambda d:d['photos'][0]['actual_references'][0].update(allowed_use='PRODUCTION_INPUT')),'SCHEMA'),
 'missing_sku':(alter('task.json',lambda d:d['identity'].pop('sku_id')),'SCHEMA'),
 'unknown_recursive_field':(alter('task.json',lambda d:d['photos'][0].update(unknown_field=1)),'SCHEMA'),
 'null_required_action':(alter('task.json',lambda d:d['photos'][0].update(activity=None)),'SCHEMA'),
 'wrong_type_sequence':(alter('task.json',lambda d:d['photos'][0].update(sequence='1')),'SCHEMA'),
 'wrong_run_binding':(alter('binding.json',lambda d:d['identity'].update(run_id='OTHER_RUN')),'IDENTITY'),
 'geometry_changed_001':(alter('projection_scene-photo-1.json',lambda d:d['geometry']['image_box'].__setitem__(1,536.001)),'GEOMETRY'),
 'clip_changed':(alter('projection_scene-photo-2.json',lambda d:d['geometry']['clip_box'].__setitem__(2,555)),'GEOMETRY'),
 'reference_order_changed':(alter('task.json',lambda d:d['photos'][0]['actual_references'].reverse()),'REFERENCE_ORDER_ROLE'),
 'black_used_as_structure':(alter('binding.json',lambda d:d['fixed_reference_catalog'][3].update(role='STRUCTURE_FACT')),'ROLE_OR_SCOPE'),
 'historical_action_changed':(alter('task.json',lambda d:d['photos'][2].update(activity='invented new action')),'ACTION_CHANGED'),
 'prd_source_pointer_changed':(alter('prd_lineage.json',lambda d:d['fields'][0].update(json_pointer='/product_specifications')),'LINEAGE'),
 'prd_exemption_inherited':(alter('prd_lineage.json',lambda d:d.update(not_applicable_verified=True)),'SCHEMA'),
 'production_requested':(alter('task.json',lambda d:d.update(production_authorized=True)),'SCHEMA'),
 'manual_semantic_PASS':(alter('review_todos.json',lambda d:d[2].update(status='PASS',reviewer='manual fake')),'SCHEMA'),
 'template_approval_forged':(alter('manifest.json',lambda d:d.update(template_status='APPROVED')),'SCHEMA'),
 'approval_instruction_added':(alter('task.json',lambda d:d.update(approval_instructions=[{'grant':'production'}])),'SCHEMA'),
}
def wrong_template(v):
 ref=dict(root='TEMPLATES',path='R04_blank.svg',sha256=hashlib.sha256((Path(DEVICE['roots']['TEMPLATES'])/'R04_blank.svg').read_bytes()).hexdigest());v['manifest.json']['template_ref']=ref
 for n,d in v.items():
  if n.startswith('projection_'):d['template_ref']=ref
 for d in v['review_todos.json']:d['template_ref']=ref
NEGATIVES['wrong_template_version']=(wrong_template,'TEMPLATE_VERSION')

class CandidateIntegrationTests(unittest.TestCase):
 def test_valid_read_only_plan_and_all_18_pending(self):
  s=CandidateSession(DEVICE['roots'],powershell=PWSH);p=s.build(DEVICE['packet']);self.assertIs(p,s.check_fresh(p));self.assertEqual(PHOTOS,p.photo_order);self.assertEqual('READ_ONLY_VALIDATED_EXECUTION_BLOCKED',p.status);self.assertFalse(p.execution_allowed);self.assertFalse(p.production_authorized);self.assertEqual('18_PENDING_0_APPROVED',p.validated['reviews'])
 def test_expired_read_only_evidence_rejected(self):
  s=CandidateSession(DEVICE['roots'],powershell=PWSH,ttl_seconds=.001);p=s.build(DEVICE['packet']);time.sleep(.01)
  with self.assertRaisesRegex(CandidateError,'EXPIRED'):s.check_fresh(p)
 def test_input_change_invalidates_issued_plan(self):
  roots,packet=mutated_case(lambda v:None);s=CandidateSession(roots,powershell=PWSH);p=s.build(packet)
  with (packet.parent/'task.json').open('ab') as f:f.write(b'\n')
  with self.assertRaisesRegex(CandidateError,'CHANGED'):s.check_fresh(p)
 def test_exported_or_forged_result_cannot_be_used(self):
  s=CandidateSession(DEVICE['roots'],powershell=PWSH);p=s.build(DEVICE['packet'])
  for fake in [p.audit(),dataclasses.replace(p,production_authorized=True),dataclasses.replace(p,status='PASS')]:
   with self.assertRaisesRegex(CandidateError,'NOT_LIVE_REGISTERED'):s.check_fresh(fake)
 def test_contract_schema_cannot_be_weakened(self):
  roots,packet=mutated_case(lambda v:None);folder=packet.parent/'weakened_contract';folder.mkdir();name='M02_REAL_TASK_READ_ONLY_CONTRACT_R01_CANDIDATE.schema.json';p=folder/name;p.write_text('{}',encoding='utf8');roots['B032_CONTRACT']=str(folder)
  # Rebuild the draft manifest/packet SHA while retaining an actually readable weak schema.
  manifest=read(packet.parent/'manifest.json');manifest['contract_ref']['sha256']=hashlib.sha256(p.read_bytes()).hexdigest();mp=packet.parent/'manifest.json';mp.write_text(json.dumps(manifest,ensure_ascii=False),encoding='utf8');env=read(packet);env['manifest']['sha256']=hashlib.sha256(mp.read_bytes()).hexdigest();packet.write_text(json.dumps(env),encoding='utf8')
  with self.assertRaisesRegex(CandidateError,'UNTRUSTED_CONTRACT_SCHEMA'):CandidateSession(roots,powershell=PWSH).build(packet)
 def test_wrong_sha_rejected_before_schema(self):
  roots,packet=mutated_case(lambda v:v['binding.json']['product_master'].update(sha256='0'*64))
  with self.assertRaisesRegex(CandidateError,'SHA_MISMATCH'):CandidateSession(roots,powershell=PWSH).build(packet)

def generate(change,expected):
 def test(self):
  roots,packet=mutated_case(change)
  with self.assertRaisesRegex(CandidateError,expected):CandidateSession(roots,powershell=PWSH).build(packet)
 return test
for name,(change,expected) in NEGATIVES.items():setattr(CandidateIntegrationTests,'test_reject_'+name,generate(change,expected))
if __name__=='__main__':unittest.main(verbosity=2)
