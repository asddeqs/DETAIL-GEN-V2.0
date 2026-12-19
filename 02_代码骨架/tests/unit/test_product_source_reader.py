"""P1 synthetic files only; no historical sources or approval database."""
import csv
from dataclasses import asdict, replace
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ecommerce_visual.repositories.product.reader import (
    ProductSourceReader, SourceRef, SourceReadError, strict_json,
    DESCRIPTOR_VERSION, INDEX_PROFILE, COLUMNS, SourceDescriptor,
)


class ProductReaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.reader = ProductSourceReader(roots={"PRODUCT_ROOT": str(self.root)})

    def ref(self, name, data, version="R1"):
        (self.root/name).write_bytes(data)
        return SourceRef("PRODUCT_ROOT", name, hashlib.sha256(data).hexdigest(), version)

    def setup_source(self, master=b'{"id":"P","version":"R1"}', pid="P", csv_raw=None,
                     profile="product-master-id/1.0.0", descriptor_changes=None):
        m = self.ref("master.json", master)
        out = io.StringIO(newline="")
        writer = csv.writer(out); writer.writerow(COLUMNS)
        writer.writerow(["original/master.json", pid, "合成,名称\n多行", "CANDIDATE", m.sha256, "TEST_ONLY", "derived/master.json"])
        i = self.ref("index.csv", csv_raw if csv_raw is not None else out.getvalue().encode("utf-8-sig"))
        obj = dict(version=DESCRIPTOR_VERSION, index_profile=INDEX_PROFILE,
                   master_profile=profile, index=asdict(i),
                   masters=[dict(index_relative_path="original/master.json", source=asdict(m))])
        obj.update(descriptor_changes or {})
        d = self.ref("descriptor.json", json.dumps(obj, ensure_ascii=False).encode(), DESCRIPTOR_VERSION)
        capture = os.environ.get("P1_FIXTURE_EVIDENCE")
        if capture:
            dest = Path(capture)/self.id().split('.')[-1]; dest.mkdir(parents=True, exist_ok=True)
            for p in self.root.iterdir():
                (dest/p.name).write_bytes(p.read_bytes())
        return d

    def read(self, **kw):
        descriptor = self.reader.load_descriptor(self.setup_source(**kw))
        index = self.reader.inspect_index(descriptor)
        return self.reader.read_master(descriptor, index.rows[0])

    def error(self, code, operation):
        with self.assertRaises(SourceReadError) as caught:
            operation()
        self.assertEqual(code, caught.exception.code)
        return caught.exception

    def test_normal_original_bytes_and_multiline_csv(self):
        d = self.reader.load_descriptor(self.setup_source())
        before = {p.name:p.read_bytes() for p in self.root.iterdir()}
        index = self.reader.inspect_index(d)
        self.assertEqual(index.rows[0][2], "合成,名称\n多行")
        result = self.reader.read_master(d, index.rows[0])
        self.assertEqual(result.product_id, "P")
        self.assertEqual(result.source_fields, ("id",))
        self.assertEqual(result.evidence.raw, before['master.json'])
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.root.iterdir()})

    def test_empty_id_preserved_not_filled(self):
        d = self.reader.load_descriptor(self.setup_source(pid="")); idx = self.reader.inspect_index(d)
        self.assertEqual(idx.unresolved_rows, (1,)); self.assertEqual(idx.rows[0][1], "")
        self.error("PRODUCT_ID_UNRESOLVED", lambda:self.reader.read_master(d, idx.rows[0]))

    def test_product_id_profile(self):
        self.assertEqual(self.read(master=b'{"product_id":"P","version":"R1"}', profile="product-master-product-id/1.0.0").product_id, "P")

    def test_equal_dual_id_keeps_both(self):
        self.assertEqual(len(self.read(master=b'{"id":"P","product_id":"P","version":"R1"}').source_fields), 2)

    def test_unknown_profile(self):
        self.error("PROFILE_UNSUPPORTED", lambda:self.read(profile="unknown"))

    def test_descriptor_version(self):
        self.error("SOURCE_VERSION_MISMATCH", lambda:self.read(descriptor_changes={"version":"2"}))

    def test_duplicate_mapping(self):
        d = self.setup_source(); obj = json.loads((self.root/'descriptor.json').read_bytes())
        obj['masters'] *= 2
        d = self.ref('descriptor.json',json.dumps(obj).encode(),DESCRIPTOR_VERSION)
        self.error('DUPLICATE_SOURCE_MAPPING', lambda:self.reader.load_descriptor(d))

    def test_missing_source(self):
        ref=SourceRef('PRODUCT_ROOT','missing.json','a'*64,'R1')
        self.error('SOURCE_UNAVAILABLE', lambda:self.reader.read_verified(ref,expected_version='R1'))

    def test_source_version_pin_mismatch(self):
        r=self.ref('m',b'{}'); self.error('SOURCE_VERSION_MISMATCH',lambda:self.reader.read_verified(r,expected_version='R2'))

    def test_sha_mismatch(self):
        r=replace(self.ref('m',b'{}'),sha256='a'*64)
        self.error('SOURCE_SHA_MISMATCH',lambda:self.reader.read_verified(r,expected_version='R1'))

    def test_path_traversal_rejected(self):
        r=SourceRef('PRODUCT_ROOT','../outside','a'*64,'R1')
        self.error('SOURCE_PATH_INVALID',lambda:self.reader.read_verified(r,expected_version='R1'))

    def test_io_exception_preserves_cause(self):
        r=self.ref('m',b'{}')
        with patch.object(self.reader,'_read_once',side_effect=PermissionError('synthetic permission denied')):
            self.assertIsInstance(self.error('SOURCE_IO_ERROR',lambda:self.reader.read_verified(r,expected_version='R1')).__cause__,PermissionError)

    def test_source_drift_between_reads(self):
        r=self.ref('m',b'{"a":1}'); original=self.reader._read_once; calls=[]
        def change(path):
            value=original(path); calls.append(True)
            if len(calls)==1: path.write_bytes(b'{"a":2}')
            return value
        with patch.object(self.reader,'_read_once',side_effect=change):
            self.error('SOURCE_CHANGED_DURING_READ',lambda:self.reader.read_verified(r,expected_version='R1'))

    def test_index_drift_after_snapshot(self):
        d=self.reader.load_descriptor(self.setup_source()); row=self.reader.inspect_index(d).rows[0]
        (self.root/'index.csv').write_bytes(b'changed')
        self.error('SOURCE_SHA_MISMATCH',lambda:self.reader.read_master(d,row))

    def test_forged_row(self):
        d=self.reader.load_descriptor(self.setup_source()); row=self.reader.inspect_index(d).rows[0]
        self.error('INDEX_ROW_INVALID',lambda:self.reader.read_master(d,('wrong',)+row[1:]))

    def test_size_limit(self):
        r=self.ref('m',b'12345'); small=ProductSourceReader(roots={'PRODUCT_ROOT':str(self.root)},max_bytes=4)
        self.error('SOURCE_TOO_LARGE',lambda:small.read_verified(r,expected_version='R1'))

    def test_csv_duplicate_full_row(self):
        self.setup_source(); raw=(self.root/'index.csv').read_bytes()
        parsed=list(csv.reader(io.StringIO(raw.decode('utf-8-sig'),newline='')))
        out=io.StringIO(newline='');w=csv.writer(out);w.writerows(parsed+[parsed[1]])
        self.error('INDEX_DUPLICATE_ROW',lambda:self.reader.inspect_index(self.reader.load_descriptor(self.setup_source(csv_raw=out.getvalue().encode()))))

    def test_utf16_is_not_guessed(self):
        self.error('ENCODING_INVALID',lambda:strict_json('{"id":"P"}'.encode('utf-16')))

    def test_bom_json_and_unknown_fields_preserved(self):
        self.assertEqual(strict_json(b'\xef\xbb\xbf{"unknown":{"list":[1,null]}}'),{'unknown':{'list':[1,None]}})

    def test_descriptor_drift_during_aggregate(self):
        d=self.reader.load_descriptor(self.setup_source());row=self.reader.inspect_index(d).rows[0]
        original=self.reader.read_verified
        def drift(ref,**kwargs):
            value=original(ref,**kwargs)
            if ref.relative_path=='master.json': (self.root/'descriptor.json').write_bytes(b'{}')
            return value
        with patch.object(self.reader,'read_verified',side_effect=drift):
            self.error('SOURCE_SHA_MISMATCH',lambda:self.reader.read_master(d,row))


    def _descriptor_fixture(self):
        d=self.reader.load_descriptor(self.setup_source())
        return d,self.reader.inspect_index(d).rows[0]

    def _reject_descriptor(self, bad, row, code='DESCRIPTOR_INVALID'):
        self.error(code,lambda:self.reader.inspect_index(bad))
        # Preserve the separate read_master anti-replacement mechanism.
        self.error('DESCRIPTOR_INVALID',lambda:self.reader.read_master(bad,row))

    def test_chain_replace_index(self):
        d,row=self._descriptor_fixture()
        raw=(self.root/'index.csv').read_bytes().replace(b'CANDIDATE',b'OTHER')
        other=self.ref('other.csv',raw)
        self._reject_descriptor(replace(d,index=other),row)

    def test_chain_manual_forged_descriptor(self):
        d,row=self._descriptor_fixture()
        other=self.ref('other.csv',(self.root/'index.csv').read_bytes())
        bad=SourceDescriptor(d.evidence,other,d.index_profile,d.master_profile,d.masters)
        self._reject_descriptor(bad,row)

    def test_chain_replace_index_profile(self):
        d,row=self._descriptor_fixture()
        self._reject_descriptor(replace(d,index_profile='unknown'),row,'PROFILE_UNSUPPORTED')

    def test_chain_replace_supported_master_profile(self):
        d,row=self._descriptor_fixture()
        self._reject_descriptor(replace(d,master_profile='product-master-product-id/1.0.0'),row)

    def test_chain_replace_masters(self):
        d,row=self._descriptor_fixture()
        self._reject_descriptor(replace(d,masters=()),row)

    def test_chain_replace_master_source(self):
        d,row=self._descriptor_fixture()
        other=self.ref('other.json',b'{"id":"OTHER","version":"R1"}')
        self._reject_descriptor(replace(d,masters=((row[0],other),)),row)

    def test_chain_replace_evidence_raw(self):
        d,row=self._descriptor_fixture()
        self._reject_descriptor(replace(d,evidence=replace(d.evidence,raw=b'{}')),row)

    def test_chain_replace_evidence_digest(self):
        d,row=self._descriptor_fixture()
        self._reject_descriptor(replace(d,evidence=replace(d.evidence,actual_sha256='a'*64)),row)

    def test_chain_malformed_evidence(self):
        d,row=self._descriptor_fixture()
        self.error('DESCRIPTOR_INVALID',lambda:self.reader.inspect_index(replace(d,evidence=None)))

    def test_chain_manual_equivalent_reverified(self):
        d,row=self._descriptor_fixture()
        same=SourceDescriptor(d.evidence,d.index,d.index_profile,d.master_profile,d.masters)
        with patch.object(self.reader,'load_descriptor',wraps=self.reader.load_descriptor) as verify:
            self.assertEqual(self.reader.inspect_index(same).rows,(row,))
            verify.assert_called_once_with(d.evidence.source)
        self.assertEqual(self.reader.read_master(same,row).product_id,'P')

    def test_chain_replace_equivalent_reverified(self):
        d,row=self._descriptor_fixture()
        self.assertEqual(self.reader.inspect_index(replace(d)).rows,(row,))

    def test_chain_descriptor_drift_during_index(self):
        d,row=self._descriptor_fixture();original=self.reader.read_verified
        def drift(ref,**kwargs):
            value=original(ref,**kwargs)
            if ref.relative_path=='index.csv': (self.root/'descriptor.json').write_bytes(b'{}')
            return value
        with patch.object(self.reader,'read_verified',side_effect=drift):
            self.error('SOURCE_SHA_MISMATCH',lambda:self.reader.inspect_index(d))


JSON_CASES = {
 'duplicate_id': (b'{"id":"P","id":"P"}', 'JSON_DUPLICATE_KEY'),
 'duplicate_nested': (b'{"a":{"x":1,"x":2}}','JSON_DUPLICATE_KEY'),
 'nan': (b'{"x":NaN}','JSON_NONFINITE'),
 'infinity': (b'{"x":Infinity}','JSON_NONFINITE'),
 'overflow': (b'{"x":1e999}','JSON_NONFINITE'),
 'array': (b'[]','JSON_ROOT_INVALID'),
 'syntax': (b'{','JSON_INVALID'),
 'encoding': (b'\xff','ENCODING_INVALID'),
}
MASTER_CASES = {
 'conflict': (b'{"id":"P","product_id":"OTHER","version":"R1"}','PRODUCT_ID_CONFLICT'),
 'index_conflict':(b'{"id":"Q","version":"R1"}','PRODUCT_ID_CONFLICT'),
 'null': (b'{"id":null,"version":"R1"}','IDENTITY_TYPE_INVALID'),
 'bool': (b'{"id":true,"version":"R1"}','IDENTITY_TYPE_INVALID'),
 'number': (b'{"id":123,"version":"R1"}','IDENTITY_TYPE_INVALID'),
 'object': (b'{"id":{},"version":"R1"}','IDENTITY_TYPE_INVALID'),
 'empty': (b'{"id":"","version":"R1"}','IDENTITY_TYPE_INVALID'),
 'missing': (b'{"task":{"id":"P"},"version":"R1"}','IDENTITY_MISSING'),
 'version': (b'{"id":"P","version":"R2"}','SOURCE_VERSION_MISMATCH'),
 'version_missing': (b'{"id":"P"}','SOURCE_VERSION_MISMATCH'),
}
CSV_CASES = {
 'duplicate_header': ((','.join(COLUMNS[:-1]+('product_id',))+'\n').encode(),'INDEX_COLUMNS_INVALID'),
 'encoding': (b'\xff','ENCODING_INVALID'),
 'row_width': ((','.join(COLUMNS)+'\na,b\n').encode(),'INDEX_ROW_INVALID'),
 'broken_quote': ((','.join(COLUMNS)+'\n"broken').encode(),'INDEX_INVALID'),
 'nul': (b'\0','INDEX_INVALID'),
}

def add_cases():
    for kind,cases in [('json',JSON_CASES),('master',MASTER_CASES),('csv',CSV_CASES)]:
        for name,(raw,code) in cases.items():
            def test(self,kind=kind,raw=raw,code=code):
                if kind=='json': operation=lambda:strict_json(raw)
                elif kind=='master': operation=lambda:self.read(master=raw)
                else: operation=lambda:self.reader.inspect_index(self.reader.load_descriptor(self.setup_source(csv_raw=raw)))
                self.error(code,operation)
            setattr(ProductReaderTests,'test_'+kind+'_'+name,test)
add_cases()

if __name__ == '__main__':
    unittest.main(verbosity=2)
