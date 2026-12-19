"""Independent synthetic original/derived/view evidence; no real product fixture."""
from copy import deepcopy
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from test_product_repository import ProductFixture
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, DESCRIPTOR_VERSION
from ecommerce_visual.repositories.product.sku_source import canonical, digest
from ecommerce_visual.services.detail_identity_view import (
    DetailIdentityReader, IdentityView, IdentityViewError, VIEW_VERSION, MODE, UNADAPTED, compare_identity_views,
)


class IdentityFixture(ProductFixture):
    def setUp(self):
        super().setUp();self.addCleanup(self.capture_final)

    def capture(self, name, value):
        target=os.environ.get('D_ID_EVIDENCE')
        if target:
            dest=Path(target)/self.id().split('.')[-1];dest.mkdir(parents=True,exist_ok=True)
            raw=value if type(value) is bytes else canonical(value)
            out=dest/hashlib.sha256(raw).hexdigest()/name;out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(raw)

    def capture_final(self):
        for p in self.root.rglob('*'):
            if p.is_file():self.capture(p.name,p.read_bytes())

    def ref(self,name,value,version='R1'):
        result=super().ref(name,value,version);self.capture(name,(self.root/name).read_bytes());return result

    def setup_identity(self,payload=None,profile='product-master-id/1.0.0',**extra):
        self.build([dict(id='P',payload=payload if payload is not None else dict(id='P',version='R1',color='black'),**extra)])
        if profile!='product-master-id/1.0.0':
            descriptor=json.loads((self.root/'descriptor.json').read_bytes());descriptor['master_profile']=profile
            self.descriptor_ref=self.ref('descriptor.json',descriptor,DESCRIPTOR_VERSION)
        desc=ProductSourceReader(roots=self.binding['roots']).load_descriptor(self.descriptor_ref)
        self.row=ProductSourceReader(roots=self.binding['roots']).inspect_index(desc).rows[0]
        self.master_ref=self.master_refs['master_0.json']
        self.reader=DetailIdentityReader.open(roots=self.binding['roots'],descriptor_ref=self.descriptor_ref,source_kind='SYNTHETIC_TEST_ONLY')
        self.request=dict(index_row=self.row,master_ref=self.master_ref,task_scope=deepcopy(self.task))
        return self.reader

    def view(self,**overrides):
        v=self.reader.inspect(**{**self.request,**overrides});self.capture('view.json',v.to_dict());return v

    def err(self,code,fn):
        with self.assertRaises(Exception) as caught:fn()
        self.assertEqual(getattr(caught.exception,'code',None),code,str(caught.exception));return caught.exception


class DetailIdentityViewTests(IdentityFixture):
    def test_D01_id_only_and_unadapted(self):
        self.setup_identity();v=self.view();d=v.to_dict()
        self.assertEqual(d['canonical_product_id'],'P');self.assertEqual(d['source_field'],'$.id');self.assertEqual(d['raw_value'],'P')
        self.assertEqual(d['native_status'],UNADAPTED);self.assertFalse(d['production_ready'])
        self.assertEqual(d['task_scope_status'],'CALLER_DECLARED_NOT_TASKPLAN_VERIFIED');self.assertEqual(d['task_scope'],self.task);self.assertEqual(d['master_ref'],asdict(self.master_ref))
        self.assertEqual(d['actual_original_sha256'],self.master_ref.sha256);self.assertEqual(d['sku_status'],'NOT_QUERIED')

    def test_D02_product_id_profile(self):
        self.setup_identity(dict(product_id='P',version='R1'),profile='product-master-product-id/1.0.0')
        d=self.view().to_dict();self.assertEqual(d['source_field'],'$.product_id')
        self.assertEqual(d['native_status'],'DETAIL_NATIVE_IDENTITY_NOT_VALIDATED')
        self.assertEqual(d['authorization'],'NOT_EVALUATED')

    def test_D03_matching_fields_and_conflict(self):
        self.setup_identity(dict(id='P',product_id='P',version='R1'));self.assertEqual(len(self.view().to_dict()['identity_observations']),2)
        self.setup_identity(dict(id='P',product_id='Q',version='R1'))
        report=self.reader.diagnose(**self.request);self.capture('conflict_report.json',report)
        self.assertEqual(report['error']['code'],'PRODUCT_ID_CONFLICT');self.assertIsNone(report['canonical_product_id'])
        self.assertEqual([x['raw_value'] for x in report['source_evidence']['identity_observations']],['P','Q'])

    def test_D04_invalid_identity_types(self):
        for value in [None,True,7,{},[], '', ' \t']:
            with self.subTest(raw=value):
                self.setup_identity(dict(id=value,version='R1'));self.err('IDENTITY_TYPE_INVALID',self.view)

    def test_D05_missing_identity_and_wrong_primary(self):
        for value in [dict(version='R1'),dict(product_id='P',version='R1')]:
            with self.subTest(payload=value):self.setup_identity(value);self.err('IDENTITY_MISSING',self.view)

    def test_D06_no_version_inference(self):
        for value in [dict(id='P'),dict(id='P',version='R2')]:
            with self.subTest(payload=value):
                self.setup_identity(value);r=self.reader.diagnose(**self.request)
                self.assertEqual(r['error']['code'],'SOURCE_VERSION_MISMATCH');self.assertEqual(r['native_status'],UNADAPTED)
                self.assertIsNone(r['canonical_product_id']);self.capture('no_version_report.json',r)

    def test_D07_no_unapproved_profile_fallback(self):
        self.build();d=json.loads((self.root/'descriptor.json').read_bytes());d['master_profile']='guess-from-filename/9'
        ref=self.ref('unsupported.json',d,DESCRIPTOR_VERSION)
        self.err('PROFILE_UNSUPPORTED',lambda:DetailIdentityReader.open(roots=self.binding['roots'],descriptor_ref=ref,source_kind='SYNTHETIC_TEST_ONLY'))

    def test_D08_duplicate_keys_strict_json(self):
        for raw in [b'{"id":"P","id":"P","version":"R1"}',b'{"id":"P","version":"R1","x":{"k":1,"k":2}}']:
            with self.subTest(raw=raw):self.setup_identity(raw);self.err('JSON_DUPLICATE_KEY',self.view)

    def test_D09_bad_json_encoding_and_nonfinite(self):
        for raw,code in [(b'{','JSON_INVALID'),(b'[]','JSON_ROOT_INVALID'),(b'{"id":"\xff"}','ENCODING_INVALID'),
                         (b'{"id":"P","x":NaN}','JSON_NONFINITE')]:
            with self.subTest(code=code):self.setup_identity(raw);self.err(code,self.view)

    def test_D10_index_identity_conflict(self):
        self.setup_identity(dict(id='OTHER',version='R1'));self.err('PRODUCT_ID_CONFLICT',self.view)

    def test_D11_original_master_and_row_binding(self):
        self.setup_identity();other=self.ref('other.json',dict(id='P',version='R1'))
        self.err('MASTER_REF_MISMATCH',lambda:self.view(master_ref=other))
        self.err('REQUEST_INVALID',lambda:self.view(index_row=list(self.row)))
        row=tuple([*self.row[:2],'edited',*self.row[3:]])
        self.err('INDEX_ROW_INVALID',lambda:self.view(index_row=row))

    def test_D12_scope_required_exact_and_defensive(self):
        self.setup_identity();self.err('TASK_SCOPE_REQUIRED',lambda:self.view(task_scope=None))
        self.err('QUERY_INVALID',lambda:self.view(task_scope={'task_id':'T'}))
        requested={**self.task,'module_id':'M02_T01','object_id':'hero'};v=self.view(task_scope=requested);requested['run_id']='mutated'
        self.assertEqual(v.to_dict()['task_scope']['run_id'],'RUN1')
        other=self.view(task_scope={**self.task,'run_id':'RUN2'});report=compare_identity_views(v,other)
        self.assertEqual(report['status'],'CONTEXT_OR_SOURCE_DIFFERENCE');self.capture('task_diff.json',report)

    def test_D13_raw_identity_is_not_normalized(self):
        self.setup_identity(dict(id=' P ',version='R1'),index_id=' P ')
        self.assertEqual(self.view().to_dict()['raw_value'],' P ');self.assertEqual(self.view().to_dict()['canonical_product_id'],' P ')

    def test_D14_digest_and_original_sha_separate(self):
        self.setup_identity();d=self.view().to_dict();without={k:v for k,v in d.items() if k!='view_digest'}
        self.assertEqual(digest(without),d['view_digest']);self.assertNotEqual(d['view_digest'],self.master_ref.sha256)
        self.assertEqual(d['references']['original']['actual_sha256'],self.master_ref.sha256)
        self.assertEqual(d['references']['identity_view']['digest_kind'],'CANONICAL_PAYLOAD_SHA256_NOT_ORIGINAL_FILE_SHA')

    def test_D15_three_refs_and_view_file_sha(self):
        self.setup_identity();derived=self.ref('derived.json',dict(product_id='P',version='R1',redacted=True))
        v=self.view(derived_ref=derived);ref=self.ref('identity_view.json',v.to_dict(),VIEW_VERSION)
        result=v.verify_view_file(ref);self.capture('three_references.json',result)
        self.assertEqual(result['actual_original_sha256'],self.master_ref.sha256)
        self.assertEqual(result['actual_view_file_sha256'],ref.sha256);self.assertNotEqual(ref.sha256,v.view_digest)
        self.assertEqual(v.to_dict()['references']['derived']['actual_sha256'],derived.sha256)
        self.err('SOURCE_SHA_MISMATCH',lambda:v.verify_view_file(replace(ref,sha256=v.view_digest)))

    def test_D16_same_sha_different_files_not_lineage(self):
        self.setup_identity();derived=self.ref('byte_identical.json',(self.root/'master_0.json').read_bytes())
        d=self.view(derived_ref=derived).to_dict();self.assertEqual(derived.sha256,self.master_ref.sha256)
        self.assertEqual(d['comparison_status'],'IDENTITY_VALUES_MATCH_ONLY_LINEAGE_UNVERIFIED')
        self.assertEqual(d['references']['derived']['lineage_status'],'NOT_VERIFIED_NO_AUTHORITY_INFERRED')

    def test_D17_original_derived_role_collision(self):
        self.setup_identity();self.err('REFERENCE_ROLE_COLLISION',lambda:self.view(derived_ref=self.master_ref))
        roots={**self.binding['roots'],'PROJECT_ROOT':str(self.root)}
        self.reader=DetailIdentityReader.open(roots=roots,descriptor_ref=self.descriptor_ref,source_kind='SYNTHETIC_TEST_ONLY')
        self.err('REFERENCE_ROLE_COLLISION',lambda:self.view(derived_ref=replace(self.master_ref,root='PROJECT_ROOT')))

    def test_D18_hardlink_is_not_separate_role(self):
        self.setup_identity();os.link(self.root/'master_0.json',self.root/'hardlink.json')
        self.err('REFERENCE_ROLE_COLLISION',lambda:self.view(derived_ref=replace(self.master_ref,relative_path='hardlink.json')))

    def test_D19_view_never_original_or_derived(self):
        self.setup_identity();v=self.view();ref=self.ref('view.json',v.to_dict(),VIEW_VERSION)
        self.err('ORIGINAL_REFERENCE_REQUIRED',lambda:self.view(master_ref=ref))
        self.err('DERIVED_REFERENCE_REQUIRED',lambda:self.view(derived_ref=ref))
        self.err('VIEW_REFERENCE_INVALID',lambda:v.verify_view_file(self.master_ref))

    def test_D20_derived_differences_keep_original_identity(self):
        self.setup_identity();ref=self.ref('derived.json',dict(id='Q',product_id=None,version='R1'))
        d=self.view(derived_ref=ref).to_dict();self.assertEqual(d['canonical_product_id'],'P')
        self.assertEqual(d['comparison_status'],'DERIVED_IDENTITY_DIFFERENCE');self.assertEqual(len(d['mismatches']),2)
        self.assertEqual(d['mismatches'][1]['raw_value'],None)

    def test_D21_missing_original_never_falls_back_to_derived(self):
        self.setup_identity();ref=self.ref('derived.json',dict(product_id='P',version='R1'));(self.root/'master_0.json').unlink()
        r=self.reader.diagnose(**self.request,derived_ref=ref);self.assertEqual(r['status'],'IDENTITY_READ_REJECTED')
        self.assertIsNone(r['canonical_product_id']);self.assertEqual(r['error']['code'],'SOURCE_UNAVAILABLE')
        self.capture('missing_original.json',r)

    def test_D22_original_source_sha_mismatch(self):
        self.setup_identity();(self.root/'master_0.json').write_bytes(b'changed')
        self.err('SOURCE_SHA_MISMATCH',self.view)

    def test_D23_drift_latches_and_keeps_frozen_evidence(self):
        for name in ['master_0.json','index.csv','descriptor.json']:
            with self.subTest(source=name):
                self.setup_identity();v=self.view();raw=(self.root/name).read_bytes();old=v.to_dict()
                (self.root/name).write_bytes(raw+b' ');self.err('IDENTITY_VIEW_INVALIDATED',v.verify_current)
                (self.root/name).write_bytes(raw);self.err('IDENTITY_VIEW_INVALIDATED',v.verify_current)
                ev=v.export_evidence();self.assertEqual(ev['identity_view'],old);self.assertTrue(ev['observed_invalidated'])
                self.assertFalse(ev['current_use_authorized']);self.capture('invalidated.json',ev)

    def test_D24_derived_drift_latches(self):
        self.setup_identity();ref=self.ref('derived.json',dict(id='P',version='R1'));v=self.view(derived_ref=ref)
        (self.root/'derived.json').write_bytes(b'{}');self.err('IDENTITY_VIEW_INVALIDATED',v.verify_current)

    def test_D25_tampered_export_and_file_rejected(self):
        self.setup_identity();v=self.view();data=v.to_dict();data['raw_value']='OTHER'
        ref=self.ref('tampered_view.json',data,VIEW_VERSION);self.err('VIEW_DIGEST_MISMATCH',lambda:v.verify_view_file(ref))
        data['view_digest']=digest({k:x for k,x in data.items() if k!='view_digest'})
        ref=self.ref('resigned_view.json',data,VIEW_VERSION);self.err('VIEW_CONTENT_MISMATCH',lambda:v.verify_view_file(ref))

    def test_D26_view_scope_substitution_rejected(self):
        self.setup_identity();a=self.view();b=self.view(task_scope={**self.task,'run_id':'OTHER'})
        ref=self.ref('other_task_view.json',b.to_dict(),VIEW_VERSION)
        self.err('VIEW_CONTENT_MISMATCH',lambda:a.verify_view_file(ref))

    def test_D27_immutable_ownership_and_frozen_export(self):
        with self.assertRaises(TypeError):IdentityView()
        with self.assertRaises(TypeError):DetailIdentityReader()
        self.setup_identity();v=self.view();data=v.to_dict();data['identity_observations'].clear()
        self.assertEqual(len(v.to_dict()['identity_observations']),2)
        with self.assertRaises(TypeError):replace(v,view_digest='0'*64)
        self.err('IDENTITY_VIEW_REQUIRED',lambda:compare_identity_views(v,v.to_dict()))
        self.assertEqual(v.export_evidence()['audience'],'FROZEN_REVIEW_ONLY')

    def test_D28_same_id_different_master_scope_not_merged(self):
        self.build([dict(id='P',color='black'),dict(id='P',color='skin')])
        p1=ProductSourceReader(roots=self.binding['roots']);desc=p1.load_descriptor(self.descriptor_ref);rows=p1.inspect_index(desc).rows
        reader=DetailIdentityReader.open(roots=self.binding['roots'],descriptor_ref=self.descriptor_ref,source_kind='SYNTHETIC_TEST_ONLY')
        a=reader.inspect(index_row=rows[0],master_ref=self.master_refs['master_0.json'],task_scope=self.task)
        b=reader.inspect(index_row=rows[1],master_ref=self.master_refs['master_1.json'],task_scope={**self.task,'run_id':'R2'})
        r=compare_identity_views(a,b);self.assertEqual(r['status'],'CONTEXT_OR_SOURCE_DIFFERENCE')
        self.assertTrue(r['shared_product_id_is_not_shared_facts']);self.capture('master_scope_diff.json',r)
        self.assertEqual(a.to_dict()['master_selection_status'],'EXPLICIT_SOURCE_ONLY_NOT_GLOBAL_MASTER_SELECTION')

    def test_D29_dependency_change_refused(self):
        self.setup_identity();v=self.view()
        with patch('ecommerce_visual.services.detail_identity_view.check_pins',side_effect=IdentityViewError('DEPENDENCY_PIN_MISMATCH','TEST_FAULT_INJECTION','changed')):
            self.err('IDENTITY_VIEW_INVALIDATED',v.verify_current)
        self.err('IDENTITY_VIEW_INVALIDATED',v.verify_current)

    def test_D30_no_file_writes_native_or_approval_calls(self):
        self.setup_identity();before={p.name:p.read_bytes() for p in self.root.iterdir()}
        with patch.object(Path,'write_bytes',side_effect=AssertionError('write forbidden')), \
             patch.object(Path,'write_text',side_effect=AssertionError('write forbidden')), \
             patch('subprocess.run',side_effect=AssertionError('native process forbidden')):
            v=self.reader.inspect(**self.request);v.verify_current();compare_identity_views(v,v)
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()})

    def test_D31_reparse_source_rejected_policy_fault_injection(self):
        self.setup_identity();real=Path.lstat
        from types import SimpleNamespace
        def marked(path,*args,**kwargs):
            info=real(path,*args,**kwargs)
            return SimpleNamespace(st_mode=info.st_mode,st_reparse_tag=0xA000000C) if path==self.root/'master_0.json' else info
        with patch.object(Path,'lstat',new=marked):self.err('LINK_SOURCE_UNSUPPORTED',self.view)

    def test_D32_traversal_and_unknown_root_rejected(self):
        self.setup_identity()
        self.err('RELATIVE_PATH_INVALID',lambda:self.view(master_ref=replace(self.master_ref,relative_path='../master_0.json')))
        self.err('UNKNOWN_LOGICAL_ROOT',lambda:DetailIdentityReader.open(roots=self.binding['roots'],descriptor_ref=replace(self.descriptor_ref,root='GUESS'),source_kind='SYNTHETIC_TEST_ONLY'))
