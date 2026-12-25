"""R04 source isolation, using real pinned P1/P2 with local synthetic files only."""
from dataclasses import asdict
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ecommerce_visual.product_facts import core
from ecommerce_visual.repositories.product.repository import ProductRepository
from test_product_repository import ProductFixture
import test_product_fact_core as legacy


class IdentityCases(ProductFixture):
    read = legacy.ProductFactCoreTests.read
    reader = legacy.ProductFactCoreTests.reader
    expect = legacy.ProductFactCoreTests.fail

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ['PC01_OUT'])/self._testMethodName
        self.out.mkdir()
        self.build()
        self.file = self.root/'master_0.json'
        self.raw = self.file.read_bytes()
        second = TemporaryDirectory()
        self.addCleanup(second.cleanup)
        self.other = Path(second.name)
        self.other_binding = dict(self.binding,roots={'PRODUCT_ROOT':second.name})
        for f in self.root.iterdir():
            (self.other/f.name).write_bytes(f.read_bytes())

    def save(self, name, value):
        (self.out/name).write_text(json.dumps(value,ensure_ascii=True,indent=2),encoding='utf8')

    def open_bound(self,binding,descriptor=None):
        repo = ProductRepository.open(descriptor_ref=descriptor or self.descriptor_ref,
                                      device_binding=binding)
        reader = core.ProductFactReader.open(repository=repo,device_binding=binding)
        return reader,repo

    def use(self,pair):
        reader,repo = pair
        return reader.read('P',fields=(core.FactField('color','/color'),),
                           expected_snapshot_id=repo.snapshot_id)

    def test_A01_mismatched_repository_and_reader(self):
        self.assertEqual(self.raw,(self.other/self.file.name).read_bytes())
        repo = self.repo()
        with patch.dict(os.environ,PC01_EVIDENCE_ROOT=str(self.root)):
            self.expect('SOURCE_BINDING_MISMATCH',lambda:core.ProductFactReader.open(
                repository=repo,device_binding=self.other_binding))

    def test_A01_same_roots_different_device(self):
        repo = self.repo()
        self.expect('SOURCE_BINDING_MISMATCH',lambda:core.ProductFactReader.open(
            repository=repo,device_binding=dict(self.binding,device_id='OTHER')))

    def test_A01_live_sources_protected_in_both_orders(self):
        for late in (False,True):
            with self.subTest(late=late):
                if late:
                    protected,writer=self.other,self.root
                    wb,pb=self.binding,self.other_binding
                else:
                    protected,writer=self.root,self.other
                    wb,pb=self.other_binding,self.binding
                    live=self.open_bound(pb)
                with patch.dict(os.environ,PC01_EVIDENCE_ROOT=str(protected)):
                    v=self.use(self.open_bound(wb))
                if late:
                    live=self.open_bound(pb)
                self.use(live).verify_current()
                target=protected/self.file.name
                source=writer/self.file.name
                source.unlink()
                target.unlink()
                try:
                    self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
                    receipt=v.persist_failure(target)
                    self.save(str(late)+'.json',dict(status=receipt['persistence_status'],
                                                     source_recreated=target.exists()))
                    self.assertFalse(target.exists())
                    self.assertEqual(receipt['persistence_status'],'EVIDENCE_PERSIST_FAILED')
                finally:
                    source.write_bytes(self.raw)
                    target.write_bytes(self.raw)

    def test_A01_source_outlives_reader_and_independent_export(self):
        live=self.read()
        with patch.dict(os.environ,PC01_EVIDENCE_ROOT=str(self.root)):
            v=self.use(self.open_bound(self.other_binding))
        independent=self.use(self.open_bound(self.other_binding))
        (self.other/self.file.name).unlink()
        self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
        self.assertEqual(v.persist_failure(self.root/'missing.json')['persistence_status'],
                         'EVIDENCE_PERSIST_FAILED')
        self.assertFalse((self.root/'missing.json').exists())
        self.assertEqual(independent.persist_failure(self.out/'first.json')['persistence_status'],
                         'EVIDENCE_PERSISTED')
        live.verify_current()

    def test_A02_first_stat_only(self):
        v=self.read()
        original=Path.stat
        denied=[]
        def transient(path,*args,**kwargs):
            if (path==self.file and not denied and kwargs.get('follow_symlinks',True)
                    and sys._getframe(1).f_code is core.resolve_path.__code__):
                denied.append(str(path))
                raise PermissionError('first stat denial only')
            return original(path,*args,**kwargs)
        with patch.object(Path,'stat',transient):
            self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
        first=v.source.first_failure
        self.save('transient.json',first)
        self.assertEqual(len(denied),1)
        self.assertTrue(all(x['dependency_status']=='PRESENT_MATCH'
                            for x in first['source_observations']))
        fault=first['first_source_error']
        self.assertEqual(fault['failure_stage'],'STAT')
        self.assertEqual(fault['type'],'SourceReadError')
        self.assertEqual(fault['chain_status'],'UNAVAILABLE')
        self.assertEqual(fault['upstream_type'],'UNAVAILABLE')
        self.assertEqual(fault['raw_summary'],{'code':'PATH_UNREACHABLE',
                                               'message':'first stat denial only'})
        self.assertEqual(fault['source_ref'],asdict(self.master_refs[self.file.name]))
        self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
        self.assertEqual(v.source.first_failure,first)
        self.assertEqual(v.persist_failure(self.out/'saved.json')['persistence_status'],
                         'EVIDENCE_PERSISTED')
        self.assertEqual(json.loads((self.out/'saved.json').read_bytes()),first)
        self.read().verify_current()

    def test_A02_io_error_with_native_cause(self):
        v=self.read()
        original=Path.open
        denied=[]
        def transient(path,*args,**kwargs):
            if path==self.file and not denied:
                denied.append(True)
                raise PermissionError('read once')
            return original(path,*args,**kwargs)
        with patch.object(Path,'open',transient):
            self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
        first=v.source.first_failure
        self.save('io.json',first)
        self.assertEqual(first['first_source_error']['chain_status'],'AVAILABLE')
        self.assertTrue(any(e['type']=='PermissionError' and e['message']=='read once'
                            for e in first['cause_chain']))

    def test_A03_first_failed_read_in_another_repository(self):
        a,b,c=[self.open_bound(dict(self.binding,device_id=name)) for name in ('ONE','TWO','THREE')]
        self.assertEqual(len({p[1].snapshot_id for p in (a,b,c)}),3)
        v,w=self.use(a),self.use(b)
        self.file.unlink()
        self.expect('SOURCE_UNAVAILABLE',lambda:self.use(c))
        self.file.write_bytes(self.raw)
        self.save('after_restore.json',[x.export_evidence() for x in (v,w)])
        for x in (v,w):
            self.assertTrue(x.source.invalidated)
            self.expect('FACT_SNAPSHOT_INVALIDATED',x.verify_current)
        self.use(c).verify_current()
        self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)

    def test_A03_same_binding_new_descriptor_sha_drift(self):
        first=self.read()
        ref=self.ref('second.json',(self.root/'descriptor.json').read_bytes(),self.descriptor_ref.version)
        second=self.open_bound(self.binding,ref)
        self.file.write_bytes(b'changed')
        self.expect('SOURCE_SHA_MISMATCH',lambda:self.use(second))
        self.file.write_bytes(self.raw)
        self.expect('FACT_SNAPSHOT_INVALIDATED',first.verify_current)
        self.use(second).verify_current()

    def test_A04_mixed_same_relative_name_only_actual_failure(self):
        # The descriptor is PRODUCT_ROOT/descriptor.json. The selected master
        # is RESOURCE_ROOT/descriptor.json. The peer uses an independent index.
        self.binding['roots']['RESOURCE_ROOT']=str(self.other)
        master=self.other/'descriptor.json'
        master.write_bytes(self.raw)
        value=json.loads((self.root/'descriptor.json').read_bytes())
        value['masters'][0]['source'].update(root='RESOURCE_ROOT',relative_path=master.name)
        self.descriptor_ref=self.ref('descriptor.json',value,self.descriptor_ref.version)
        second=dict(value,index=dict(value['index'],relative_path='independent.csv'))
        self.ref('independent.csv',(self.root/'index.csv').read_bytes())
        second_ref=self.ref('independent.json',second,self.descriptor_ref.version)
        trigger=self.read()
        unaffected=self.use(self.open_bound(self.binding,second_ref))
        (self.root/'descriptor.json').unlink()
        self.expect('FACT_SNAPSHOT_INVALIDATED',trigger.verify_current)
        self.save('same_name.json',dict(trigger=trigger.source.first_failure,
                                        peer_invalid=unaffected.source.invalidated))
        self.assertFalse(unaffected.source.invalidated)
        unaffected.verify_current()
        self.assertEqual(trigger.source.first_failure['first_source_error']['source_ref']['root'],
                         'PRODUCT_ROOT')

    def test_A04_separate_roots_equal_and_different_bytes(self):
        for same in (True,False):
            with self.subTest(same=same):
                if not same:
                    self.build([dict(id='P',color='blue')])
                a=self.read()
                with patch.object(self,'root',self.other),patch.object(self,'binding',self.other_binding):
                    self.build()
                    b=self.read()
                self.assertEqual(a.source.original_bytes()==b.source.original_bytes(),same)
                self.file.unlink()
                self.expect('FACT_SNAPSHOT_INVALIDATED',a.verify_current)
                self.assertFalse(b.source.invalidated)
                b.verify_current()
                self.file.write_bytes(self.raw)

    def test_A02_native_stat_before_path_resolution(self):
        v=self.read()
        original=Path.stat
        denied=[]
        def once(path,*args,**kwargs):
            if path==self.file and not denied and kwargs.get('follow_symlinks',True):
                denied.append(True)
                raise PermissionError('transient native stat')
            return original(path,*args,**kwargs)
        with patch.object(Path,'stat',once):
            self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
        first=v.source.first_failure
        self.save('native-stat.json',first)
        fault=first['first_source_error']
        self.assertEqual(fault['type'],'PermissionError')
        self.assertEqual(fault['message'],'transient native stat')
        self.assertEqual(fault['failure_stage'],'STAT')
        self.assertEqual(fault['chain_status'],'AVAILABLE')
        self.assertEqual(fault['source_ref'],asdict(self.master_refs[self.file.name]))
        self.assertTrue(all(x['dependency_status']=='PRESENT_MATCH'
                            for x in first['source_observations']))

    def test_A04_same_file_different_logical_root(self):
        # Same actual location and bytes, but distinct logical identities.
        self.binding['roots']['RESOURCE_ROOT']=str(self.root)
        one=self.read()
        value=json.loads((self.root/'descriptor.json').read_bytes())
        value['masters'][0]['source']['root']='RESOURCE_ROOT'
        alt=self.ref('alternate.json',value,self.descriptor_ref.version)
        two=self.use(self.open_bound(self.binding,alt))
        self.file.write_bytes(b'drift')
        self.expect('FACT_SNAPSHOT_INVALIDATED',one.verify_current)
        self.file.write_bytes(self.raw)
        self.assertFalse(two.source.invalidated)
        two.verify_current()
        self.expect('FACT_SNAPSHOT_INVALIDATED',one.verify_current)

    def test_A01_late_source_registration_after_writer_open(self):
        with patch.dict(os.environ,PC01_EVIDENCE_ROOT=str(self.other)):
            writer=self.read()
        later=self.open_bound(self.other_binding)
        self.file.unlink()
        self.expect('FACT_SNAPSHOT_INVALIDATED',writer.verify_current)
        path=self.other/'must_not_write.json'
        self.assertEqual(writer.persist_failure(path)['persistence_status'],'EVIDENCE_PERSIST_FAILED')
        self.assertFalse(path.exists())
        self.use(later).verify_current()
