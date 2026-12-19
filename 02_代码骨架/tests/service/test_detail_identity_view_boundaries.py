"""P2 public composition plus preservation of existing DETAIL source boundaries."""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import ast
import unittest
from unittest.mock import patch

from test_detail_identity_view import IdentityFixture
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.services.detail_identity_view import UNADAPTED, MODE, DetailIdentityReader
from ecommerce_visual.adapters.legacy.detail.read_model import map_detail_inspection


class DetailIdentityBoundaryTests(IdentityFixture):
    def native_case(self,master_kind):
        """Actual RuntimeProfile constructor, independent synthetic files only.

        This does not replace the unavailable historical load_runtime_profile
        regression and is not device/production acceptance.
        """
        from ecommerce_visual.production.detail.runtime_profile import RuntimeProfile, FileReference
        from types import MappingProxyType
        from ecommerce_visual.repositories.product.sku_source import digest
        self.setup_identity(dict(product_id='P',version='R1'),profile='product-master-product-id/1.0.0') if master_kind=='native' else self.setup_identity()
        view=self.view();pins={}
        def existing(name):
            import hashlib
            ref=FileReference(self.root,name,hashlib.sha256((self.root/name).read_bytes()).hexdigest());pins[name]=ref;return ref
        def write(name,data):
            (self.root/name).parent.mkdir(parents=True,exist_ok=True)
            self.ref(name,data);ref=existing(name);return dict(path=str(ref.path),sha256=ref.sha256)
        for name in ['engine','fixtures','output','templates']:(self.root/name).mkdir(exist_ok=True)
        original=existing('master_0.json');master_ref=dict(path=str(original.path),sha256=original.sha256)
        if master_kind=='view':master_ref=write('identity_view.json',view.to_dict())
        task=dict(product_id='P',sku_id=None,task_id='T_SYN',run_id='R_SYN',module_id='M02_T01',photo_object_id='hero',is_mock=True)
        task_ref=write('fixtures/task.json',task)
        selector=write('fixtures/selector.json',dict(product_id='P',version='R1'))
        template=write('templates/template.json',dict(version='R1',mode='SYNTHETIC_TEST_ONLY'));template['version']='R1'
        slots=write('fixtures/slots.json',{key:'SYNTHETIC' for key in ['STYLE','VISUAL','PRODUCT','CHARACTER','COPY','IMAGE','TEXT','FINAL']})
        request=write('fixtures/request.json',dict(referenced_image_paths=[]))
        photo=dict(product_id='P',sku_id=None,binding=dict(photo_object_id='hero',template_id='M02_T01',template_version='R1',template_sha256=template['sha256'],template_ref=template))
        taskdata=write('fixtures/task_data.json',dict(photo_tasks=[photo]))
        binding=dict(mode='MOCK_TEST',test_only=True,product_id='P',sku_id=None,task_refs={'M02_T01':{'hero':task_ref}},
            request_refs={'M02_T01':{'hero':dict(slots=slots,request=request)}},asset_records=[],asset_uses=[],photo_uses={},
            product_master=master_ref,selector=selector,project_root=str(self.root),scene_root=str(self.root))
        binding_ref=write('fixtures/binding.json',binding)
        manifest=write('fixtures/manifest.json',dict(binding_ref=binding_ref,templates={'M02_T01':template},task_data=taskdata))
        write('fixtures/input.json',dict(task=task,manifest_path=manifest['path'],request={'referenced_image_paths':[]},approval_instructions=[]))
        for name in ['config','routing','registry','schema','fixture_evidence']:write(name+'.json',dict(mode='SYNTHETIC_TEST_ONLY',test_only=True))
        profile=RuntimeProfile(preparation_root=self.root,runtime_root=self.root,engine_root=self.root/'engine',fixture_root=self.root/'fixtures',
            output_root=self.root/'output',template_root=self.root/'templates',config=pins['config.json'],routing=pins['routing.json'],
            registry=pins['registry.json'],schema=pins['schema.json'],fixture_evidence=pins['fixture_evidence.json'],prdprefill=None,scene_gate=None,
            templates=MappingProxyType({'M02_T01':dict(reference=pins['templates/template.json'],version='R1')}),files=MappingProxyType(pins),
            dependencies=MappingProxyType({}),issues=(),profile_sha256=digest({'fixture':'D_ID_INDEPENDENT_CONSTRUCTOR_BOUNDARY'}))
        return profile,view,binding

    def test_B01_actual_p2_p1_read_only_composition(self):
        self.setup_identity();repo=ProductRepository.open(descriptor_ref=self.descriptor_ref,device_binding=self.binding)
        original=repo.get('P',expected_snapshot_id=repo.snapshot_id,task_scope=self.task);before=deepcopy(original)
        view=self.reader.inspect(index_row=tuple(original['product']['index_values']),master_ref=self.master_ref,task_scope=self.task)
        self.assertEqual(view.to_dict()['canonical_product_id'],original['product']['product_id'])
        self.assertEqual(view.to_dict()['master_ref'],original['product']['master_ref']);self.assertEqual(original,before)
        self.assertNotIn('product_id',original['product']['source_payload']);self.assertEqual(view.to_dict()['native_status'],UNADAPTED)
        self.assertEqual(original['product']['authorization'],'NOT_EVALUATED');self.capture('p2_composition.json',view.export_evidence())

    def test_B02_existing_detail_read_model_not_injected(self):
        self.setup_identity();view=self.view()
        inspection=dict(inspection_status='READ_ONLY_NOT_PREFLIGHT',native_execution=False,authority_status='BLOCKED_AUTHORITY_UNVERIFIED',
            job={'task':{'task_id':'T','run_id':'R','module_id':'M02_T01'}},manifest={'product_master':{'path':'ORIGINAL','sha256':self.master_ref.sha256}},
            binding={'product_id':'OTHER','product_master':{'path':'ORIGINAL','sha256':self.master_ref.sha256}},observed_sources={})
        before=deepcopy(inspection);mapped=map_detail_inspection(inspection).to_dict()
        self.assertEqual(inspection,before);self.assertNotIn('product_id',mapped['original_inspection']['job']['task'])
        self.assertEqual(mapped['original_inspection']['binding'],before['binding'])
        self.assertNotIn('identity_view',mapped);self.assertEqual(view.to_dict()['native_status'],UNADAPTED)
        self.assertEqual(view.to_dict()['taskplan_adaptation'],'NOT_INSTALLED')

    def test_B03_native_direct_product_id_condition_remains(self):
        self.setup_identity();view=self.view();original=__import__('json').loads((self.root/'master_0.json').read_bytes())
        self.assertEqual(view.to_dict()['canonical_product_id'],'P')
        with self.assertRaises(KeyError):_ = original['product_id']
        # Exact owning source remains the native check, not this analogy alone.
        code=Path(__file__).resolve().parents[2]
        source=(code/'src/ecommerce_visual/production/detail/runtime_profile.py').read_text(encoding='utf-8')
        tree=ast.parse(source);condition=any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)
            and isinstance(n.func.value,ast.Name) and n.func.value.id=='master' and n.func.attr=='get'
            and n.args and isinstance(n.args[0],ast.Constant) and n.args[0].value=='product_id' for n in ast.walk(tree))
        self.assertTrue(condition);self.assertIn('TASKPLAN_NATIVE_CONTRACT_UNVERIFIED',source)
        self.capture('native_boundary.json',dict(native_product_id_present=False,view_resolved=True,native_status=UNADAPTED,
            scope='STATIC_NATIVE_BOUNDARY_PLUS_LITERAL_SYNTHETIC_FIELD_CHECK_NOT_NATIVE_EXECUTION'))

    def test_B04_no_q_policy_input_or_production_import(self):
        import ecommerce_visual.services.detail_identity_view as sidecar
        tree=ast.parse(Path(sidecar.__file__).read_text(encoding='utf-8'))
        imports=[n.module for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
        forbidden=['product_asset_query','synthetic_permission_provider','query_snapshot','approval','production','generator','runtime_profile','native']
        self.assertFalse(any(word in (name or '') for name in imports for word in forbidden))
        self.setup_identity()
        with self.assertRaises(TypeError):self.reader.inspect(**self.request,q_syn_allow=True)
        d=self.view().to_dict();self.assertEqual(d['mode'],MODE);self.assertFalse(d['production_ready'])
        self.assertEqual(d['unverified_facts'],['color','packaging','size_or_spec'])

    def test_B05_context_differences_never_write_input(self):
        self.setup_identity();before={p.name:p.read_bytes() for p in self.root.iterdir()};view=self.view()
        other=self.view(task_scope={**self.task,'module_id':'M09','object_id':'hero'})
        from ecommerce_visual.services.detail_identity_view import compare_identity_views
        diff=compare_identity_views(view,other);self.assertEqual(diff['status'],'CONTEXT_OR_SOURCE_DIFFERENCE')
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()})
        self.assertEqual(other.to_dict()['native_status'],UNADAPTED)
        self.assertEqual(other.to_dict()['authorization'],'NOT_EVALUATED');self.capture('M09_scope_not_approval.json',diff)

    def test_B06_actual_taskplan_rejects_original_id_only(self):
        from ecommerce_visual.production.detail.runtime_profile import build_task_plan
        profile,view,binding=self.native_case('id_only');before=deepcopy(binding)
        self.assertEqual(view.to_dict()['canonical_product_id'],'P')
        self.err('PRODUCT_ID_MISMATCH',lambda:build_task_plan(profile,['fixtures/input.json']))
        self.assertEqual(binding,before);self.assertEqual(view.to_dict()['native_status'],UNADAPTED)
        self.capture('actual_taskplan_id_only_rejected.json',dict(code='PRODUCT_ID_MISMATCH',native_status=UNADAPTED,
            layer='ACTUAL_RUNTIMEPROFILE_CONSTRUCTOR_AND_BUILD_TASK_PLAN_SYNTHETIC_FIXTURE_NOT_HISTORICAL_REGRESSION'))

    def test_B07_actual_product_id_taskplan_keeps_blocked_contract(self):
        from ecommerce_visual.production.detail.runtime_profile import build_task_plan
        profile,view,binding=self.native_case('native');before=deepcopy(binding)
        plan=build_task_plan(profile,['fixtures/input.json']);self.assertEqual(binding,before)
        self.assertTrue(plan.structure_valid);self.assertEqual(plan.status,'BLOCKED')
        self.assertEqual(plan.native_contract_status,'BLOCKED_UNVERIFIED');self.assertEqual(plan.approval_status,'NOT_AUTHORIZED')
        self.assertFalse(plan.production_authorized);self.assertNotIn('identity_view',plan.steps[0].binding)
        self.capture('actual_taskplan_native_preserved.json',dict(status=plan.status,approval_status=plan.approval_status,
            native_contract_status=plan.native_contract_status,production_authorized=plan.production_authorized,
            layer='ACTUAL_RUNTIMEPROFILE_CONSTRUCTOR_AND_BUILD_TASK_PLAN_SYNTHETIC_FIXTURE_NOT_DEVICE_ACCEPTANCE'))

    def test_B08_actual_taskplan_cannot_substitute_view_for_master(self):
        from ecommerce_visual.production.detail.runtime_profile import build_task_plan
        profile,view,binding=self.native_case('view')
        self.err('PRODUCT_ID_MISMATCH',lambda:build_task_plan(profile,['fixtures/input.json']))
        self.assertEqual(view.to_dict()['native_status'],UNADAPTED)
