"""Approved P2 plan groups 16-23. All authority records are synthetic."""
from dataclasses import asdict, replace
import json
from unittest.mock import patch
from test_product_repository import ProductFixture
from ecommerce_visual.repositories.product.sku_source import JsonSKUAuthoritySource, SKU_VERSION, TEST_SCOPE, digest, APPLICABILITY_VERSION, COLOR_PROFILE


class SKUAuthorityTests(ProductFixture):
    def sku_source(self, records=None, mutate=None, review_mutate=None, source_mutate=None):
        records=records if records is not None else [dict(sku_id='S1',product_id='P',pieces=1,label='单只装')]
        rows=[]
        for i,r in enumerate(records):
            core=dict(sku_id=r.get('sku_id','S1'),product_id=r.get('product_id','P'),task_scope=r.get('task_scope'),
                packaging=dict(pieces_per_sales_unit=r.get('pieces',1),unit=r.get('unit','piece'),sales_unit_label=r.get('label','单只装')),
                color=r.get('color','black'),size_or_spec=r.get('size_or_spec','M'))
            review=dict(version='R1',record_type='SKU_OWNERSHIP',scope=TEST_SCOPE,record_sha256=digest(core))
            if review_mutate:review_mutate(review)
            rr=self.ref(f'sku_review_{i}.json',review)
            row=dict(**core,field_sources={k:f'/records/{i}/{k}' for k in core},ownership_review_ref=asdict(rr))
            if mutate:mutate(row)
            rows.append(row)
        data=dict(version=SKU_VERSION,records=rows)
        if source_mutate:source_mutate(data)
        self.sku_ref=self.ref('skus.json',data,SKU_VERSION)
        auth=self.ref('sku_authority.json',dict(version='R1',record_type='SKU_SOURCE',scope=TEST_SCOPE,source_ref=asdict(self.sku_ref)))
        return JsonSKUAuthoritySource.open(device_binding=self.binding,source_ref=self.sku_ref,authority_ref=auth)

    def applicability(self, source_ref, master_ref, task_scope=None, mutate=None, evidence_mutate=None):
        # Generate explicit, isolated synthetic evidence only; never edit original SKU/master data.
        data=json.loads((self.root/source_ref.relative_path).read_bytes());rows=[]
        payload=json.loads((self.root/master_ref.relative_path).read_bytes())
        for i,r in enumerate(data['records']):
            content={k:r[k] for k in ('sku_id','product_id','task_scope','packaging','color','size_or_spec')}
            core=dict(product_id=r['product_id'],sku_id=r['sku_id'],task_scope=task_scope if task_scope is not None else r['task_scope'],
                master_ref=asdict(master_ref),sku_source_ref=asdict(source_ref),sku_record_sha256=digest(content),fact_profile=COLOR_PROFILE)
            if mutate:mutate(core)
            evidence=dict(version='R1',record_type='SKU_MASTER_APPLICABILITY',scope=TEST_SCOPE,binding_sha256=digest(core),
                master_color_sha256=digest(payload.get('color')),sku_color_sha256=digest(r['color']))
            if evidence_mutate:evidence_mutate(evidence)
            ref=self.ref(f'applicability_evidence_{i}.json',evidence)
            rows.append(dict(**core,evidence_ref=asdict(ref)))
        self.app_ref=self.ref('applicability.json',dict(version=APPLICABILITY_VERSION,bindings=rows),APPLICABILITY_VERSION)
        return self.app_ref

    def repo(self, **kwargs):
        automatic=kwargs.pop('_synthetic_binding',True)
        if not hasattr(self,'descriptor_ref'):self.build()
        if automatic and kwargs.get('sku_source') is not None and 'sku_master_binding_ref' not in kwargs:
            selection=kwargs.get('selection_ref')
            if selection is not None:
                rule=json.loads((self.root/selection.relative_path).read_bytes())['selections'][0]
                from ecommerce_visual.repositories.product.reader import SourceRef
                master=SourceRef(**rule['master_ref']);task_scope=rule['task_scope']
            else:
                # All default fixtures here have one master. Multi-master cases pass explicit selection above.
                self.assertEqual(len(self.master_refs),1);master=next(iter(self.master_refs.values()));task_scope=None
            kwargs['sku_master_binding_ref']=self.applicability(self.sku_ref,master,task_scope)
        return super().repo(**kwargs)

    def resolve(self, repo, sku='S1', **kw):
        return repo.resolve_sku('P',sku,expected_snapshot_id=repo.snapshot_id,**kw)

    def test_P2_16_unconfigured_source(self):
        repo=self.repo();self.assertEqual(self.get(repo)['status'],'OK');self.assertEqual(self.listing(repo)['total'],1)
        self.error('SKU_SOURCE_UNCONFIGURED',lambda:self.resolve(repo))

    def test_P2_17_valid_synthetic_authority(self):
        repo=self.repo(sku_source=self.sku_source());result=self.resolve(repo)
        self.assertEqual(result['product_id'],'P');self.assertEqual(result['sku_id'],'S1')
        self.assertEqual(result['authority_state'],'PINNED_SYNTHETIC_EVIDENCE_ONLY')
        self.assertEqual(result['field_sources']['packaging']['source']['sha256'],self.sku_ref.sha256)
        self.assertEqual(result['authorization'],'NOT_EVALUATED')
        result['packaging']['pieces_per_sales_unit']=999
        self.assertEqual(self.resolve(repo)['packaging']['pieces_per_sales_unit'],1)
        repo=self.repo(sku_source=self.sku_source([dict(color=dict(status='NOT_APPLICABLE',reason='synthetic source states no color'))]))
        # A no-color SKU cannot inherit applicability to a black master.
        self.error('SKU_MASTER_FACT_CONFLICT',lambda:self.resolve(repo))

    def test_P2_18_single_vs_pair(self):
        source=self.sku_source([dict(sku_id='ONE',pieces=1,label='单只装'),dict(sku_id='PAIR',pieces=2,label='一对装')]);repo=self.repo(sku_source=source)
        one=self.resolve(repo,'ONE');pair=self.resolve(repo,'PAIR')
        self.assertEqual(one['packaging']['pieces_per_sales_unit'],1);self.assertEqual(pair['packaging']['pieces_per_sales_unit'],2)
        self.assertEqual(pair['packaging']['sales_unit_label'],'一对装')

    def test_P2_19_missing_fields_fail(self):
        for field in ['color','size_or_spec','ownership_review_ref','field_sources']:
            with self.subTest(missing=field):self.error('SKU_FIELDS_INCOMPLETE',lambda:self.sku_source(mutate=lambda row:row.pop(field)))
        for values in [dict(color=None),dict(color='UNKNOWN'),dict(size_or_spec=''),dict(size_or_spec=True)]:
            with self.subTest(value=values):self.error('SKU_FIELDS_INCOMPLETE',lambda:self.sku_source([values]))
        for values in [dict(pieces=True),dict(pieces=0),dict(unit='pair')]:
            with self.subTest(pack=values):self.error('SKU_PACKAGING_UNRESOLVED',lambda:self.sku_source([values]))
        self.error('SKU_SOURCE_UNVERIFIED',lambda:self.sku_source(mutate=lambda r:r['field_sources'].update(color='/records/9/color')))

    def test_P2_20_conflicting_sku_ownership(self):
        source=self.sku_source([dict(product_id='OTHER')]);repo=self.repo(sku_source=source)
        self.error('SKU_PRODUCT_MISMATCH',lambda:self.resolve(repo))
        for records in [[dict(color='black'),dict(color='skin')],[dict(product_id='P'),dict(product_id='OTHER')]]:
            with self.subTest(records=records):
                repo=self.repo(sku_source=self.sku_source(records));self.error('SKU_CONFLICT',lambda:self.resolve(repo))
        self.build([dict(id='P',file='black.json'),dict(id='P',file='skin.json',color='skin')])
        selection=self.selection([dict(product_id='P',task_scope=self.task,master_ref=self.master_refs['black.json'])])
        repo=self.repo(selection_ref=selection,sku_source=self.sku_source())
        self.error('SKU_SOURCE_UNVERIFIED',lambda:self.resolve(repo,task_scope=self.task))
        repo=self.repo(selection_ref=selection,sku_source=self.sku_source([dict(task_scope=self.task)]))
        self.assertEqual(self.resolve(repo,task_scope=self.task)['product_master_ref'],asdict(self.master_refs['black.json']))

    def test_P2_21_unknown_vs_unverified(self):
        repo=self.repo(sku_source=self.sku_source());self.error('SKU_UNKNOWN',lambda:self.resolve(repo,'ABSENT'))
        source=self.sku_source(review_mutate=lambda r:r.update(scope='PRODUCTION'))
        repo=self.repo(sku_source=source);self.error('SKU_SOURCE_UNVERIFIED',lambda:self.resolve(repo))
        self.sku_source();authority=json.loads((self.root/'sku_authority.json').read_bytes());authority['scope']='UNKNOWN'
        auth=self.ref('bad_authority.json',authority)
        self.error('SKU_SOURCE_UNVERIFIED',lambda:JsonSKUAuthoritySource.open(device_binding=self.binding,source_ref=self.sku_ref,authority_ref=auth))

    def test_P2_22_sku_sources_failure_and_drift(self):
        for name in ['skus.json','sku_authority.json','sku_review_0.json']:
            with self.subTest(source=name):
                source=self.sku_source();repo=self.repo(sku_source=source);(self.root/name).write_bytes(b'changed')
                self.error('SOURCE_SHA_MISMATCH',lambda:self.resolve(repo))
        source=self.sku_source();repo=self.repo(sku_source=source);(self.root/'skus.json').unlink()
        self.ref('derived_skus.json',b'{}')
        self.error('SOURCE_UNAVAILABLE',lambda:self.resolve(repo))
        self.error('SOURCE_VERSION_MISMATCH',lambda:self.sku_source(source_mutate=lambda r:r.update(version='R2')))
        source=self.sku_source();repo=self.repo(sku_source=source)
        original=JsonSKUAuthoritySource.read_record
        def change_product(instance,**kwargs):
            result=original(instance,**kwargs);(self.root/'master_0.json').write_bytes(b'changed during SKU read')
            return result
        with patch.object(JsonSKUAuthoritySource,'read_record',new=change_product):
            self.error('SOURCE_SHA_MISMATCH',lambda:self.resolve(repo))

    def test_P2_23_no_sales_sku_inference(self):
        repo=self.repo(sku_source=self.sku_source())
        for value in [None,'',True,['black-M']]:
            with self.subTest(sku=repr(value)):self.error('QUERY_INVALID',lambda:self.resolve(repo,value))
        self.error('SKU_UNKNOWN',lambda:self.resolve(repo,'BLACK_FROM_FILENAME'))
        self.assertFalse(any(hasattr(repo,n) for n in ['generate_sku','assign_sku','update_sku']))

    def test_R01_same_scope_different_color_rejected(self):
        self.build([dict(id='P',file='black.json'),dict(id='P',file='skin.json',color='skin')])
        selection=self.selection([dict(product_id='P',task_scope=self.task,master_ref=self.master_refs['black.json'])])
        source=self.sku_source([dict(task_scope=self.task,color='skin')]);repo=self.repo(selection_ref=selection,sku_source=source)
        error=self.error('SKU_MASTER_FACT_CONFLICT',lambda:self.resolve(repo,task_scope=self.task))
        self.assertEqual(error.upstream['master_value'],'black');self.assertEqual(error.upstream['sku_value'],'skin')
        self.assertEqual(error.upstream['master_ref'],asdict(self.master_refs['black.json']))

    def test_R01_compatible_scoped_success(self):
        self.build([dict(id='P',file='a.json'),dict(id='P',file='b.json',color='skin')])
        selection=self.selection([dict(product_id='P',task_scope=self.task,master_ref=self.master_refs['b.json'])])
        source=self.sku_source([dict(task_scope=self.task,color='skin')]);repo=self.repo(selection_ref=selection,sku_source=source)
        result=self.resolve(repo,task_scope=self.task)
        self.assertEqual(result['color'],'skin');self.assertEqual(result['product_master_ref'],asdict(self.master_refs['b.json']))
        self.assertEqual(result['master_applicability']['status'],'PINNED_SYNTHETIC_COLOR_COMPATIBLE')

    def test_R01_missing_binding_not_equal_text_inference(self):
        repo=self.repo(sku_source=self.sku_source(),_synthetic_binding=False)
        self.error('SKU_MASTER_BINDING_REQUIRED',lambda:self.resolve(repo))

    def test_R01_empty_binding_and_missing_evidence(self):
        self.build();source=self.sku_source()
        ref=self.ref('empty.json',dict(version=APPLICABILITY_VERSION,bindings=[]),APPLICABILITY_VERSION)
        repo=self.repo(sku_source=source,sku_master_binding_ref=ref)
        self.error('SKU_MASTER_BINDING_MISSING',lambda:self.resolve(repo))
        ref=self.applicability(self.sku_ref,self.master_refs['master_0.json'],task_scope=dict(task_id='OTHER',run_id='RUN1'))
        repo=self.repo(sku_source=source,sku_master_binding_ref=ref)
        self.error('SKU_MASTER_BINDING_MISSING',lambda:self.resolve(repo))
        repo=self.repo(sku_source=source);(self.root/'applicability_evidence_0.json').unlink()
        self.error('SOURCE_UNAVAILABLE',lambda:self.resolve(repo))

    def test_R01_same_sha_different_master_ref_rejected(self):
        self.build([dict(id='P',file='A.json'),dict(id='P',file='B.json')])
        a,b=self.master_refs['A.json'],self.master_refs['B.json'];self.assertEqual(a.sha256,b.sha256)
        selection=self.selection([dict(product_id='P',task_scope=self.task,master_ref=a)])
        source=self.sku_source([dict(task_scope=self.task)])
        ref=self.applicability(self.sku_ref,b,self.task)
        repo=self.repo(selection_ref=selection,sku_source=source,sku_master_binding_ref=ref)
        self.error('SKU_MASTER_BINDING_MISMATCH',lambda:self.resolve(repo,task_scope=self.task))

    def test_R01_filename_not_fact(self):
        self.build([dict(id='P',file='skin_NAME_ONLY.json',color='black')])
        repo=self.repo(sku_source=self.sku_source())
        self.assertEqual(self.resolve(repo)['color'],'black')

    def test_R01_packaging_change_invalidates_binding(self):
        self.build();source=self.sku_source();old=self.applicability(self.sku_ref,self.master_refs['master_0.json'])
        old_digest=json.loads((self.root/'applicability.json').read_bytes())['bindings'][0]['sku_record_sha256']
        source=self.sku_source([dict(pieces=2,label='一对装')])
        repo=self.repo(sku_source=source,sku_master_binding_ref=old)
        self.error('SKU_MASTER_BINDING_MISMATCH',lambda:self.resolve(repo))
        ref=self.applicability(self.sku_ref,self.master_refs['master_0.json'],mutate=lambda r:r.update(sku_record_sha256=old_digest))
        repo=self.repo(sku_source=source,sku_master_binding_ref=ref)
        self.error('SKU_MASTER_BINDING_MISMATCH',lambda:self.resolve(repo))

    def test_R01_invalid_profile_and_no_guessed_nested_fact(self):
        self.build();source=self.sku_source()
        ref=self.applicability(self.sku_ref,self.master_refs['master_0.json'],mutate=lambda r:r.update(fact_profile='infer-any-color-word'))
        repo=self.repo(sku_source=source,sku_master_binding_ref=ref)
        self.error('SKU_MASTER_PROFILE_UNSUPPORTED',lambda:self.resolve(repo))
        self.build([dict(id='P',payload=dict(id='P',version='R1',note='black',nested=dict(color='black')))])
        repo=self.repo(sku_source=self.sku_source())
        self.error('SKU_MASTER_FACT_UNVERIFIED',lambda:self.resolve(repo))

    def test_R01_binding_conflict_and_drift(self):
        repo=self.repo(sku_source=self.sku_source());ref=self.app_ref
        raw=json.loads((self.root/'applicability.json').read_bytes());raw['bindings']*=2
        duplicate=self.ref('duplicate_bindings.json',raw,APPLICABILITY_VERSION)
        repo=self.repo(sku_source=self.sku_source(),sku_master_binding_ref=duplicate)
        self.error('SKU_MASTER_BINDING_CONFLICT',lambda:self.resolve(repo))
        repo=self.repo(sku_source=self.sku_source());(self.root/'applicability.json').write_bytes(b'{}')
        self.error('SOURCE_SHA_MISMATCH',lambda:self.resolve(repo))

    def test_R01_explicit_not_applicable_facts(self):
        value=dict(status='NOT_APPLICABLE',reason='explicit synthetic no-color product')
        self.build([dict(id='P',payload=dict(id='P',version='R1',color=value))])
        repo=self.repo(sku_source=self.sku_source([dict(color=value)]))
        self.assertEqual(self.resolve(repo)['color'],value)

    def test_R01_applicability_evidence_must_match_original_values(self):
        self.build();source=self.sku_source();master=self.master_refs['master_0.json']
        for key in ['binding_sha256','master_color_sha256','sku_color_sha256']:
            with self.subTest(wrong_evidence=key):
                ref=self.applicability(self.sku_ref,master,evidence_mutate=lambda value:value.update({key:'a'*64}))
                repo=self.repo(sku_source=source,sku_master_binding_ref=ref)
                self.error('SKU_MASTER_BINDING_UNVERIFIED',lambda:self.resolve(repo))

    def test_R02_color_unknown_whitespace_variants(self):
        variants=['UNKNOWN','unknown',' UNKNOWN','UNKNOWN ',' UNKNOWN ','\tUNKNOWN','unknown\t','\tUNKNOWN\t','\nUNKNOWN','UNKNOWN\n','\nUNKNOWN\n',' \tUnKnOwN\n ','\r\nunknown\t','\t\n']
        for value in variants:
            with self.subTest(raw_value=repr(value)):
                error=self.error('SKU_FIELDS_INCOMPLETE',lambda:self.sku_source([dict(color=value)]))
                self.assertEqual(error.upstream['raw_value'],value)
                raw=(self.root/'skus.json').read_bytes();self.assertEqual(json.loads(raw)['records'][0]['color'],value)
                import hashlib
                self.assertEqual(hashlib.sha256(raw).hexdigest(),error.upstream['source']['sha256'])
                self.assertEqual(error.upstream['pointer'],'/records/0/color')

    def test_R02_spec_unknown_whitespace_variants(self):
        variants=['UNKNOWN','unknown',' UNKNOWN','UNKNOWN ',' UNKNOWN ','\tUNKNOWN','unknown\t','\tUNKNOWN\t','\nUNKNOWN','UNKNOWN\n','\nUNKNOWN\n',' \tUnKnOwN\n ','\r\nunknown\t','\t\n']
        for value in variants:
            with self.subTest(raw_value=repr(value)):
                error=self.error('SKU_FIELDS_INCOMPLETE',lambda:self.sku_source([dict(size_or_spec=value)]))
                self.assertEqual(error.upstream['raw_value'],value)
                self.assertEqual(json.loads((self.root/'skus.json').read_bytes())['records'][0]['size_or_spec'],value)
                self.assertEqual(error.upstream['pointer'],'/records/0/size_or_spec')
                import hashlib
                self.assertEqual(hashlib.sha256((self.root/'skus.json').read_bytes()).hexdigest(),error.upstream['source']['sha256'])

    def test_R02_known_original_text_unchanged(self):
        color=' black\t';size=' M\n'
        self.build([dict(id='P',payload=dict(id='P',version='R1',color=color))])
        repo=self.repo(sku_source=self.sku_source([dict(color=color,size_or_spec=size)]))
        result=self.resolve(repo);self.assertEqual(result['color'],color);self.assertEqual(result['size_or_spec'],size)
