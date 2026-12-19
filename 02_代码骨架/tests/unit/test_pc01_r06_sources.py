"""R06. Real local P1/P2 + PC01. Only the one-shot read error is injected."""
import ctypes
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch

from ecommerce_visual.product_facts import core
from ecommerce_visual.repositories.product.repository import ProductRepository
from test_product_repository import ProductFixture
import test_product_fact_core as legacy


class FirstReadCases(ProductFixture):
    read = legacy.ProductFactCoreTests.read
    reader = legacy.ProductFactCoreTests.reader
    expect = legacy.ProductFactCoreTests.fail

    def setUp(self):
        super().setUp()
        self.out = Path(os.environ.get('PC01_OUT',self.root))/self._testMethodName
        self.out.mkdir()
        self.folder = self.root/'Synthetic_Parent_Directory'/'Second_Level_Facts'
        self.folder.mkdir(parents=True)
        self.file = self.folder/'Long_Master_Filename_Synthetic.json'
        self.long = self.file.relative_to(self.root).as_posix()
        self.binding['roots']['RESOURCE_ROOT'] = str(self.root)
        self.build([dict(id='P',file=self.long),dict(id='Q')])
        self.desc = json.loads((self.root/'descriptor.json').read_bytes())
        self.number = 0

    def record(self, name, obj):
        with (self.out/(name+'.json')).open('x',encoding='utf8') as f:
            json.dump(obj,f,ensure_ascii=True,indent=2)

    def inputs(self):
        return {p.relative_to(self.root).as_posix():dict(sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                raw=p.read_text('utf8')) for p in self.root.rglob('*') if p.is_file()
                and not p.is_relative_to(self.out)}

    def alias(self, path, mask):
        if os.name != 'nt':
            self.skipTest('Windows NTFS required')
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(str(path),buf,len(buf))
        self.assertTrue(0 < n < len(buf))
        shorts = Path(buf.value).parts[-3:]
        parts = path.relative_to(self.root).parts
        if not all(a.lower()!=b.lower() for a,b in zip(parts,shorts)):
            self.skipTest('Distinct native 8.3 names required at all levels')
        name = '/'.join(short if bit=='S' else long
                        for bit,long,short in zip(mask,parts,shorts))
        self.assertTrue(path.samefile(self.root/name))
        return name

    def alternate(self, relative, root='PRODUCT_ROOT', version='R1'):
        self.number += 1
        desc = json.loads(json.dumps(self.desc))
        desc['masters'][0]['source'].update(relative_path=relative,root=root,version=version)
        ref = self.ref(f'alt{self.number}.json',desc,self.descriptor_ref.version)
        return ProductRepository.open(descriptor_ref=ref,device_binding=self.binding)

    def product(self, repo, pid='P'):
        reader,repo = self.reader(repo)
        return reader.read(pid,fields=(core.FactField('color','/color'),),
                           expected_snapshot_id=repo.snapshot_id)

    def transient(self, path, operation):
        real = Path.open
        seen = []
        def once(f,*args,**kwargs):
            if not seen and f==path.resolve(strict=True):
                seen.append(str(f))
                raise PermissionError('synthetic transient open denial')
            return real(f,*args,**kwargs)
        with patch.object(Path,'open',once):
            exc = self.expect('SOURCE_IO_ERROR',operation)
        self.assertEqual(len(seen),1)
        return exc

    def check(self, name, views, expected, exc, raw, alias):
        observed = [v.source.invalidated for v in views]
        self.record(name,dict(inputs=raw,requested=alias,code=exc.code,error=exc.evidence,
                  expected=expected,actual=observed,views=[v.export_evidence() for v in views]))
        self.assertEqual(observed,expected)
        for v,invalid in zip(views,expected):
            if invalid:
                self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)
            else:
                v.verify_current()

    def master_case(self, mask, missing=False):
        name = self.alias(self.file,mask)
        fresh = self.alternate(name)
        x,z = self.read(),self.read(repo=self.alternate(self.long))
        other = self.read(repo=self.alternate(self.long,'RESOURCE_ROOT'))
        raw = self.inputs()
        if missing:
            original = self.file.read_bytes()
            self.file.unlink()
            exc = self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=fresh))
            self.file.write_bytes(original)
        else:
            exc = self.transient(self.file,lambda:self.read(repo=fresh))
        self.check(mask,[x,z,other],[True,True,False],exc,raw,name)
        self.read(repo=fresh).verify_current()
        self.expect('FACT_SNAPSHOT_INVALIDATED',z.verify_current)

    def test_A01_short_parents_first_denial(self):
        self.master_case('SSL')

    def selection_case(self, mask, missing=False):
        original = self.selection([])
        path = self.folder/'Long_Selection_Manifest.json'
        token = self.ref(path.relative_to(self.root).as_posix(),
                         (self.root/original.relative_path).read_bytes(),original.version)
        name = self.alias(path,mask)
        fresh = self.repo(selection_ref=replace(token,relative_path=name))
        x = self.read(repo=self.repo(selection_ref=token))
        z = self.product(self.repo(selection_ref=token),'Q')
        y = self.read()
        w = self.read(repo=self.repo(selection_ref=original))
        raw = self.inputs()
        if missing:
            data = path.read_bytes()
            path.unlink()
            exc = self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=fresh))
            path.write_bytes(data)
        else:
            exc = self.transient(path,lambda:self.read(repo=fresh))
        self.check(mask,[x,y,z,w],[True,False,True,False],exc,raw,name)
        self.read(repo=fresh).verify_current()
        self.expect('FACT_SNAPSHOT_INVALIDATED',x.verify_current)

    def test_A01_manifest_mixed_first_denial(self):
        self.selection_case('LSS')

    def test_A01_ntfs_volume(self):
        if os.name != 'nt':
            self.skipTest('Native Windows filesystem required')
        fs = ctypes.create_unicode_buffer(128)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            self.root.anchor,None,0,None,None,None,fs,len(fs))
        self.assertTrue(ok)
        self.record('volume',dict(expected='NTFS',actual=fs.value,anchor=self.root.anchor))
        self.assertEqual(fs.value,'NTFS')

    def test_A01_all_parent_and_leaf_combinations(self):
        for mask in ('LLL','LLS','LSL','LSS','SLL','SLS','SSL','SSS'):
            with self.subTest(mask=mask):
                name = self.alias(self.file,mask)
                fresh = self.alternate(name)
                peer = self.read()
                raw = self.inputs()
                exc = self.transient(self.file,lambda:self.read(repo=fresh))
                self.check(mask,[peer],[True],exc,raw,name)
                self.assertEqual(exc.evidence['identity_basis'],'PHYSICAL_FILE')
                self.assertEqual(exc.evidence['source_identity_status'],'BOUND')
                self.assertEqual(exc.evidence['matched_instances'],1)
                self.read(repo=fresh).verify_current()
                self.expect('FACT_SNAPSHOT_INVALIDATED',peer.verify_current)

    def test_A01_missing_master_short_entry(self):
        name = self.alias(self.file,'SSS')
        fresh = self.alternate(name)
        x,z = self.read(),self.read(repo=self.alternate(self.long))
        copy = self.folder/'Independent_Master.json'
        copy.write_bytes(self.file.read_bytes())
        self.assertFalse(copy.samefile(self.file))
        other = self.read(repo=self.alternate(copy.relative_to(self.root).as_posix()))
        raw = self.inputs()
        self.file.unlink()
        exc = self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=fresh))
        self.file.write_bytes(copy.read_bytes())
        self.check('SSS',[x,z,other],[True,True,False],exc,raw,name)
        self.assertEqual(exc.evidence['identity_basis'],'FROZEN_DIRECTORY_ENTRY')
        self.read().verify_current()

    def test_A01_missing_selection_mixed_entry(self):
        self.selection_case('SLS',missing=True)

    def test_A01_unregistered_hard_link(self):
        path = self.folder/'Unregistered_Link.json'
        # The hard link uses a long leaf. A second DOS name for that
        # leaf is optional on NTFS. Verify the actual short parent first.
        parent = Path(self.alias(self.file,'SLL')).parent
        os.link(self.file,path)
        name = (parent/path.name).as_posix()
        self.assertTrue(path.samefile(self.file))
        self.assertTrue((self.root/name).samefile(self.file))
        fresh = self.alternate(name)
        x,z = self.read(),self.read(repo=self.alternate(self.long))
        exc = self.transient(path,lambda:self.read(repo=fresh))
        self.check('link',[x,z],[True,True],exc,self.inputs(),name)
        self.assertEqual(exc.evidence['identity_basis'],'PHYSICAL_FILE')

    def test_A01_no_proven_entry_no_guess(self):
        name = 'Absent_Parent/'+self.file.name
        fresh = self.alternate(name)
        old = self.read()
        exc = self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=fresh))
        self.check('absent',[old],[False],exc,self.inputs(),name)
        self.assertEqual(exc.evidence['source_identity_status'],'UNVERIFIED')
        self.assertEqual(exc.evidence['matched_instances'],0)

    def test_A01_unavailable_ref_never_revokes_by_guess(self):
        peer = self.read()
        reader = self.repo()
        with patch.object(core,'_P1_READ',None),patch.object(core,'_P1_LOCATE',None):
            exc = self.transient(self.file,lambda:self.read(repo=reader))
        self.check('unknown',[peer],[False],exc,self.inputs(),self.long)
        self.assertEqual(exc.evidence['source_identity_status'],'UNVERIFIED')
        self.assertEqual(exc.evidence['source_status'],'UNVERIFIED')

    def test_A01_same_path_new_file_does_not_revoke_older_identity(self):
        old = self.read()
        data = self.file.read_bytes()
        replacement = self.root/'replacement.json'
        replacement.write_bytes(data)
        self.assertFalse(replacement.samefile(self.file))
        replacement.replace(self.file)
        new = self.read()
        fresh = self.repo()
        exc = self.transient(self.file,lambda:self.read(repo=fresh))
        flags = [v.source.invalidated for v in (old,new)]
        self.record('reuse',dict(requested=self.long,expected=[False,True],actual=flags,
                    inputs=self.inputs(),error=exc.evidence,views=[v.export_evidence() for v in (old,new)]))
        self.assertEqual(flags,[False,True])
        self.expect('FACT_SNAPSHOT_INVALIDATED',new.verify_current)
        self.expect('FACT_SNAPSHOT_INVALIDATED',old.verify_current)

    def test_A01_ambiguous_missing_entry_is_unverified(self):
        old = self.read()
        replacement = self.root/'second.json'
        replacement.write_bytes(self.file.read_bytes())
        replacement.replace(self.file)
        new = self.read()
        raw = self.inputs()
        reader = self.repo()
        self.file.unlink()
        exc = self.expect('SOURCE_UNAVAILABLE',lambda:self.read(repo=reader))
        flags = [v.source.invalidated for v in (old,new)]
        self.record('ambiguous',dict(requested=self.long,expected=[False,False],actual=flags,
                    inputs=raw,error=exc.evidence,views=[v.export_evidence() for v in (old,new)]))
        self.assertEqual(flags,[False,False])
        self.assertEqual(exc.evidence['source_identity_status'],'UNVERIFIED')
        for v in (old,new):
            self.expect('FACT_SNAPSHOT_INVALIDATED',v.verify_current)

    def test_A01_existing_snapshot_recheck_same_group(self):
        name = self.alias(self.file,'SLS')
        old = self.read(repo=self.alternate(name))
        peer = self.read()
        other = self.read(repo=self.alternate(self.long,'RESOURCE_ROOT'))
        raw = self.inputs()
        original = self.file.read_bytes()
        self.file.write_bytes(b'changed')
        exc = self.expect('FACT_SNAPSHOT_INVALIDATED',old.verify_current)
        self.file.write_bytes(original)
        self.check('recheck',[old,peer,other],[True,True,False],exc,raw,name)
        self.assertEqual(old.source.first_failure['first_source_error']['identity_basis'],'SNAPSHOT')
