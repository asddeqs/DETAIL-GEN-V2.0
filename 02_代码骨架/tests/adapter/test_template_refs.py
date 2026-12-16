"""Synthetic templates + real Factory/Reader/Repository. No historical approvals.

Font fixture bytes are metadata-only test data, not an installed/rendered font.
The real Junction method requires the native Windows environment; no SKIPs.
"""
import ast
import base64
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

CODE=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(CODE/'src'))
from ecommerce_visual.adapters.resources import template_refs as templates
from ecommerce_visual.entrypoints.sku_render_trial import select_sku_template
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.repositories.asset import reader as readers
from ecommerce_visual.repositories.asset import registry as repositories

ROOTS=('PROJECT_ROOT','RESOURCE_ROOT','PRODUCT_ROOT','TEMPLATE_ROOT','RULE_ROOT','WORKSPACE_ROOT','OUTPUT_ROOT','LOG_ROOT','CACHE_ROOT')
REGISTRY_REF=dict(root='PROJECT_ROOT',relative_path='registry.json')
PNG='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a7u0AAAAASUVORK5CYII='

def digest(raw):return hashlib.sha256(raw).hexdigest()


class TemplateTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.base=Path(temp.name).resolve();self.devices={}
        for name in ['DEVICE_A','DEVICE_B']:
            base=self.base/name;base.mkdir();roots={}
            for key in ROOTS:
                p=base/key.lower();p.mkdir();roots[key]=str(p)
            config=dict(device_id=name,roots=roots);path=base/'device.json';path.write_bytes(json.dumps(config).encode())
            registry=dict(schema_version='v2.asset-registry/1.0.0',registry_id='SYNTHETIC',created_at='2026-12-11T00:00:00Z',assets=[])
            (Path(roots['PROJECT_ROOT'])/'registry.json').write_bytes(json.dumps(registry).encode())
            root=Path(roots['TEMPLATE_ROOT']);(root/'font.ttf').write_bytes(b'SYNTHETIC font metadata fixture; NOT a rendering/font license test')
            (root/'license.txt').write_bytes(b'SYNTHETIC permission record. Not a commercial license.')
            self.devices[name]=dict(path=path,config=config,root=root,roots=roots)

    def reader(self,name='DEVICE_A',**changes):
        d=self.devices[name];args=dict(device_config=d['path'],registry_ref=deepcopy(REGISTRY_REF),expected_config_sha256=digest(d['path'].read_bytes()),expected_device_id=name)
        args.update(changes);return readers.ReaderFactory.create(**args)

    def svg(self,line='MAIN',href=None):
        href=href or 'data:image/png;base64,'+PNG
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100" viewBox="0 0 200 100" data-production-line="{line}">'
          '<style>@font-face{font-family:FixtureSans;src:url("font.ttf");}</style>'
          f'<image id="photo" x="10" y="10" width="180" height="60" preserveAspectRatio="xMidYMid meet" href="{href}"/>'
          '<text id="title" x="10" y="90" font-family="FixtureSans">合成标题</text></svg>').encode('utf-8')

    def description(self,line='MAIN',name='DEVICE_A',raw=None,identity='SYNTH-TEMPLATE',version='R1'):
        d=self.devices[name];raw=self.svg(line) if raw is None else raw;(d['root']/'template.svg').write_bytes(raw)
        def ref(file):return dict(root='TEMPLATE_ROOT',relative_path=file,sha256=digest((d['root']/file).read_bytes()))
        scope={'MAIN':'MAIN-01','CAROUSEL':'CAR-01','SKU':'SKU-01','DETAIL':'M02'}[line]
        font_ref=ref('font.ttf')
        return dict(descriptor_version=templates.VERSION,template_id=identity,version=version,sha256=digest(raw),production_line=line,
            module_scope=[scope],canvas_ratio=dict(width=200,height=100,view_box=[0,0,200,100]),
            image_slots=[dict(slot_id='photo',object_id='photo',role='REFERENCE',x=10,y=10,width=180,height=60,transform_chain=[],fill_mode='FIT_NO_CROP')],
            text_slots=[dict(slot_id='title',object_id='title',role='TITLE',x=10,y=90,transform_chain=[],font_dependency_id='font')],
            font_dependencies=[dict(dependency_id='font',family='FixtureSans',file_ref=font_ref,license_ref=ref('license.txt'),license_status='APPROVED')],
            fill_rules=dict(preserve_product_facts=True,preserve_native_logo=True,allow_product_crop=False,object_whitelist=['photo','title']),
            compatibility=dict(production_lines=[line],module_scope=[scope],native_engine_version='SYNTHETIC-NO-RENDER/1',native_sku=line=='SKU'),
            source_ref=ref('template.svg'),status='APPROVED',artifact_role='MASTER',
            permissions=dict(template_use='APPROVED',commercial_use='APPROVED',embedded_content='APPROVED'),
            dependency_refs=[dict(uri='font.ttf',file_ref=font_ref,permission_status='APPROVED')])

    def adapter(self,descriptors=(),name='DEVICE_A',reader=None,**changes):
        reader=self.reader(name) if reader is None else reader
        return templates.TemplateAdapter(reader=reader,device_config=reader.device_config,registry_ref=REGISTRY_REF,descriptors=descriptors,**changes)

    def context(self,d):return dict(production_line=d['production_line'],module_scope=d['module_scope'][0],canvas_ratio=deepcopy(d['canvas_ratio']))
    def inspect(self,d,**changes):return self.adapter([d]).inspect_template(d['template_id'],d['version'],context=self.context(d),**changes)

    def error(self,kind,code,stage,call,location=None):
        with self.assertRaises(kind) as caught:call()
        e=caught.exception;self.assertEqual(e.code,code);self.assertEqual(e.stage,stage)
        if location is not None:self.assertEqual(e.location,location)
        return e

    def read(self,reader,d,**changes):
        args=dict(expected_sha256=d['sha256'],max_bytes=32*1024*1024);args.update(changes)
        return reader.read_template_bytes(dict(root='TEMPLATE_ROOT',relative_path='template.svg'),**args)

    def test_T01_normal_real_bytes(self):
        d=self.description();result=self.read(self.reader(),d)
        self.assertEqual(result['bytes'],self.svg());self.assertEqual(result['sha256'],digest(self.svg()))
        self.assertEqual(result['authorization'],'NOT_EVALUATED')

    def test_T02_template_root_and_registry_are_separate(self):
        d=self.description();reader=self.reader();out=self.read(reader,d)
        self.assertEqual(out['resolution']['resolved_path'],str(self.devices['DEVICE_A']['root']/'template.svg'))
        self.assertEqual(reader(REGISTRY_REF)['registry_id'],'SYNTHETIC');self.assertEqual(len(reader.calls),1)
        self.error(repositories.RepositoryError,'TEMPLATE_REF_INVALID','template_bind',lambda:reader.read_template_bytes(
            dict(root='RESOURCE_ROOT',relative_path='template.svg'),expected_sha256=d['sha256'],max_bytes=10000))

    def test_T03_unauthorized_paths(self):
        d=self.description();reader=self.reader()
        for ref in [dict(root='TEMPLATE_ROOT',relative_path='../escape.svg'),dict(root='TEMPLATE_ROOT',relative_path=str(self.base/'outside.svg'))]:
            e=self.error(repositories.RepositoryError,'PATH_RESOLUTION_FAILED','resolve',lambda:reader.read_template_bytes(ref,expected_sha256=d['sha256'],max_bytes=10000))
            self.assertIsNotNone(e.__cause__);self.assertEqual(e.upstream['code'],'RELATIVE_PATH_INVALID')

    def test_T04_two_devices_and_cross_binding(self):
        a=self.description();b=self.description(name='DEVICE_B',identity='B');ra=self.reader();rb=self.reader('DEVICE_B')
        for reader,config in [(ra,rb.device_config),(rb,ra.device_config)]:
            self.error(repositories.RepositoryError,'CONFIG_IDENTITY_MISMATCH','bind',lambda:templates.TemplateAdapter(
                reader=reader,device_config=config,registry_ref=REGISTRY_REF,descriptors=[a]))
        for name,d,reader in [('DEVICE_A',a,ra),('DEVICE_B',b,rb)]:
            out=self.adapter([d],name=name,reader=reader).inspect_template(d['template_id'],'R1',context=self.context(d))
            self.assertEqual(out['device_id'],name)

    def test_T05_config_sha_mismatch(self):
        self.error(repositories.RepositoryError,'CONFIG_SHA_MISMATCH','config',lambda:self.reader(expected_config_sha256='0'*64))

    def test_T06_forged_reader_and_dict_config(self):
        d=self.description();fake=object.__new__(readers.RegistryReader)
        self.error(repositories.RepositoryError,'READER_NOT_VALIDATED','bind',lambda:self.read(fake,d))
        reader=self.reader()
        self.error(repositories.RepositoryError,'CONFIG_NOT_VALIDATED','bind',lambda:templates.TemplateAdapter(
            reader=reader,device_config=self.devices['DEVICE_A']['config'],registry_ref=REGISTRY_REF))

    def test_T07_file_changes_during_read(self):
        d=self.description();reader=self.reader();path=self.devices['DEVICE_A']['root']/'template.svg';real=Path.open
        class Changed:
            def __init__(self,stream):self.stream=stream
            def __enter__(self):return self
            def __exit__(self,*args):self.stream.close()
            def fileno(self):return self.stream.fileno()
            def read(self,*args):
                raw=self.stream.read(*args)
                with real(path,'wb') as f:f.write(b'changed-size')
                return raw
        def opening(p,*args,**kwargs):
            stream=real(p,*args,**kwargs)
            return Changed(stream) if p==path and args and args[0]=='rb' else stream
        with patch.object(Path,'open',opening):self.error(repositories.RepositoryError,'TEMPLATE_CHANGED','template_read',lambda:self.read(reader,d))

    def test_T08_template_sha_mismatch(self):
        d=self.description();self.error(repositories.RepositoryError,'TEMPLATE_SHA_MISMATCH','template_integrity',lambda:self.read(self.reader(),d,expected_sha256='0'*64))

    def test_T09_missing_template_retains_cause(self):
        d=self.description();(self.devices['DEVICE_A']['root']/'template.svg').unlink()
        e=self.error(repositories.RepositoryError,'TEMPLATE_MISSING','template_read',lambda:self.read(self.reader(),d))
        self.assertIsInstance(e.__cause__,FileNotFoundError)

    def test_T10_empty_library_and_no_matches(self):
        self.assertEqual(self.adapter().query_templates()['status'],'EMPTY_TEMPLATE_LIBRARY')
        d=self.description();a=self.adapter([d]);self.assertEqual(a.query_templates(production_line='SKU')['status'],'NO_MATCH')

    def test_T11_duplicate_template_identity(self):
        d=self.description();self.error(templates.TemplateError,'DUPLICATE_TEMPLATE_ID','descriptor',lambda:self.adapter([d,deepcopy(d)]))

    def test_T12_version_conflict_and_explicit_versions(self):
        d=self.description();conflict=deepcopy(d);conflict['sha256']='f'*64;conflict['source_ref']['sha256']='f'*64
        self.error(templates.TemplateError,'VERSION_CONFLICT','descriptor',lambda:self.adapter([d,conflict]))
        newer=deepcopy(d);newer['version']='R2';a=self.adapter([d,newer]);self.assertEqual(len(a.query_templates()['descriptors']),2)
        self.assertEqual(a.get_template(d['template_id'],'R2')['version'],'R2')

    def test_T13_main_compatibility_no_fallback(self):
        d=self.description();a=self.adapter([d]);self.assertEqual(self.inspect(d)['canvas'],d['canvas_ratio'])
        ctx=self.context(d);ctx['production_line']='CAROUSEL'
        self.error(templates.TemplateError,'INCOMPATIBLE','compatibility',lambda:a.inspect_template(d['template_id'],'R1',context=ctx))

    def test_T14_carousel_identity_and_slot_sequence(self):
        d=self.description('CAROUSEL');out=self.inspect(d)
        self.assertEqual([s['slot_id'] for s in out['slots']],['photo','title'])
        ctx=self.context(d);ctx['module_scope']='CAR-02'
        self.error(templates.TemplateError,'INCOMPATIBLE','compatibility',lambda:self.adapter([d]).inspect_template(d['template_id'],'R1',context=ctx))

    def test_T15_native_sku_missing_and_wrong_main_layout(self):
        a=self.adapter();self.error(templates.TemplateError,'TEMPLATE_NOT_FOUND','select',lambda:a.get_template('SKU','R1'))
        d=self.description('SKU',raw=self.svg('MAIN'))
        self.error(templates.TemplateError,'SKU_NATIVE_TEMPLATE_REQUIRED','compatibility',lambda:self.inspect(d))

    def test_sku_master_selection_from_library(self):
        sku = self.description("SKU")
        newer = dict(sku, version="R2")
        retired = dict(sku, version="R0", status="RETIRED")
        library = self.adapter([sku, newer, retired])
        args = {"slot": "SKU-01", "canvas_ratio": sku["canvas_ratio"]}
        with self.assertRaisesRegex(TaskError, "SKU_TEMPLATE_AMBIGUOUS"):
            select_sku_template(library, **args)
        selected = select_sku_template(library, **args, template_version="R2")
        self.assertEqual(selected["version"], "R2")
        inspected = library.inspect_template(
            selected["template_id"], selected["version"], context=self.context(sku),
        )
        self.assertEqual(inspected["actual_sha256"], sku["sha256"])
        with self.assertRaisesRegex(TaskError, "SKU_TEMPLATE_NOT_FOUND"):
            select_sku_template(library, **args, template_version="R0")
        with self.assertRaisesRegex(TaskError, "SKU_TEMPLATE_NOT_FOUND"):
            select_sku_template(library, **(args | {"slot": "SKU-02"}))
        denied = dict(sku, permissions=dict(sku["permissions"], template_use="DENY"))
        with self.assertRaisesRegex(TaskError, "SKU_TEMPLATE_USE_DENIED"):
            select_sku_template(self.adapter([denied]), **args)
        main = self.description("MAIN")
        with self.assertRaisesRegex(TaskError, "SKU_TEMPLATE_NOT_FOUND"):
            select_sku_template(self.adapter([main]), **args)

    def test_T16_detail_module_scope(self):
        d=self.description('DETAIL');d['module_scope']=[f'M{i:02d}' for i in range(1,11)];d['compatibility']['module_scope']=deepcopy(d['module_scope'])
        a=self.adapter([d]);ctx=self.context(d);ctx['module_scope']='M10'
        self.assertEqual(a.inspect_template(d['template_id'],'R1',context=ctx)['status'],'OK')
        ctx['module_scope']='M11';self.error(templates.TemplateError,'INCOMPATIBLE','compatibility',lambda:a.inspect_template(d['template_id'],'R1',context=ctx))

    def test_T17_actual_canvas_and_viewbox(self):
        for old,new in [(b'width="200"',b'width="201"'),(b'0 0 200 100',b'0 0 200 101')]:
            d=self.description(raw=self.svg().replace(old,new))
            self.error(templates.TemplateError,'INCOMPATIBLE','svg',lambda:self.inspect(d))

    def test_T18_image_slots_geometry_transform_and_type(self):
        for change in ['width','object_id','transform_chain']:
            d=self.description();s=d['image_slots'][0]
            if change=='width':s['width']=179
            if change=='object_id':s['object_id']='title';d['text_slots']=[];d['fill_rules']['object_whitelist']=['title']
            if change=='transform_chain':s['transform_chain']=['translate(1 2)']
            self.error(templates.TemplateError,'SLOT_INCOMPATIBLE','svg',lambda:self.inspect(d))

    def test_T19_text_slots_and_font_per_object(self):
        d=self.description();d['text_slots'][0]['x']=11
        self.error(templates.TemplateError,'SLOT_INCOMPATIBLE','svg',lambda:self.inspect(d))
        raw=self.svg().replace(b'font-family="FixtureSans"',b'font-family="OtherFont"');d=self.description(raw=raw)
        self.error(templates.TemplateError,'FONT_REFERENCE_UNBOUND','svg',lambda:self.inspect(d))

    def test_T20_font_dependency_missing(self):
        d=self.description();(self.devices['DEVICE_A']['root']/'font.ttf').unlink()
        e=self.error(templates.TemplateError,'DEPENDENCY_MISSING','dependency',lambda:self.inspect(d))
        self.assertEqual(e.upstream['code'],'TEMPLATE_MISSING');self.assertIsInstance(e.__cause__,repositories.RepositoryError)

    def test_T21_relative_image_dependency_missing(self):
        d=self.description(raw=self.svg(href='missing.png'));d['dependency_refs'].append(dict(uri='missing.png',
            file_ref=dict(root='TEMPLATE_ROOT',relative_path='missing.png',sha256='1'*64),permission_status='UNKNOWN'))
        self.error(templates.TemplateError,'DEPENDENCY_MISSING','dependency',lambda:self.inspect(d))

    def test_T22_test_only_refuses_production(self):
        d=self.description();d['status']='TEST_ONLY'
        self.error(templates.TemplateError,'TEMPLATE_USE_BLOCKED','permission',lambda:self.inspect(d,production=True))
        self.assertEqual(self.inspect(d)['descriptor']['status'],'TEST_ONLY')

    def test_T23_candidate_draft_rejected_and_retired(self):
        for status in ['CANDIDATE','DRAFT','REJECTED','RETIRED']:
            d=self.description();d['status']=status
            self.error(templates.TemplateError,'TEMPLATE_USE_BLOCKED','permission',lambda:self.inspect(d,production=True))

    def test_T24_deny_is_separate(self):
        for field in ['template_use','commercial_use','embedded_content']:
            d=self.description();d['permissions'][field]='DENY'
            self.error(templates.TemplateError,'PERMISSION_DENIED','permission',lambda:self.inspect(d,production=True))

    def test_T25_unreviewed_license_states_never_pass(self):
        for status in ['UNKNOWN','DENY','REVIEW_REQUIRED','NOT_EVALUATED']:
            d=self.description();d['font_dependencies'][0]['license_status']=status
            self.error(templates.TemplateError,'PERMISSION_DENIED','permission',lambda:self.inspect(d,production=True))
            d=self.description();d['permissions']['commercial_use']=status
            self.error(templates.TemplateError,'PERMISSION_DENIED','permission',lambda:self.inspect(d,production=True))

    def test_T26_reading_does_not_authorize_production(self):
        d=self.description();out=self.inspect(d,production=True)
        self.assertFalse(out['production_authorized']);self.assertEqual(out['authorization'],'DECLARED_APPROVALS_ONLY')
        self.assertEqual(out['render_validation'],'NOT_EXECUTED')
        d['artifact_role']='FILLED_OUTPUT';self.error(templates.TemplateError,'NOT_TEMPLATE_MASTER','permission',lambda:self.inspect(d,production=True))

    def test_T27_external_reference_and_escape(self):
        for uri in ['https://example.invalid/photo.png','file:///C:/private/photo.png']:
            d=self.description(raw=self.svg(href=uri));self.error(templates.TemplateError,'DEPENDENCY_UNSUPPORTED','dependency',lambda:self.inspect(d))
        d=self.description(raw=self.svg(href='../outside.png'));d['dependency_refs'].append(dict(uri='../outside.png',
            file_ref=dict(root='TEMPLATE_ROOT',relative_path='../outside.png',sha256='1'*64),permission_status='APPROVED'))
        e=self.error(templates.TemplateError,'DEPENDENCY_READ_FAILED','dependency',lambda:self.inspect(d));self.assertEqual(e.__cause__.upstream['code'],'RELATIVE_PATH_INVALID')

    def test_T28_read_error_and_original_cause(self):
        d=self.description();reader=self.reader();real=Path.open;path=self.devices['DEVICE_A']['root']/'template.svg'
        fault=PermissionError('synthetic read fault')
        def opening(p,*args,**kwargs):
            if p==path:raise fault
            return real(p,*args,**kwargs)
        with patch.object(Path,'open',opening):e=self.error(repositories.RepositoryError,'TEMPLATE_READ_FAILED','template_read',lambda:self.read(reader,d))
        self.assertIs(e.__cause__,fault)

    def add_asset(self,permission='REVIEW_REQUIRED'):
        d=self.devices['DEVICE_A'];file=Path(d['roots']['RESOURCE_ROOT'])/'product.bin';file.write_bytes(b'product')
        row=dict(asset_id='ASSET-P',asset_name='Synthetic Product',asset_type='REAL_PRODUCT_PHOTO',category='PRODUCT_ASSET',
            relative_path='product.bin',resource_root='RESOURCE_ROOT',sha256=digest(b'product'),product_id='P',sku_id='S',version='R1',
            source='synthetic',provenance='tests only',source_refs=[],status='CANDIDATE',evidence_level='UNVERIFIED',usage_permission=permission,
            usage_scope=['PRODUCT_REFERENCE'] if permission=='APPROVED' else [],usage_restrictions=['No real product authorization'],created_at='2026-12-11T00:00:00Z')
        if permission=='APPROVED':row['approval_source']='approval.json'
        path=Path(d['roots']['PROJECT_ROOT'])/'registry.json';reg=json.loads(path.read_bytes());reg['assets']=[row];path.write_bytes(json.dumps(reg).encode())
        return dict(slot_id='photo',library_id='PRODUCT_ASSET',asset_id='ASSET-P',version='R1',sha256=row['sha256'])

    def test_T29_resource_root_and_registry_unchanged(self):
        d=self.description();binding=self.add_asset();d['image_slots'][0]['role']='PRODUCT';a=self.adapter([d]);ctx=self.context(d);ctx.update(product_id='P',sku_id='S')
        out=a.inspect_template(d['template_id'],'R1',context=ctx,image_bindings=[binding])
        self.assertEqual(out['asset_results'][0]['items'][0]['integrity']['status'],'MATCH')
        self.assertEqual((Path(self.devices['DEVICE_A']['roots']['RESOURCE_ROOT'])/'product.bin').read_bytes(),b'product')

    def test_T30_first_batch_actual_library_context(self):
        d=self.description();binding=self.add_asset();d['image_slots'][0]['role']='PRODUCT';ctx=self.context(d);ctx.update(product_id='WRONG',sku_id='S')
        self.error(repositories.RepositoryError,'PRODUCT_ID_MISMATCH','context',lambda:self.adapter([d]).inspect_template(d['template_id'],'R1',context=ctx,image_bindings=[binding]))

    def test_T31_core_registry_read_semantics_preserved(self):
        d=self.description();reader=self.reader();before=reader(REGISTRY_REF);count=len(reader.calls)
        self.read(reader,d);self.assertEqual(len(reader.calls),count);self.assertEqual(reader(REGISTRY_REF),before)
        self.assertEqual(readers.MAX_REGISTRY_BYTES,16*1024*1024)

    def test_T32_real_template_junctions(self):
        d=self.description();reader=self.reader();root=self.devices['DEVICE_A']['root'];inside=root/'inside';inside.mkdir();(inside/'t.svg').write_bytes(self.svg())
        outside=self.base/'outside';outside.mkdir();(outside/'t.svg').write_bytes(self.svg())
        gone=root/'gone_target';gone.mkdir();(gone/'t.svg').write_bytes(self.svg())
        def cleanup_link(link,name):
            os.rmdir(link)
            absent=not os.path.lexists(link)
            inside_sha=digest((inside/'t.svg').read_bytes());outside_sha=digest((outside/'t.svg').read_bytes())
            print('TEMPLATE_JUNCTION_CLEANUP',name,json.dumps(dict(link_absent=absent,inside_sha256=inside_sha,outside_sha256=outside_sha,gone_parent_exists=gone.parent.is_dir())),flush=True)
            self.assertTrue(absent);self.assertEqual(inside_sha,d['sha256']);self.assertEqual(outside_sha,d['sha256'])
        for name,target,expected in [('inside_link',inside,None),('escape_link',outside,'PATH_ESCAPE'),('broken_link',gone,'BROKEN_SYMLINK')]:
            with self.subTest(junction=name):
                link=root/name;proc=subprocess.run(['cmd','/c','mklink','/J',str(link),str(target)],capture_output=True)
                print('TEMPLATE_JUNCTION',name,'exit',proc.returncode,'stdout',repr(proc.stdout),'stderr',repr(proc.stderr),flush=True)
                self.assertEqual(proc.returncode,0,repr(proc.stderr));self.addCleanup(cleanup_link,link,name)
                self.assertEqual(link.lstat().st_reparse_tag,0xA0000003);self.assertTrue(link.lstat().st_file_attributes & 0x10)
                print('TEMPLATE_JUNCTION_VERIFIED',name,link.lstat().st_file_attributes,os.readlink(link),flush=True)
                if expected=='BROKEN_SYMLINK':(gone/'t.svg').unlink();gone.rmdir()
                ref=dict(root='TEMPLATE_ROOT',relative_path=name+'/t.svg')
                if expected:
                    e=self.error(repositories.RepositoryError,'PATH_RESOLUTION_FAILED','resolve',lambda:reader.read_template_bytes(ref,expected_sha256=d['sha256'],max_bytes=10000))
                    self.assertEqual(e.upstream['code'],expected)
                else:self.assertEqual(reader.read_template_bytes(ref,expected_sha256=d['sha256'],max_bytes=10000)['integrity_status'],'MATCH')

    def test_T33_unsafe_svg_and_duplicate_objects(self):
        for fragment,code in [('<script/>','SVG_UNSAFE'),('<foreignObject/>','SVG_UNSAFE'),('<rect id="title"/>','SVG_DUPLICATE_OBJECT')]:
            raw=self.svg().replace(b'</svg>',fragment.encode()+b'</svg>');d=self.description(raw=raw)
            self.error(templates.TemplateError,code,'svg',lambda:self.inspect(d))
        raw=b'<!DOCTYPE svg [<!ENTITY a "test">]>'+self.svg();d=self.description(raw=raw)
        self.error(templates.TemplateError,'SVG_INVALID','svg',lambda:self.inspect(d))

    def test_T34_dependency_cannot_be_rebound_elsewhere(self):
        d=self.description();d['dependency_refs'][0]['file_ref']=deepcopy(d['font_dependencies'][0]['license_ref'])
        self.error(templates.TemplateError,'DEPENDENCY_BINDING_MISMATCH','dependency',lambda:self.inspect(d))

    def test_T35_sku_context_is_unchanged(self):
        d=self.description('SKU');ctx=self.context(d);ctx.update(product_id='P',sku_id='S',product_ready=dict(product_id='P',sku_id='S',fact_sha256='a'*64,quantity=2,color='red',packaging_quantity=1))
        original=deepcopy(ctx);out=self.adapter([d]).inspect_template(d['template_id'],'R1',context=ctx,production=True)
        self.assertEqual(ctx,original);self.assertEqual(out['product_context'],original);self.assertEqual(out['product_fact_verification'],'NOT_EVALUATED')
        ctx['product_ready']['product_id']='OTHER'
        self.error(templates.TemplateError,'PRODUCT_READY_REQUIRED','context',lambda:self.adapter([d]).inspect_template(d['template_id'],'R1',context=ctx,production=True))

    def test_T36_bounded_read_limits_and_directory(self):
        d=self.description();reader=self.reader()
        for limit in [True,0,129*1024*1024]:self.error(repositories.RepositoryError,'TEMPLATE_LIMIT_INVALID','template_bind',lambda:self.read(reader,d,max_bytes=limit))
        self.error(repositories.RepositoryError,'TEMPLATE_TOO_LARGE','template_read',lambda:self.read(reader,d,max_bytes=8))
        ref=dict(root='TEMPLATE_ROOT',relative_path='dir');(self.devices['DEVICE_A']['root']/'dir').mkdir()
        self.error(repositories.RepositoryError,'TEMPLATE_TYPE_UNSUPPORTED','template_read',lambda:reader.read_template_bytes(ref,expected_sha256='a'*64,max_bytes=100))

    def test_T37_changed_config_invalidates_old_adapter(self):
        d=self.description();a=self.adapter([d]);self.devices['DEVICE_A']['path'].write_text('{}')
        self.error(repositories.RepositoryError,'CONFIG_CHANGED','config',lambda:a.query_templates())

    def test_T38_asset_permissions_are_independent(self):
        d=self.description();binding=self.add_asset();d['image_slots'][0]['role']='PRODUCT';ctx=self.context(d);ctx.update(product_id='P',sku_id='S')
        self.error(templates.TemplateError,'PERMISSION_DENIED','permission',lambda:self.adapter([d]).inspect_template(d['template_id'],'R1',context=ctx,production=True,image_bindings=[binding]))

    def test_T39_dependency_sha_and_original_error_chain(self):
        d=self.description();(self.devices['DEVICE_A']['root']/'font.ttf').write_bytes(b'changed font')
        e=self.error(templates.TemplateError,'DEPENDENCY_READ_FAILED','dependency',lambda:self.inspect(d))
        self.assertEqual(e.upstream['code'],'TEMPLATE_SHA_MISMATCH');self.assertIsInstance(e.__cause__,repositories.RepositoryError)

    def test_T40_defensive_description_snapshot(self):
        d=self.description();a=self.adapter([d]);d['permissions']['commercial_use']='DENY';first=a.get_template(d['template_id'],'R1');first['text_slots'][0]['x']=99
        self.assertEqual(a.get_template(d['template_id'],'R1')['text_slots'][0]['x'],10)
        self.assertEqual(a.get_template(d['template_id'],'R1')['permissions']['commercial_use'],'APPROVED')

    def test_T41_missing_core_fields_never_filled(self):
        d=self.description();d['font_dependencies']=None
        self.error(templates.TemplateError,'DESCRIPTOR_INCOMPLETE','descriptor',lambda:templates.validate_descriptor(d))
        d=self.description();d['template_id']=None
        self.error(templates.TemplateError,'DESCRIPTOR_INCOMPLETE','descriptor',lambda:templates.validate_descriptor(d))

    def test_T42_no_critical_assert_or_other_engines(self):
        for file in [Path(templates.__file__),Path(readers.__file__)]:
            tree=ast.parse(file.read_text('utf-8-sig'));self.assertFalse(any(isinstance(n,ast.Assert) for n in ast.walk(tree)))
        tree=ast.parse(Path(templates.__file__).read_text('utf-8-sig'))
        self.assertFalse(any(n.module and any(x in n.module for x in ['quality','delivery','prompt','production']) for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)))

    def test_T43_no_distortion_or_overflow(self):
        for old,new in [(b'xMidYMid meet',b'none'),(b'xMidYMid meet',b'xMidYMid slice')]:
            d=self.description(raw=self.svg().replace(old,new))
            self.error(templates.TemplateError,'INCOMPATIBLE','svg',lambda:self.inspect(d))
        d=self.description(raw=self.svg().replace(b'width="180"',b'width="201"'));d['image_slots'][0]['width']=201
        self.error(templates.TemplateError,'INCOMPATIBLE','svg',lambda:self.inspect(d))

    def test_T44_context_fields_never_replaced_by_layout(self):
        d=self.description();d['fill_rules']['preserve_product_facts']=False
        self.error(templates.TemplateError,'DESCRIPTOR_INVALID','descriptor',lambda:self.adapter([d]))

    def test_T45_nested_active_data_not_treated_as_safe_image(self):
        uri='data:image/svg+xml;base64,'+base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>').decode()
        d=self.description(raw=self.svg(href=uri))
        self.error(templates.TemplateError,'DEPENDENCY_UNSUPPORTED','dependency',lambda:self.inspect(d))
        d=self.description();d['image_slots'][0]['role']='UNCONTROLLED'
        self.error(templates.TemplateError,'DESCRIPTOR_INVALID','descriptor',lambda:self.adapter([d]))


if __name__=='__main__':unittest.main(verbosity=2)
