"""Structured SKU/master applicability. Only the isolated synthetic review format."""
from dataclasses import asdict
from pathlib import Path
import os

from ecommerce_visual.product_facts import task_facts as tf
from test_product_repository import ProductFixture
import test_pc01_r03_sku as previous


class StructuredCases(ProductFixture):
    reader = previous.SkuCases.reader
    read = previous.SkuCases.read
    constrain = previous.SkuCases.constrain
    review = previous.SkuCases.review
    run_gate = previous.SkuCases.run_gate
    pack = previous.SkuCases.pack
    size = previous.SkuCases.size
    na = dict(status='NOT_APPLICABLE',reason='made to order')

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ.get('PC01_OUT',self.root))/self._testMethodName
        self.out.mkdir()
        self.master = dict(id='P',version='R1',material='wool',color='black')
        self.build([dict(id='P',payload=self.master)])
        self.view = self.read()
        self.ref_master = asdict(self.master_refs['master_0.json'])
        self.sku = dict(version=tf.PARTIAL,mode='SYNTHETIC_TEST_ONLY',product_id='P',
                        sku_id='S',master_ref=self.ref_master,task_scope=None,color='black')
        self.counter = 0

    def test_B01_master_not_applicable_size_and_reverse(self):
        self.constrain(size_or_spec=self.na)
        fact=self.size('M',False)
        self.assertEqual(fact['fact_status'],'CONFLICT')
        self.assertEqual(fact['conflicting_sources'][1]['raw_value'],self.na)
        self.assertEqual(fact['conflicting_sources'][1]['source_ref'],self.ref_master)
        self.assertIsNone(fact['normalized_value'])
        self.constrain(size_or_spec='M')
        self.assertEqual(self.size(self.na,False)['fact_status'],'CONFLICT')

    def test_B01_master_not_applicable_package_and_spec(self):
        for attr in ('pieces_per_sales_unit','sales_spec'):
            for selector in ('row','nested','root'):
                with self.subTest(attr=attr,selector=selector):
                    self.master.pop('sku_id',None)
                    self.master.pop('packaging',None)
                    field='sales_unit_label' if attr=='sales_spec' else attr
                    pack={field:self.na}
                    if selector=='row':
                        self.constrain(**{attr:self.na})
                    elif selector=='nested':
                        self.constrain(packaging=pack)
                    else:
                        self.master.update(sku_id='S',packaging=pack)
                        self.constrain(sku='OTHER')
                    fact=self.pack('SKU_PAIR',2,'PAIR',False)[attr]
                    self.assertEqual(fact['fact_status'],'CONFLICT')
                    self.assertTrue(any(x['raw_value']==self.na for x in fact['conflicting_sources']))

    def test_B01_sku_not_applicable_package_and_spec_reverse(self):
        for attr in ('pieces_per_sales_unit','sales_spec'):
            with self.subTest(attr=attr):
                self.constrain(pieces_per_sales_unit=2,sales_spec='PAIR')
                facts=self.pack('SKU_PAIR',self.na if attr=='pieces_per_sales_unit' else 2,
                                self.na if attr=='sales_spec' else 'PAIR',False)
                self.assertEqual(facts[attr]['fact_status'],'CONFLICT')

    def test_B01_both_na_and_absent_or_irrelevant(self):
        self.size('M',True)
        self.constrain(sku='OTHER',size_or_spec=self.na,sales_spec=self.na)
        self.size('M',True)
        self.pack('SKU_PAIR',2,'PAIR',True)
        self.constrain(size_or_spec=self.na)
        fact=self.size(dict(status='NOT_APPLICABLE',reason='custom fit'),False)
        self.assertEqual(fact['fact_status'],'NOT_APPLICABLE')
        self.assertEqual(fact['raw_value']['reason'],'custom fit')
        self.assertEqual(fact['master_constraints'][0]['raw_value'],self.na)
        self.sku.pop('size_or_spec')
        self.run_gate('MAIN',dict(sku_id='S'),True)

    def test_B01_invalid_master_na_cannot_validate_size(self):
        for reason in ('', 'unknown', ' MISSING '):
            with self.subTest(reason=reason):
                self.constrain(size_or_spec=dict(status='NOT_APPLICABLE',reason=reason))
                fact=self.size('M',False)
                self.assertEqual(fact['fact_status'],'UNVERIFIED')

    def test_input_bad_packaging_object_does_not_crash(self):
        for malformed in (1,True,'PAIR',[]):
            with self.subTest(packaging=malformed):
                self.sku['packaging']=malformed
                facts=self.run_gate('MAIN',dict(sku_id='S'),True)
                self.assertEqual(facts['pieces_per_sales_unit']['presence'],'MALFORMED')
                self.assertEqual(facts['pieces_per_sales_unit']['fact_status'],'UNVERIFIED')
                self.run_gate('SKU_SINGLE',dict(sku_id='S',pieces_per_sales_unit=1),False)

    def test_input_bad_count_and_real_piece(self):
        for count in (True,'1',1.0,0,-1,[],{},None):
            with self.subTest(count=count):
                fact=self.pack('SKU_SINGLE',count,'SINGLE',False)['pieces_per_sales_unit']
                self.assertIsNone(fact['normalized_value'])
                self.assertEqual(fact['raw_value'],count)
        self.pack('SKU_SINGLE',1,'SINGLE',True)

    def test_input_review_label_disagrees_or_has_no_source(self):
        for label,claimed in ((None,'PAIR'),('SINGLE','PAIR'),('PAIR','SINGLE'),
                              ('NOT_PROVIDED','PAIR'),(None,'SINGLE')):
            with self.subTest(label=label,claimed=claimed):
                self.sku['packaging']=dict(unit='piece',pieces_per_sales_unit=1)
                if label is not None:
                    self.sku['packaging']['sales_unit_label']=label
                facts=self.run_gate('SKU_SINGLE',dict(sku_id='S',pieces_per_sales_unit=1,
                                                      sales_spec=claimed),False)
                fact=facts['sales_spec']
                self.assertEqual(fact['fact_status'],'CONFLICT')
                self.assertEqual(fact['raw_value'],label)
                self.assertIsNone(fact['normalized_value'])
                for value,ref in [(label,fact['source_ref']),(claimed,fact['evidence_ref'])]:
                    self.assertTrue(any(s['raw_value']==value and s['source_ref']==ref
                                        for s in fact['conflicting_sources']))

    def test_input_missing_label_contract_and_unrelated_main(self):
        self.pack('SKU_SINGLE',1,None,True)
        self.pack('SKU_PAIR',2,None,False)
        self.constrain(size_or_spec=self.na)
        self.sku['size_or_spec']='M'
        self.sku.pop('packaging')
        facts=self.run_gate('MAIN',dict(sku_id='S',size_or_spec='M'),True)
        self.assertEqual(facts['size_or_spec']['fact_status'],'CONFLICT')
