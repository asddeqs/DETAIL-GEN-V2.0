"""R08. Physical NTFS file identities; only the transient open error is injected."""
from dataclasses import asdict
import gc
import json
import os
from pathlib import Path
import tempfile
import weakref
from unittest.mock import patch

from test_product_repository import ProductFixture
import test_pc01_r06_sources as previous


class PhysicalCases(ProductFixture):
    read = previous.FirstReadCases.read
    reader = previous.FirstReadCases.reader
    expect = previous.FirstReadCases.expect
    transient = previous.FirstReadCases.transient
    alternate = previous.FirstReadCases.alternate
    record = previous.FirstReadCases.record

    def setUp(self):
        super().setUp()
        target = os.environ.get('PC01_OUT')
        if not target:
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            target = tmp.name
        self.out = Path(target)/self._testMethodName
        self.out.mkdir()
        env = patch.dict(os.environ, {'PC01_EVIDENCE_ROOT':str(self.out)})
        env.start()
        self.addCleanup(env.stop)
        self.binding['roots']['RESOURCE_ROOT'] = str(self.root)
        self.build()
        self.number = 0
        self.desc = json.loads((self.root/'descriptor.json').read_bytes())
        self.p = self.root/'master_0.json'
        self.q = self.root/'live_A.json'
        self.r = self.root/'live_B.json'
        os.link(self.p,self.q)
        self.r.write_bytes(self.p.read_bytes())
        self.assertTrue(self.p.samefile(self.q))
        self.assertFalse(self.r.samefile(self.q))
        self.assertEqual(self.q.read_bytes(),self.r.read_bytes())

    def save_inputs(self):
        for f in self.root.glob('*'):
            if f.is_file():
                (self.out/f.name).write_bytes(f.read_bytes())

    def identity(self, v):
        return v.export_evidence()['source_identities']

    def relink(self, target):
        if self.p.exists():
            self.p.unlink()
        os.link(target,self.p)
        self.assertTrue(target.samefile(self.p))

    def failed_owner(self, register, restore=False):
        old = self.read()
        sibling = self.read(repo=self.alternate(self.q.name))
        separate = self.read(repo=self.alternate(self.r.name,'RESOURCE_ROOT'))
        b = self.read(repo=self.alternate(self.r.name)) if register else None
        fresh = self.repo()
        before = [self.identity(v)[0] for v in (old,sibling,separate)]
        self.assertEqual(before[0]['file_id'],before[1]['file_id'])
        self.assertNotEqual(before[0]['file_id'],before[2]['file_id'])
        self.assertEqual(len({v['source_ref']['sha256'] for v in before}),1)
        self.relink(self.r)
        self.save_inputs()
        first = self.transient(self.p,lambda:self.read(repo=fresh))
        self.assertEqual(first.evidence['identity_basis'],'PHYSICAL_FILE')
        self.assertEqual(first.evidence['source_status'],'UNVERIFIED')
        self.assertEqual(first.evidence['matched_instances'],int(register))
        observed = first.evidence['observed_identity']
        self.assertEqual(observed['source_ref'],before[0]['source_ref'])
        self.assertEqual(observed['file_id'],str(self.p.stat().st_ino))
        self.assertEqual(observed['file_id'],before[2]['file_id'])
        self.assertNotEqual(observed['source_ref']['root'],before[2]['source_ref']['root'])
        self.assertFalse(any(v.source.invalidated for v in (old,sibling,separate)))
        retired = None
        if register:
            self.assertTrue(b.source.invalidated)
            retired = b.export_evidence()
            self.assertEqual(retired['source_identities'][0]['file_id'],str(self.p.stat().st_ino))
            self.expect('FACT_SNAPSHOT_INVALIDATED',b.verify_current)
            if not restore:
                weak = weakref.ref(b.source)
                del b
                gc.collect()
                self.assertIsNone(weak())
        self.p.unlink()
        second = self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=fresh))
        flags = [v.source.invalidated for v in (old,sibling,separate)]
        self.record('history',dict(first=first.evidence,second=second.evidence,retired=retired,
                     initial=before,registered=register,kept=restore,expected=[False]*3,actual=flags,
                     views=[v.export_evidence() for v in (old,sibling,separate)]))
        self.assertEqual(flags,[False]*3)
        self.assertEqual(second.evidence['matched_instances'],0)
        self.assertEqual(second.evidence['source_identity_status'],'UNVERIFIED')
        sibling.verify_current()
        separate.verify_current()
        self.relink(self.r)
        self.read(repo=fresh).verify_current()
        sibling.verify_current()
        if register and restore:
            self.expect('FACT_SNAPSHOT_INVALIDATED',b.verify_current)
            self.assertEqual(b.source.first_failure,retired['first_failure'])
        self.p.unlink()
        repeat = self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=fresh))
        self.assertEqual(repeat.evidence['source_identity_status'],'UNVERIFIED')
        sibling.verify_current()

    def test_A01_moved_B_denied_then_missing(self):
        self.failed_owner(True)

    def test_A01_unissued_B_still_ambiguous(self):
        self.failed_owner(False)

    def test_A01_restored_B_does_not_revive(self):
        self.failed_owner(True,restore=True)

    def test_A01_proven_alias_unique_and_repeated(self):
        sibling = self.read(repo=self.alternate(self.q.name))
        fresh = self.repo()
        first = self.transient(self.p,lambda:self.read(repo=fresh))
        saved = sibling.source.first_failure
        self.assertTrue(sibling.source.invalidated)
        new = self.read(repo=self.alternate(self.q.name))
        other = self.read(repo=self.alternate(self.r.name))
        self.save_inputs()
        self.p.unlink()
        second = self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=fresh))
        flags = [v.source.invalidated for v in (sibling,new,other)]
        self.record('unique',dict(first=first.evidence,second=second.evidence,expected=[True,True,False],
                    actual=flags,views=[v.export_evidence() for v in (sibling,new,other)]))
        self.assertEqual(flags,[True,True,False])
        self.assertEqual(second.evidence['matched_instances'],1)
        self.assertEqual(sibling.source.first_failure,saved)
        other.verify_current()

    def shared(self, reverse):
        a = self.read()
        self.relink(self.r)
        b = self.read()
        self.assertEqual(a.source.digest,b.source.digest)
        identities = [self.identity(v) for v in (a,b)]
        self.assertNotEqual(identities[0][0]['file_id'],identities[1][0]['file_id'])
        self.assertEqual(identities[0][0]['source_ref'],identities[1][0]['source_ref'])
        self.assertEqual(identities[0][1:],identities[1][1:])
        self.save_inputs()
        if reverse:
            self.relink(self.q)
        trigger = a if reverse else b
        descriptor = self.root/'descriptor.json'
        data = descriptor.read_bytes()
        descriptor.unlink()
        self.expect('FACT_SNAPSHOT_INVALIDATED',trigger.verify_current)
        self.assertTrue(a.source.invalidated and b.source.invalidated)
        first = [v.source.first_failure for v in (a,b)]
        on_disk = []
        for label,v in zip(('A','B'),(a,b)):
            dest = self.out/(label+'_first.json')
            receipt = v.persist_failure(dest)
            self.assertEqual(receipt['persistence_status'],'EVIDENCE_PERSISTED')
            on_disk.append(json.loads(dest.read_bytes()))
        self.assertEqual(first,on_disk)
        physical = [i[0]['file_id'] for i in identities]
        observed = [x['source_identities'][0]['file_id'] for x in on_disk]
        self.record('shared',dict(trigger='A' if reverse else 'B',source_digest=a.source.digest,
                   expected=physical,actual=observed,identities=identities,first=first))
        self.assertEqual(physical,observed)
        self.assertNotEqual(first[0]['failure_id'],first[1]['failure_id'])
        for index,x in enumerate(first):
            self.assertEqual(x['source_identities'],identities[index])
            self.assertEqual(x['first_source_error']['matched_instances'],2)
            self.assertEqual(x['first_source_error']['source_ref'],asdict(self.descriptor_ref))
        descriptor.write_bytes(data)
        fresh = self.read()
        fresh.verify_current()
        for index,v in enumerate((a,b)):
            with self.subTest(old=index):
                self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
                self.assertEqual(v.source.first_failure,first[index])
        descriptor.unlink()
        self.expect('FACT_SNAPSHOT_INVALIDATED',fresh.verify_current)
        descriptor.write_bytes(data)
        self.read().verify_current()
        self.assertEqual([v.source.first_failure for v in (a,b)],first)

    def test_A02_shared_descriptor_B_first(self):
        self.shared(False)

    def test_A02_shared_descriptor_A_first(self):
        self.shared(True)
