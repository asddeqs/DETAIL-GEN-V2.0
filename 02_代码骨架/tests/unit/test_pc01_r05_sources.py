"""R05 logical/physical identity and selection on local synthetic P1/P2 files."""
import ctypes
from dataclasses import asdict
import json
import os
from pathlib import Path
from unittest.mock import patch

from ecommerce_visual.product_facts import core
from ecommerce_visual.repositories.product.repository import ProductRepository
from test_product_repository import ProductFixture
import test_product_fact_core as legacy


class SourceCases(ProductFixture):
    read = legacy.ProductFactCoreTests.read
    reader = legacy.ProductFactCoreTests.reader
    expect = legacy.ProductFactCoreTests.fail
    long_name = 'Long_Master_Filename_Synthetic.json'

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ.get('PC01_OUT',self.root))/self._testMethodName
        self.out.mkdir()
        self.build([dict(id='P',file=self.long_name),dict(id='Q')])
        self.path = self.root/self.long_name
        self.raw = self.path.read_bytes()

    def save(self, name, data):
        (self.out/name).write_text(json.dumps(data,indent=2),encoding='utf8')

    def open_alias(self, name, root='PRODUCT_ROOT'):
        desc = json.loads((self.root/'descriptor.json').read_bytes())
        desc['masters'][0]['source'].update(relative_path=name,root=root)
        self.binding['roots'][root] = str(self.root)
        ref = self.ref('other_descriptor.json',desc,self.descriptor_ref.version)
        return ProductRepository.open(descriptor_ref=ref,device_binding=self.binding)

    def short_name(self):
        if os.name != 'nt':
            self.skipTest('Windows 8.3 alias required')
        buf = ctypes.create_unicode_buffer(4096)
        n = ctypes.windll.kernel32.GetShortPathNameW(str(self.path),buf,len(buf))
        self.assertTrue(0 < n < len(buf))
        short = Path(buf.value).name
        if short.lower() == self.long_name.lower():
            self.skipTest('No distinct native short name on this volume')
        self.assertTrue(self.path.samefile(self.root/short))
        return short

    def revoke_aliases(self, name, *, remove=False):
        other = self.open_alias(name)
        first = self.read()
        peer = self.read(repo=other)
        self.assertNotEqual(first.source.digest,peer.source.digest)
        if remove:
            self.path.unlink()
        else:
            self.path.write_bytes(b'drift')
        self.expect('FACT_SNAPSHOT_INVALIDATED',first.verify_current)
        self.path.write_bytes(self.raw)
        self.save('aliases.json',dict(long=self.long_name,alias=name,
                  original=first.export_evidence(),peer=peer.export_evidence()))
        self.assertTrue(peer.source.invalidated,'equivalent peer survived restoration')
        self.expect('FACT_SNAPSHOT_INVALIDATED',peer.verify_current)
        self.read(repo=other).verify_current()
        self.expect('FACT_SNAPSHOT_INVALIDATED',first.verify_current)

    def test_A01_ntfs_short(self):
        self.revoke_aliases(self.short_name(),remove=True)

    def test_A01_samefile(self):
        linked = self.root/'linked.json'
        os.link(self.path,linked)
        self.assertTrue(self.path.samefile(linked))
        self.revoke_aliases(linked.name)

    def product(self, repo, pid):
        reader,repo = self.reader(repo)
        return reader.read(pid,fields=(core.FactField('color','/color'),),
                           expected_snapshot_id=repo.snapshot_id)

    def test_A02_xyz(self):
        token = self.selection([])
        x = self.read(repo=self.repo(selection_ref=token))
        y = self.read()
        z = self.product(self.repo(selection_ref=token),'Q')
        selection = self.root/token.relative_path
        raw = selection.read_bytes()
        selection.unlink()
        self.expect('FACT_SNAPSHOT_INVALIDATED',x.verify_current)
        selection.write_bytes(raw)
        self.save('xyz.json',[v.export_evidence() for v in (x,y,z)])
        self.assertEqual([v.source.invalidated for v in (x,y,z)],[True,False,True])
        y.verify_current()
        self.expect('FACT_SNAPSHOT_INVALIDATED',z.verify_current)
        self.read(repo=self.repo(selection_ref=token)).verify_current()
        self.expect('FACT_SNAPSHOT_INVALIDATED',x.verify_current)

    def test_A01_first_read_short_after_delete(self):
        alias = self.open_alias(self.short_name())
        old = self.read()
        self.path.unlink()
        self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=alias))
        self.path.write_bytes(self.raw)
        self.assertTrue(old.source.invalidated)
        self.expect('FACT_SNAPSHOT_INVALIDATED',old.verify_current)
        self.read(repo=alias).verify_current()

    def test_A01_reverse_drift_and_identity_evidence(self):
        name = self.short_name()
        via_short = self.read(repo=self.open_alias(name))
        via_long = self.read()
        q = self.product(self.repo(),'Q')
        self.path.write_bytes(b'changed')
        self.expect('FACT_SNAPSHOT_INVALIDATED',via_short.verify_current)
        self.path.write_bytes(self.raw)
        self.expect('FACT_SNAPSHOT_INVALIDATED',via_long.verify_current)
        q.verify_current()
        rows = [v.source.first_failure['source_identities'][0] for v in (via_long,via_short)]
        self.save('identity.json',rows)
        for row,raw_path in zip(rows,(self.long_name,name)):
            with self.subTest(raw=raw_path):
                self.assertEqual(row['source_ref'],dict(asdict(self.master_refs[self.long_name]),
                                                       relative_path=raw_path))
                self.assertTrue(self.path.samefile(row['resolved_path']))
                self.assertEqual(row['file_id'],str(self.path.stat().st_ino))
                self.assertEqual(row['device'],str(self.path.stat().st_dev))

    def test_A01_samefile_distinct_logical_roots(self):
        alt = self.open_alias(self.long_name,root='RESOURCE_ROOT')
        a,b = self.read(),self.read(repo=alt)
        self.path.write_bytes(b'changed')
        self.expect('FACT_SNAPSHOT_INVALIDATED',a.verify_current)
        self.path.write_bytes(self.raw)
        self.assertFalse(b.source.invalidated)
        b.verify_current()

    def test_A01_copy_same_root_same_sha(self):
        copy = self.root/'independent.json'
        copy.write_bytes(self.raw)
        self.assertFalse(copy.samefile(self.path))
        independent = self.read(repo=self.open_alias(copy.name))
        trigger = self.read()
        self.path.unlink()
        self.expect('FACT_SNAPSHOT_INVALIDATED',trigger.verify_current)
        self.assertFalse(independent.source.invalidated)
        independent.verify_current()

    def test_A01_replaced_same_bytes(self):
        a = self.read()
        replacement = self.root/'new.json'
        replacement.write_bytes(self.raw)
        self.assertFalse(self.path.samefile(replacement))
        replacement.replace(self.path)
        self.expect('FACT_SNAPSHOT_INVALIDATED',a.verify_current)
        self.read().verify_current()
        self.expect('FACT_SNAPSHOT_INVALIDATED',a.verify_current)

    def test_A02_loaded_vs_matched(self):
        manifest = self.selection([dict(product_id='P',master_ref=self.master_refs[self.long_name])])
        with_rules = self.repo(selection_ref=manifest)
        for repo,pid,loaded,matched in [(self.repo(),'P',False,False),
                                        (with_rules,'P',True,True),(with_rules,'Q',True,False)]:
            with self.subTest(product=pid,loaded=loaded,matched=matched):
                view = self.product(repo,pid)
                packet = view.source.to_dict()
                self.save(f'{pid}_{loaded}.json',view.export_evidence())
                self.assertIs(packet['selection_manifest_loaded'],loaded)
                self.assertIs(packet['selection_rule_matched'],matched)
                self.assertEqual(packet['selection_manifest_ref'],asdict(manifest) if loaded else None)
                deps = [row['source_ref'] for row in view.export_evidence()['source_identities']]
                self.assertEqual(deps.count(asdict(manifest)),int(loaded))
                self.assertEqual(any(r['relative_path']=='selection_auth_0.json' for r in deps),matched)

    def test_A02_same_master_independent_manifests(self):
        one = self.selection([])
        file = self.root/one.relative_path
        raw = file.read_bytes()
        two = self.ref('independent-selection.json',raw,one.version)
        x = self.read(repo=self.repo(selection_ref=one))
        y = self.read(repo=self.repo(selection_ref=two))
        z = self.read()
        file.write_bytes(b'changed')
        self.expect('FACT_SNAPSHOT_INVALIDATED',x.verify_current)
        file.write_bytes(raw)
        self.assertEqual([v.source.invalidated for v in (x,y,z)],[True,False,False])
        self.assertEqual(x.source.first_failure['first_source_error']['source_ref'],asdict(one))
        y.verify_current()
        z.verify_current()

    def test_A02_unmatched_first_failed_get(self):
        manifest = self.selection([])
        a,b = [self.repo(selection_ref=manifest) for _ in range(2)]
        dependent, independent = self.product(a,'Q'), self.read()
        path = self.root/manifest.relative_path
        raw = path.read_bytes()
        path.unlink()
        self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=b))
        path.write_bytes(raw)
        self.expect('FACT_SNAPSHOT_INVALIDATED',dependent.verify_current)
        independent.verify_current()

    def test_RISK_p1_no_traceback(self):
        for code in ('SOURCE_SHA_MISMATCH','SOURCE_UNAVAILABLE'):
            with self.subTest(code=code):
                err = core.SourceReadError(code,self.long_name,'summary only')
                obs = core._first_error(err)
                self.assertIsNone(obs['source_ref'])
                self.assertIsNone(obs['raw_summary'])
                self.assertEqual(obs['chain_status'],'UNAVAILABLE')
                self.assertEqual(obs['source_ref_status'],'UNAVAILABLE')
                self.assertIn('summary only',obs['message'])

    def test_RISK_missing_frame_injection(self):
        a = self.read()
        other = self.product(self.repo(),'Q')
        self.path.write_bytes(b'mismatch')
        with patch.object(core,'_P1_READ',None),patch.object(core,'_P1_LOCATE',None):
            self.expect('FACT_SNAPSHOT_INVALIDATED',a.verify_current)
        self.path.write_bytes(self.raw)
        fault = a.source.first_failure['first_source_error']
        self.save('unavailable.json',fault)
        self.assertIsNone(fault['source_ref'])
        self.assertEqual(fault['chain_status'],'UNAVAILABLE')
        self.expect('FACT_SNAPSHOT_INVALIDATED',a.verify_current)
        other.verify_current()

    def test_RISK_p2_missing_members_injection(self):
        for member in ('reader','selection_ref','selection','sku','sku_master_ref','descriptor','snapshot'):
            with self.subTest(missing=member):
                repo = self.repo()
                delattr(repo,'_ProductRepository__'+member)
                with self.assertRaises(core.ProductFactError) as error:
                    self.reader(repo)
                self.assertEqual(error.exception.evidence['source_status'],'UNVERIFIED')

    def test_RISK_p2_changed_layout_injection(self):
        token = self.selection([])
        repo = self.repo(selection_ref=token)
        v = self.read(repo=repo)
        with patch.object(repo,'_ProductRepository__selection',None):
            exc = self.expect('SOURCE_BINDING_MISMATCH',lambda:self.reader(repo))
            self.assertEqual(exc.evidence['source_status'],'UNVERIFIED')
            self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
        self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
        self.assertEqual(v.source.first_failure['first_source_error']['chain_status'],'UNAVAILABLE')
        self.read(repo=repo).verify_current()
