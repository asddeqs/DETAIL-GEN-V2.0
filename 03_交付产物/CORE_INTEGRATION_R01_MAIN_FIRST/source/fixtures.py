"""SYNTHETIC_ONLY. Test host with externally supplied task, disposable input files and test grants."""
from pathlib import Path
from copy import deepcopy
import json
from PIL import Image
from bootstrap import DEPS
from test_pc02_stage2 import fixture as master_fixture
from test_product_repository import ProductFixture
from test_sku_authority_source import SKUAuthorityTests
from test_template_refs import TemplateTests, REGISTRY_REF
from ecommerce_visual.repositories.asset.registry import JsonAssetRepository
from core_integration_r01.task_run_port import identity, digest, encoded, sha, MODE, require
import profile_rules
import binding_rules as br


class Host:
    mode=MODE
    tick=2
    technical_only=True
    review_ref=None
    pins=frozenset()
    proposal={}
    fault=''
    renders=0

    def __init__(self, root, case, pieces=1, omit_function=False):
        self.root=root
        self.path=root/'generated'/'MAIN-01.png'
        self.path.parent.mkdir()
        self.output=root/'packages'
        self.reports=root/'qa'
        self.profile=dict(name='SYNTHETIC_ONLY',width=800,height=1000)
        self.brief=json.loads((DEPS/'compiler/examples/MAIN_zh.json').read_bytes())
        t=self.task=dict(mode=MODE,runtime='REAL_RUNTIME_NOT_EXECUTED',product_id='P',
            task_id='SIM-MAIN-1',run_id='SIM-RUN-1',production_line='MAIN',image_slot_id='MAIN-01',
            product_version='R1',sku='S1',prompt_ref='SIM-PROMPT-1',visual_snapshot_ref='SIM-VIS-1',
            asset_refs=['ASSET-P'],template_ref='SYNTH-TEMPLATE',expected_output_ref='MAIN-01.png',
            authorization_ref='SYNTHETIC_ONLY-NO-PRODUCTION',execution_state='TEST_ONLY',
            prompt_profile_sha256=self.brief['prompt_profile']['template_sha256'])
        ctx=self.brief['task_context']
        ctx.update(product_id='P',sku_id='S1',image_ratio='4:5')
        for item in self.brief['slot_inputs'].values():
            ex=item['exchange']
            if ex:
                ex.update(product_id='P',sku_ids=['S1'])
                if 'product_id' in ex['slot_payload']:
                    ex['slot_payload']['product_id']='P'
        t['brief_sha256']=digest(self.brief)
        f=ProductFixture()
        f.setUp()
        case.addCleanup(f.doCleanups)
        self.product_root=f.root
        master=master_fixture()
        master.update(function='synthetic display only',appearance='black synthetic fixture',
                      proportion='as referenced',logo_position='none',key_structures=['knit','edge'])
        if omit_function:
            master.pop("function")
        f.build([dict(id='P',payload=master)])
        sku=SKUAuthorityTests.sku_source(f,records=[dict(sku_id='S1',product_id='P',pieces=pieces,
                    label='SINGLE' if pieces==1 else 'PAIR')])
        link=SKUAuthorityTests.applicability(f,f.sku_ref,f.master_refs['master_0.json'])
        self.repo=f.repo(sku_source=sku,sku_master_binding_ref=link)
        self.binding=f.binding
        self.request=dict(product_id='P',product_version='R1',requested_task_id=t['task_id'],
                          production_line='MAIN',requested_scope='PRODUCT_FACTS')
        self.evidence=dict(mode=MODE,snapshot_id=self.repo.snapshot_id,
            source_sha256=f.master_refs['master_0.json'].sha256,sku_sha256=f.sku_ref.sha256,
            facts={k:digest(v) for k,v in dict(master,size='M',sku_spec='S1',
              package_quantity=json.loads((f.root/'skus.json').read_bytes())['records'][0]['packaging']).items()})
        template=TemplateTests()
        template.setUp()
        case.addCleanup(template.doCleanups)
        self.roots=template.devices['DEVICE_A']['roots']
        svg=template.svg().replace(b'"200"',b'"800"').replace(b'0 0 200 ',b'0 0 800 ').replace(b'100"',b'1000"')
        d=template.description(raw=svg)
        d['canvas_ratio']=dict(width=800,height=1000,view_box=[0,0,800,1000])
        d['image_slots'][0]['role']='PRODUCT'
        self.template_path=Path(self.roots['TEMPLATE_ROOT'])/'template.svg'
        template.add_asset('APPROVED')
        self.photo=Path(self.roots['RESOURCE_ROOT'])/'fixture.png'
        Image.new('RGB',(12,12),'black').save(self.photo)
        ref=Path(self.roots['PROJECT_ROOT'])/'registry.json'
        reg=json.loads(ref.read_bytes())
        row=reg['assets'][0]
        row.update(relative_path=self.photo.name,sha256=sha(self.photo.read_bytes()),sku_id='S1')
        ref.write_bytes(encoded(reg))
        reader=template.reader()
        self.assets=JsonAssetRepository.open(REGISTRY_REF,device_config=reader.device_config,reader=reader)
        self.adapter=template.adapter([d])
        self.asset_request=dict(asset_id='ASSET-P',asset_version='R1',requested_product_id='P',
                                usage_scope='PRODUCT_REFERENCE',requested_task_id=t['task_id'])
        self.permit=dict(mode=MODE,status='SYNTHETIC_ACTIVE',start=1,end=9,run_id=t['run_id'],
                         request=deepcopy(self.asset_request),sha256=row['sha256'],ref='SIM-USE')
        self.template=dict(template_id=d['template_id'],template_version='R1',production_line='MAIN',
            image_slot_id='MAIN-01',requested_task_id=t['task_id'],template_sha256=d['sha256'],
            descriptor_sha256=digest(d),canvas=d['canvas_ratio'],photo_slot='photo')
        self.style=b'P3\n1 1\n255\n50 60 70\n'
        ref=dict(id='SYNTH-LIGHT',role='STYLE_LIGHT',sha256=sha(self.style),
                 status='SYNTHETIC_ACTIVE',task_id=t['task_id'],start=1,end=9)
        initial=profile_rules.line_case('MAIN')['parameters']
        initial['lighting.key_light_direction']=['左侧',None]
        self.visual=dict(**identity(t),selected_profile=profile_rules.profile('MAIN')['profile_id'],
            profile_sha256=digest(profile_rules.profile('MAIN')),initial=initial,decision='SIM_CONFIRMED',
            policy={'lighting.key_light_direction':dict(level='SOFT',reference=ref['id'],
                reference_sha256=ref['sha256'])},reference_refs=[ref],reason='synthetic art direction',
            requested_visual_changes={'camera.lens_type':['定焦',None],'camera.focal_length':[55,'mm'],
                'camera.iso':[200,None],'camera.exposure_compensation':['+1','EV'],
                'camera.camera_angle':['平视',None],'lighting.key_light_direction':['右前',None],
                'lighting.fill_light_direction':['左后',None],'lighting.light_quality':['柔光',None],
                'composition.shot_scale':['近景',None],'composition.subject_position':['居中',None],
                'composition.product_occupancy':[55,'%'],'composition.background':['浅灰背景',None],
                'color.primary_color':['浅灰',None],'color.contrast_level':['柔和',None]})

    def contract_observation(self,p,a):
        return dict(**identity(self.task),snapshot_sha256=p['snapshot_sha256'],
                    asset_sha256=a['asset_sha256'],hard='UNMET' if self.fault=='hard' else 'MET',
                    version='SYNTHETIC_CONTRACT_FIXTURE_NOT_PC02')

    def after_freeze(self,packet,frozen):
        self.frozen=frozen
        if self.fault=='brief':self.brief['task_context']['scene']='different'
        if self.fault=='change':packet['visual']['version']+=1
        if self.fault=='expire':self.tick=10
        if self.fault=='replace':self.photo.write_bytes(b'wrong')
        if self.fault=='overwrite':self.path.write_bytes(b'previous')
        if self.fault=='template':self.template_path.write_bytes(b'wrong')

    def create_png_pipeline(self, *, root_bindings, registered_identities, font_bindings,
                            approved_text_by_identity, profile, output_root):
        require(root_bindings==self.roots and registered_identities[1]['object_id']=='title'
                and font_bindings[0]['family']=='FixtureSans' and profile==self.profile
                and output_root==self.path.parent,'FACTORY_ARGUMENTS')
        def render_and_save(photo_identity, *, image_bytes, image_sha256, text_by_identity, filename):
            self.renders+=1
            require(photo_identity=='photo' and image_bytes==self.photo.read_bytes() and
                    sha(image_bytes)==image_sha256 and filename==self.path.name and
                    text_by_identity==approved_text_by_identity,'HANDOFF_ARGUMENTS')
            if self.fault=='unknown':
                return dict(status='UNKNOWN_EXECUTION')
            # Plain test swatch for file IO. No product rendering or engine substitution.
            size=(799,1000) if self.fault=='dimensions' else (800,1000)
            with self.path.open('xb') as f:
                Image.new('RGB',size,(20,40,60)).save(f,format='PNG')
            row=dict(**identity(self.task),identity=self.frozen.read()['identity'],
                     frozen_sha256=self.frozen.sha256,output_ref=filename,
                     output_sha256=sha(self.path.read_bytes()),output_dimensions=[800,1000],
                     status='SYNTHETIC_OUTPUT',engine='CONTRACT_FIXTURE')
            if self.fault=='return':row['identity']['run_id']='WRONG'
            return row
        return render_and_save

    def before_qa(self):
        if self.fault=='corrupt':self.path.write_bytes(b'wrong')

    def after_qa(self,qa):
        if self.fault=='changed_after_qa':self.path.write_bytes(b'wrong')
        if self.fault=='qa_run':qa['run_id']='WRONG'

    def document_grant(self,pin):
        return dict(sha256=pin,source_ref='synthetic://trace',approval_ref='synthetic://fixture')

    def test_grant(self,plan):
        # Same local simulation convention as test_auto_delivery_r01, never a production grant.
        if self.fault=='no_grant':
            return None
        grant={k:plan[k] for k in ('delivery_id','task_id','product_id','production_line',
                                  'delivery_version','plan_sha256')}
        grant.update(action='COMMIT_DELIVERY',authority_kind='EXPLICIT_TASK_APPROVAL',
                     approved_by='synthetic-test-only',approval_ref='synthetic://fixture-only')
        if self.fault=='wrong_grant':grant['task_id']='WRONG'
        return grant
