"""R07. Retired identities, reused names and real links in synthetic local files."""
import gc
import json
import os
from pathlib import Path
import weakref

from test_product_repository import ProductFixture
import test_pc01_r06_sources as previous


class HistoryCases(ProductFixture):
    read = previous.FirstReadCases.read
    reader = previous.FirstReadCases.reader
    expect = previous.FirstReadCases.expect
    transient = previous.FirstReadCases.transient
    alternate = previous.FirstReadCases.alternate
    record = previous.FirstReadCases.record

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ.get('PC01_OUT', self.root)) / self._testMethodName
        self.out.mkdir()
        self.binding['roots']['RESOURCE_ROOT'] = str(self.root)
        self.build()
        self.desc = json.loads((self.root / 'descriptor.json').read_bytes())
        self.number = 0
        self.path = self.root / 'master_0.json'
        self.link = self.root / 'retained_A.json'
        os.link(self.path, self.link)
        self.assertTrue(self.path.samefile(self.link))

    def save_inputs(self):
        for p in self.root.glob('*'):
            if p.is_file():
                (self.out / p.name).write_bytes(p.read_bytes())

    def failure(self, repo):
        return self.expect('SOURCE_UNAVAILABLE', lambda: self.read(repo=repo))

    def replaced(self, release):
        # The path and bytes stay the same. The sibling link keeps A accessible.
        old = self.read()
        sibling = self.read(repo=self.alternate(self.link.name))
        copy = self.root / 'replacement.json'
        copy.write_bytes(self.path.read_bytes())
        self.assertFalse(copy.samefile(self.link))
        copy.replace(self.path)
        current = self.read()
        new_link = self.root / 'retained_B.json'
        os.link(self.path, new_link)
        self.assertEqual(old.source.digest, current.source.digest)
        ids = [v.export_evidence()['source_identities'][0] for v in (old, sibling, current)]
        self.assertEqual(ids[0]['file_id'], ids[1]['file_id'])
        self.assertNotEqual(ids[0]['file_id'], ids[2]['file_id'])
        self.assertEqual(ids[0]['source_ref'], ids[2]['source_ref'])
        fresh = self.repo()
        self.save_inputs()
        def deny():
            return self.transient(self.path, lambda: self.read(repo=fresh)).evidence
        first = deny()
        self.assertEqual([v.source.invalidated for v in (old, sibling, current)], [False,False,True])
        saved = current.source.first_failure
        if release:
            weak = weakref.ref(current.source)
            del current
            gc.collect()
            self.assertIsNone(weak())
        self.path.unlink()
        fault = self.failure(fresh)
        flags = [v.source.invalidated for v in (old, sibling)]
        self.record('ambiguous', dict(ids=ids, first=first, released=release, first_failure=saved,
                    error=fault.evidence, expected=[False,False], actual=flags,
                    views=[v.export_evidence() for v in (old,sibling)]))
        self.assertEqual(flags, [False,False])
        self.assertEqual(fault.evidence['source_identity_status'], 'UNVERIFIED')
        self.assertEqual(fault.evidence['matched_instances'], 0)
        sibling.verify_current()
        os.link(new_link, self.path)
        self.read(repo=fresh).verify_current()
        if not release:
            self.expect('FACT_SNAPSHOT_INVALIDATED', current.verify_current)
            self.assertEqual(saved, current.source.first_failure)
        sibling.verify_current()

    def test_A01_retired_B_does_not_select_A(self):
        self.replaced(False)

    def test_A01_released_B_still_disambiguates(self):
        self.replaced(True)

    def test_A01_unique_missing_revokes_live_peers_once(self):
        retired = self.read()
        fresh = self.repo()
        self.transient(self.path, lambda: self.read(repo=fresh))
        initial = retired.source.first_failure
        x = self.read()
        z = self.read(repo=self.alternate(self.link.name))
        separate = self.read(repo=self.alternate(self.link.name, 'RESOURCE_ROOT'))
        self.save_inputs()
        self.path.unlink()
        fault = self.failure(fresh)
        views = [retired,x,z,separate]
        flags = [v.source.invalidated for v in views]
        self.record('unique', dict(error=fault.evidence, initial=initial,
                    expected=[True,True,True,False], actual=flags,
                    views=[v.export_evidence() for v in views]))
        self.assertEqual(fault.evidence['matched_instances'], 2)
        self.assertEqual(fault.evidence['identity_basis'], 'FROZEN_DIRECTORY_ENTRY')
        self.assertEqual(flags, [True,True,True,False])
        os.link(self.link, self.path)
        self.read().verify_current()
        separate.verify_current()
        for name,v in zip(('retired','reader','peer'), views[:3]):
            with self.subTest(snapshot=name):
                self.expect('FACT_SNAPSHOT_INVALIDATED', v.verify_current)
        self.assertEqual(initial, retired.source.first_failure)

    def test_A01_retired_only_never_repeated(self):
        x = self.read()
        fresh = self.repo()
        self.save_inputs()
        self.path.unlink()
        first = self.failure(fresh)
        reason = x.source.first_failure
        second = self.failure(fresh)
        counts = [e.evidence['matched_instances'] for e in (first,second)]
        self.record('repeated', dict(expected=[1,0],actual=counts,first=first.evidence,
                    second=second.evidence,view=x.export_evidence()))
        self.assertEqual(counts,[1,0])
        self.assertEqual(reason,x.source.first_failure)
        self.assertEqual(second.evidence['identity_basis'],'FROZEN_DIRECTORY_ENTRY')
