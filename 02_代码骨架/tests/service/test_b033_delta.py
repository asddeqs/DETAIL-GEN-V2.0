"""B03.3 delta checks only; does not rerun B03.1/B03.2 suites."""
import importlib.util,json,hashlib,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];p=ROOT/'02_代码骨架/tools/b033_readiness.py';s=importlib.util.spec_from_file_location('b033_delta',p);m=importlib.util.module_from_spec(s);sys.modules[s.name]=m;s.loader.exec_module(m)
OUT=ROOT/'03_交付产物/B03_3_M02'
def read(n):return json.loads((OUT/n).read_text('utf8'))
class ReadinessDeltaTests(unittest.TestCase):
 def test_zero_exit_cannot_override_native_false(self):
  self.assertFalse(m.registry_pass({'exit_code':0,'native_valid':False,'valid':False}));self.assertFalse(m.registry_pass({'native_valid':True,'valid':False}));self.assertFalse(m.registry_pass({'native_valid':'true','valid':True}))
 def test_new_real_registry_failure_is_retained(self):
  d=read('registry_validation.json');self.assertFalse(d['valid']);self.assertEqual(74,d['error_count']);self.assertEqual(32,d['invalid_record_count']);self.assertEqual('BLOCKED',d['decision'])
 def test_exact_recovered_structure_and_route_originals(self):
  a=read('authority_sources.json');self.assertEqual('a3e2395ca469fc54cadacbaca07bbfbe87ec5172c998db73dc7d2434ca0493e6',a['structure_121']['sha256']);self.assertEqual('4c64633d56ce337cb635e815e0d459778adbdaf8818cc45d0b95683608aa72fc',a['route']['sha256']);self.assertNotEqual(a['registry']['sha256'],a['route_registry_historical_pin'])
 def test_candidate_unregistered_and_revoked_have_no_new_grant(self):
  rows=read('data/reference_permissions.json');self.assertEqual(15,len(rows));self.assertEqual(6,sum(r['decision']=='BLOCKED_UNREGISTERED' for r in rows));self.assertEqual(3,sum(r['decision']=='BLOCKED_PERMISSION_REVIEW_REQUIRED' for r in rows));self.assertEqual('BLOCKED_REVOKED',m.permission({'revoked':True,'status':'APPROVED','usage_permission':'APPROVED'}))
 def test_full_registry_sha_change_is_not_a_consumed_dependency_failure(self):
  d=read('data/registry_lineage.json');self.assertTrue(d['permission_rule_metadata_equal']);self.assertTrue(d['known_consumed_record_fields_equal']);self.assertEqual(8,len(d['known_consumed_identities']));self.assertTrue(d['does_not_override_invalid_current_registry']);self.assertNotIn('ROUTE_REGISTRY_VERSION_TRANSITION_UNVERIFIED',read('readiness_plan_final.audit.json')['execution_blockers'])
 def test_remeasured_bbox_has_loaded_font_and_six_objects(self):
  d=read('bbox_measurement.json');self.assertEqual('REMEASURED',d['status']);self.assertTrue(d['font_loaded']);rows=read('data/text_bbox_R01.json');self.assertEqual(6,len(rows));self.assertEqual([439,1007,1007],[r['x'] for r in rows if r['id'].startswith('scene-caption')])
 def test_new_scene_gates_and_native_slots_do_not_authorize_generation(self):
  rows=read('native_readonly_calls.json');scenes=[r for r in rows if r['function']=='scene_gate.expand'];slots=[r for r in rows if r['function']=='m02_m04_prepare.prompt_slots'];self.assertEqual(3,len(scenes));self.assertTrue(all(r['result']=='PASS' and not r['generation_authorized'] for r in scenes));self.assertEqual(3,len(slots))
 def test_all_18_new_evidence_records_remain_independent_and_blocked(self):
  rows=read('data/review_results.json');self.assertEqual(18,len(rows));self.assertEqual(18,len({(r['photo_id'],r['check']) for r in rows}))
  for r in rows:
   self.assertEqual('BLOCKED',r['result']);self.assertFalse(r['approved']);p=OUT/'data'/r['evidence']['path'];self.assertEqual(r['evidence']['sha256'],hashlib.sha256(p.read_bytes()).hexdigest());e=json.loads(p.read_text('utf8'));self.assertFalse(e['human_review']);self.assertFalse(e['production_approval']);self.assertIsNone(e['output_image_sha256']);self.assertEqual('TMT_M02_B033_READINESS_R02',e['identity']['task_id']);self.assertEqual(hashlib.sha256((ROOT/'02_代码骨架/tools/b033_readiness.py').read_bytes()).hexdigest(),e['validator_source_sha256'])
 def test_real_new_plan_preserves_all_unresolved_conditions(self):
  p=read('readiness_plan_final.audit.json');self.assertEqual('BLOCKED',p['status']);self.assertFalse(p['execution_allowed']);self.assertFalse(p['production_authorized']);self.assertIn('V1_REAL_REGISTRY_NATIVE_INVALID',p['execution_blockers']);self.assertIn('NATIVE_ROUTE_R04_VS_REQUESTED_R06_NOT_RELEASED',p['execution_blockers']);self.assertEqual(8,len(p['execution_blockers']))
if __name__=='__main__':unittest.main(verbosity=2)
