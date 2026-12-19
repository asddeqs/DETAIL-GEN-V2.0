"""R05 master quantities and invisible markers. Only the isolated synthetic review format."""
from dataclasses import asdict
from pathlib import Path
import os

from ecommerce_visual.product_facts import task_facts as tf
from test_product_repository import ProductFixture
import test_pc01_r03_sku as previous


class PackCases(ProductFixture):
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


    count = 'pieces_per_sales_unit'

    def test_B01_numeric_string(self):
        self.constrain(pieces_per_sales_unit='2')
        self.pack('SKU_SINGLE',1,'SINGLE',False)

    def test_B01_bool(self):
        self.constrain(packaging=dict(pieces_per_sales_unit=True))
        self.pack('SKU_PAIR',2,'PAIR',False)

    def check(self, value, kind, expected, status):
        self.constrain(pieces_per_sales_unit=value)
        fact = self.pack('SKU_SINGLE',1,'SINGLE',expected)[self.count]
        item, = fact['master_constraints']
        self.assertEqual(item['constraint_status'],kind)
        self.assertEqual(item['source_ref'],self.ref_master)
        self.assertEqual(item['raw_value'],value)
        self.assertIs(type(item['raw_value']),type(value))
        self.assertEqual(fact['fact_status'],status)
        if not expected:
            self.assertIsNone(fact['normalized_value'])

    def test_B01_type_range(self):
        for value in ('1',' 2 ',1.0,False,True,0,-5,[],[1],{},dict(count=1),None):
            with self.subTest(value=value,kind=type(value).__name__):
                self.check(value,'INVALID',False,'UNVERIFIED')

    def test_B01_absent_and_positive(self):
        fact = self.pack('SKU_SINGLE',1,None,True)[self.count]
        self.assertEqual(fact['master_constraints'],[])
        self.check(1,'VALUE',True,'VERIFIED')
        self.check(2,'VALUE',False,'CONFLICT')
        self.pack('SKU_PAIR',2,'PAIR',True)

    def test_B01_unavailable_vs_absent(self):
        for marker in ('NOT_PROVIDED',dict(status='NOT_PROVIDED')):
            with self.subTest(marker=marker):
                self.check(marker,'NOT_PROVIDED',True,'VERIFIED')
                fact = self.pack('SKU_SINGLE',None,None,False)[self.count]
                self.assertEqual(fact['fact_status'],'NOT_PROVIDED')
        for value in ('UNKNOWN','未知','UNVERIFIED',dict(status='UNVERIFIED',reason='pending')):
            with self.subTest(value=value):
                self.check(value,'UNVERIFIED',False,'UNVERIFIED')

    def test_B01_explicit_conflict_and_inapplicable(self):
        for value in ('CONFLICT',dict(status='CONFLICT',reason='records disagree')):
            with self.subTest(value=value):
                self.check(value,'CONFLICT',False,'CONFLICT')
        self.check(self.na,'NOT_APPLICABLE',False,'CONFLICT')
        for value in ('NOT_APPLICABLE',dict(status='NOT_APPLICABLE'),
                      dict(status='NOT_APPLICABLE',reason='UNKNOWN')):
            with self.subTest(value=value):
                self.check(value,'INVALID',False,'UNVERIFIED')

    def test_B01_does_not_freeze_unrelated_tasks(self):
        for value in ('1',self.na,'CONFLICT','UNVERIFIED'):
            with self.subTest(value=value):
                self.constrain(pieces_per_sales_unit=value)
                self.pack('SKU_PAIR',2,'PAIR',False)
                facts = self.run_gate('MAIN',dict(sku_id='S',pieces_per_sales_unit=2,sales_spec='PAIR'),True)
                self.assertNotEqual(facts[self.count]['fact_status'],'VERIFIED')
                self.size('M',True)

    def test_B01_nested_and_master_selector(self):
        self.master.update(sku_id='S',packaging=dict(pieces_per_sales_unit=0))
        self.constrain(sku='OTHER',pieces_per_sales_unit='invalid')
        fact = self.pack('SKU_SINGLE',1,None,False)[self.count]
        item, = fact['master_constraints']
        self.assertEqual((item['selector'],item['field']),('master','packaging.'+self.count))
        self.master.pop('packaging')
        self.constrain(sku='OTHER',pieces_per_sales_unit='invalid')
        self.pack('SKU_SINGLE',1,None,True)
        self.constrain(pieces_per_sales_unit=1,packaging=dict(pieces_per_sales_unit='1'))
        fact = self.pack('SKU_SINGLE',1,None,False)[self.count]
        self.assertEqual([c['constraint_status'] for c in fact['master_constraints']],['VALUE','INVALID'])

    def test_B01_malformed_container_or_unit(self):
        for value in (1,[],None,dict(pieces_per_sales_unit=1,unit='case')):
            with self.subTest(value=value):
                self.constrain(packaging=value)
                fact = self.pack('SKU_SINGLE',1,None,False)[self.count]
                self.assertEqual(fact['master_constraints'][0]['constraint_status'],'INVALID')
                self.run_gate('MAIN',dict(sku_id='S'),True)

    def test_RISK_invisible_markers(self):
        for value in ('\u200b','\ufeff','U\u200bNKNOWN','\ufeff未\u2060知',
                      'NOT\u200c_PROVIDED','\u200d\tMiSSING\n\u202e','\u2066M\u2069','M\u00ad'):
            with self.subTest(value=ascii(value)):
                fact = self.size(value,False)
                self.assertEqual(fact['fact_status'],'UNVERIFIED')
                self.assertEqual(fact['raw_value'],value)
                self.assertIsNone(fact['normalized_value'])

    def test_RISK_invisible_label_or_reason(self):
        self.pack('SKU_SINGLE',1,'P\u200bAIR',False)
        self.pack('SKU_PAIR',2,'\ufeffPAIR',False)
        self.check('1\u200d','INVALID',False,'UNVERIFIED')
        self.check(dict(status='NOT_APPLICABLE',reason='\u200b\ufeff'),'INVALID',False,'UNVERIFIED')
        self.constrain(sales_spec='P\u2060AIR')
        self.pack('SKU_SINGLE',1,None,False)
        self.pack('SKU_SINGLE',1,'SINGLE',False)
