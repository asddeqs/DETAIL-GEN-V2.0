"""R02.1 P2-B01 only: synthetic real P1/P2 composition and labelled fault injection."""
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch

from test_product_repository import ProductFixture
import test_product_fact_core as legacy
from ecommerce_visual.product_facts import core, ProductFactReader, ProductFactError, ProductFactValidator
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.repositories.product.sku_source import ProductReadError, canonical

TRUSTED_P2 = 'f7498af826f91fcc6ba5d342d3d5482c47b2324b54f39c6e5f447f7e22e069b3'


class P2B01Tests(ProductFixture):
    read = legacy.ProductFactCoreTests.read
    reader = legacy.ProductFactCoreTests.reader
    expect_error = legacy.ProductFactCoreTests.fail

    def open_reader(self, repo):
        return ProductFactReader.open(repository=repo,device_binding=self.binding)

    def check_observation(self, view, role, status, raw=None):
        first = view.source.first_failure
        matches = [r for r in first['source_observations'] if r['dependency_role']==role]
        self.assertEqual(len(matches),1)
        row = matches[0]
        expected_ref = self.descriptor_ref if role=='DESCRIPTOR' else self.index_ref
        self.assertEqual(row['source_ref'],asdict(expected_ref))
        self.assertEqual(row['expected_sha256'],expected_ref.sha256)
        self.assertEqual(row['dependency_status'],status)
        self.assertEqual(row['actual_sha256'],hashlib.sha256(raw).hexdigest() if raw is not None else None)
        self.assertEqual(first['source_snapshot_id'],view.source.digest)
        self.assertEqual(first['repository_snapshot_id'],view.source.to_dict()['context']['repository_snapshot_id'])
        self.assertEqual(first['descriptor_identity']['source_ref'],asdict(self.descriptor_ref))
        self.assertEqual(first['index_identity']['source_ref'],asdict(self.index_ref))
        self.assertTrue(first['failure_id'])
        self.assertTrue(first['first_detected_at_utc'].endswith('Z'))
        self.assertTrue(row['dependency_identity'])
        if status in ('MISSING','READ_ERROR','UNAVAILABLE','PRESENT_MISMATCH'):
            self.assertTrue(row['failure_reason'])
        self.save(view,role+'_'+status)
        return row

    def save(self, view, label):
        directory = Path(os.environ['PC01_R021_EVIDENCE_DIR']) / self.id().split('.')[-1]
        directory.mkdir(parents=True,exist_ok=True)
        saved = directory / (label+'.json')
        raw = canonical(view.export_evidence())
        saved.write_bytes(raw)
        readback = json.loads(saved.read_bytes())
        self.assertEqual(readback['first_failure'],view.source.first_failure)
        self.assertEqual(readback['source']['repository_dependencies'],view.source.to_dict()['repository_dependencies'])
        (directory / (label+'.sha256')).write_text(hashlib.sha256(raw).hexdigest(),encoding='utf-8')
        return raw

    def test_01_normal_dependency_api_copy_and_normal_view(self):
        repo = self.repo()
        evidence = repo.source_dependencies(expected_snapshot_id=repo.snapshot_id)
        self.assertEqual(evidence['repository_snapshot_id'],repo.snapshot_id)
        for role,ref in (('DESCRIPTOR',self.descriptor_ref),('INDEX',self.index_ref)):
            with self.subTest(role=role):
                row=evidence['dependencies'][role]
                self.assertEqual(row,{'source_ref':asdict(ref),'expected_sha256':ref.sha256})
        evidence['dependencies']['INDEX']['expected_sha256']='0'*64
        self.assertEqual(repo.source_dependencies(expected_snapshot_id=repo.snapshot_id)['dependencies']['INDEX']['expected_sha256'],self.index_ref.sha256)
        view=self.read(repo=repo)
        self.assertEqual(view.verify_current()['status'],'CURRENT_SOURCE_EVIDENCE_ONLY')
        self.assertIsNone(view.export_evidence()['first_failure'])
        self.assertEqual(ProductFactValidator.validate(view)['status'],'SOURCE_BOUND_CANDIDATES_ONLY')
        self.save(view,'normal')

    def test_02_descriptor_sha_drift_records_actual_bytes(self):
        view=self.read();raw=b'changed descriptor bytes';(self.root/'descriptor.json').write_bytes(raw)
        error=self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.assertEqual(error.evidence['first_failure']['reason_code'],'SOURCE_SHA_MISMATCH')
        self.check_observation(view,'DESCRIPTOR','PRESENT_MISMATCH',raw)
        self.check_observation(view,'INDEX','PRESENT_MATCH',(self.root/'index.csv').read_bytes())

    def test_03_index_sha_drift_records_actual_bytes(self):
        view=self.read();raw=(self.root/'index.csv').read_bytes()+b'\r\n';(self.root/'index.csv').write_bytes(raw)
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.check_observation(view,'INDEX','PRESENT_MISMATCH',raw)
        self.check_observation(view,'DESCRIPTOR','PRESENT_MATCH',(self.root/'descriptor.json').read_bytes())

    def test_04_descriptor_points_to_other_index_never_repins(self):
        view=self.read();obj=json.loads((self.root/'descriptor.json').read_bytes())
        other=self.ref('other_index.csv',(self.root/'index.csv').read_bytes())
        obj['index']=asdict(other);raw=canonical(obj);(self.root/'descriptor.json').write_bytes(raw)
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        row=self.check_observation(view,'DESCRIPTOR','PRESENT_MISMATCH',raw)
        self.assertNotEqual(row['expected_sha256'],row['actual_sha256'])
        self.assertFalse(any(r['source_ref']['relative_path']=='other_index.csv' for r in view.source.first_failure['source_observations']))

    def test_05_same_index_other_version_is_descriptor_failure(self):
        view=self.read();obj=json.loads((self.root/'descriptor.json').read_bytes())
        obj['index']['version']='UNAPPROVED-R2';raw=canonical(obj);(self.root/'descriptor.json').write_bytes(raw)
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.check_observation(view,'DESCRIPTOR','PRESENT_MISMATCH',raw)
        self.check_observation(view,'INDEX','PRESENT_MATCH',(self.root/'index.csv').read_bytes())
        self.assertEqual(view.source.first_failure['index_identity']['source_ref']['version'],'R1')

    def test_06_fault_injection_missing_source_ref_prevents_issuance(self):
        repo=self.repo();original=repo.source_dependencies(expected_snapshot_id=repo.snapshot_id)
        for role in ('DESCRIPTOR','INDEX'):
            with self.subTest(role=role):
                bad=deepcopy(original);del bad['dependencies'][role]['source_ref']
                with patch.object(ProductRepository,'source_dependencies',return_value=bad):
                    self.expect_error('DEPENDENCY_EVIDENCE_INVALID',lambda:self.open_reader(repo))

    def test_07_fault_injection_missing_expected_sha_prevents_issuance(self):
        repo=self.repo();original=repo.source_dependencies(expected_snapshot_id=repo.snapshot_id)
        for role in ('DESCRIPTOR','INDEX'):
            with self.subTest(role=role):
                bad=deepcopy(original);del bad['dependencies'][role]['expected_sha256']
                with patch.object(ProductRepository,'source_dependencies',return_value=bad):
                    self.expect_error('DEPENDENCY_EVIDENCE_INVALID',lambda:self.open_reader(repo))

    def test_08_fault_injection_expected_and_ref_identity_mismatch(self):
        repo=self.repo();original=repo.source_dependencies(expected_snapshot_id=repo.snapshot_id)
        for field in ('expected_sha256','source_ref_sha256'):
            with self.subTest(field=field):
                bad=deepcopy(original)
                if field=='expected_sha256':bad['dependencies']['INDEX']['expected_sha256']='0'*64
                else:bad['dependencies']['INDEX']['source_ref']['sha256']='0'*64
                with patch.object(ProductRepository,'source_dependencies',return_value=bad):
                    self.expect_error('DEPENDENCY_EVIDENCE_INVALID',lambda:self.open_reader(repo))

    def test_09_snapshot_and_other_repository_rejected(self):
        repo=self.repo()
        for expected in ('wrong',None,1):
            with self.subTest(expected=expected):
                with self.assertRaises(ProductReadError) as caught:
                    repo.source_dependencies(expected_snapshot_id=expected)
                self.assertEqual(caught.exception.code,'SNAPSHOT_MISMATCH')
        first=repo.source_dependencies(expected_snapshot_id=repo.snapshot_id)
        self.build([dict(id='Q')]);other=self.repo()
        with self.assertRaises(ProductReadError):other.source_dependencies(expected_snapshot_id=repo.snapshot_id)
        with patch.object(ProductRepository,'source_dependencies',return_value=first):
            self.expect_error('DEPENDENCY_EVIDENCE_INVALID',lambda:self.open_reader(other))

    def test_10_fault_injection_other_ref_after_issuance_keeps_original(self):
        repo=self.repo();view=self.read(repo=repo)
        bad=repo.source_dependencies(expected_snapshot_id=repo.snapshot_id)
        bad['dependencies']['INDEX']=deepcopy(bad['dependencies']['DESCRIPTOR'])
        with patch.object(ProductRepository,'source_dependencies',return_value=bad):
            self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.assertEqual(view.source.first_failure['reason_code'],'DEPENDENCY_EVIDENCE_CHANGED')
        self.check_observation(view,'INDEX','PRESENT_MATCH',(self.root/'index.csv').read_bytes())

    def test_11_each_missing_dependency_has_null_actual_and_correct_role(self):
        for role,name in (('DESCRIPTOR','descriptor.json'),('INDEX','index.csv')):
            with self.subTest(role=role):
                self.build();view=self.read();(self.root/name).unlink()
                self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
                row=self.check_observation(view,role,'MISSING')
                self.assertEqual(row['state'],'MISSING')
                other='INDEX' if role=='DESCRIPTOR' else 'DESCRIPTOR'
                other_name='index.csv' if other=='INDEX' else 'descriptor.json'
                self.check_observation(view,other,'PRESENT_MATCH',(self.root/other_name).read_bytes())

    def test_12_fault_injection_dependency_read_error_is_not_missing(self):
        original=core.ProductSourceReader._read_once
        for role,name in (('DESCRIPTOR','descriptor.json'),('INDEX','index.csv')):
            with self.subTest(role=role):
                self.build();view=self.read();target=self.root/name
                def denied(reader,path):
                    if path==target:raise PermissionError(13,'synthetic read denied',str(path))
                    return original(reader,path)
                with patch.object(core.ProductSourceReader,'_read_once',denied):
                    self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
                row=self.check_observation(view,role,'READ_ERROR')
                self.assertEqual(row['state'],'UNAVAILABLE')
                self.assertEqual(row['diagnostic_error']['type'],'PermissionError')

    def test_13_fault_injection_location_unavailable_never_claims_missing(self):
        view=self.read();(self.root/'index.csv').write_bytes(b'drift')
        with patch.object(core,'resolve_path',side_effect=ValueError('synthetic unresolvable binding')):
            self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        row=self.check_observation(view,'INDEX','UNAVAILABLE')
        self.assertEqual(row['state'],'UNAVAILABLE')

    def test_14_later_other_dependency_never_overwrites_first(self):
        view=self.read();(self.root/'index.csv').write_bytes(b'first index drift')
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        first=deepcopy(view.source.first_failure);raw=self.save(view,'first')
        (self.root/'descriptor.json').write_bytes(b'second descriptor drift')
        for operation in (view.verify_current,view.source.verify_current,view.facts[0].verify_current):
            with self.subTest(consumer=operation.__qualname__):
                self.expect_error('FACT_SNAPSHOT_INVALIDATED',operation)
                self.assertEqual(view.source.first_failure,first)
        self.assertEqual(raw,self.save(view,'later'))

    def test_15_export_copy_and_actual_roundtrip_complete(self):
        view=self.read();(self.root/'descriptor.json').unlink()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.check_observation(view,'DESCRIPTOR','MISSING')
        original=deepcopy(view.source.first_failure)
        exported=view.export_evidence();exported['first_failure']['descriptor_identity']['source_ref']['sha256']='0'*64
        self.assertEqual(view.source.first_failure,original)
        raw=self.save(view,'complete_roundtrip');self.assertEqual(json.loads(raw)['first_failure'],original)
        self.expect_error('FACT_OBJECT_UNTRUSTED',lambda:ProductFactValidator.validate(json.loads(raw)))

    def test_16_restore_cannot_revive_old_object_explicit_new_object_required(self):
        view=self.read();path=self.root/'index.csv';original=path.read_bytes();path.unlink()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current);first=deepcopy(view.source.first_failure)
        path.write_bytes(original)
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        rebuilt=self.read()
        self.assertIsNot(rebuilt.source,view.source)
        self.assertIsNone(rebuilt.source.first_failure)
        self.assertEqual(rebuilt.verify_current()['status'],'CURRENT_SOURCE_EVIDENCE_ONLY')
        self.assertEqual(view.source.first_failure,first)
        self.save(view,'restored_old_still_invalid')
        self.save(rebuilt,'explicit_new_live_object')

    def test_17_fault_injection_diagnostics_failure_keeps_both_refs(self):
        view=self.read();(self.root/'index.csv').unlink()
        with patch.object(core,'_failure_observations',side_effect=RuntimeError('synthetic diagnostic failure')):
            self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        for role in ('DESCRIPTOR','INDEX'):
            with self.subTest(role=role):
                self.check_observation(view,role,'UNAVAILABLE')

    def test_18_untrusted_fact_ref_is_not_a_dependency(self):
        other=self.ref('not_dependency.json',{'version':'R1'})
        self.build([dict(id='P',payload=dict(id='P',version='R1',color='black',ref=asdict(other)))])
        view=self.read();(self.root/'index.csv').unlink()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.assertNotIn('not_dependency.json',[r['source_ref']['relative_path'] for r in view.source.first_failure['source_observations']])

    def test_19_unchanged_trusted_pin_refuses_candidate(self):
        repo=self.repo()
        with patch.dict(core.PINS,{'repositories/product/repository.py':TRUSTED_P2}):
            self.expect_error('DEPENDENCY_PIN_MISMATCH',lambda:self.open_reader(repo))

    def test_20_fault_injection_missing_ref_after_issuance_uses_frozen_binding(self):
        repo=self.repo();view=self.read(repo=repo)
        bad=repo.source_dependencies(expected_snapshot_id=repo.snapshot_id);del bad['dependencies']['INDEX']['source_ref']
        with patch.object(ProductRepository,'source_dependencies',return_value=bad):
            self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        self.check_observation(view,'INDEX','PRESENT_MATCH',(self.root/'index.csv').read_bytes())
        self.assertEqual(view.source.first_failure['reason_code'],'DEPENDENCY_EVIDENCE_INVALID')

    def test_21_public_dependency_evidence_is_pinned_after_file_drift(self):
        repo=self.repo();before=repo.source_dependencies(expected_snapshot_id=repo.snapshot_id)
        (self.root/'index.csv').write_bytes(b'new bytes cannot be automatically expected')
        self.assertEqual(repo.source_dependencies(expected_snapshot_id=repo.snapshot_id),before)
        with self.assertRaises(ProductReadError):repo.get('P',expected_snapshot_id=repo.snapshot_id)

    def test_22_non_file_dependency_is_unavailable_not_missing(self):
        view=self.read();path=self.root/'index.csv';path.unlink();path.mkdir()
        self.expect_error('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        row=self.check_observation(view,'INDEX','UNAVAILABLE')
        self.assertEqual(row['state'],'DIRECTORY')
