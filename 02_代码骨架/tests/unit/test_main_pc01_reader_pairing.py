"""MAIN reader pairing regression; isolated synthetic facts, no generation."""
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
from unittest.mock import patch
import test_sku_authority_source as fixtures
from ecommerce_visual.entrypoints.main_imagegen_daily import _read_pc01
from ecommerce_visual.entrypoints.main_pc01_assembly import read_with_local_assembly, PROFILE
from ecommerce_visual.product_facts import core_r09_5
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity, TaskError
from ecommerce_visual.repositories.product.reader import SourceRef

class MainReaderPairingRegression(fixtures.ProductFixture):
    def setUp(self):
        super().setUp()
        self.build([dict(id='P',payload=dict(id='P',product_id='P',version='R1',color='black'))])
        fixture=fixtures.SKUAuthorityTests()
        fixture.root=self.root;fixture.binding=self.binding;fixture.master_refs=self.master_refs
        fixture.sku_source([dict(sku_id='S1',product_id='P',color='black')])
        app=fixture.applicability(fixture.sku_ref,self.master_refs['master_0.json'],task_scope=self.task)
        auth=SourceRef('PRODUCT_ROOT','sku_authority.json',sha256((self.root/'sku_authority.json').read_bytes()).hexdigest(),'R1')
        identity=TaskIdentity('P',self.task['task_id'],self.task['run_id'],'MAIN','MAIN-01',None)
        self.host=dict(device_binding=self.binding,descriptor_ref=asdict(self.descriptor_ref),
            sku_source_ref=asdict(fixture.sku_ref),sku_authority_ref=asdict(auth),sku_master_binding_ref=asdict(app),
            order=dict(identity=identity.to_dict(),sales_sku_id='S1',master_ref=asdict(self.master_refs['master_0.json'])))
    def test_current_pair_reads_facts_without_granting_authority(self):
        result=_read_pc01(self.host)
        self.assertEqual(result['facts'],dict(product_id='P',sku_id='S1',size='M',pieces=1))
        self.assertEqual(result['source_authority'],'SYNTHETIC_TEST_ONLY')
        self.assertNotIn('production_authorized',result)
    def rejected(self,host):
        with self.assertRaises(TaskError) as error:_read_pc01(host)
        self.assertNotEqual(error.exception.code,'DEPENDENCY_PIN_MISMATCH')
    def test_wrong_product_rejected(self):
        host=deepcopy(self.host);host['order']['identity']['product_id']='OTHER';self.rejected(host)
    def test_wrong_sku_rejected(self):
        host=deepcopy(self.host);host['order']['sales_sku_id']='OTHER';self.rejected(host)
    def test_wrong_run_rejected(self):
        host=deepcopy(self.host);host['order']['identity']['run_id']='OTHER';self.rejected(host)
    def test_changed_master_rejected(self):
        (self.root/'master_0.json').write_text('{}',encoding='utf-8');self.rejected(self.host)
    def test_dependency_pin_still_enforced(self):
        with patch.dict(core_r09_5.PINS,{'repositories/product/repository.py':'0'*64}):
            with self.assertRaises(TaskError) as error:_read_pc01(self.host)
        self.assertEqual(error.exception.code,'DEPENDENCY_PIN_MISMATCH')
    def test_historical_local_assembly_preserved(self):
        host=deepcopy(self.host);host['pc01_assembly']=PROFILE
        result=read_with_local_assembly(host)
        self.assertEqual(result['facts']['pieces'],1)
        self.assertEqual(result['pc01_assembly'],PROFILE)

    def test_historical_assembly_cannot_expand_to_real_scope(self):
        host=deepcopy(self.host);host['pc01_assembly']=PROFILE
        host['device_binding']['scope']='REAL_PRODUCT'
        with self.assertRaises(TaskError) as error:read_with_local_assembly(host)
        self.assertEqual(error.exception.code,'MAIN_PC01_ASSEMBLY_SCOPE_INVALID')
