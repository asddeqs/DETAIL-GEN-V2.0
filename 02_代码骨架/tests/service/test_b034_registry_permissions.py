"""B03.4-only diagnostics/proposal/route delta tests; no earlier suites or execution."""
import copy,hashlib,importlib.util,json,sys,unittest
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[3];spec=importlib.util.spec_from_file_location('b034',ROOT/'02_代码骨架/tools/b034_registry_permissions.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
OUT=ROOT/'03_交付产物/B03_4_M02'
def read(n):return json.loads((OUT/n).read_text('utf8'))
class RegistryPermissionDeltaTests(unittest.TestCase):
 def test_74_errors_have_identity_field_location_and_disposition(self):
  rows=read('errors_74.json');self.assertEqual(74,len(rows));self.assertEqual(74,len({r['error_id'] for r in rows}));self.assertEqual(Counter(enum=48,const=18,type=6,format=1,calendar=1),Counter(r['error_type'] for r in rows))
  for r in rows:self.assertTrue(r['instance']);self.assertTrue(r['field']);self.assertTrue(r['handling']);self.assertTrue(r['owner_confirmation_required'])
 def test_32_records_are_disjoint_from_m02(self):
  rows=read('records_32.json');self.assertEqual(32,len(rows));self.assertEqual({'HX57'},{r['product_id'] for r in rows});self.assertFalse(any(r['m02_asset_id_overlap'] or r['m02_sha_overlap'] for r in rows));self.assertEqual(Counter(GENERIC_TYPE_CONDITIONAL_ENUM_CONFLICT=26,PRESENTATION_REFERENCE_ROLE_MODEL_CONFLICT=6),Counter(r['classification'] for r in rows))
 def test_conflicting_enums_already_exist_in_global_schema(self):
  cfg=read('local/device.json');s=m.read(Path(cfg['roots']['V1_SCHEMA'])/'02-全局资产与数据/02-统一资产索引/asset_registry_schema.json');props=s['properties']['assets']['items']['properties']
  for e in read('errors_74.json'):
   if e['error_type']=='enum':self.assertIn(e['actual_value'],props[e['field']]['enum']);self.assertNotIn(e['actual_value'],e['required_constraint']['enum'])
 def test_schema_snapshots_do_not_prove_new_compatible_version(self):
  rows=read('schema_snapshot_comparison.json');self.assertEqual(4,len(rows));self.assertTrue(all(r['matches_locked_schema'] for r in rows))
 def test_timestamp_candidate_preserves_all_577_records_and_authority(self):
  cfg=read('local/device.json');source=Path(cfg['roots']['V1_ORIGINAL'])/'02-全局资产与数据/02-统一资产索引/asset_registry.json';a=m.read(source);b=m.read(OUT/'local/registry_577_document_timestamp_candidate.json');self.assertEqual(a['assets'],b['assets']);self.assertEqual(577,len(b['assets']));self.assertEqual(['updated_at'],[k for k in a if a[k]!=b[k]]);self.assertEqual(read('source_protection.json')['registry']['sha256'],m.sha(source));self.assertTrue(read('timestamp_candidate_proposal.json')['approval_required_for_adoption'])
 def test_native_candidate_reduces_only_document_errors_and_still_fails(self):
  a,b=read('native_validation_results.json');self.assertEqual((74,72),(a['error_count'],b['error_count']));self.assertEqual((32,32),(a['invalid_records'],b['invalid_records']));self.assertFalse(a['valid']);self.assertFalse(b['valid']);self.assertEqual(dict(enum=48,const=18,type=6),b['keyword_counts']);self.assertFalse(a['authority_applied']);self.assertFalse(b['authority_applied'])
 def test_nine_requests_eight_unique_images_are_not_grants(self):
  rows=read('permission_requests_9.json');self.assertEqual(9,len(rows));self.assertEqual(8,len({r['sha256'] for r in rows}));self.assertEqual(5,len({r['sha256'] for r in rows if r['asset_id'] is None}))
  for r in rows:self.assertEqual('PENDING_NOT_APPROVED',r['decision']);self.assertFalse(r['grant_ready_for_signature']);self.assertFalse(r['production_authorized']);self.assertEqual('TMT_WARM_KNEE',r['target_task_identity']['product_id']);self.assertIsNone(r['sku_id'])
 def test_fixed_four_native_snapshot_is_not_live_permission(self):
  a=read('authority_revocation_snapshot.json');self.assertEqual('PASS',a['native_replay']);self.assertEqual(0,a['events']);self.assertTrue(a['authority_matches_route_pin']);self.assertEqual(4,len(a['fixed_reference_results']))
  for r in a['fixed_reference_results']:self.assertTrue(r['record_digest_matches']);self.assertTrue(r['decision_digest_in_route_pin']);self.assertFalse(r['live_revocation_verified']);self.assertFalse(r['new_production_permission'])
 def test_extra_c_structure_not_promoted_by_registry_status(self):
  rows=[r for r in read('permissions_15.json') if r['asset_id']=='AST-1060702d-4fd0-5e45-8dd8-a3c220e6df87'];self.assertEqual(1,len(rows));self.assertEqual(0,rows[0]['legacy_authority_decisions']);self.assertFalse(rows[0]['execution_permission_verified'])
 def test_new_route_is_inactive_and_semantic_safe_area_pending(self):
  route=read('route_R06_candidate.json');self.assertEqual('TECHNICAL_REFERENCE_MATCH_ONLY_NOT_RELEASED',m.route_technical_check(route));check=read('route_validation.json');self.assertTrue(check['bbox_matches_b033']);self.assertTrue(check['geometry_exact']);self.assertEqual('UNVERIFIED',check['semantic_safe_area']);self.assertFalse(check['formal_release'])
 def test_route_cannot_activate_or_authorize_by_flag(self):
  for field in ['active','production_authorized','execution_allowed']:
   r=copy.deepcopy(read('route_R06_candidate.json'));r[field]=True
   with self.assertRaisesRegex(ValueError,'ROUTE_EXECUTION_FORBIDDEN'):m.route_technical_check(r)
 def test_route_rejects_wrong_template_pin(self):
  r=copy.deepcopy(read('route_R06_candidate.json'));r['template']['sha256']='0'*64
  with self.assertRaisesRegex(ValueError,'TEMPLATE_PIN_INVALID'):m.route_technical_check(r)
 def test_route_rejects_changed_geometry_or_forged_semantic_acceptance(self):
  r=copy.deepcopy(read('route_R06_candidate.json'));r['photo_objects'][0]['image_box'][1]+=1
  with self.assertRaisesRegex(ValueError,'EXACT_GEOMETRY_INVALID'):m.route_technical_check(r)
  r=copy.deepcopy(read('route_R06_candidate.json'));r['photo_objects'][0]['semantic_safe_area']='APPROVED'
  with self.assertRaisesRegex(ValueError,'SEMANTIC_APPROVAL_NOT_PROVEN'):m.route_technical_check(r)
 def test_phase5_stops_before_taskplan_creation(self):
  d=read('phase5_gate.json');self.assertFalse(d['phase5_allowed']);self.assertFalse(d['new_taskplan_built']);self.assertFalse(d['new_contract_created']);self.assertEqual('NOT_REBUILT_PRECONDITIONS_FAILED',d['taskplan_status']);self.assertFalse(m.eligible_for_phase5({'native_valid':True,'valid':True},True,False));self.assertFalse(m.eligible_for_phase5({'native_valid':True,'valid':False},True,True))
if __name__=='__main__':unittest.main(verbosity=2)
