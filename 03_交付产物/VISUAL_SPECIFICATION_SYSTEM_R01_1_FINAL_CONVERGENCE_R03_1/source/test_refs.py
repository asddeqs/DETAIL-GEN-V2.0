"""Synthetic-only regression checks for reference identities, reassessment and evidence."""
import hashlib
import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from ref_rules import (ROOT, manifest, verify_reference_change, claim, replacement_fixture,
                       verify_claim, replace_claims)

FOCAL = 'camera.focal_length'
LIGHT = 'lighting.light_quality'
COUNT = 'composition.subject_count'


def images(*keys):
    return [manifest(key) for key in keys]


class SyntheticReferences(unittest.TestCase):
    def setUp(self):
        self.old, self.new = replacement_fixture()
        self.a, self.b = images('A'), images('B')

    def swap(self, incoming=None, **kwargs):
        verify_reference_change(self.a, self.b if incoming is None else incoming,
                                ['A'], ['B'], **kwargs)

    def test_VC04_matrix(self):
        def read(name):
            return json.loads((ROOT / name).read_bytes())
        catalog = read('VISUAL_PARAMETER_SCHEMA_R01_1.json')['parameters']
        matrix = read('REFERENCE_INHERITANCE_MATRIX.json')
        rows = matrix['parameters']
        self.assertEqual(len(rows), 60)
        self.assertEqual({p['parameter_path'] for p in rows},
                         {p['parameter_path'] for p in catalog})
        self.assertEqual(len(matrix['related_targets']), 11)
        by_path = {p['parameter_path']: p for p in catalog}
        for item in rows:
            spec = by_path[item['parameter_path']]
            self.assertEqual(item['reobserve'], 'OBSERVED' in spec['evidence_status'])
            self.assertEqual(item['task_override'], spec['modification_permission'] != 'READ_ONLY_FACT')
            self.assertTrue({'inherit', 'reobserve', 'reconfirm', 'authorization_required',
                             'task_override', 'affects_final', 'evidence_required'} <= item.keys())

    def test_VC04_transition(self):
        baseline = deepcopy(self.old)
        report = replace_claims(self.old, self.new, self.a, self.b)
        self.assertEqual(self.old, baseline)
        self.assertEqual(report['preserved_hard'], [COUNT, 'composition.subject_position'])
        self.assertEqual(report['affected'], [LIGHT, FOCAL])
        self.assertEqual(report['inherited_soft'], ['color.background_color'])
        self.assertEqual(report['reconfirm'], [FOCAL])
        self.assertEqual(report['reobserved'], [LIGHT])
        self.assertIsNone(self.new[FOCAL]['parameter_value'])
        for k in ('old', 'new'):
            rec = report[k][0]
            data = (ROOT / rec['original_path_or_uri']).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), rec['file_sha256'])

    def test_VC04_A_to_A_plus_A(self):
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_ID'):
            replace_claims(self.old, self.new, self.a, images('A', 'A'))

    def test_VC04_A_plus_B_keeps_A_guess(self):
        self.new[FOCAL] = self.old[FOCAL]
        with self.assertRaisesRegex(ValueError, 'REFERENCE_COUNT'):
            replace_claims(self.old, self.new, self.a, images('A', 'B'))

    def test_VC04_multi_active_ordered(self):
        report = replace_claims(self.old, self.new, images('A', 'C'), images('B', 'C'),
                                include_composition=True)
        self.assertEqual(report['old'][1], report['new'][1])

    def test_VC04_reversed_order(self):
        with self.assertRaisesRegex(ValueError, 'REFERENCE_ORDER_OR_ID'):
            verify_reference_change(images('A','C'), images('C','B'), ['A','C'], ['B','C'])

    def test_VC04_same_role_twice(self):
        with self.assertRaisesRegex(ValueError, 'REFERENCE_ROLE'):
            verify_reference_change(self.a, images('A','B'), ['A'], ['A','B'])

    def test_VC04_same_bytes_different_paths_ids(self):
        original, duplicate = images('A', 'A_COPY')
        self.assertNotEqual(original['original_path_or_uri'], duplicate['original_path_or_uri'])
        self.assertEqual(original['file_sha256'], duplicate['file_sha256'])
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_CONTENT'):
            verify_reference_change(self.b, [original,duplicate], ['B'], ['A','A_COPY'])

    def test_VC04_alias_only(self):
        with self.assertRaisesRegex(ValueError, 'SAME_CONTENT'):
            verify_reference_change(self.a, images('A_ALIAS'), ['A'], ['A_ALIAS'])

    def test_VC04_bytes_mismatch(self):
        with patch.object(Path,'read_bytes',return_value=b'x' * self.a[0]['file_size']):
            with self.assertRaisesRegex(ValueError, 'FILE_SHA'):
                self.swap()

    def test_VC04_missing_or_empty_media(self):
        with patch.object(Path, 'read_bytes', side_effect=FileNotFoundError()):
            with self.assertRaisesRegex(ValueError, 'MISSING_MEDIA'):
                self.swap()
        with patch.object(Path, 'read_bytes', return_value=b''):
            with self.assertRaisesRegex(ValueError, 'FILE_SIZE'):
                self.swap()

    def test_VC04_each_manifest_field_bound(self):
        for field in self.b[0]:
            with self.subTest(field=field):
                incoming = images('B')
                incoming[0][field] = 'FORGED'
                with self.assertRaises(ValueError):
                    self.swap(incoming)

    def test_VC04_denied(self):
        with self.assertRaisesRegex(ValueError, 'REFERENCE_DENIED'):
            self.swap(images('MISSING_GRANT'))

    def test_VC04_revoked(self):
        with self.assertRaisesRegex(ValueError, 'REFERENCE_DENIED'):
            self.swap(images('REVOKED'))

    def test_VC04_other_task_wrong_profile(self):
        with self.assertRaisesRegex(ValueError, 'TASK_SCOPE'):
            self.swap(task_id='WRONG')
        with self.assertRaisesRegex(ValueError, 'WRONG_PROFILE'):
            self.swap(profile='SKU_VISUAL_PROFILE')

    def test_VC04_same_asset_separate_grants(self):
        self.swap()
        self.swap(task_id='SIM-TASK-2')

    def test_VC04_prior_inference_reused(self):
        self.new[FOCAL] = self.old[FOCAL]
        with self.assertRaisesRegex(ValueError, 'STALE_ESTIMATE'):
            replace_claims(self.old, self.new, self.a, self.b)

    def test_VC04_B_conflicts_hard_count(self):
        self.new[COUNT] = claim('B-COUNT')
        with self.assertRaisesRegex(ValueError, 'KEEP_HARD'):
            replace_claims(self.old, self.new, self.a, self.b)
        self.assertEqual(self.old[COUNT], claim('USER-COUNT'))

    def test_VC04_changed_B_observation(self):
        self.new[LIGHT]['parameter_value'] = 'HARD'
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_MISMATCH'):
            replace_claims(self.old, self.new, self.a, self.b)

    def test_VC04_A_observation_unused(self):
        self.new[LIGHT] = self.old[LIGHT]
        with self.assertRaisesRegex(ValueError, 'OLD_REFERENCE'):
            replace_claims(self.old, self.new, self.a, self.b)

    def test_VC04_unsupported_active_set(self):
        with self.assertRaisesRegex(ValueError, 'REFERENCE_ROLE'):
            verify_claim(LIGHT, claim('A-LIGHT'), ['A', 'B'])
        with self.assertRaisesRegex(ValueError, 'OLD_REFERENCE'):
            verify_claim(LIGHT, claim('A-LIGHT'), 'FAKE')

    def test_VC04_protected_deletion_or_extra(self):
        for path in (COUNT, LIGHT, FOCAL, 'color.background_color'):
            with self.subTest(path=path):
                changed = deepcopy(self.new)
                del changed[path]
                with self.assertRaisesRegex(ValueError, 'ORIGINAL_SET'):
                    replace_claims(self.old, changed, self.a, self.b)
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_SET'):
            replace_claims(self.old, dict(self.new,extra=None), self.a, self.b)

    def test_VE01_directly_visible(self):
        for path, ref in [(COUNT,'A-COUNT'), ('composition.subject_position','C-FRAME'),
                          ('lighting.key_light_direction','A-KEY'), (LIGHT,'A-LIGHT'),
                          ('camera.depth_of_field','A-DEPTH')]:
            with self.subTest(ref=ref):
                verify_claim(path, claim(ref), ['A','C'])

    def test_VE01_no_device_claim_from_appearance(self):
        for key, value, unit in [('focal_length','85','mm'),('iso',800,None),
                                ('shutter_speed','1/125','s'),('aperture','f/2.8',None),
                                ('exposure_compensation','+1','EV')]:
            with self.subTest(key=key):
                bad = dict(claim('A-LIGHT'),parameter_id=key,parameter_value=value,
                           parameter_unit=unit)
                with self.assertRaisesRegex(ValueError, 'NOT_FROM_APPEARANCE'):
                    verify_claim('camera.'+key, bad, ['A'])

    def test_VE01_observation_must_match(self):
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_MISMATCH'):
            verify_claim(LIGHT, dict(claim('A-LIGHT'),parameter_value='HARD'), ['A'])

    def test_VE01_color_temperature_ambiguity(self):
        for path in ['color.color_temperature', 'lighting.color_temperature']:
            with self.assertRaisesRegex(ValueError, 'NOT_FROM_APPEARANCE'):
                verify_claim(path, dict(claim('A-LIGHT'),parameter_id='color_temperature'), ['A'])

    def test_VE02_explicit_user_or_task(self):
        verify_claim('camera.iso', claim('USER-ISO'), ['A'], effective=True)
        verify_claim('color.background_color', claim('TASK-BG'), ['A'], effective=True)

    def test_VE02_guess_is_preview_only(self):
        verify_claim(FOCAL, claim('A-FOCAL'), ['A'])
        with self.assertRaisesRegex(ValueError, 'CONFIRMATION_REQUIRED'):
            verify_claim(FOCAL, claim('A-FOCAL'), ['A'], effective=True)
        with self.assertRaises(ValueError):
            verify_claim(FOCAL, dict(claim('A-FOCAL'),constraint_level='HARD'), ['A'])

    def test_VE02_inference_confirmed_separately(self):
        old, new = replacement_fixture(confirm=True)
        replace_claims(old, new, self.a, self.b)
        self.assertEqual(old[FOCAL]['evidence_status'], 'INFERRED')
        self.assertEqual(new[FOCAL]['evidence_status'], 'DECLARED')

    def test_VE02_invented_or_estimate_identity(self):
        for source in ['USER','ESTIMATE']:
            with self.subTest(source=source):
                self.new[FOCAL] = dict(claim('A-FOCAL'), evidence_status='DECLARED',
                                       evidence_ref='NO-SUCH-RECEIPT', source_type=source)
                with self.assertRaisesRegex(ValueError, 'EVIDENCE_NOT_FOUND'):
                    replace_claims(self.old,self.new,self.a,self.b)

    def test_VE02_wrong_confirmation_origin(self):
        self.new[FOCAL] = claim('USER-OTHER')
        with self.assertRaisesRegex(ValueError, 'CONFIRMATION_LINEAGE'):
            replace_claims(self.old,self.new,self.a,self.b)
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_SCOPE'):
            verify_claim(FOCAL, claim('USER-FOCAL'), ['A'], revision='v04')

    def test_VE02_blank_ref(self):
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_NOT_FOUND'):
            verify_claim('camera.iso',dict(claim('USER-ISO'),evidence_ref='  '),['A'])

    def test_VE02_pending_cannot_apply_or_lock(self):
        verify_claim('camera.iso', claim('USER-WAIT'), ['A'])
        with self.assertRaises(ValueError):
            verify_claim('camera.iso', claim('USER-WAIT'), ['A'], effective=True)
        with self.assertRaises(ValueError):
            verify_claim('camera.iso', dict(claim('USER-WAIT'),constraint_level='HARD'), ['A'])

    def test_VE02_empty_exposure_remains_unspecified(self):
        row = dict(self.new[FOCAL],parameter_id='exposure_compensation')
        verify_claim('camera.exposure_compensation',row,['B'],revision='v05')
        with self.assertRaisesRegex(ValueError, 'INVENTED'):
            verify_claim('camera.exposure_compensation',dict(row,parameter_value=0),['B'])

    def test_VE02_wrong_source_scope_version(self):
        for field, value in [('source_type','USER'),('profile_version',''),
                             ('applicability',{}), ('evidence_status','DECLARED')]:
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    verify_claim(LIGHT, dict(claim('A-LIGHT'), **{field:value}), ['A'])

    def test_VE02_facts_not_available_from_picture(self):
        with self.assertRaisesRegex(ValueError, 'FACT_READ_ONLY'):
            verify_claim('material_presentation.material_type',claim('A-LIGHT'), ['A'])


if __name__ == '__main__':
    unittest.main()
