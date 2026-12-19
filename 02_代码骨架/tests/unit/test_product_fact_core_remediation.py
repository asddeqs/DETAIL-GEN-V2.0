"""PC01 R01/R02: real P1/P2 synthetic composition and explicit fault injection."""
from concurrent.futures import ThreadPoolExecutor
from copy import copy,deepcopy
from dataclasses import replace
from datetime import datetime
import gc
import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch

from test_product_repository import ProductFixture
import test_product_fact_core as legacy
from ecommerce_visual.product_facts import (
    ProductFactReader,ProductFactSource,ProductFactValidator,ProductFactError,FactField,
)
from ecommerce_visual.product_facts import core


class ProductFactRemediationTests(ProductFixture):
    reader=legacy.ProductFactCoreTests.reader
    read=legacy.ProductFactCoreTests.read
    expect_error=legacy.ProductFactCoreTests.fail
    sku_repo=legacy.ProductFactCoreTests.sku_repo

    def ref(self,name,value,version='R1'):
        ref=super().ref(name,value,version)
        capture=os.environ.get('PC01_FIXTURE_EVIDENCE')
        if capture:
            out=Path(capture)/self.id().rsplit('.',1)[-1]/ref.sha256
            out.mkdir(parents=True,exist_ok=True)
            (out/Path(name).name).write_bytes((self.root/name).read_bytes())
        return ref

    def master_observation(self,first):
        return next(o for o in first['source_observations'] if o['source_role'].startswith('/originals/MASTER'))

    def lock_args(self):
        return dict(product_id='P',sku_id=None,master_ref=next(iter(self.master_refs.values())),task_scope=None)

    def test_R01_01_valid_fixed_reader_and_downstream(self):
        view=self.read();snapshot=view.facts[0]
        self.assertEqual(view.source.verify_current()['source_digest'],view.source.digest)
        self.assertEqual(snapshot.verify_current()['evidence_status'],'UNVERIFIED')
        self.assertEqual(view.identity_lock.verify(**self.lock_args())['status'],'IDENTITY_SOURCE_BINDING_MATCH')
        self.assertEqual(ProductFactValidator.validate(view)['status'],'SOURCE_BOUND_CANDIDATES_ONLY')
        self.assertIsNone(view.source.first_failure)
        self.assertIsNone(view.export_evidence()['first_failure'])

    def test_R01_02_reader_subclass_overrides_cannot_get_issued(self):
        repo=self.repo()
        for method in ('_load','_once'):
            with self.subTest(overridden_method=method):
                bad=type('UnapprovedReader',(ProductFactReader,),{method:lambda *a,**k:{'forged':True}})
                self.expect_error('READER_UNSUPPORTED',lambda:bad.open(repository=repo,device_binding=self.binding))
                instance=object.__new__(bad)
                self.expect_error('READER_UNSUPPORTED',lambda:ProductFactReader.read(instance,'P',
                    fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id))

    def test_R01_03_fake_fault_injection_reader_virtual_methods_unused(self):
        reader,repo=self.reader()
        with patch.object(ProductFactReader,'_load',side_effect=AssertionError('untrusted virtual load')), \
             patch.object(ProductFactReader,'_once',side_effect=AssertionError('untrusted virtual once')):
            view=reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id)
            self.assertEqual(ProductFactValidator.validate(view)['status'],'SOURCE_BOUND_CANDIDATES_ONLY')
            (self.root/'master_0.json').unlink()
            self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)

    def test_R01_04_old_reader_cannot_return_cached_pass_after_delete(self):
        reader,repo=self.reader()
        before=reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id)
        (self.root/'master_0.json').unlink()
        self.expect_error('SOURCE_UNAVAILABLE',lambda:reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id))
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',before.source.verify_current)

    def test_R01_05_each_downstream_propagates_source_failure(self):
        for consumer in ('source','snapshot','identity','validator','view'):
            with self.subTest(first_consumer=consumer):
                self.build();view=self.read();args=self.lock_args()
                (self.root/'master_0.json').unlink()
                operations={'source':view.source.verify_current,'snapshot':view.facts[0].verify_current,
                    'identity':lambda:view.identity_lock.verify(**args),
                    'validator':lambda:ProductFactValidator.validate(view),'view':view.verify_current}
                err=self.expect_error('FACT_SNAPSHOT_INVALIDATED',operations[consumer])
                first=err.evidence['first_failure']
                for operation in operations.values():
                    subsequent=self.expect_error('FACT_SNAPSHOT_INVALIDATED',operation)
                    self.assertEqual(subsequent.evidence['first_failure'],first)
                    self.assertEqual(subsequent.upstream,err.upstream)

    def test_R01_06_original_replaced_at_same_path_rejected(self):
        view=self.read();new=self.ref('replacement.json',dict(id='P',version='R1',color='skin'))
        (self.root/new.relative_path).replace(self.root/'master_0.json')
        error=self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        observation=self.master_observation(error.evidence['first_failure'])
        self.assertEqual(observation['actual_sha256'],new.sha256)
        self.assertNotEqual(observation['actual_sha256'],observation['expected_sha256'])

    def test_R01_07_mismatched_index_sha_refused(self):
        self.build()
        # Only this test's isolated synthetic CSV/descriptor is replaced.
        raw=(self.root/'index.csv').read_text(encoding='utf-8')
        original=next(iter(self.master_refs.values())).sha256
        self.index_ref=self.ref('index.csv',raw.replace(original,'0'*64).encode())
        value=json.loads((self.root/'descriptor.json').read_bytes())
        from dataclasses import asdict
        value['index']=asdict(self.index_ref)
        self.descriptor_ref=self.ref('descriptor.json',value,self.descriptor_ref.version)
        self.expect_error('SOURCE_SHA_MISMATCH',lambda:self.read())

    def test_R01_08_embedded_version_conflict_not_hidden_by_matching_sha(self):
        self.build([dict(id='P',payload=dict(id='P',version='R2',color='black'))])
        ref=next(iter(self.master_refs.values()))
        self.assertEqual(hashlib.sha256((self.root/ref.relative_path).read_bytes()).hexdigest(),ref.sha256)
        self.expect_error('SOURCE_VERSION_MISMATCH',lambda:self.read())

    def test_R01_09_restore_never_revives_old_snapshot(self):
        reader,repo=self.reader()
        old=reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id)
        path=self.root/'master_0.json';raw=path.read_bytes();path.unlink()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',old.facts[0].verify_current)
        first=old.source.first_failure
        path.write_bytes(raw)
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',lambda:ProductFactValidator.validate(old))
        self.assertEqual(old.source.first_failure,first)
        rebuilt=reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id)
        self.assertIsNone(rebuilt.source.first_failure)
        self.assertEqual(rebuilt.facts[0].to_dict()['evidence_status'],'UNVERIFIED')

    def test_R01_10_manual_construction_and_packet_replay_refused(self):
        view=self.read()
        self.expect_error('FACT_OBJECT_UNTRUSTED',ProductFactSource)
        self.expect_error('FACT_OBJECT_UNTRUSTED',lambda:ProductFactSource._create(None,view.source.to_dict(),lambda:view.source.to_dict()))
        self.expect_error('FACT_OBJECT_UNTRUSTED',lambda:core._verify_source(view.source.to_dict()))
        unissued=object.__new__(ProductFactSource)
        self.expect_error('FACT_OBJECT_UNTRUSTED',lambda:ProductFactSource.verify_current(unissued))
        self.expect_error('FACT_OBJECT_UNTRUSTED',lambda:ProductFactValidator.validate(view.export_evidence()))
        try:cloned=copy(view.source)
        except (AttributeError,TypeError):pass
        else:self.expect_error('FACT_OBJECT_UNTRUSTED',cloned.verify_current)

    def test_R01_11_same_sha_other_ref_cannot_replace_identity(self):
        self.build();ref=next(iter(self.master_refs.values()))
        self.ref('other.json',(self.root/ref.relative_path).read_bytes())
        self.expect_error('MASTER_SELECTION_UNVERIFIED',lambda:self.read(master_ref=replace(ref,relative_path='other.json')))
        view=self.read()
        exported=view.export_evidence();exported['source']['originals']['MASTER']['source_ref']['sha256']='0'*64
        self.assertEqual(view.facts[0].to_dict()['source_sha256'],ref.sha256)
        self.assertEqual(view.verify_current()['status'],'CURRENT_SOURCE_EVIDENCE_ONLY')

    def test_R02_01_first_failure_contains_refs_actual_sha_time_ids(self):
        view=self.read();path=self.root/'master_0.json';changed=b'first drift raw bytes';path.write_bytes(changed)
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.source.verify_current)
        first=view.source.first_failure;obs=self.master_observation(first)
        self.assertEqual(first['source_snapshot_id'],view.source.digest)
        self.assertEqual(first['repository_snapshot_id'],view.source.to_dict()['context']['repository_snapshot_id'])
        self.assertIsNotNone(datetime.fromisoformat(first['first_detected_at_utc'].replace('Z','+00:00')).tzinfo)
        self.assertTrue(first['first_detected_at_utc'].endswith('Z'))
        self.assertEqual(first['reason_code'],'SOURCE_SHA_MISMATCH')
        self.assertEqual(obs['source_ref'],view.facts[0].to_dict()['source_ref'])
        self.assertEqual(obs['expected_sha256'],view.facts[0].to_dict()['source_sha256'])
        self.assertEqual(obs['actual_sha256'],hashlib.sha256(changed).hexdigest())
        self.assertEqual(obs['state'],'FILE')
        self.assertTrue(first['error_chain'])

    def test_R02_02_repeated_drifts_do_not_replace_first_evidence(self):
        view=self.read();path=self.root/'master_0.json';path.write_bytes(b'first')
        first_error=self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        first=deepcopy(view.source.first_failure)
        for raw in (b'second',b'third'):
            with self.subTest(later_raw=raw):
                path.write_bytes(raw)
                error=self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.facts[0].verify_current)
                self.assertEqual(error.evidence['first_failure'],first)
                self.assertEqual(error.upstream,first_error.upstream)
        self.assertEqual(self.master_observation(first)['actual_sha256'],hashlib.sha256(b'first').hexdigest())

    def test_R02_03_deletion_has_missing_observation_and_survives_restore(self):
        view=self.read();path=self.root/'master_0.json';raw=path.read_bytes();path.unlink()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        first=view.source.first_failure;obs=self.master_observation(first)
        self.assertEqual(obs['state'],'MISSING');self.assertIsNone(obs['actual_sha256'])
        self.assertEqual(first['reason_code'],'SOURCE_UNAVAILABLE')
        path.write_bytes(raw)
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.assertEqual(view.export_evidence()['first_failure'],first)

    def test_R02_04_export_mutation_cannot_rewrite_first_evidence(self):
        view=self.read();(self.root/'master_0.json').write_bytes(b'first')
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        first=deepcopy(view.source.first_failure)
        returned=view.source.first_failure;returned['reason_code']='PASS'
        exported=view.export_evidence();exported['first_failure']['source_snapshot_id']='FORGED'
        self.assertEqual(view.source.first_failure,first)
        self.assertEqual(view.export_evidence()['first_failure'],first)

    def test_R02_05_evidence_is_actually_serialized_and_read_back(self):
        view=self.read();(self.root/'master_0.json').unlink()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        ref=self.ref('first_failure_saved.json',view.export_evidence())
        saved=json.loads((self.root/ref.relative_path).read_bytes())
        self.assertEqual(saved['first_failure'],view.source.first_failure)
        self.assertTrue(saved['observed_invalidated'])
        self.assertFalse(saved['production_ready'])
        self.expect_error('FACT_OBJECT_UNTRUSTED',lambda:ProductFactValidator.validate(saved))

    def test_R02_06_sku_source_loss_records_original_sku_ref(self):
        repo=self.sku_repo();view=self.read(repo=repo,sku_id='S1')
        (self.root/'skus.json').unlink()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        first=view.source.first_failure
        sku=next(o for o in first['source_observations'] if o['source_role'].startswith('/originals/SKU'))
        self.assertEqual(sku['source_ref']['sha256'],self.sku_ref.sha256)
        self.assertEqual(sku['state'],'MISSING')
        self.assertIsNone(sku['actual_sha256'])

    def test_R02_07_concurrent_checks_preserve_one_first_failure(self):
        view=self.read();(self.root/'master_0.json').write_bytes(b'concurrent drift')
        def inspect():
            try:view.verify_current()
            except ProductFactError as exc:return exc.evidence['first_failure']
        with ThreadPoolExecutor(max_workers=2) as pool:
            a,b=list(pool.map(lambda _:inspect(),range(2)))
        self.assertEqual(a,b);self.assertEqual(a,view.source.first_failure)

    def test_R02_08_live_source_binding_survives_reader_collection(self):
        reader,repo=self.reader()
        view=reader.read('P',fields=(FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id)
        del reader;gc.collect()
        self.assertEqual(view.verify_current()['status'],'CURRENT_SOURCE_EVIDENCE_ONLY')
        (self.root/'master_0.json').unlink()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)

    def test_R02_09_fake_fault_injection_diagnostics_cannot_claim_match(self):
        view=self.read();(self.root/'master_0.json').write_bytes(b'wrong sha')
        with patch.object(core,'resolve_path',side_effect=OSError('diagnostic path unavailable')):
            self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        first=view.source.first_failure
        self.assertEqual(first['reason_code'],'SOURCE_SHA_MISMATCH')
        self.assertEqual(self.master_observation(first)['state'],'UNAVAILABLE')
        self.assertIsNone(self.master_observation(first)['actual_sha256'])

    def test_R02_10_fact_contract_unchanged_first_failure_is_sidecar(self):
        view=self.read();body=view.facts[0].to_dict();field_set=set(body)
        (self.root/'master_0.json').unlink()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.assertEqual(set(view.facts[0].to_dict()),field_set)
        self.assertEqual(view.facts[0].to_dict(),body)
        self.assertNotIn('first_failure',body)
        self.assertIn('first_failure',view.export_evidence())

    def test_R02_11_raw_fact_ref_shape_does_not_expand_diagnostic_sources(self):
        from dataclasses import asdict
        other=self.ref('not_a_source.json',dict(version='R1',note='UNVERIFIED_RAW_FACT_REF'))
        self.build([dict(id='P',payload=dict(id='P',version='R1',color='black',reference_like_fact=asdict(other)))])
        view=self.read();(self.root/'master_0.json').write_bytes(b'drift')
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        paths=[o['source_ref']['relative_path'] for o in view.source.first_failure['source_observations']]
        self.assertNotIn('not_a_source.json',paths)
        self.assertIn('master_0.json',paths)

    def test_R02_12_fake_fault_injection_diagnostic_failure_cannot_lose_invalidation(self):
        view=self.read();path=self.root/'master_0.json';raw=path.read_bytes();path.write_bytes(b'drift')
        with patch.object(core,'_failure_observations',side_effect=RuntimeError('diagnostic failure')):
            error=self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        first=error.evidence['first_failure']
        self.assertEqual(first['reason_code'],'SOURCE_SHA_MISMATCH')
        self.assertEqual(self.master_observation(first)['state'],'UNAVAILABLE')
        self.assertEqual(self.master_observation(first)['source_ref'],view.facts[0].to_dict()['source_ref'])
        path.write_bytes(raw)
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.assertEqual(view.source.first_failure,first)
