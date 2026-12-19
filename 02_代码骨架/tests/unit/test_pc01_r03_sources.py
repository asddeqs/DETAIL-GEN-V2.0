"""R03 safety cases. All changes are confined to temporary synthetic roots."""
import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from ecommerce_visual.product_facts import core
from test_product_repository import ProductFixture
import test_product_fact_core as legacy


class SourceCases(ProductFixture):
    read = legacy.ProductFactCoreTests.read
    reader = legacy.ProductFactCoreTests.reader
    expect = legacy.ProductFactCoreTests.fail

    def setUp(self):
        import tempfile
        super().setUp()
        # Keep link tests on the same volume in two independent sibling trees.
        if self._testMethodName.startswith('test_A01_native_'):
            root = Path(os.environ['PC01_EVIDENCE_ROOT']).parent
            fixture = tempfile.TemporaryDirectory(dir=root)
            self.addCleanup(fixture.cleanup)
            self.root = Path(fixture.name)
            self.binding['roots']['PRODUCT_ROOT'] = str(self.root)
        self.out = Path(os.environ['PC01_EVIDENCE_ROOT'])/self._testMethodName
        self.out.mkdir()
        self.build()
        self.file = self.root/'master_0.json'
        self.raw = self.file.read_bytes()

    def record(self, name, data):
        (self.out/name).write_text(json.dumps(data, ensure_ascii=True, indent=2), encoding='utf-8')

    def invalidate(self, view):
        self.file.unlink()
        self.expect('FACT_SNAPSHOT_INVALIDATED',view.verify_current)

    def test_A01_deleted_source(self):
        view = self.read()
        path = self.root/'descriptor.json'
        path.unlink()
        self.expect('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        report = view.persist_failure(path)
        self.record('result.json',dict(receipt=report,source_exists=path.exists()))
        self.assertFalse(path.exists())
        self.assertEqual(report['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertEqual(report['persistence_error']['failure_stage'],'PATH_ISOLATION')
        self.assertTrue(view.source.invalidated)

    def test_A01_normalized_relative_escape_and_existing_targets(self):
        view = self.read()
        self.invalidate(view)
        before = view.source.first_failure
        for path in (self.root, self.file, self.root/'other.json',
                     self.out/'..'/'..'/'elsewhere.json', Path('relative.json'),
                     Path(os.path.relpath(self.file)), self.out/'..'/'alias.json'):
            with self.subTest(path=str(path)):
                self.assertEqual(view.persist_failure(path)['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertFalse(self.file.exists())
        dest = self.out/'saved.json'
        self.assertEqual(view.persist_failure(dest)['persistence_status'],'EVIDENCE_PERSISTED')
        self.assertEqual(view.persist_failure(dest)['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertEqual(json.loads(dest.read_bytes()),before)

    def test_A01_overlapping_roots_and_changed_environment(self):
        for root in (self.root, self.root.parent, self.root/'child'):
            with self.subTest(root=str(root)), patch.dict(os.environ,PC01_EVIDENCE_ROOT=str(root)):
                (self.root/'child').mkdir(exist_ok=True)
                view = self.read()
                self.invalidate(view)
                report = view.persist_failure(root/'must_not_create.json')
                self.assertEqual(report['persistence_status'],'EVIDENCE_PERSIST_FAILED')
                self.assertFalse((root/'must_not_create.json').exists())
                self.file.write_bytes(self.raw)
        view = self.read()
        self.invalidate(view)
        with patch.dict(os.environ,PC01_EVIDENCE_ROOT=str(self.root)):
            self.assertEqual(view.persist_failure(self.file)['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertFalse(self.file.exists())

    def check_link(self, link):
        view = self.read()
        self.invalidate(view)
        report = view.persist_failure(link/self.file.name)
        self.assertEqual(report['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertFalse(self.file.exists())
        self.assertEqual(view.persist_failure(self.out/'independent.json')['persistence_status'],'EVIDENCE_PERSISTED')

    def test_A01_native_directory_symlink(self):
        link = self.out/'alias'
        try:
            link.symlink_to(self.root,target_is_directory=True)
        except OSError as err:
            if getattr(err,'winerror',None)==1314:
                self.skipTest(str(err))
            raise
        try:
            self.check_link(link)
        finally:
            link.unlink()

    def test_A01_native_junction(self):
        if os.name!='nt':
            self.skipTest('Windows junction')
        import _winapi
        link = self.out/'junction'
        _winapi.CreateJunction(str(self.root),str(link))
        try:
            self.assertTrue(link.is_junction())
            self.check_link(link)
        finally:
            if link.is_junction():
                link.rmdir()

    def test_A01_swap_before_publish_injected(self):
        view = self.read()
        self.invalidate(view)
        dest = self.out/'saved.json'
        original = core._write_evidence
        def collide(stream, data):
            dest.write_bytes(b'keep')
            return original(stream,data)
        with patch.object(core,'_write_evidence',collide):
            self.assertEqual(view.persist_failure(dest)['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertEqual(dest.read_bytes(),b'keep')

    def test_A02_stat_permission_summary(self):
        view = self.read()
        original = Path.stat
        def deny(path, *args, **kw):
            if path == self.file and kw.get('follow_symlinks',True):
                raise PermissionError('injected stat denial')
            return original(path,*args,**kw)
        with patch.object(Path,'stat',deny):
            self.expect('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        first = view.source.first_failure
        self.record('stat.json',first)
        obs = next(x for x in first['source_observations'] if 'MASTER' in x['source_role'])
        self.assertEqual(obs['dependency_status'],'READ_ERROR')
        error = obs['diagnostic_error']
        self.assertEqual(error['chain_status'],'UNAVAILABLE')
        self.assertEqual(error['failure_stage'],'STAT')
        self.assertIn('injected stat denial',error['message'])
        self.assertNotIn('cause_chain',error)
        self.assertNotIn('type',error)

    def test_A02_actual_exception_vs_summary(self):
        view = self.read()
        self.file.unlink()
        def deny(*args):
            try:
                raise ValueError('another context')
            except ValueError:
                raise PermissionError('read denied') from OSError('inner cause')
        with patch.object(core,'resolve_path',side_effect=deny):
            self.expect('FACT_SNAPSHOT_INVALIDATED',view.verify_current)
        first = view.source.first_failure
        self.record('actual.json',first)
        d = first['source_observations'][0]['diagnostic_error']
        self.assertEqual(d['chain_status'],'AVAILABLE')
        graph = d['cause_chain']
        self.assertEqual(graph[graph[0]['cause']]['message'],'inner cause')
        self.assertEqual(graph[graph[0]['context']]['message'],'another context')

    def test_A03_sibling_revoked_after_restore(self):
        first, other = self.read(), self.read()
        self.assertEqual(first.source.digest,other.source.digest)
        self.invalidate(first)
        self.file.write_bytes(self.raw)
        self.record('sibling.json',other.export_evidence())
        self.expect('FACT_SNAPSHOT_INVALIDATED',other.verify_current)
        self.assertEqual(first.source.first_failure,other.source.first_failure)
        rebuilt = self.read()
        self.assertEqual(rebuilt.source.digest,first.source.digest)
        self.assertFalse(rebuilt.source.invalidated)
        self.expect('FACT_SNAPSHOT_INVALIDATED',other.facts[0].verify_current)

    def test_A03_changed_version_and_unrelated_product(self):
        self.build([dict(id='P'),dict(id='Q')])
        reader,repo = self.reader()
        def read_q():
            return reader.read('Q',fields=(core.FactField('color','/color'),),
                               expected_snapshot_id=repo.snapshot_id)
        old, peer, q = self.read(repo=repo), self.read(repo=repo), read_q()
        self.invalidate(old)
        self.assertTrue(peer.source.invalidated)
        self.assertFalse(q.source.invalidated)
        q.verify_current()
        self.file.write_bytes(self.raw)
        self.build([dict(id='P',payload=dict(id='P',version='R1',color='blue'))])
        replacement = self.read()
        self.assertNotEqual(replacement.source.digest, old.source.digest)
        self.expect('FACT_SNAPSHOT_INVALIDATED',peer.verify_current)
        replacement.verify_current()

    def test_A03_shared_master_distinct_scope_concurrent(self):
        first = self.read()
        peer = self.read(task_scope=self.task)
        self.assertNotEqual(first.source.digest,peer.source.digest)
        self.file.write_bytes(b'drift')
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(v.verify_current) for v in (first,peer)]
            for future in futures:
                self.expect('FACT_SNAPSHOT_INVALIDATED',future.result)
        self.file.write_bytes(self.raw)
        for v in (first,peer):
            self.assertTrue(v.source.invalidated)
            self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
            self.assertEqual(v.source.first_failure['source_snapshot_id'],v.source.digest)

    def test_A03_same_sha_different_root(self):
        first = self.read()
        import tempfile
        with tempfile.TemporaryDirectory() as name:
            with patch.object(self,'root',Path(name)), patch.dict(self.binding['roots'],PRODUCT_ROOT=name):
                self.build()
                other = self.read()
            self.invalidate(first)
            other.verify_current()
            self.assertFalse(other.source.invalidated)

    def test_A03_reader_detects_before_existing_view(self):
        old = self.read()
        self.file.unlink()
        self.expect('SOURCE_UNAVAILABLE',self.read)
        self.file.write_bytes(self.raw)
        self.expect('FACT_SNAPSHOT_INVALIDATED',old.verify_current)


    def test_A03_new_version_is_not_revoked_with_old(self):
        old, sibling = self.read(), self.read()
        ref = self.ref
        def versioned(name, value, version='R1'):
            return ref(name,value,'R2' if name=='master_0.json' else version)
        with patch.object(self,'ref',side_effect=versioned):
            self.build([dict(id='P',payload=dict(id='P',version='R2',color='black'))])
        fresh = self.read()
        self.expect('FACT_SNAPSHOT_INVALIDATED',old.verify_current)
        self.assertTrue(sibling.source.invalidated)
        self.assertFalse(fresh.source.invalidated)
        fresh.verify_current()

    def test_A01_reparse_marker_injected(self):
        view = self.read()
        self.invalidate(view)
        stat = Path.lstat
        from types import SimpleNamespace
        def reparse(path):
            return SimpleNamespace(st_file_attributes=0x400) if path==self.out else stat(path)
        dest = self.out/'denied.json'
        with patch.object(Path,'lstat',reparse):
            report = view.persist_failure(dest)
        self.assertFalse(dest.exists())
        self.assertEqual(report['persistence_error']['failure_stage'],'PATH_ISOLATION')

    def test_A01_binding_missing_or_replaced(self):
        with patch.dict(os.environ,PC01_EVIDENCE_ROOT=''):
            view = self.read()
        self.invalidate(view)
        self.assertEqual(view.persist_failure(self.out/'no_binding.json')['persistence_status'],
                         'EVIDENCE_PERSIST_FAILED')
        self.file.write_bytes(self.raw)
        folder = self.out/'logs'
        folder.mkdir()
        with patch.dict(os.environ,PC01_EVIDENCE_ROOT=str(folder)):
            view = self.read()
        self.invalidate(view)
        folder.rename(self.out/'previous')
        folder.mkdir()
        self.assertEqual(view.persist_failure(folder/'new.json')['persistence_status'],
                         'EVIDENCE_PERSIST_FAILED')
        self.assertFalse((folder/'new.json').exists())
