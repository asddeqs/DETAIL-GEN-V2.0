"""PC01/P2 task profiles on real synthetic files; synthetic reviewer only."""
from dataclasses import asdict
import json
import os
from pathlib import Path
from unittest.mock import patch

from ecommerce_visual.product_facts import core, task_facts as tf
from ecommerce_visual.repositories.product.reader import SourceReadError
from test_product_repository import ProductFixture
import test_product_fact_core as legacy

Gate = tf.TaskFactRequirements


class TaskCases(ProductFixture):
    read = legacy.ProductFactCoreTests.read
    reader = legacy.ProductFactCoreTests.reader
    sku_repo = legacy.ProductFactCoreTests.sku_repo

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

    def review(self, task, proofs, *, sku_id='S', partial=True, method='DOCUMENT_REVIEW'):
        self.counter += 1
        data = self.view.source.to_dict()
        review = dict(version=tf.REVIEW,mode='SYNTHETIC_TEST_ONLY',product_id='P',
                      sku_id=sku_id,task=task,task_scope=None,source_digest=self.view.source.digest,
                      attributes={})
        sku_ref = None
        if partial:
            sku_ref = asdict(self.ref('partial.json',self.sku,tf.PARTIAL))
            review['partial_sku_ref'] = sku_ref
        elif data['sku']:
            sku_ref = data['sku']['source']
        for name,value in dict(product_id='P',**proofs).items():
            src = sku_ref if name in tf._SKU_ONLY or (sku_id and name=='color') else self.ref_master
            review['attributes'][name] = dict(attribute=name,source_ref=src,value=value,
                  method=method if name!='product_id' else 'DOCUMENT_REVIEW',applicable=True)
        ref = self.ref('approval.json',review,tf.REVIEW)
        for name in ['approval.json','partial.json','descriptor.json','master_0.json','index.csv']:
            if (self.root/name).exists():
                (self.out/f'{self.counter}_{name}').write_bytes((self.root/name).read_bytes())
        return ref

    def run_gate(self, task, proofs, expected, **kw):
        ref = self.review(task,proofs,**kw)
        gate = Gate(frozenset([ref]))
        result = gate.evaluate(self.view,task,review_ref=ref,sku_id=kw.get('sku_id','S'))
        (self.out/f'{self.counter}_decision.json').write_text(json.dumps(result,indent=2))
        self.assertEqual(result['decision'],'FACT_REQUIREMENTS_MET' if expected else 'BLOCKED')
        self.assertEqual(result['source_digest'],self.view.source.digest)
        self.assertFalse(result['production_ready'] or result['generation_authorized'])
        return result['facts']

    def test_six_states_and_partial_sku_do_not_freeze_product(self):
        self.sku['size_or_spec'] = dict(status='NOT_APPLICABLE',reason='custom fit')
        facts = self.run_gate('MAIN',dict(sku_id='S',size_or_spec=self.sku['size_or_spec'],
                                          material='cotton'),True)
        for name,state in [('product_id','VERIFIED'),('size_or_spec','NOT_APPLICABLE'),
                           ('color','UNVERIFIED'),('material','CONFLICT'),
                           ('pieces_per_sales_unit','NOT_PROVIDED')]:
            with self.subTest(attribute=name):
                self.assertEqual(facts[name]['fact_status'],state)
        self.assertEqual([x['raw_value'] for x in facts['material']['conflicting_sources']],['wool','cotton'])
        absent = self.run_gate('SIZE_COMPARISON',{},False,partial=False)
        self.assertEqual(absent['sku_id']['fact_status'],'MISSING')
        self.assertIsNone(absent['sku_id']['raw_value'])
        self.assertFalse(self.view.source.invalidated)

    def test_missing_packaging_and_size_per_task(self):
        for task in ('MAIN','MAIN_COLOR','SIZE_COMPARISON','SKU_SINGLE','SKU_PAIR'):
            with self.subTest(task=task):
                facts = self.run_gate(task,dict(sku_id='S',color='black'),task.startswith('MAIN'))
                self.assertEqual(facts['pieces_per_sales_unit']['fact_status'],'NOT_PROVIDED')
                self.assertEqual(facts['size_or_spec']['fact_status'],'NOT_PROVIDED')
                self.assertIsNone(facts['size_or_spec']['normalized_value'])
        self.assertEqual(len(self.view.facts[0].to_dict()),14)

    def test_single_pair_and_sales_spec_separate(self):
        for task,count,spec,verified,ok in [
            ('SKU_SINGLE',1,'SINGLE',True,True),('SKU_SINGLE',2,'PAIR',True,False),
            ('SKU_PAIR',2,'PAIR',True,True),('SKU_PAIR',1,'PAIR',True,False),
            ('SKU_PAIR',2,'PAIR',False,False),('SKU_PAIR',2,'SINGLE',True,False)]:
            with self.subTest(task=task,count=count,spec=spec,verified=verified):
                self.sku['packaging'] = dict(unit='piece',pieces_per_sales_unit=count,sales_unit_label=spec)
                proofs = dict(sku_id='S',pieces_per_sales_unit=count)
                if verified:
                    proofs['sales_spec'] = spec
                self.run_gate(task,proofs,ok)

    def test_partial_size_requires_ownership_and_exact_evidence(self):
        self.sku['size_or_spec'] = 'M'
        for proofs,expected in [(dict(size_or_spec='M'),False),(dict(sku_id='S'),False),
                                (dict(sku_id='S',size_or_spec='M'),True)]:
            with self.subTest(proofs=proofs):
                self.run_gate('SIZE_COMPARISON',proofs,expected)
        for value in [' \tUNknown\n',None,dict(status='NOT_APPLICABLE',reason='not sized')]:
            with self.subTest(value=value):
                self.sku['size_or_spec'] = value
                facts = self.run_gate('SIZE_COMPARISON',dict(sku_id='S',size_or_spec=value),False)
                self.assertEqual(facts['size_or_spec']['raw_value'],value)
                self.assertIsNone(facts['size_or_spec']['normalized_value'])

    def test_material_requires_document_and_structure_cannot_be_removed(self):
        for method in ['IMAGE_APPEARANCE','USER_COMMENT','DOCUMENT_REVIEW']:
            with self.subTest(method=method):
                self.run_gate('MATERIAL_FEATURE',dict(material='wool'),method=='DOCUMENT_REVIEW',
                              method=method,sku_id=None,partial=False)
        self.run_gate('MAIN_STRUCTURE_COLOR',dict(color='black'),False,sku_id=None,partial=False)
        with self.assertRaises(TypeError):
            Gate().evaluate(self.view,'SIZE_COMPARISON',required=())
        with self.assertRaises(core.ProductFactError):
            Gate().evaluate(self.view,'UNKNOWN')

    def test_untrusted_or_retargeted_review_does_not_authorize(self):
        self.assertEqual(Gate().evaluate(self.view,'MAIN')['decision'],'BLOCKED')
        ref = self.review('MAIN',{})
        with self.assertRaises(core.ProductFactError):
            Gate().evaluate(self.view,'MAIN',sku_id='S',review_ref=ref)
        gate = Gate(frozenset([ref]))
        for task,sku in [('SKU_PAIR','S'),('MAIN','another')]:
            with self.subTest(task=task), self.assertRaises(core.ProductFactError):
                gate.evaluate(self.view,task,sku_id=sku,review_ref=ref)
        (self.root/'partial.json').write_bytes(b'edited')
        with self.assertRaises(SourceReadError):
            gate.evaluate(self.view,'MAIN',sku_id='S',review_ref=ref)

    def test_master_color_conflict_and_cross_product_rejected(self):
        self.sku['color'] = 'skin'
        result = self.run_gate('MAIN_COLOR',dict(color='skin',sku_id='S'),False)
        self.assertEqual(result['color']['fact_status'],'CONFLICT')
        self.sku['product_id'] = 'OTHER'
        with self.assertRaises(core.ProductFactError) as cm:
            self.run_gate('MAIN',{},True)
        self.assertEqual(cm.exception.code,'SKU_PRODUCT_CONFLICT')

    def test_real_p2_color_does_not_verify_other_attributes(self):
        self.view = self.read(repo=self.sku_repo(),sku_id='S1')
        facts = self.run_gate('SKU_SINGLE',dict(sku_id='S1',color='black'),False,
                              sku_id='S1',partial=False)
        self.assertEqual(facts['color']['fact_status'],'VERIFIED')
        self.assertEqual(facts['pieces_per_sales_unit']['fact_status'],'UNVERIFIED')
        self.assertEqual(facts['size_or_spec']['fact_status'],'UNVERIFIED')

    def test_r01_invalidated_blocks_every_task_after_restore(self):
        ref = self.review('MAIN',dict(sku_id='S'))
        gate = Gate(frozenset([ref]))
        def evaluate():
            return gate.evaluate(self.view,'MAIN',review_ref=ref,sku_id='S')
        historical = evaluate()
        self.assertEqual(historical['decision'],'FACT_REQUIREMENTS_MET')
        path = self.root/'index.csv'
        raw = path.read_bytes()
        path.unlink()
        with patch.object(core,'_encode_failure',side_effect=ValueError('injected serialization failure')):
            with self.assertRaises(core.ProductFactError) as err:
                evaluate()
        self.assertEqual(err.exception.code,'FACT_SNAPSHOT_INVALIDATED')
        path.write_bytes(raw)
        with self.assertRaises(core.ProductFactError) as err:
            evaluate()
        self.assertEqual(err.exception.code,'FACT_SNAPSHOT_INVALIDATED')
        with self.assertRaises(core.ProductFactError):
            gate.evaluate(historical,'MAIN')

    def test_structure_positive_and_unknown_material_remain_independent(self):
        self.master['structure'] = 'ribbed'
        self.master['material'] = ' UNKNOWN '
        self.build([dict(id='P',payload=self.master)])
        self.ref_master = asdict(self.master_refs['master_0.json'])
        self.view = self.read()
        facts = self.run_gate('MAIN_STRUCTURE_COLOR',dict(structure='ribbed',color='black',
                              material=' UNKNOWN '),True,sku_id=None,partial=False)
        self.assertEqual(facts['structure']['fact_status'],'VERIFIED')
        self.assertEqual(facts['material']['fact_status'],'UNVERIFIED')
        self.assertIsNone(facts['material']['normalized_value'])
