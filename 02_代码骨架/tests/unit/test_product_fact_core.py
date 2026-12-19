"""PC01 real P1/P2 composition on isolated synthetic files; no true authority.

Only tests explicitly named fake_fault_injection monkeypatch dependency behavior.
"""
from copy import deepcopy
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch

from test_product_repository import ProductFixture
from test_sku_authority_source import SKUAuthorityTests
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical
from ecommerce_visual.product_facts import (
    FactField, ProductFactError, ProductFactReader, ProductFactSource,
    ProductFactSnapshot, ProductIdentityLock, ProductFactValidator,
    ProductFactConflict, ProductFactView,
)
from ecommerce_visual.product_facts import core


class ProductFactCoreTests(ProductFixture):
    def ref(self, name, value, version='R1'):
        ref = super().ref(name,value,version)
        capture = os.environ.get('PC01_FIXTURE_EVIDENCE')
        if capture:
            out = Path(capture)/self.id().rsplit('.',1)[-1]/ref.sha256
            out.mkdir(parents=True,exist_ok=True)
            (out/Path(name).name).write_bytes((self.root/name).read_bytes())
        return ref

    def reader(self, repo=None):
        repo = repo or self.repo()
        return ProductFactReader.open(repository=repo,device_binding=self.binding),repo

    def read(self, fields=None, repo=None, **kw):
        reader,repo = self.reader(repo)
        return reader.read('P',fields=fields or (FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id,**kw)

    def fail(self, code, operation):
        with self.assertRaises(ProductFactError) as cm:
            operation()
        self.assertEqual(cm.exception.code,code)
        return cm.exception

    def sku_repo(self, records=None, master=None):
        if not hasattr(self,'descriptor_ref'): self.build()
        source = SKUAuthorityTests.sku_source(self,records=records)
        chosen = master or next(iter(self.master_refs.values()))
        app = SKUAuthorityTests.applicability(self,self.sku_ref,chosen)
        return self.repo(sku_source=source,sku_master_binding_ref=app)

    def test_01_normal_source_bound_not_authority(self):
        view = self.read()
        fact = view.facts[0].to_dict()
        self.assertEqual(fact['authoritative_value'],'black')
        self.assertEqual(fact['evidence_status'],'UNVERIFIED')
        self.assertEqual(fact['source_sha256'],next(iter(self.master_refs.values())).sha256)
        report = ProductFactValidator.validate(view)
        self.assertFalse(report['all_facts_verified'])
        self.assertFalse(report['production_ready'])
        self.assertEqual(report['facts'][0]['reason_codes'],['AUTHORITY_UNAVAILABLE'])

    def test_02_r02_snapshot_shape_and_separate_observations(self):
        view = self.read(); fact = view.facts[0].to_dict()
        schema = Path(__file__).resolve().parents[3]/'03_交付产物/V2_0_PRODUCT_CONSTRAINT_R02_TOLERANCE_DESIGN/04_分离存储合同.schema.candidate.json'
        definition = json.loads(schema.read_text(encoding='utf-8'))['$defs']['FactSnapshot']
        self.assertEqual(set(fact),set(definition['required']))
        self.assertEqual(fact['contract_version'],core.CONTRACT_VERSION)
        self.assertNotIn('measurement_value',fact)
        self.assertNotIn('validation_status',fact)
        self.assertEqual(view.facts[0].audit()['validation_status'],'NOT_RUN')

    def test_03_original_bytes_bom_and_whitespace_preserved(self):
        raw = b'\xef\xbb\xbf{ "id" : "P", "version":"R1", "color" : " black " }\n'
        self.build([dict(id='P',payload=raw)])
        view = self.read()
        self.assertEqual(view.source.original_bytes(),raw)
        self.assertEqual(view.facts[0].to_dict()['authoritative_value'],' black ')
        self.assertEqual(view.facts[0].audit()['raw_value'],' black ')

    def test_04_root_identity_conflicts_rejected(self):
        for payload in [dict(id='OTHER',version='R1',color='black'),
                        dict(id='P',product_id='OTHER',version='R1',color='black')]:
            with self.subTest(payload=payload):
                self.build([dict(id='P',payload=payload)])
                self.fail('PRODUCT_ID_CONFLICT',lambda:self.read())

    def test_05_missing_or_wrong_source_version_not_filled(self):
        for payload in [dict(id='P',color='black'),dict(id='P',color='black',version='R2')]:
            with self.subTest(payload=payload):
                self.build([dict(id='P',payload=payload)])
                self.fail('SOURCE_VERSION_MISMATCH',lambda:self.read())

    def test_06_absent_product_not_guessed(self):
        reader,repo=self.reader()
        self.fail('PRODUCT_NOT_FOUND',lambda:reader.read('OTHER',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id))

    def test_07_missing_fact_retained_without_defaults(self):
        fact=self.read((FactField('material','/material'),)).facts[0]
        body=fact.to_dict()
        self.assertEqual(body['evidence_status'],'MISSING')
        self.assertIsNone(body['authoritative_value'])
        self.assertIsNotNone(body['source_ref'])
        self.assertEqual(fact.audit()['presence'],'MISSING')
        self.assertEqual(fact.audit()['reason_codes'],['FIELD_MISSING'])

    def test_08_unknown_variants_preserve_raw_strings(self):
        for attr in ['color','size_or_spec']:
            for value in ['UNKNOWN','unknown',' UNKNOWN ','\tUNKNOWN\t','\nunknown\n',' \tUnKnOwN\n ']:
                with self.subTest(attribute=attr,value=repr(value)):
                    self.build([dict(id='P',payload=dict(id='P',version='R1',**{attr:value}))])
                    fact=self.read((FactField(attr,'/'+attr),)).facts[0]
                    self.assertEqual(fact.to_dict()['evidence_status'],'UNVERIFIED')
                    self.assertEqual(fact.audit()['raw_value'],value)
                    self.assertEqual(fact.audit()['reason_codes'],['FIELD_UNKNOWN'])

    def test_09_null_blank_and_missing_are_distinct(self):
        self.build([dict(id='P',payload=dict(id='P',version='R1',null=None,blank=' \t\n'))])
        view=self.read(tuple(FactField(k,'/'+k) for k in ['null','blank','absent']))
        self.assertEqual([f.audit()['presence'] for f in view.facts],['NULL','VALUE','MISSING'])
        self.assertEqual([f.to_dict()['evidence_status'] for f in view.facts],['UNVERIFIED','UNVERIFIED','MISSING'])

    def test_10_declared_primitive_types_succeed_without_coercion(self):
        values={'text':'woven','count':2,'ratio':1.25,'flag':False,'zero':0}
        self.build([dict(id='P',payload=dict(id='P',version='R1',**values))])
        fields=tuple(FactField(k,'/'+k,t) for k,t in [('text','TEXT'),('count','INTEGER'),('ratio','NUMBER'),('flag','BOOLEAN'),('zero','INTEGER')])
        view=self.read(fields)
        self.assertEqual([f.to_dict()['authoritative_value'] for f in view.facts],list(values.values()))

    def test_11_illegal_type_refused_with_original_evidence(self):
        for val,kind in [(True,'INTEGER'),(1.5,'INTEGER'),('2','INTEGER'),(2,'TEXT'),({},'TEXT'),([],'TEXT'),(1,'BOOLEAN')]:
            with self.subTest(value=val,kind=kind):
                self.build([dict(id='P',payload=dict(id='P',version='R1',value=val))])
                err=self.fail('FACT_TYPE_INVALID',lambda:self.read((FactField('fact','/value',kind),)))
                self.assertEqual(err.evidence['raw_value'],val)
                self.assertEqual(err.evidence['source_field'],'/value')

    def test_12_duplicate_facts_kept_in_rejection_report(self):
        fields=(FactField('color','/color'),FactField('color','/color'))
        err=self.fail('FACT_CONFLICT',lambda:self.read(fields))
        issue=err.evidence['issues'][0]
        self.assertEqual(issue['code'],'DUPLICATE_FACT')
        self.assertEqual(len(issue['records']),2)

    def test_13_conflicting_alias_values_not_first_wins(self):
        self.build([dict(id='P',payload=dict(id='P',version='R1',color='black',alternate='skin'))])
        err=self.fail('FACT_CONFLICT',lambda:self.read((FactField('color','/color'),FactField('color','/alternate'))))
        issue=err.evidence['issues'][0]
        self.assertEqual(issue['code'],'FACT_VALUE_CONFLICT')
        self.assertEqual([r['audit']['raw_value'] for r in issue['records']],['black','skin'])

    def test_14_multiple_masters_remain_p2_selection_error(self):
        self.build([dict(id='P',file='a.json'),dict(id='P',file='b.json')])
        self.fail('AMBIGUOUS_PRODUCT_MASTER',lambda:self.read())
        self.fail('MASTER_SELECTION_UNVERIFIED',lambda:self.read(master_ref=self.master_refs['a.json']))

    def test_15_master_sha_mismatch_rejected(self):
        reader,repo=self.reader();(self.root/'master_0.json').write_bytes(b'changed')
        err=self.fail('SOURCE_SHA_MISMATCH',lambda:reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id))
        self.assertEqual(err.upstream['code'],'SOURCE_SHA_MISMATCH')

    def test_16_source_ref_substitution_rejected_even_same_sha(self):
        self.build();old=next(iter(self.master_refs.values()))
        self.ref('copy.json',(self.root/old.relative_path).read_bytes())
        self.fail('MASTER_SELECTION_UNVERIFIED',lambda:self.read(master_ref=replace(old,relative_path='copy.json')))
        self.fail('MASTER_SELECTION_UNVERIFIED',lambda:self.read(master_ref=replace(old,version='R2')))

    def test_17_source_drift_is_sticky_after_restore(self):
        view=self.read();path=self.root/'master_0.json';raw=path.read_bytes()
        path.write_bytes(b'drift')
        err=self.fail('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.assertEqual(err.upstream['code'],'SOURCE_SHA_MISMATCH')
        path.write_bytes(raw)
        self.fail('FACT_SNAPSHOT_INVALIDATED',view.facts[0].verify_current)
        self.assertTrue(view.export_evidence()['observed_invalidated'])
        self.assertEqual(self.read().facts[0].to_dict()['authoritative_value'],'black')

    def test_18_descriptor_and_index_drift_invalidate(self):
        for file in ['descriptor.json','index.csv']:
            with self.subTest(file=file):
                self.build();view=self.read();(self.root/file).write_bytes(b'changed')
                self.fail('FACT_SNAPSHOT_INVALIDATED',view.verify_current)

    def test_19_source_disappearance_no_derived_fallback(self):
        view=self.read();raw=view.source.original_bytes()
        self.ref('derived.json',raw);(self.root/'master_0.json').unlink()
        self.fail('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.assertEqual(view.source.original_bytes(),raw)

    def test_20_owned_binding_and_scope_survive_caller_mutation(self):
        reader,repo=self.reader();task=deepcopy(self.task)
        view=reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id,task_scope=task)
        task['task_id']='OTHER';self.binding['roots'].clear()
        self.assertEqual(view.source.to_dict()['context']['task_scope']['task_id'],'TASK1')
        self.assertEqual(view.verify_current()['status'],'CURRENT_SOURCE_EVIDENCE_ONLY')

    def test_21_readonly_objects_and_immutable_bytes(self):
        view=self.read()
        for obj in [view,view.source,view.facts[0],view.identity_lock]:
            with self.subTest(type=type(obj).__name__):
                with self.assertRaises(AttributeError):obj.value='changed'
        with self.assertRaises(TypeError):replace(view.facts[0],evidence_status='VERIFIED')
        self.assertIs(type(view.source.original_bytes()),bytes)

    def test_22_export_mutation_cannot_change_facts(self):
        view=self.read();export=view.export_evidence()
        export['view']['facts'][0]['authoritative_value']='skin'
        export['view']['facts'][0]['evidence_status']='VERIFIED'
        export['source']['originals']['MASTER']['raw_hex']='00'
        self.assertEqual(view.facts[0].to_dict()['authoritative_value'],'black')
        self.assertEqual(view.facts[0].to_dict()['evidence_status'],'UNVERIFIED')
        self.fail('FACT_OBJECT_UNTRUSTED',lambda:ProductFactValidator.validate(export))
        self.assertEqual(view.facts[0].verify_current()['evidence_status'],'UNVERIFIED')

    def test_23_fact_source_files_not_written(self):
        self.build();paths=list(self.root.iterdir());before={p.name:p.read_bytes() for p in paths}
        view=self.read();ProductFactValidator.validate(view);view.export_evidence()
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()})

    def test_24_snapshot_id_and_request_types(self):
        reader,repo=self.reader()
        for wrong in ['other',None,False]:
            with self.subTest(snapshot=wrong):
                self.fail('SNAPSHOT_MISMATCH',lambda:reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=wrong))
        self.fail('FIELD_PROFILE_INVALID',lambda:reader.read('P',fields=(),expected_snapshot_id=repo.snapshot_id))
        self.fail('REQUEST_INVALID',lambda:reader.read('P',fields=(FactField('color','/color'),),sku_id='',expected_snapshot_id=repo.snapshot_id))

    def test_25_identity_lock_exact_context(self):
        view=self.read(task_scope=self.task)
        args=dict(product_id='P',sku_id=None,master_ref=next(iter(self.master_refs.values())),task_scope=self.task)
        self.assertEqual(view.identity_lock.verify(**args)['status'],'IDENTITY_SOURCE_BINDING_MATCH')
        for change in [dict(product_id='OTHER'),dict(sku_id='S1'),dict(task_scope=None),dict(master_ref=None)]:
            with self.subTest(change=change):
                self.fail('PRODUCT_IDENTITY_CONFLICT',lambda:view.identity_lock.verify(**{**args,**change}))

    def test_26_sku_composition_preserves_packaging_limits(self):
        repo=self.sku_repo()
        fields=(FactField('color','/color',origin='SKU'),FactField('packaging.pieces','/packaging/pieces_per_sales_unit','INTEGER','SKU'),FactField('specification','/size_or_spec',origin='SKU'))
        view=self.read(fields,repo=repo,sku_id='S1')
        self.assertEqual([f.to_dict()['authoritative_value'] for f in view.facts],['black',1,'M'])
        self.assertTrue(all(f.to_dict()['sku_id']=='S1' for f in view.facts))
        self.assertTrue(all(f.to_dict()['evidence_status']=='UNVERIFIED' for f in view.facts))
        self.assertEqual(view.source.to_dict()['sku']['master_applicability']['unverified_master_facts'],['packaging','size_or_spec'])
        self.assertTrue(view.facts[1].to_dict()['source_field'].endswith('/packaging/pieces_per_sales_unit'))

    def test_27_sku_ownership_conflict_rejected(self):
        repo=self.sku_repo([dict(product_id='OTHER')])
        self.fail('SKU_PRODUCT_MISMATCH',lambda:self.read(repo=repo,sku_id='S1'))

    def test_28_sku_color_applicability_conflict_rejected(self):
        repo=self.sku_repo([dict(color='skin')])
        self.fail('SKU_MASTER_FACT_CONFLICT',lambda:self.read(repo=repo,sku_id='S1'))

    def test_29_sku_no_authority_or_binding_cannot_bypass(self):
        self.fail('SKU_SOURCE_UNCONFIGURED',lambda:self.read(sku_id='S1'))
        self.fail('SKU_SOURCE_REQUIRED',lambda:self.read((FactField('color','/color',origin='SKU'),)))
        source=SKUAuthorityTests.sku_source(self)
        repo=self.repo(sku_source=source)
        self.fail('SKU_MASTER_BINDING_REQUIRED',lambda:self.read(repo=repo,sku_id='S1'))

    def test_30_sku_and_review_sources_drift_invalidate(self):
        for file in ['skus.json','sku_authority.json','sku_review_0.json','applicability.json','applicability_evidence_0.json']:
            with self.subTest(file=file):
                repo=self.sku_repo();view=self.read(repo=repo,sku_id='S1')
                (self.root/file).write_bytes(b'changed')
                self.fail('FACT_SNAPSHOT_INVALIDATED',view.verify_current)

    def test_31_field_profiles_no_inference_or_objects(self):
        for args in [('x','color'),('x','/a~2b'),(' ','/color'),('x','/color','AUTO'),('x','/color','TEXT','MODEL')]:
            with self.subTest(args=args):
                self.fail('FIELD_PROFILE_UNSUPPORTED' if args[-1] in ('AUTO','MODEL') else 'FIELD_PROFILE_INVALID',lambda:FactField(*args))
        self.build([dict(id='P',payload=dict(id='P',version='R1',packaging=dict(count=1)))])
        self.fail('FACT_TYPE_INVALID',lambda:self.read((FactField('packaging','/packaging'),)))

    def test_32_strict_json_and_encoding_reuse_p1(self):
        for raw,code in [(b'{"id":"P","id":"OTHER","version":"R1"}','JSON_DUPLICATE_KEY'),
                         (b'{"id":"P","version":"R1","value":NaN}','JSON_NONFINITE'),
                         (b'\xff\xfeinvalid','ENCODING_INVALID')]:
            with self.subTest(code=code):
                self.build([dict(id='P',payload=raw)])
                self.fail(code,lambda:self.read())

    def test_33_factory_objects_cannot_be_hand_constructed(self):
        for cls in [ProductFactSource,ProductFactSnapshot,ProductIdentityLock,ProductFactView]:
            with self.subTest(cls=cls.__name__):self.fail('FACT_OBJECT_UNTRUSTED',cls)
        self.fail('FACT_OBJECT_UNTRUSTED',lambda:ProductFactSource._create(None,{},lambda:{}))
        self.fail('REPOSITORY_UNSUPPORTED',lambda:ProductFactReader.open(repository={},device_binding=self.binding))

    def test_34_no_visual_thresholds_or_fake_constraint_join(self):
        view=self.read()
        self.assertFalse(view.to_dict()['numeric_profiles_active'])
        self.assertFalse(view.to_dict()['generation_authorized'])
        self.fail('PC02_PC04_NOT_IMPLEMENTED',view.to_constraint_view)
        self.assertFalse(any(hasattr(view,x) for x in ['generate','approve','detect_image','set_fact','save']))

    def test_35_fake_fault_injection_drift_during_composition(self):
        reader,repo=self.reader()
        from ecommerce_visual.repositories.product.repository import ProductRepository
        original=ProductRepository.get
        def change(instance,*args,**kwargs):
            result=original(instance,*args,**kwargs)
            (self.root/'master_0.json').write_bytes(b'changed after P2 result')
            return result
        with patch.object(ProductRepository,'get',new=change):
            self.fail('SOURCE_SHA_MISMATCH',lambda:reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id))

    def test_36_fake_fault_injection_pin_change_stops_assembly(self):
        repo=self.repo();pins={**core.PINS,'repositories/product/reader.py':'0'*64}
        with patch.object(core,'PINS',pins):
            self.fail('DEPENDENCY_PIN_MISMATCH',lambda:ProductFactReader.open(repository=repo,device_binding=self.binding))

    def test_37_json_pointer_nested_arrays_and_escaping(self):
        self.build([dict(id='P',payload={'id':'P','version':'R1','a/b':{'~key':['woven']}})])
        fact=self.read((FactField('material','/a~1b/~0key/0'),)).facts[0]
        self.assertEqual(fact.to_dict()['authoritative_value'],'woven')
        missing=self.read((FactField('missing','/a~1b/~0key/01'),)).facts[0]
        self.assertEqual(missing.to_dict()['evidence_status'],'MISSING')

    def test_38_independent_products_not_merged_by_attribute(self):
        self.build([dict(id='P',file='p.json'),dict(id='Q',file='q.json',color='skin')])
        reader,repo=self.reader()
        p=reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id)
        q=reader.read('Q',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id)
        report=ProductFactConflict.inspect(p.facts+q.facts).to_dict()
        self.assertEqual(report['issues'],[])
        self.assertNotEqual(p.facts[0].to_dict()['fact_id'],q.facts[0].to_dict()['fact_id'])

    def test_39_repeated_reads_stable_snapshot_without_production_claim(self):
        view=self.read();again=self.read()
        self.assertEqual(view.digest,again.digest)
        self.assertEqual(view.facts[0].digest,again.facts[0].digest)
        self.assertFalse(view.export_evidence()['generation_authorized'])

    def test_40_source_path_escape_rejected_by_existing_resolver(self):
        self.build();descriptor=json.loads((self.root/'descriptor.json').read_bytes())
        descriptor['masters'][0]['source']['relative_path']='../outside.json'
        self.descriptor_ref=self.ref('descriptor.json',descriptor,self.descriptor_ref.version)
        self.fail('SOURCE_PATH_INVALID',lambda:self.read())

    def test_41_identity_field_cannot_be_relabelled_from_other_value(self):
        fact=self.read((FactField('product_id','/id'),)).facts[0]
        self.assertEqual(fact.to_dict()['authoritative_value'],'P')
        for field in [FactField('product_id','/color'),FactField('sku_id','/color'),FactField('product_id','/absent')]:
            with self.subTest(field=field):
                self.fail('PRODUCT_IDENTITY_CONFLICT',lambda:self.read((field,)))

    def test_42_invalid_binding_raises_public_error(self):
        repo=self.repo()
        for binding in [{},{**self.binding,'scope':'PRODUCTION'}]:
            with self.subTest(binding=binding):
                err=self.fail('DEVICE_BINDING_INVALID',lambda:ProductFactReader.open(repository=repo,device_binding=binding))
                self.assertEqual(err.upstream['code'],'DEVICE_BINDING_INVALID')
