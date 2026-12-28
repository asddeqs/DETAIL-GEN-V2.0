"""Independent artifact checks for B03.1; no production validators or executors invoked."""
import copy,hashlib,importlib.util,json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
spec=importlib.util.spec_from_file_location('b031',ROOT/'02_代码骨架/tools/b031_intake_assessment.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
OUT=ROOT/'03_交付产物/B03_1_M02'
def read(n):return json.loads((OUT/n).read_text('utf8'))
class IntakeEvidenceTests(unittest.TestCase):
 def test_corrupt_package_is_rejected(self):
  row=dict(package_sha256=m.digest(b'a'),package_bytes='1',sha256=m.digest(b'a'),bytes='1',copy_status='EXACT_COPY')
  with self.assertRaisesRegex(ValueError,'PACKAGE_INTEGRITY'):m.verify_member(b'b',row)
 def test_sanitized_bytes_cannot_satisfy_original_pin(self):
  row=dict(package_sha256=m.digest(b'b'),package_bytes='1',sha256=m.digest(b'a'),bytes='1',copy_status='SANITIZED_DERIVATIVE')
  record=m.verify_member(b'b',row)
  with self.assertRaisesRegex(ValueError,'ORIGINAL_REFERENCE'):m.match_reference({'sha256':m.digest(b'b')},record)
 def test_cross_product_and_sku_rejected(self):
  for lock in [dict(product_id='OTHER',sku_id=None),dict(product_id='TMT',sku_id='invented')]:
   with self.assertRaisesRegex(ValueError,'IDENTITY_MISMATCH'):m.check_identity(dict(product_id='TMT',sku_id=None),lock,dict(product_id='TMT'))
 def test_all_41_copied_sources_rehash(self):
  records=read('sources.json')['records'];self.assertEqual(41,len(records))
  for r in records:
   b=(OUT/'local'/r['archive_alias']/r['member']).read_bytes();self.assertEqual(r['actual_sha256'],m.digest(b));self.assertEqual(r['bytes'],len(b))
 def test_original_lock_has_exact_references(self):
  records=read('sources.json')['records'];paths={r['source_relative_path']:r for r in records if r['archive_alias']=='PRIORITY'}
  r=paths['11-全局前置约束/12_固定测试产品.json'];lock=json.loads((OUT/'local'/r['archive_alias']/r['member']).read_bytes())
  for ref in [lock['product_master'],lock['effective_structure'],lock['mandatory_override'],*lock['references']]:self.assertTrue(m.match_reference(ref,paths[ref['relative_path']]))
 def test_three_slots_keep_history_and_no_executable_binding(self):
  slots=read('three_slot_binding_candidates.json');self.assertEqual(['scene-photo-1','scene-photo-2','scene-photo-3'],[x['photo_id'] for x in slots])
  for i,s in enumerate(slots):
   self.assertEqual('TMT_WARM_KNEE',s['product_id']);self.assertFalse(s['production_authorized']);self.assertTrue(s['candidate_only']);self.assertIsNone(s['task_binding_manifest']['binding']);self.assertEqual(5,len(s['historical_references']));self.assertTrue(all(r['integrity']=='EXACT_COPY_SHA_VERIFIED' for r in s['historical_references']))
  self.assertEqual(['NOT_FULL_PASS','NOT_FULL_PASS','PASS_INITIAL_PENDING_HUMAN'],[s['historical_result'] for s in slots])
 def test_18_real_reviews_are_independent_pending(self):
  rows=read('review_readiness.json');self.assertEqual(18,len(rows));self.assertEqual(18,len({(r['photo_id'],r['check']) for r in rows}))
  for r in rows:self.assertEqual('PENDING_NEW_REAL_TASK_EVIDENCE',r['status']);self.assertIsNone(r['evidence_ref']);self.assertFalse(r['synthetic_result_inherited'])
 def test_no_real_execution_or_production_authority(self):
  s=read('assessment_status.json');self.assertFalse(s['production_authorized']);self.assertEqual([],s['production_inputs']);self.assertEqual(0,s['model_requests_sent']);self.assertEqual(0,s['real_product_approvals_executed']);self.assertEqual('NOT_EXECUTED',s['native_PRE']);self.assertEqual('NOT_EXECUTED',s['native_POST'])
 def test_native_pins_match_prior_batch(self):
  rows=read('code_native_locks.json')['native'];self.assertEqual(8,len(rows));self.assertTrue(all(x['match'] and x['sha256']==x['b023_pin'] for x in rows))
if __name__=='__main__':unittest.main(verbosity=2)
