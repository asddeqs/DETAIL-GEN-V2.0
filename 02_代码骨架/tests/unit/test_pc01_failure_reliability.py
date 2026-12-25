"""Isolated real PC01 reads. 'injected' cases mark artificial I/O or exceptions."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from unittest.mock import patch

from ecommerce_visual.product_facts import core
from test_product_repository import ProductFixture
import test_product_fact_core as legacy

PIN = 'repositories/product/repository.py'
CANDIDATE = '833acf3477b1b91e7f989308dfa58a45a8b670af00a5254674b212d1839c81e4'
OUT = Path(os.environ['PC01_OUT']) if 'PC01_OUT' in os.environ else None


class DefaultGuard(ProductFixture):
    def test_real_unmodified_default_refuses(self):
        with self.assertRaises(core.ProductFactError) as error:
            core.ProductFactReader.open(repository=self.repo(), device_binding=self.binding)
        self.assertEqual(error.exception.code, 'DEPENDENCY_PIN_MISMATCH')
        self.assertEqual(error.exception.location, PIN)


class Reliability(ProductFixture):
    read = legacy.ProductFactCoreTests.read
    reader = legacy.ProductFactCoreTests.reader
    expect = legacy.ProductFactCoreTests.fail

    def setUp(self):
        super().setUp()
        self.out = (OUT or self.root)/self._testMethodName
        self.out.mkdir()
        self.view = self.read()
        self.path = self.root/'descriptor.json'
        self.original = self.path.read_bytes()

    def invalidate(self, raw=b'drift'):
        if raw is None:
            self.path.unlink()
        else:
            self.path.write_bytes(raw)
        error = self.expect('FACT_SNAPSHOT_INVALIDATED', self.view.verify_current)
        self.assertTrue(self.view.source.invalidated)
        return error.evidence

    def restore_and_check(self):
        self.path.write_bytes(self.original)
        v = self.view
        for check in (v.verify_current, v.source.verify_current, v.facts[0].verify_current,
                      lambda:core.ProductFactValidator.validate(v),
                      lambda:v.identity_lock.verify(product_id='P',sku_id=None,task_scope=None,
                                                    master_ref=self.master_refs['master_0.json'])):
            self.expect('FACT_SNAPSHOT_INVALIDATED', check)
        self.assertNotIn('CURRENT', self.view.export_evidence()['snapshot_status'])

    def test_surrogate_and_saved_round_trip(self):
        raw = b'{"version":"\\ud800"}'
        first = self.invalidate(raw)['first_failure']
        obs = next(x for x in first['source_observations'] if x['dependency_role']=='DESCRIPTOR')
        self.assertEqual(obs['expected_sha256'],self.descriptor_ref.sha256)
        self.assertEqual(obs['actual_sha256'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(obs['embedded_version'],r'\ud800')
        self.assertEqual(first['product_id'],'P')
        self.assertEqual(first['snapshot_id'],self.view.source.digest)
        path = self.out/'first.json'
        result = self.view.persist_failure(path)
        self.assertEqual(result['persistence_status'],'EVIDENCE_PERSISTED')
        self.assertEqual(json.loads(path.read_bytes()),first)
        self.assertEqual(self.view.persist_failure(path)['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertEqual(json.loads(path.read_bytes()),first)
        self.restore_and_check()

    def test_injected_serialization_failure_and_restore(self):
        with patch.object(core,'_encode_failure',side_effect=ValueError('encode fault')):
            evidence = self.invalidate()
        self.assertEqual(evidence['snapshot_status'],'SNAPSHOT_INVALIDATED')
        self.assertEqual(evidence['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertEqual(evidence['persistence_error']['failure_stage'],'SERIALIZE')
        self.assertEqual(evidence['first_failure']['reason_code'],'SOURCE_SHA_MISMATCH')
        self.restore_and_check()
        dest = self.out/'failed.json'
        self.assertEqual(self.view.persist_failure(dest)['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertFalse(dest.exists())
        (self.out/'review_only.json').write_text(json.dumps(self.view.export_evidence()))

    def test_partial_write_injected_never_published(self):
        self.invalidate()
        dest = self.out/'partial.json'
        with patch.object(core,'_write_evidence',lambda stream,raw:stream.write(raw[:10])):
            receipt = self.view.persist_failure(dest)
        self.assertEqual(receipt['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertEqual(receipt['persistence_error']['failure_stage'],'WRITE')
        self.assertFalse(dest.exists())
        self.assertFalse(list(self.out.iterdir()))
        self.restore_and_check()

    def test_delete_disk_failure_repeat_and_new_object(self):
        first = self.invalidate(None)['first_failure']
        missing = next(x for x in first['source_observations'] if x['dependency_role']=='DESCRIPTOR')
        self.assertEqual(missing['dependency_status'],'MISSING')
        self.assertIsNone(missing['actual_sha256'])
        receipt = self.view.persist_failure(self.out/'absent'/'blocked.json')
        self.assertEqual(receipt['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertEqual(self.invalidate(b'second')['first_failure'],first)
        receipt['first_failure'].clear()
        self.restore_and_check()
        fresh = self.read()
        self.assertFalse(fresh.source.invalidated)
        self.assertEqual(self.view.source.first_failure,first)
        self.assertEqual(fresh.source.digest,self.view.source.digest)
        self.assertIsNot(fresh.source,self.view.source)

    def test_injected_graph_includes_long_causes_context_cycles_and_diagnostics(self):
        outer = RuntimeError('original')
        for i in range(12):
            err = ValueError(str(i))
            err.__cause__ = outer
            outer = err
        outer.__context__ = OSError('independent')
        outer.__context__.__context__ = outer
        diag = RuntimeError('read fault')
        diag.__cause__ = KeyError('deep diagnostic')
        with patch.object(core,'_read_source_packet',side_effect=outer), \
             patch.object(core,'_failure_observations',side_effect=diag):
            first = self.invalidate()['first_failure']
        self.assertEqual(len(first['error_chain']),13)
        self.assertEqual(first['error_chain'][-1]['message'],'original')
        graph = first['cause_chain']
        self.assertEqual(graph[graph[0]['context']]['context'],0)
        d = first['diagnostic_error']['cause_chain']
        self.assertEqual(d[d[0]['cause']]['type'],'KeyError')
        self.assertEqual(first['failure_stage'],'SOURCE_RECHECK')
        self.assertEqual(self.view.persist_failure(self.out/'graph.json')['persistence_status'],'EVIDENCE_PERSISTED')

    def test_concurrent_export_waits_for_first_failure(self):
        entered, release, exporting = Event(), Event(), Event()
        original = core._encode_failure
        def paused(first):
            entered.set()
            if not release.wait(10):
                raise TimeoutError()
            return original(first)
        def export():
            exporting.set()
            return self.view.export_evidence()
        with patch.object(core,'_encode_failure',paused), ThreadPoolExecutor(2) as pool:
            check = pool.submit(self.invalidate)
            try:
                self.assertTrue(entered.wait(10))
                self.assertTrue(self.view.source.invalidated)
                snapshot = pool.submit(export)
                self.assertTrue(exporting.wait(10))
                self.assertFalse(snapshot.done())
            finally:
                release.set()
            self.assertEqual(snapshot.result()['first_failure'],check.result()['first_failure'])
            self.assertTrue(snapshot.result()['observed_invalidated'])

    def test_restart_rejects_old_export_and_requires_fresh_source(self):
        packet = self.view.export_evidence()
        self.invalidate()
        failed = self.view.persist_failure(self.out/'absent'/'first.json')
        self.assertEqual(failed['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        spec = self.out/'input.json'
        spec.write_text(json.dumps(dict(before=packet,after=self.view.export_evidence(),
            binding=self.binding,ref=asdict(self.descriptor_ref),paths=sys.path)))
        for phase in ('drift','restored'):
            if phase=='restored':
                self.restore_and_check()
            with self.subTest(phase=phase):
                cmd = [sys.executable,'-B','-X','utf8']+(['-O'] if sys.flags.optimize else [])+[
                    '-c',RESTART,str(spec),phase,CANDIDATE]
                run = subprocess.run(cmd,capture_output=True)
                (self.out/(phase+'.stdout')).write_bytes(run.stdout)
                (self.out/(phase+'.stderr')).write_bytes(run.stderr)
                (self.out/(phase+'.json')).write_text(json.dumps(dict(command=cmd,exit_code=run.returncode)))
                self.assertEqual(run.returncode,0,run.stderr)
                data = json.loads(run.stdout)
                self.assertNotEqual(data['pid'],os.getpid())
                self.assertEqual(data['replay_rejected'],4)
                self.assertEqual(data['fresh'],'SOURCE_SHA_MISMATCH' if phase=='drift' else 'EXPLICIT_REBUILD_ONLY')


RESTART = """
import os,sys,json
from unittest.mock import patch
spec=json.load(open(sys.argv[1]))
sys.path[:0]=spec['paths']
from ecommerce_visual.product_facts import core
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.repositories.product.reader import SourceRef
count=0
for key in ('before','after'):
    for f,arg in [(core.ProductFactValidator.validate,spec[key]),(core._verify_source,spec[key]['source'])]:
        try:f(arg)
        except core.ProductFactError as err:
            if err.code!='FACT_OBJECT_UNTRUSTED':raise
            count+=1
try:
    repo=ProductRepository.open(device_binding=spec['binding'],descriptor_ref=SourceRef(**spec['ref']))
    with patch.dict(core.PINS,{'repositories/product/repository.py':sys.argv[3]}):
        reader=core.ProductFactReader.open(repository=repo,device_binding=spec['binding'])
        reader.read('P',fields=(core.FactField('color','/color'),),expected_snapshot_id=repo.snapshot_id).verify_current()
    fresh='EXPLICIT_REBUILD_ONLY'
except Exception as err:
    fresh=err.code
print(json.dumps(dict(pid=os.getpid(),replay_rejected=count,fresh=fresh)))
"""
