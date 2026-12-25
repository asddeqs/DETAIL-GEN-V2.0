"""R06. Review presence and raw values in scoped, synthetic-only decisions."""
from dataclasses import asdict
import json
import os
from pathlib import Path

from ecommerce_visual.product_facts import task_facts as tf
from test_product_repository import ProductFixture
import test_pc01_task_facts as legacy

ABSENT = object()


class ReviewCases(ProductFixture):
    reader = legacy.TaskCases.reader
    read = legacy.TaskCases.read
    review = legacy.TaskCases.review

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ.get('PC01_OUT',self.root))/self._testMethodName
        self.out.mkdir()
        self.build()
        self.view = self.read()
        self.ref_master = asdict(self.master_refs['master_0.json'])
        self.sku = dict(version=tf.PARTIAL,mode='SYNTHETIC_TEST_ONLY',product_id='P',
                        sku_id='S',master_ref=self.ref_master,task_scope=None,color='black')
        self.counter = 0

    def exercise(self, claim, *, raw=ABSENT, count=1, task='SKU_SINGLE',
                 ok=False, invalid=False, malformed=ABSENT):
        pack = self.sku['packaging'] = dict(pieces_per_sales_unit=count,unit='piece')
        if raw is not ABSENT:
            pack['sales_unit_label'] = raw
        proofs = dict(sku_id='S',pieces_per_sales_unit=count)
        if claim is not ABSENT:
            proofs['sales_spec'] = claim
        ref = self.review(task,proofs)
        if malformed is not ABSENT:
            data = json.loads((self.root/'approval.json').read_bytes())
            data['attributes']['sales_spec'] = malformed
            ref = self.ref('malformed.json',data,tf.REVIEW)
            (self.out/f'{self.counter}_malformed.json').write_bytes((self.root/'malformed.json').read_bytes())
        gate = tf.TaskFactRequirements(frozenset([ref]))
        expected = 'FACT_REQUIREMENTS_MET' if ok else 'BLOCKED'
        result = gate.evaluate(self.view,task,review_ref=ref,sku_id='S')
        fact = result['facts']['sales_spec']
        (self.out/f'{self.counter}_case.json').write_text(json.dumps(
            dict(expected=expected,expect_invalid=invalid,review_file=ref.relative_path,result=result),
            ensure_ascii=True,indent=2),encoding='utf8')
        self.assertEqual(result['decision'],expected)
        self.assertFalse(result['generation_authorized'] or result['production_ready'])
        if invalid:
            self.assertIn(fact['fact_status'],('UNVERIFIED','CONFLICT'))
            self.assertIsNone(fact['normalized_value'])
            if task!='MAIN':
                self.assertIn('sales_spec',result['blockers'])
            original = json.loads((self.root/ref.relative_path).read_bytes())['attributes']['sales_spec']
            self.assertEqual(fact['candidate_evidence'],[original])
            self.assertEqual(fact['evidence_ref'],asdict(ref))
        return fact

    def test_B01_hidden_review_original_label_absent(self):
        for claim in ('P\u200bAIR','\ufeffPAIR','P\u2060AIR'):
            with self.subTest(claim=ascii(claim)):
                self.exercise(claim,invalid=True)

    def test_B01_no_review_differs_from_null(self):
        absent = self.exercise(ABSENT,ok=True)
        self.assertEqual(absent['fact_status'],'NOT_PROVIDED')
        self.assertEqual(absent['candidate_evidence'],[])
        self.assertIsNone(absent['evidence_ref'])
        self.exercise(None,invalid=True)
        self.exercise(ABSENT,malformed=None,invalid=True)

    def test_B01_valid_labels_and_mismatches(self):
        for task,count,raw,claim,ok in (
            ('SKU_SINGLE',1,'SINGLE','SINGLE',True),
            ('SKU_PAIR',2,'PAIR','PAIR',True),
            ('SKU_SINGLE',1,'PAIR','PAIR',False),
            ('SKU_PAIR',2,'SINGLE','SINGLE',False),
            ('SKU_SINGLE',1,'SINGLE','PAIR',False),
            ('SKU_PAIR',2,'PAIR','SINGLE',False),
            ('SKU_PAIR',2,'PAIR',ABSENT,False)):
            with self.subTest(task=task,raw=raw,claim=claim if claim is not ABSENT else 'absent'):
                self.exercise(claim,task=task,count=count,raw=raw,ok=ok)

    def test_B01_visible_claim_cannot_supply_absent_label(self):
        for claim in ('SINGLE','PAIR'):
            with self.subTest(claim=claim):
                fact = self.exercise(claim,invalid=True)
                self.assertEqual(fact['fact_status'],'CONFLICT')

    def test_B01_prefix_middle_suffix_and_combinations(self):
        for claim in ('\u200bPAIR','PAIR\u200b','P\ufeffAIR','PAIR\ufeff','\u2060pAiR',
                      'paIr\u2060','\u200b\ufeffPa\u2060iR\u200d','\u2066SINGLE\u2069',
                      'S\u00adINGLE','SI\u200cNGLE','SING\u202eLE','\tP\u200bAIR\n'):
            with self.subTest(claim=ascii(claim)):
                fact = self.exercise(claim,invalid=True)
                self.assertEqual(fact['candidate_evidence'][0]['value'],claim)

    def test_B01_placeholder_review_is_not_absence(self):
        for claim in ('UNKNOWN','\tUnknoWn\n','未\u200b知','未知',' NOT_provided ',
                      'unverified','missing','not-applicable','CONFLICT','  ','\ufeff'):
            with self.subTest(claim=ascii(claim)):
                self.exercise(claim,invalid=True)

    def test_B01_bad_value_types(self):
        for claim in (True,1,1.5,[],['PAIR'],{},dict(value='PAIR'),
                      dict(status='NOT_APPLICABLE',reason='\u2060')):
            with self.subTest(value=claim):
                self.exercise(claim,invalid=True)

    def test_B01_invalid_review_envelope(self):
        for bad in (False,1,[],{},'PAIR',dict(value='PAIR'),dict(attribute='sales_spec',value='PAIR')):
            with self.subTest(item=bad):
                self.exercise(ABSENT,malformed=bad,invalid=True)

    def test_B01_related_tasks_only(self):
        for task,count,raw in [('SKU_SINGLE',1,'SINGLE'),('SKU_PAIR',2,'PAIR'),
                               ('MAIN',1,ABSENT),('MAIN',2,'PAIR')]:
            with self.subTest(task=task,count=count):
                self.exercise('P\u200bAIR',task=task,count=count,raw=raw,ok=task=='MAIN',invalid=True)
