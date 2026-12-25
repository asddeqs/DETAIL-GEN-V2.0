from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from unittest.mock import patch
import os
import time
import unittest

from ecommerce_visual.repositories.product.reader import SourceRef, SourceReadError
from ecommerce_visual.repositories.visual_rule_repository import RuleCatalogError, RuleReference, VisualRuleRepository


class VisualRuleRepositoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = VisualRuleRepository(roots={"RULE_ROOT": str(self.root)})
        self.refs = []
        for identity, category, lines, products in (
            ("common", "商品视觉规则", ("MAIN", "CAROUSEL", "SKU", "DETAIL"), ()),
            ("knee", "人物视觉规则", ("MAIN",), ("HX28",)),
            ("wrist", "人物视觉规则", ("CAROUSEL",), ("WR01",)),
        ):
            raw = identity.encode()
            name = identity + ".txt"
            (self.root / name).write_bytes(raw)
            self.refs.append(RuleReference(identity, category, identity,
                SourceRef("RULE_ROOT", name, sha256(raw).hexdigest(), "R01"), lines, products))
        self.catalog = self.register(self.refs)

    def register(self, entries, *, filename="catalog.json", revision="R01"):
        return self.repo.register_catalog(root="RULE_ROOT", relative_path=filename,
                                          revision=revision, entries=entries)

    def read(self, product="HX28", line="MAIN", **kwargs):
        return self.repo.read(self.catalog, line=line, product_id=product, **kwargs)

    def test_registration_and_read_returns_original_bytes(self):
        results = self.read()
        self.assertEqual([row.reference.rule_id for row in results], ["common", "knee"])
        self.assertEqual(results[1].raw, b"knee")
        self.assertEqual(results[1].sha256, self.refs[1].source.sha256)
        self.assertEqual(self.register(self.refs), self.catalog)
        self.assertEqual([row.reference.rule_id for row in self.read(category="人物视觉规则")], ["knee"])
        reopened = VisualRuleRepository(roots={"RULE_ROOT": str(self.root)})
        self.assertEqual(reopened.read(self.catalog, line="MAIN", product_id="HX28"), results)

    def test_concurrent_cross_product_and_line_isolation(self):
        cases = [("HX28","MAIN"), ("WR01","CAROUSEL"), ("HX28","DETAIL"), ("WR01","MAIN")]*12
        expected = {("HX28","MAIN"): ["common","knee"], ("WR01","CAROUSEL"): ["common","wrist"],
                    ("HX28","DETAIL"): ["common"], ("WR01","MAIN"): ["common"]}
        with ThreadPoolExecutor(max_workers=8) as workers:
            results = list(workers.map(lambda item: self.read(*item), cases))
        for case, rows in zip(cases, results):
            self.assertEqual([row.reference.rule_id for row in rows], expected[case])

    def test_concurrent_registration_same_catalog_is_idempotent(self):
        with ThreadPoolExecutor(max_workers=6) as workers:
            results = list(workers.map(lambda _: self.register(self.refs, filename="new.json"), range(12)))
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(len(self.repo.read(results[0], line="MAIN", product_id="HX28")), 2)

    def test_duplicate_and_changed_catalog_rejected_old_snapshot_preserved(self):
        with self.assertRaisesRegex(RuleCatalogError, "duplicate"):
            self.register([self.refs[0], self.refs[0]], filename="bad.json")
        before = (self.root / "catalog.json").read_bytes()
        with self.assertRaises(SourceReadError):
            self.register(self.refs[:1])
        self.assertEqual((self.root / "catalog.json").read_bytes(), before)
        new = self.register(self.refs[:1], filename="r02.json", revision="R02")
        self.assertEqual(len(self.repo.read(new,line="MAIN",product_id="HX28")),1)
        self.assertEqual(len(self.read()),2)

    def test_changed_source_blocks_only_affected_request(self):
        (self.root / "knee.txt").write_bytes(b"changed")
        with self.assertRaises(SourceReadError):
            self.read()
        self.assertEqual([row.reference.rule_id for row in self.read("WR01","CAROUSEL")],["common","wrist"])

    def test_deleted_source_or_wrong_catalog_pin_blocks(self):
        (self.root / "knee.txt").unlink()
        with self.assertRaises(SourceReadError):
            self.read()
        with self.assertRaises(SourceReadError):
            self.repo.read(replace(self.catalog,sha256="0"*64),line="MAIN",product_id="HX28")

    def test_invalid_scope_and_missing_registration_source_block(self):
        with self.assertRaises(RuleCatalogError):
            self.read(line="OTHER")
        with self.assertRaises(RuleCatalogError):
            replace(self.refs[0],lines=("UNKNOWN",))
        missing = replace(self.refs[0],source=replace(self.refs[0].source,relative_path="missing.txt"))
        with self.assertRaises(SourceReadError):
            self.register([missing],filename="missing.json")
        self.assertFalse((self.root/"missing.json").exists())

    def test_cold_concurrent_cache_reads_each_source_once(self):
        cold = VisualRuleRepository(roots={"RULE_ROOT": str(self.root)})
        original = cold._reader.read_verified
        counts = {}
        lock = Lock()
        def count(ref, **kwargs):
            with lock:
                counts[ref.relative_path] = counts.get(ref.relative_path, 0) + 1
            time.sleep(0.015)
            return original(ref, **kwargs)
        with patch.object(cold._reader,"read_verified",side_effect=count):
            with ThreadPoolExecutor(max_workers=24) as workers:
                values=list(workers.map(lambda _:cold.read(self.catalog,line="MAIN",product_id="HX28"),range(72)))
            self.assertTrue(all(value==values[0] for value in values))
            cold.read(self.catalog,line="MAIN",product_id="HX28")
        self.assertEqual(counts,{"catalog.json":1,"common.txt":1,"knee.txt":1})

    def test_same_size_change_even_if_mtime_restored(self):
        self.read()
        path=self.root/"knee.txt"
        stat=path.stat()
        path.write_bytes(b"nope")
        os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        with self.assertRaises(SourceReadError):
            self.read()
        self.assertEqual(self.read("WR01","CAROUSEL")[1].raw,b"wrist")

    def test_negative_cache_coalesces_bad_digest_and_missing_file(self):
        cold = VisualRuleRepository(roots={"RULE_ROOT":str(self.root)},negative_ttl=1)
        bad=replace(self.catalog,sha256="0"*64)
        def reject(ref):
            with self.assertRaises(SourceReadError):
                cold.read(ref,line="MAIN",product_id="HX28")
        with patch.object(cold._reader,"read_verified",wraps=cold._reader.read_verified) as verified:
            with ThreadPoolExecutor(max_workers=16) as workers:
                list(workers.map(reject,[bad]*24))
            self.assertEqual(verified.call_count,1)
        lost=replace(self.catalog,relative_path="missing.json")
        with patch.object(cold._reader,"_locate",wraps=cold._reader._locate) as locate:
            with ThreadPoolExecutor(max_workers=16) as workers:
                list(workers.map(reject,[lost]*24))
            self.assertEqual(locate.call_count,1)

    def test_negative_expiry_and_no_unbounded_query_keys(self):
        cold=VisualRuleRepository(roots={"RULE_ROOT":str(self.root)},cache_max_entries=4,negative_ttl=0.02)
        original=(self.root/"catalog.json").read_bytes()
        missing=replace(self.catalog,relative_path="later.json")
        with self.assertRaises(SourceReadError):
            cold.read(missing,line="MAIN",product_id="HX28")
        (self.root/"later.json").write_bytes(original)
        time.sleep(0.05)
        self.assertEqual(len(cold.read(missing,line="MAIN",product_id="HX28")),2)
        for i in range(30):
            self.assertEqual(cold.read(missing,line="DETAIL",product_id=f"unknown-{i}",category="人物视觉规则"),())
        self.assertLessEqual(len(cold._cache._items),4)
        for i in range(12):
            with self.assertRaises(SourceReadError):
                cold.read(replace(missing,relative_path=f"not-{i}.json"),line="MAIN",product_id="HX28")
        self.assertLessEqual(len(cold._cache._items),4)

    def test_byte_limit_eviction_does_not_change_result(self):
        cold=VisualRuleRepository(roots={"RULE_ROOT":str(self.root)},cache_max_bytes=5)
        self.assertEqual(cold.read(self.catalog,line="MAIN",product_id="HX28"),self.read())
        self.assertLessEqual(cold._cache._bytes,5)
