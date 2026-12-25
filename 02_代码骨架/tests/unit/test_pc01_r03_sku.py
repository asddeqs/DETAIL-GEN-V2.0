"""R03 explicit per-SKU applicability and cross-work-package synthetic tests."""
from dataclasses import asdict
from pathlib import Path
import os

from ecommerce_visual.product_facts import core, task_facts as tf
from test_product_repository import ProductFixture
import test_pc01_task_facts as older


class SkuCases(ProductFixture):
    reader = older.TaskCases.reader
    read = older.TaskCases.read
    review = older.TaskCases.review
    run_gate = older.TaskCases.run_gate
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

    def constrain(self, *, sku='S', **attrs):
        self.master['sku_constraints'] = {sku:attrs}
        self.build([dict(id='P',payload=self.master)])
        self.view = self.read()
        self.ref_master = asdict(self.master_refs['master_0.json'])
        self.sku['master_ref'] = self.ref_master

    def size(self, value, expected):
        self.sku['size_or_spec'] = value
        return self.run_gate('SIZE_COMPARISON',dict(sku_id='S',size_or_spec=value),expected)['size_or_spec']

    def pack(self, task, count, label, expected, *, prove=True):
        pack = self.sku['packaging'] = dict(unit='piece',pieces_per_sales_unit=count)
        proofs = dict(sku_id='S',pieces_per_sales_unit=count)
        if label is not None:
            pack['sales_unit_label'] = label
            if prove:
                proofs['sales_spec'] = label
        return self.run_gate(task,proofs,expected)

    def test_B01_size_conflict(self):
        self.constrain(size_or_spec='L')
        fact = self.size('M',False)
        self.assertEqual(fact['fact_status'],'CONFLICT')
        self.assertEqual(fact['conflicting_sources'][1]['source_ref'],self.ref_master)
        self.assertEqual(fact['conflicting_sources'][1]['raw_value'],'L')
        self.assertEqual(self.size('L',True)['fact_status'],'VERIFIED')

    def test_B01_per_attribute_package_conflict(self):
        for attr,value in [('pieces_per_sales_unit',1),('sales_spec','SINGLE')]:
            with self.subTest(attribute=attr):
                self.constrain(**{attr:value})
                facts = self.pack('SKU_PAIR',2,'PAIR',False)
                self.assertEqual(facts[attr]['fact_status'],'CONFLICT')
                self.assertEqual(facts[attr]['conflicting_sources'][1]['raw_value'],value)
                self.size('M',True)
        self.constrain(pieces_per_sales_unit=2,sales_spec='PAIR')
        self.pack('SKU_PAIR',2,'PAIR',True)

    def test_B01_other_sku_and_no_master_constraint(self):
        self.size('M',True)
        self.constrain(sku='OTHER',size_or_spec='L',sales_spec='PAIR',pieces_per_sales_unit=2)
        self.size('M',True)
        self.pack('SKU_SINGLE',1,'SINGLE',True)
        self.constrain(size_or_spec='L')
        self.sku['size_or_spec']='M'
        facts = self.run_gate('MAIN',dict(sku_id='S',size_or_spec='M'),True)
        self.assertEqual(facts['size_or_spec']['fact_status'],'CONFLICT')

    def test_B01_unscoped_master_does_not_constrain_all(self):
        self.master['size_or_spec']='XL'
        self.constrain(sales_spec='PAIR')
        self.size('M',True)
        self.pack('SKU_SINGLE',1,None,False)

    def test_B02_one_piece_pair_label(self):
        facts = self.pack('SKU_SINGLE',1,'PAIR',False)
        for name in ('pieces_per_sales_unit','sales_spec'):
            self.assertEqual(facts[name]['fact_status'],'CONFLICT')
            self.assertIsNone(facts[name]['normalized_value'])
        self.pack('SKU_SINGLE',1,'PAIR',False,prove=False)

    def test_B02_both_directions(self):
        for task,count,label,ok in [('SKU_SINGLE',1,'SINGLE',True),('SKU_PAIR',2,'PAIR',True),
                                    ('SKU_PAIR',2,'SINGLE',False),('SKU_PAIR',1,'SINGLE',False),
                                    ('SKU_SINGLE',2,'PAIR',False),('SKU_SINGLE',2,'SINGLE',False)]:
            with self.subTest(task=task,count=count,label=label):
                facts = self.pack(task,count,label,ok)
                if count==2 and label=='SINGLE':
                    self.assertEqual(facts['sales_spec']['fact_status'],'CONFLICT')

    def test_B02_missing_label_not_inferred(self):
        for task,count,ok in [('SKU_SINGLE',1,True),('SKU_PAIR',2,False)]:
            with self.subTest(task=task):
                fact = self.pack(task,count,None,ok)['sales_spec']
                self.assertIsNone(fact['raw_value'])
                self.assertEqual(fact['fact_status'],'NOT_PROVIDED')

    def test_B03_reserved_size_text(self):
        for value in ('未知','NOT_PROVIDED','MiSSing',' NOT_APPLICABLE ','\tUNVERIFIED\n',
                      'UNKNOWN',' unKnown ','  ','CONFLICT','not provided'):
            with self.subTest(value=value):
                fact = self.size(value,False)
                self.assertEqual(fact['raw_value'],value)
                self.assertEqual(fact['fact_status'],'UNVERIFIED')

    def test_B03_packaging_and_na_reason(self):
        for value in (' 未知 ','\tNot_Applicable\n','MISSING','UNVERIFIED','UNKNOWN','NOT_PROVIDED',' '):
            with self.subTest(value=value):
                facts = self.pack('SKU_PAIR',value,value,False)
                for name in ('pieces_per_sales_unit','sales_spec'):
                    self.assertEqual(facts[name]['fact_status'],'UNVERIFIED')
                    self.assertIsNone(facts[name]['normalized_value'])
                fact = self.size(dict(status='NOT_APPLICABLE',reason=value),False)
                self.assertEqual(fact['fact_status'],'UNVERIFIED')
        fact = self.size(dict(status='NOT_APPLICABLE',reason='custom cut'),False)
        self.assertEqual(fact['fact_status'],'NOT_APPLICABLE')

    def test_AB_old_gate_rejected_after_write_failure_and_restore(self):
        peer = self.read()
        ref = self.review('MAIN',dict(sku_id='S'))
        gate = tf.TaskFactRequirements(frozenset([ref]))
        path = self.root/'master_0.json'
        raw = path.read_bytes()
        path.unlink()
        with self.assertRaises(core.ProductFactError):
            peer.verify_current()
        self.assertEqual(peer.persist_failure(path)['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertFalse(path.exists())
        path.write_bytes(raw)
        with self.assertRaises(core.ProductFactError) as cm:
            gate.evaluate(self.view,'MAIN',review_ref=ref,sku_id='S')
        self.assertEqual(cm.exception.code,'FACT_SNAPSHOT_INVALIDATED')
        self.view = self.read()
        self.pack('SKU_SINGLE',1,'SINGLE',True)
        self.pack('SKU_SINGLE',1,'PAIR',False)

    def test_B01_master_explicit_sku_owner_nested_packaging(self):
        self.master.update(sku_id='S',size_or_spec='XL',
                           packaging=dict(pieces_per_sales_unit=2,sales_unit_label='PAIR'))
        self.constrain(sku='OTHER',size_or_spec='M')
        self.size('M',False)
        self.size('XL',True)
        self.pack('SKU_SINGLE',1,'SINGLE',False)
        self.pack('SKU_PAIR',2,'PAIR',True)

    def test_AB_drift_during_gate(self):
        self.sku['size_or_spec']='M'
        ref = self.review('SIZE_COMPARISON',dict(sku_id='S',size_or_spec='M'))
        gate = tf.TaskFactRequirements(frozenset([ref]))
        peer = self.read()
        path = self.root/'master_0.json'
        raw = path.read_bytes()
        from unittest.mock import patch
        original = tf._inputs
        def drift(*args):
            result = original(*args)
            path.write_bytes(b'changed')
            return result
        with patch.object(tf,'_inputs',side_effect=drift), self.assertRaises(core.ProductFactError) as cm:
            gate.evaluate(self.view,'SIZE_COMPARISON',review_ref=ref,sku_id='S')
        self.assertEqual(cm.exception.code,'FACT_SNAPSHOT_INVALIDATED')
        path.write_bytes(raw)
        self.assertTrue(peer.source.invalidated)
        with self.assertRaises(core.ProductFactError):
            peer.verify_current()
