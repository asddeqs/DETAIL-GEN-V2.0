"""Shared isolated fixture and Q1 snapshot tests; helpers have no inherited test methods."""
from copy import deepcopy
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import unittest
from test_product_repository import ProductFixture
import test_sku_authority_source as sku_tests
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.repositories.product.sku_source import canonical, digest
from ecommerce_visual.services.query_snapshot import MODE, FIXTURE_VERSION, SyntheticAssetSource, QuerySnapshot, QSynError
from ecommerce_visual.services.synthetic_permission_provider import POLICY_VERSION, SyntheticPermissionProvider

NOTE={'version':'R1','mode':MODE,'scope':'NOT_A_REAL_APPROVAL'}
PURPOSES=['SIM_VISUAL_STYLE','SIM_VISUAL_COMPOSITION','SIM_VISUAL_ACTION','SIM_COLOR_REFERENCE','SIM_PACKAGE_FACT','SIM_SIZE_FACT']


class QFixture(ProductFixture):
    sku_source=sku_tests.SKUAuthorityTests.sku_source
    applicability=sku_tests.SKUAuthorityTests.applicability

    def setUp(self):
        super().setUp();self.binding['roots']['RESOURCE_ROOT']=str(self.root);self.binding['roots']['PROJECT_ROOT']=str(self.root)
        self.addCleanup(self._final_capture)

    def _capture(self,path):
        target=os.environ.get('Q_SYN_EVIDENCE')
        if target and path.is_file():
            raw=path.read_bytes();where=Path(target)/self.id().split('.')[-1]/'inputs'/hashlib.sha256(raw).hexdigest()
            where.mkdir(parents=True,exist_ok=True);(where/path.name).write_bytes(raw)

    def _final_capture(self):
        for path in self.root.rglob('*'):
            if path.is_file():self._capture(path)

    def ref(self,name,value,version='R1'):
        result=super().ref(name,value,version);self._capture(self.root/name);return result

    @staticmethod
    def asset(aid='A',permission='ALLOW_SCOPE',**extra):
        row=dict(asset_id=aid,asset_name='SYNTHETIC '+aid,asset_type='VISUAL_REFERENCE',category='CHARACTER',
            resource_root='RESOURCE_ROOT',relative_path=aid+'.png',sha256='a'*64,product_id='P',sku_id=None,version='R1',
            source='Q_SYN',provenance=MODE,source_refs=[],status='CANDIDATE',evidence_level='UNVERIFIED',
            usage_permission=permission,usage_scope=['STYLE_REFERENCE','COMPOSITION_REFERENCE','PRODUCT_REFERENCE'],usage_restrictions=[],created_at='2000-01-01T00:00:00Z',
            approval_source='synthetic_note.json')
        row.update(extra);return row

    def setup_product(self,sku=False,color='black',sku_color='black',payload=None):
        self.build([dict(id='P',payload=payload if payload is not None else dict(id='P',version='R1',color=color))])
        args={}
        if sku:
            args['sku_source']=self.sku_source([dict(sku_id='S1',color=sku_color,task_scope=self.task)])
            args['sku_master_binding_ref']=self.applicability(self.sku_ref,self.master_refs['master_0.json'],self.task)
        self.product=ProductRepository.open(descriptor_ref=self.descriptor_ref,device_binding=self.binding,**args)

    def setup_assets(self,records=None):
        self.ref('synthetic_note.json',NOTE)
        self.records=deepcopy(records if records is not None else [self.asset()])
        data=dict(schema_version='v2.asset-registry/1.0.0',registry_id='Q_SYN_TEST_ONLY',created_at='2000-01-01T00:00:00Z',assets=self.records)
        self.registry_ref=self.ref('q_registry.json',data,'v2.asset-registry/1.0.0')
        self.registry_ref=replace(self.registry_ref,root='PROJECT_ROOT')
        from ecommerce_visual.repositories.asset.reader import CONFIG_VERSION
        roots={name:str(self.root) for name in ['PROJECT_ROOT','RESOURCE_ROOT','PRODUCT_ROOT','TEMPLATE_ROOT','RULE_ROOT','WORKSPACE_ROOT','OUTPUT_ROOT','LOG_ROOT','CACHE_ROOT']}
        self.asset_config_ref=self.ref('q_asset_device.json',dict(device_id='Q_SYN_ASSET_DEVICE',roots=roots),CONFIG_VERSION)
        self.fixture_ref=self.ref('q_fixture_manifest.json',dict(version=FIXTURE_VERSION,mode=MODE,
            asset_ref=asdict(self.registry_ref),device_binding_sha256=digest(self.binding),asset_config_ref=asdict(self.asset_config_ref),asset_device_id='Q_SYN_ASSET_DEVICE'),FIXTURE_VERSION)
        self.assets=SyntheticAssetSource.open(source_ref=self.registry_ref,fixture_manifest_ref=self.fixture_ref,device_binding=self.binding,asset_config_ref=self.asset_config_ref,expected_asset_device_id='Q_SYN_ASSET_DEVICE')

    def context(self,purpose='SIM_VISUAL_STYLE',sku=False,layer='ACTUAL_COMPONENT_COMPOSITION',uses=None,**extra):
        if not hasattr(self,'product'):self.setup_product(sku=sku)
        kind={'SIM_VISUAL_STYLE':'STYLE','SIM_VISUAL_COMPOSITION':'COMPOSITION','SIM_VISUAL_ACTION':'ACTION','SIM_COLOR_REFERENCE':'COLOR','SIM_PACKAGE_FACT':'PRODUCT_FACT','SIM_SIZE_FACT':'PRODUCT_FACT'}.get(purpose,'UNKNOWN')
        body=dict(mode=MODE,product_id='P',sku_id='S1' if sku else None,product_snapshot_id=self.product.snapshot_id,
            task_scope=deepcopy(self.task),uses=uses if uses is not None else [dict(role='REFERENCE',kind=kind,purpose=purpose,object_id='OBJ1',required_master_facts=[])],
            filters={},test_layer=layer,master_ref=None,evaluation_epoch=0)
        for key in ['request','selector']:
            ref=self.ref('q_'+key+'.json',dict(version='R1',mode=MODE,kind=key.upper(),product_id=body['product_id'],sku_id=body['sku_id'],task_scope=body['task_scope']))
            body[key+'_ref']=asdict(ref)
        body.update(extra);return body

    def policy(self,ctx,decisions=None,grant_ids=None,mutate_rule=None,epoch=0):
        rules=[];decisions=decisions or {}
        for row in self.records:
            if grant_ids is not None and row['asset_id'] not in grant_ids:continue
            for use in ctx['uses']:
                rule=dict(asset_id=row['asset_id'],record_digest=digest(row),context_digest=digest(ctx),use_digest=digest(use),
                    master_ref=asdict(self.master_refs['master_0.json']),decision=decisions.get((row['asset_id'],use['purpose']),decisions.get(row['asset_id'],'ALLOW')),
                    reason_codes=['EXPLICIT_SYNTHETIC_RULE'],evidence_id='SYN-'+row['asset_id']+'-'+use['object_id'])
                if mutate_rule:mutate_rule(rule)
                rules.append(rule)
        self.policy_ref=self.ref('q_policy.json',dict(version=POLICY_VERSION,mode=MODE,epoch=epoch,rules=rules),POLICY_VERSION)
        self.provider=SyntheticPermissionProvider.open(source_ref=self.policy_ref,device_binding=self.binding)
        return self.provider

    def entry(self,aid,indices=None,**extra):
        row=next((r for r in self.records if r['asset_id']==aid),None)
        item=dict(asset_id=aid,asset_snapshot_id=self.assets.binding()['snapshot_id'],record_digest=digest(row) if row else '0'*64,
            use_indices=indices if indices is not None else [0],reason='EXPLICIT_SYNTHETIC_REFERENCE')
        item.update(extra);return item

    def candidate_doc(self,kind,ctx,refs,**extra):
        from ecommerce_visual.services.product_asset_query import CANDIDATE_VERSION
        value=dict(version=CANDIDATE_VERSION,mode=MODE,kind=kind,context_digest=digest(ctx),complete=True,refs=refs)
        value.update(extra);return self.ref(kind+'.json',value,CANDIDATE_VERSION)

    def make(self,records=None,ctx=None,task_entries=None,scope_entries=None,policy_args=None):
        from ecommerce_visual.services.product_asset_query import ProductAssetQuery
        if not hasattr(self,'product'):self.setup_product()
        if records is not None or not hasattr(self,'assets'):self.setup_assets(records)
        self.ctx=ctx if ctx is not None else self.context()
        self.policy(self.ctx,**(policy_args or {}))
        self.task_ref=self.candidate_doc('E_task',self.ctx,task_entries or [])
        self.scope_ref=self.candidate_doc('E_scope',self.ctx,scope_entries or [])
        self.service=ProductAssetQuery(asset_source=self.assets,product_repository=self.product,permission_provider=self.provider,device_binding=self.binding)
        return self.run_query()

    def run_query(self,ctx=None):
        snapshot=self.service.build_evaluation(self.ctx if ctx is None else ctx,task_ref=self.task_ref,scope_ref=self.scope_ref)
        self.capture_snapshot(snapshot,'built');return snapshot

    def capture_snapshot(self,snapshot,label):
        target=os.environ.get('Q_SYN_EVIDENCE')
        if target:
            raw=canonical(snapshot.export_evidence());dest=Path(target)/self.id().split('.')[-1]/'evaluations';dest.mkdir(parents=True,exist_ok=True)
            path=dest/(snapshot.evaluation_id+'_'+label+'.json')
            if path.exists():self.assertEqual(path.read_bytes(),raw)
            else:path.write_bytes(raw)

    def qerror(self,code,fn):
        with self.assertRaises(Exception) as caught:fn()
        self.assertEqual(getattr(caught.exception,'code',None),code,str(caught.exception));return caught.exception

    def usable(self,snapshot,**kwargs):return snapshot.list_usable(evaluation_id=snapshot.evaluation_id,**kwargs)
    def decisions(self,snapshot,**kwargs):return snapshot.list_decisions(evaluation_id=snapshot.evaluation_id,**kwargs)


class SnapshotFoundationTests(QFixture):
    def test_Q1_source_factory_actual_core(self):
        self.setup_assets();self.assertEqual(self.assets.query(product_id='P',sku_id=None)['records'][0]['asset_id'],'A')
        self.assertEqual(self.assets.get('MISSING')['status'],'NOT_FOUND')
        self.assertEqual(self.assets.binding()['assembly'],'ACTUAL_ASSET_C_WITH_FACTORY_READER_SYNTHETIC_DATA')

    def test_Q1_no_public_snapshot_or_source_constructor(self):
        with self.assertRaises(TypeError):QuerySnapshot()
        with self.assertRaises(TypeError):SyntheticAssetSource()
        self.setup_assets();data=self.assets.binding();data['source']['sha256']='f'*64
        self.assertNotEqual(data,self.assets.binding())
        with self.assertRaises(TypeError):replace(self.assets,source='other')

    def test_Q1_source_manifest_and_drift(self):
        self.setup_assets();bad=json.loads((self.root/'q_fixture_manifest.json').read_bytes());bad['mode']='REAL'
        ref=self.ref('bad_manifest.json',bad,FIXTURE_VERSION)
        self.qerror('SOURCE_BINDING_INVALID',lambda:SyntheticAssetSource.open(source_ref=self.registry_ref,fixture_manifest_ref=ref,device_binding=self.binding,asset_config_ref=self.asset_config_ref,expected_asset_device_id='Q_SYN_ASSET_DEVICE'))
        (self.root/'q_registry.json').write_bytes(b'changed')
        self.qerror('SOURCE_SHA_MISMATCH',self.assets.verify_current)

    def test_C_config_identity_is_factory_issued(self):
        self.setup_assets();binding=self.assets.binding()
        self.assertEqual(binding['reader_binding']['device_id'],'Q_SYN_ASSET_DEVICE')
        self.assertEqual(binding['reader_binding']['config_sha256'],self.asset_config_ref.sha256)
        self.assertEqual(len(binding['reader_binding']['resource_roots']),9)
        self.assertEqual(binding['reader_binding']['registry_ref'],dict(root='PROJECT_ROOT',relative_path='q_registry.json'))

    def test_C_config_pin_and_identity_mismatch(self):
        self.setup_assets()
        manifest=json.loads((self.root/'q_fixture_manifest.json').read_bytes());manifest['asset_device_id']='Q_SYN_WRONG'
        ref=self.ref('wrong_device_manifest.json',manifest,FIXTURE_VERSION)
        self.qerror('DEVICE_ID_MISMATCH',lambda:SyntheticAssetSource.open(source_ref=self.registry_ref,fixture_manifest_ref=ref,
            device_binding=self.binding,asset_config_ref=self.asset_config_ref,expected_asset_device_id='Q_SYN_WRONG'))

    def test_C_configuration_invalidation_latches(self):
        self.setup_assets();raw=(self.root/'q_asset_device.json').read_bytes()
        (self.root/'q_asset_device.json').write_bytes(raw+b' ')
        self.qerror('CONFIG_CHANGED',lambda:self.assets.get('A'))
        (self.root/'q_asset_device.json').write_bytes(raw)
        self.qerror('CONFIG_CHANGED',self.assets.verify_current)

    def test_C_same_content_other_root_is_not_same_source(self):
        self.setup_assets();other=self.root/'other';other.mkdir()
        (other/'q_registry.json').write_bytes((self.root/'q_registry.json').read_bytes())
        config=json.loads((self.root/'q_asset_device.json').read_bytes());config['roots']['PROJECT_ROOT']=str(other)
        from ecommerce_visual.repositories.asset.reader import CONFIG_VERSION
        cref=self.ref('other_device.json',config,CONFIG_VERSION)
        manifest=json.loads((self.root/'q_fixture_manifest.json').read_bytes());manifest['asset_config_ref']=asdict(cref)
        mref=self.ref('other_manifest.json',manifest,FIXTURE_VERSION)
        self.qerror('SOURCE_BINDING_INVALID',lambda:SyntheticAssetSource.open(source_ref=self.registry_ref,
            fixture_manifest_ref=mref,device_binding=self.binding,asset_config_ref=cref,expected_asset_device_id='Q_SYN_ASSET_DEVICE'))

    def test_C_external_config_sha_cannot_be_self_certified(self):
        self.setup_assets();cref=replace(self.asset_config_ref,sha256='0'*64)
        manifest=json.loads((self.root/'q_fixture_manifest.json').read_bytes());manifest['asset_config_ref']=asdict(cref)
        mref=self.ref('wrong_config_sha_manifest.json',manifest,FIXTURE_VERSION)
        self.qerror('SOURCE_SHA_MISMATCH',lambda:SyntheticAssetSource.open(source_ref=self.registry_ref,
            fixture_manifest_ref=mref,device_binding=self.binding,asset_config_ref=cref,expected_asset_device_id='Q_SYN_ASSET_DEVICE'))
