"""File-backed PC02 integration checks, using only the accepted synthetic fixtures."""
from copy import deepcopy
from dataclasses import asdict, replace
import json
import unittest
from uuid import UUID

import test_pc02_stage2 as joint
from ecommerce_visual.product_constraints.engine import ProductConstraintEngine


# Independent expectations, never supplied as an argument to the engine.
EXPECTED = {
    'MAIN': '1234', 'MATERIAL_FEATURE': '123', 'COLOR_DISPLAY': '14',
    'SIZE_COMPARISON': '15', 'SKU_SINGLE': '15', 'SKU_PAIR': '15',
    'STRUCTURE_MATERIAL': '123', 'MATERIAL_COLOR': '1234',
    'STRUCTURE_MATERIAL_COLOR': '1234',
}
VARIATIONS = {'knit': ['NORMAL_PERSPECTIVE', 'NORMAL_DEFORMATION'],
              'edge': ['MINOR_EDGE', 'MINOR_TEXTURE', 'PHOTOGRAPHIC_ONLY']}


class EngineTests(unittest.TestCase):
    setUp = joint.StageTests.setUp
    create = joint.StageTests.create
    select = joint.StageTests.select
    prepare = joint.StageTests.prepare

    def evaluate_case(self, name, plan, claim, *blockers, line=None, product='P',
                      sku=None, variations=None, unpinned=False, wrong_hash=False,
                      task=None, view_ok=True):
        reference = self.f.ref(name + '-plan.json', plan, joint.pc.PROFILE)
        if wrong_hash:
            reference = replace(reference, sha256='0' * 64)
        engine = ProductConstraintEngine(frozenset() if unpinned else frozenset([reference]))
        caller = engine.for_line(line) if line else engine
        request = dict(product_id=product, sku_id=sku or self.sku, task_type=task or plan['task_type'],
                       task_scope=None, master_ref=self.ref, review_ref=reference,
                       proposal=claim, variations=variations)
        before = deepcopy(request)
        result = caller.evaluate(self.view if view_ok else None, **request)
        expected = 'BLOCKED' if blockers else 'CONSTRAINT_REQUIREMENTS_MET'
        record = dict(case=name, expected=expected, expected_reasons=blockers,
                      pinned=not unpinned, line=line, live_view=view_ok,
                      request=dict(before, master_ref=asdict(self.ref), review_ref=asdict(reference)),
                      result=result)
        with (self.root / (name + '.engine.json')).open('x', encoding='utf-8') as output:
            json.dump(record, output, indent=2, allow_nan=False)
        self.assertEqual(before, request)
        self.assertEqual(result['overall_decision'], expected, result['block_reasons'])
        self.assertEqual(result['line'], line)
        self.assertEqual(result['task_type'], request['task_type'])
        self.assertEqual(result['product_id'], product)
        self.assertEqual(result['sku_id'], request['sku_id'])
        self.assertEqual(UUID(result['evaluation_id']).version, 4)
        self.assertEqual(result['mode'], 'SYNTHETIC_TEST_ONLY')
        self.assertEqual(result['numeric_thresholds'], 'DISABLED')
        self.assertIs(result['generation_authorized'], False)
        self.assertIs(result['production_ready'], False)
        self.assertTrue(set(blockers) <= set(result['block_reasons']), result['block_reasons'])
        ids = ['LOCK-0' + n for n in EXPECTED.get(request['task_type'], '')]
        self.assertEqual(result['required_lock_ids'], ids)
        returned = {row['lock_id']: row for row in result['lock_results']}
        self.assertEqual(list(returned), list(result['fact_states']))
        self.assertEqual(list(returned) + result['locks_without_result'], ids)
        if not blockers:
            self.assertEqual(result['block_reasons'], [])
            self.assertEqual(list(returned), ids)
            self.assertTrue(all(v['decision'] == 'LOCK_REQUIREMENTS_MET' for v in returned.values()))
            self.assertEqual(result['source_digest'], self.view.source.digest)
            self.assertEqual(result['repository_snapshot_id'], self.ctx['repository_snapshot_id'])
        for key, row in returned.items():
            self.assertEqual(result['fact_states'][key]['fact_status'], row['fact_status'])
            for code in row['block_reasons']:
                self.assertIn(key + ':' + code, result['block_reasons'])
        for ref in result['evidence_references']:
            self.assertEqual(ref['reference']['version'], ref['version'])
            self.assertEqual(ref['reference']['sha256'], ref['sha256'])
        return result

    def test_task_union_and_lines(self):
        self.create()
        self.assertEqual(set(joint.pc.TASKS), set(EXPECTED))
        for task, line in [('MAIN', 'MAIN'), ('MATERIAL_FEATURE', 'DETAIL'),
                           ('COLOR_DISPLAY', 'CAROUSEL'), ('STRUCTURE_MATERIAL', 'DETAIL'),
                           ('MATERIAL_COLOR', 'MAIN'), (joint.TRIPLE, 'CAROUSEL')]:
            with self.subTest(task=task):
                self.evaluate_case(task, *self.prepare(task), line=line)
        for field in ('structure', 'materials', 'colors'):
            with self.subTest(omitted=field):
                plan, claim = self.prepare(joint.TRIPLE)
                del claim[field]
                self.evaluate_case('omit-' + field, plan, claim, 'TASK_PROJECTION_MISMATCH')

    def test_joint_blockers_and_variations(self):
        self.create()
        plan, original = self.prepare(joint.TRIPLE)
        self.evaluate_case('allowed', plan, original, variations=VARIATIONS)
        reasons = ('LOCK-02:COMPONENT_ABSENT', 'LOCK-03:/materials/edge/inner/category:CLAIM_CONFLICT',
                   'LOCK-04:/color:CLAIM_CONFLICT')
        for mask in ((0,), (1,), (2,), (0, 1, 2)):
            with self.subTest(errors=mask):
                claim = deepcopy(original)
                if 0 in mask:
                    claim['structure']['components']['knit']['component_status'] = 'ABSENT'
                if 1 in mask:
                    claim['materials']['edge']['inner']['category'] = 'substitute'
                if 2 in mask:
                    claim['colors']['base'] = 'white'
                result = self.evaluate_case('error-' + ''.join(map(str, mask)), plan, claim,
                                            *(reasons[i] for i in mask), variations=VARIATIONS)
                self.assertEqual([v['lock_id'] for v in result['lock_results']
                                  if v['decision'] == 'BLOCKED'], ['LOCK-0'+str(i+2) for i in mask])

    def test_binding_and_review_guards(self):
        self.create()
        plan, claim = self.prepare('MAIN')
        for name, args, code in [
                ('id', dict(product='Q'), 'PRODUCT_IDENTITY_CONFLICT'),
                ('view', dict(view_ok=False), 'LIVE_VIEW_REQUIRED'),
                ('pin', dict(unpinned=True), 'REVIEW_NOT_PINNED'),
                ('sha', dict(wrong_hash=True), 'SOURCE_SHA_MISMATCH'),
                ('unsupported', dict(task='OTHER'), 'UNSUPPORTED_TASK'),
                ('wrong-task', dict(task='COLOR_DISPLAY'), 'REVIEW_BINDING_MISMATCH')]:
            with self.subTest(case=name):
                result = self.evaluate_case(name, plan, claim, code, **args)
                self.assertFalse(any(r['lock_id'] != 'LOCK-01' for r in result['lock_results']))
                self.assertEqual(result['evaluator_fact_status'], 'UNVERIFIED')
        with self.assertRaises(ValueError):
            ProductConstraintEngine().for_line('OTHER')

    def test_main_and_independent_states(self):
        master = joint.fixture()
        del master['measurements']
        del master['materials']['knit']['outer']['shares']
        self.create(master=master)
        plan, claim = self.prepare('MAIN')
        original = self.evaluate_case('no-spec', plan, claim, line='MAIN')
        self.assertNotIn('LOCK-05', original['fact_states'])
        self.assertIn('NOT_PROVIDED', [x['fact_status'] for x in original['fact_states']['LOCK-03']['items']])
        plan['materials']['knit']['outer']['category'] = 'NOT PROVIDED'
        plan['colors']['base'] = 'white'
        result = self.evaluate_case('mixed', plan, claim,
                                    'LOCK-03:/materials/knit/outer/category:UNVERIFIED',
                                    'LOCK-04:/color:CONFLICT')
        self.assertEqual(result['fact_states']['LOCK-03']['fact_status'], 'UNVERIFIED')
        self.assertEqual(result['fact_states']['LOCK-04']['fact_status'], 'CONFLICT')

    def test_sku_binding_and_size(self):
        self.create(sku='S1')
        plan, claim = self.prepare('COLOR_DISPLAY')
        self.evaluate_case('different-sku', plan, claim, 'PRODUCT_IDENTITY_CONFLICT', sku='S2')
        plan['colors']['sku'] = 'skin'
        result = self.evaluate_case('sku-color', plan, claim, 'LOCK-04:/records/0/color:CONFLICT')
        self.assertEqual(result['fact_states']['LOCK-04']['fact_status'], 'CONFLICT')
        plan, claim = self.prepare('SIZE_COMPARISON')
        self.evaluate_case('size', plan, claim, line='DETAIL')
        del plan['measurement']
        self.evaluate_case('no-measurement', plan, claim, 'LOCK-05:/measurements/S1:UNVERIFIED')

    def packaging(self, task, count):
        self.create(sku='S1', count=count)
        self.evaluate_case('correct', *self.prepare(task), line='SKU')
        for key in ('sales_spec', 'pieces_per_sales_unit'):
            with self.subTest(missing=key):
                self.evaluate_case('missing-' + key, *self.prepare(task, omit=(key,)),
                                   'LOCK-05:' + key + ':UNVERIFIED', line='SKU')

    def test_single(self):
        self.packaging('SKU_SINGLE', 1)

    def test_pair(self):
        self.packaging('SKU_PAIR', 2)
