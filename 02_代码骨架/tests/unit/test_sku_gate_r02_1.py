"""SKU-R02-01. Exercise the task gate with actual synthetic SKU and review files."""
from dataclasses import asdict
import json
import os
from pathlib import Path

import test_pc01_task_facts as existing
from test_product_repository import ProductFixture


ABSENT = object()
LABEL = 'sales_unit_label'
SPEC = 'sales_spec'
COUNT = 'pieces_per_sales_unit'
MET = 'FACT_REQUIREMENTS_MET'


class SalesLabelCases(ProductFixture):
    reader = existing.TaskCases.reader
    read = existing.TaskCases.read
    review = existing.TaskCases.review

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ.get('PC01_OUT', self.root)) / self._testMethodName
        self.out.mkdir()
        self.counter = 0
        master = dict(id='P', version='R1', color='black', structure='ribbed', material='wool')
        self.build([dict(id='P', payload=master)])
        self.view = self.read()
        self.ref_master = asdict(self.master_refs['master_0.json'])
        self.sku = dict(mode='SYNTHETIC_TEST_ONLY', version=existing.tf.PARTIAL,
                        product_id='P', sku_id='S', master_ref=self.ref_master,
                        task_scope=None, color='black')

    def decide(self, label, task, expected, *, count=1, claim=ABSENT, omit_id=False, **attrs):
        package = self.sku['packaging'] = dict(pieces_per_sales_unit=count, unit='piece')
        if label is not ABSENT:
            package[LABEL] = label
        if claim is not ABSENT:
            attrs[SPEC] = claim
        ref = self.review(task, dict(sku_id='S', pieces_per_sales_unit=count, **attrs))
        if omit_id:
            doc = json.loads((self.root / 'approval.json').read_bytes())
            del doc['attributes']['product_id']
            ref = self.ref('approval.json', doc, existing.tf.REVIEW)
            (self.out / f'{self.counter}_approval.json').write_bytes(
                (self.root / 'approval.json').read_bytes())
        expectation = dict(task=task, decision=expected, review_ref=asdict(ref))
        (self.out / f'{self.counter}_expected.json').write_text(
            json.dumps(expectation, indent=2), encoding='utf-8')
        result = existing.Gate(frozenset([ref])).evaluate(
            self.view, task, sku_id='S', review_ref=ref)
        audit = self.out / f'{self.counter}_decision.json'
        audit.write_bytes(existing.tf.canonical(result))
        self.assertEqual(json.loads(audit.read_text(encoding='utf-8')), result)
        self.assertEqual(result['mode'], 'SYNTHETIC_TEST_ONLY')
        self.assertFalse(result['generation_authorized'] or result['production_ready'])
        self.assertEqual(result['review_ref'], asdict(ref))
        original = json.loads((self.root / 'approval.json').read_bytes())
        fact = result['facts'][SPEC]
        self.assertEqual(fact['source_ref'], original['partial_sku_ref'])
        self.assertEqual(fact['source_sha256'], original['partial_sku_ref']['sha256'])
        self.assertEqual(fact['presence'], 'ABSENT' if label is ABSENT else
                         'NULL' if label is None else 'VALUE')
        raw = None if label is ABSENT else label
        self.assertIs(type(fact['raw_value']), type(raw))
        self.assertEqual(fact['raw_value'], raw)
        self.assertEqual(result['decision'], expected)
        return result

    def test_only_absence_keeps_optional_label(self):
        result = self.decide(ABSENT, 'SKU_SINGLE', MET)
        fact = result['facts'][SPEC]
        self.assertEqual(fact['fact_status'], 'NOT_PROVIDED')
        self.assertIsNone(fact['normalized_value'])
        self.assertEqual(fact['candidate_evidence'], [])
        self.assertEqual(result['required'], ['product_id', 'sku_id', COUNT])
        self.assertEqual(result['facts'][COUNT]['normalized_value'], 1)

    def check_invalid(self, value):
        result = self.decide(value, 'SKU_SINGLE', 'BLOCKED')
        self.assertEqual(result['blockers'], {SPEC: 'INVALID_REVIEW_EVIDENCE'})
        self.assertEqual(result['facts'][COUNT]['fact_status'], 'VERIFIED')
        fact = result['facts'][SPEC]
        self.assertEqual(fact['candidate_evidence'], [])
        self.assertEqual(fact['fact_status'], 'UNVERIFIED')
        self.assertIsNone(fact['normalized_value'])
        issue, = fact['packaging_issues']
        self.assertEqual(issue['source_ref'], fact['source_ref'])
        self.assertEqual(json.loads(issue['entry_json']), [LABEL, value])

    def test_original_counterexamples(self):
        for label in ('UNKNOWN', 123):
            with self.subTest(label=label):
                self.check_invalid(label)

    def test_non_text_and_explicit_null(self):
        for label in (1.5, True, False, None, [], ['SINGLE'], {}, {'value': 'SINGLE'}):
            with self.subTest(label=label):
                self.check_invalid(label)

    def test_placeholder_and_whitespace(self):
        for label in ('', ' \t\n', '\u3000', ' \tUnKnOwn\n', '未知', 'NOT_PROVIDED',
                      'MISSING', 'NOT_APPLICABLE', 'UNVERIFIED', 'CONFLICT'):
            with self.subTest(label=label):
                self.check_invalid(label)

    def test_matching_and_contradictory_labels(self):
        for task, count, label, claim, expected in (
            ('SKU_SINGLE', 1, 'SINGLE', 'SINGLE', MET),
            ('SKU_PAIR', 2, 'PAIR', 'PAIR', MET),
            ('SKU_SINGLE', 1, 'PAIR', ABSENT, 'BLOCKED'),
            ('SKU_PAIR', 2, 'SINGLE', ABSENT, 'BLOCKED'),
        ):
            with self.subTest(task=task, count=count, label=label):
                facts = self.decide(label, task, expected, count=count, claim=claim)['facts']
                for key in (COUNT, SPEC):
                    self.assertEqual(facts[key]['fact_status'],
                                     'VERIFIED' if expected == MET else 'CONFLICT')

    def test_main_still_checks_identity(self):
        for label in ('UNKNOWN', 123, None, False, ['PAIR'], {'value': 'PAIR'}):
            with self.subTest(label=label):
                result = self.decide(label, 'MAIN', MET)
                self.assertEqual(result['required'], ['product_id'])
                self.assertEqual(result['facts']['product_id']['fact_status'], 'VERIFIED')
                self.assertEqual(result['facts'][SPEC]['fact_status'], 'UNVERIFIED')
                self.assertEqual(result['blockers'], {})
        denied = self.decide('UNKNOWN', 'MAIN', 'BLOCKED', omit_id=True)
        self.assertEqual(denied['blockers'], {'product_id': 'UNVERIFIED'})

    def test_required_features_still_gate_their_own_tasks(self):
        for task, attribute, value in (
            ('MAIN_STRUCTURE', 'structure', 'ribbed'),
            ('MAIN_COLOR', 'color', 'black'),
            ('MATERIAL_FEATURE', 'material', 'wool'),
        ):
            for reviewed in (False, True):
                with self.subTest(task=task, reviewed=reviewed):
                    claims = {attribute: value} if reviewed else {}
                    result = self.decide('UNKNOWN', task, MET if reviewed else 'BLOCKED',
                                         **claims)
                    self.assertIn(attribute, result['required'])
                    self.assertEqual(result['blockers'], {} if reviewed else
                                     {attribute: 'UNVERIFIED'})
