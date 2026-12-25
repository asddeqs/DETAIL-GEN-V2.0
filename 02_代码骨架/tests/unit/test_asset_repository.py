"""A/B business regression with real C factory/file assembly; synthetic data."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ecommerce_visual.repositories.asset import registry as core
from ecommerce_visual.validators.asset.registry_validator import validate_registry
from ecommerce_visual.repositories.asset.reader import ReaderFactory

ROOT_NAMES = ("PROJECT_ROOT", "RESOURCE_ROOT", "PRODUCT_ROOT", "TEMPLATE_ROOT",
              "RULE_ROOT", "WORKSPACE_ROOT", "OUTPUT_ROOT", "LOG_ROOT", "CACHE_ROOT")
REGISTRY_REF = dict(root="PROJECT_ROOT", relative_path="registry.json")


def assembled_reader(case, data, *, base=None, config=None):
    """Only real temporary files and the production factory issue credentials."""
    if base is None:
        temp = tempfile.TemporaryDirectory()
        case.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
    if config is None:
        config = dict(device_id="TEST", roots={name: str(base) for name in ROOT_NAMES})
    config_path = base / "device.json"
    config_path.write_bytes(json.dumps(config, ensure_ascii=False).encode("utf-8"))
    (base / "registry.json").write_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    return ReaderFactory.create(device_config=config_path, registry_ref=REGISTRY_REF,
                                expected_config_sha256=hashlib.sha256(config_path.read_bytes()).hexdigest(),
                                expected_device_id=config.get("device_id", "TEST"))


def asset(id="A", **extra):
    data = dict(asset_id=id, asset_name="Synthetic", asset_type="VISUAL_REFERENCE",
                category="CHARACTER", resource_root="RESOURCE_ROOT", relative_path="fixture.png",
                sha256="a" * 64, product_id=None, sku_id=None, version="R1",
                source="synthetic", provenance="test only", source_refs=[], status="CANDIDATE",
                evidence_level="UNVERIFIED", usage_permission="DENY", usage_scope=[],
                usage_restrictions=[], created_at="2026-12-09T02:00:00Z")
    data.update(extra)
    return data


def fixture(*assets):
    return dict(schema_version="v2.asset-registry/1.0.0", registry_id="TEST_ONLY",
                created_at="2026-12-09T02:00:00Z", assets=list(assets))


class Reader:
    def __init__(self, data):
        self.data, self.calls = data, []
    def __call__(self, ref):
        self.calls.append(ref)
        return self.data


class RepositoryTests(unittest.TestCase):
    def open(self, data):
        self.reader = assembled_reader(self, data)
        return core.JsonAssetRepository.open(REGISTRY_REF,
                 device_config=self.reader.device_config, reader=self.reader)

    def error(self, code, call):
        with self.assertRaises(core.RepositoryError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)
        self.assertIsNotNone(caught.exception.__cause__)
        return caught.exception

    def test_T01_real_composition_and_contract(self):
        repo = self.open(fixture(asset()))
        result = repo.get("A")
        self.assertEqual(result["records"], [asset()])
        self.assertEqual(result["result_version"], core.RESULT_VERSION)
        self.assertEqual(len(self.reader.calls), 1)
        self.assertEqual(result["integrity"], dict(status="NOT_CHECKED", expected=None, actual=None))
        self.assertIsNone(result["file"])
        self.assertTrue(callable(repo.inspect_file))  # B adds the third protocol method.

    def test_T02_legal_missing_and_context_not_checked(self):
        result = self.open(fixture(asset())).get("MISSING", expected_product_id="P")
        self.assertEqual(result["status"], "NOT_FOUND")
        self.assertEqual(result["records"], [])
        self.assertEqual(result["context_check"], "NOT_REQUESTED")

    def test_T03_empty(self):
        repo = self.open(fixture())
        self.assertEqual(repo.query()["records"], [])
        self.assertEqual(repo.get("A")["status"], "NOT_FOUND")

    def test_T03_missing_and_reader_failure_causes(self):
        for mode, code, kind in [("missing", "REGISTRY_MISSING", FileNotFoundError),
                                 ("json", "REGISTRY_READ_FAILED", ValueError)]:
            reader = assembled_reader(self, fixture(asset()))
            path = Path(reader.device_config["roots"]["PROJECT_ROOT"]) / "registry.json"
            if mode == "missing":path.unlink()
            else:path.write_bytes(b"{invalid JSON")
            err = self.error(code, lambda: core.JsonAssetRepository.open(
                REGISTRY_REF, device_config=reader.device_config, reader=reader))
            self.assertIsInstance(err.__cause__, kind)
            self.assertEqual(err.upstream["type"], type(err.__cause__).__name__)
        reader = assembled_reader(self, fixture(asset()))
        path = Path(reader.device_config["roots"]["PROJECT_ROOT"]) / "registry.json"
        original = PermissionError(13, "controlled denied")
        real_open = Path.open
        def denied(selected, *args, **kwargs):
            if selected == path:raise original
            return real_open(selected, *args, **kwargs)
        # Fault forwarding only. Real unmocked binding is tested separately.
        with patch.object(Path, "open", denied):
            err = self.error("REGISTRY_READ_FAILED", lambda: core.JsonAssetRepository.open(
                REGISTRY_REF, device_config=reader.device_config, reader=reader))
        self.assertIs(err.__cause__, original)
        self.assertEqual(err.upstream["type"], "PermissionError")

    def test_T04_bad_id(self):
        repo = self.open(fixture(asset()))
        for id in [None, True, 7, "", " ", "A/B", "A:B", "A\\B", "A\n", " A", [], {}]:
            with self.subTest(id=id):
                self.error("INVALID_ASSET_ID", lambda: repo.get(id))

    def test_T04_unicode_case_exact(self):
        repo = self.open(fixture(asset("护膝"), asset("a"), asset("A")))
        self.assertEqual([x["asset_id"] for x in repo.query()["records"]], ["A", "a", "护膝"])
        self.assertEqual(repo.get("护膝")["records"][0]["asset_id"], "护膝")

    def test_T05_full_validation_and_pointers(self):
        for mutate in [lambda a: a.update(extra=True), lambda a: a.pop("version"),
                       lambda a: a.update(asset_type="UNKNOWN"), lambda a: a.update(created_at="bad")]:
            bad = asset("BAD"); mutate(bad)
            data = fixture(asset("A"), bad)
            expected = validate_registry(data)
            self.assertFalse(expected["valid"])
            err = self.error("REGISTRY_INVALID", lambda: self.open(data))
            self.assertEqual(err.upstream, expected)
            self.assertIn("/assets/1/", str(err.upstream["errors"]))
            serialized = err.to_dict(); serialized["upstream"]["errors"].clear()
            self.assertTrue(err.upstream["errors"])

    def test_T05_non_registry_and_old_version(self):
        for data in [None, [], "x", {"schema_version": "1.0"}, fixture(asset(usage_permission="APPROVED"))]:
            self.error("REGISTRY_INVALID", lambda: self.open(data))

    def test_T05_schema_unavailable(self):
        with patch.object(core, "SCHEMA_PATH", Path(__file__).with_name("NONEXISTENT_SCHEMA_FIXTURE")):
            self.error("SCHEMA_INVALID", lambda: self.open(fixture(asset())))

    def test_T05_validator_schema_errors_preserved(self):
        from ecommerce_visual.validators.asset import registry_validator
        with patch.object(registry_validator, "SCHEMA_PATH", Path(__file__).with_name("NONEXISTENT_SCHEMA_FIXTURE")):
            err = self.error("SCHEMA_INVALID", lambda: self.open(fixture(asset())))
            self.assertEqual(err.upstream["error_count"], 1)
            self.assertEqual(err.upstream["errors"][0]["keyword"], "schema")

    def test_T06_duplicate_ids(self):
        self.error("DUPLICATE_ASSET_ID", lambda: self.open(fixture(asset(), asset(asset_name="different"))))
        self.error("REGISTRY_INVALID", lambda: self.open(fixture(asset(), asset())))

    def test_T06_same_sha_distinct_ids(self):
        self.assertEqual(len(self.open(fixture(asset("A"), asset("B"))).query()["records"]), 2)

    def test_T07_exact_filters_sort_page(self):
        repo = self.open(fixture(asset("C", product_id="P", sku_id="S"), asset("B"), asset("A", category="STYLE")))
        self.assertEqual([a["asset_id"] for a in repo.query(offset=1, limit=1)["records"]], ["B"])
        self.assertEqual(len(repo.query(product_id=None)["records"]), 2)
        self.assertEqual(len(repo.query()["records"]), 3)
        self.assertEqual(repo.query(product_id="P", sku_id="S", category="CHARACTER", asset_type="VISUAL_REFERENCE")["records"][0]["asset_id"], "C")
        self.assertEqual(repo.query(category="character")["records"], [])
        self.assertEqual(repo.query(offset=100)["records"], [])

    def test_T07_invalid_queries(self):
        repo = self.open(fixture(asset()))
        for kwargs in [dict(offset=True), dict(offset=-1), dict(offset=1.2), dict(limit=False),
                       dict(limit=0), dict(limit=1001), dict(limit="1"), dict(product_id=1),
                       dict(sku_id="bad/id"), dict(category=None), dict(asset_type=[])]:
            with self.subTest(kwargs=kwargs):self.error("INVALID_QUERY", lambda: repo.query(**kwargs))

    def test_T08_context_exact_nullable(self):
        repo = self.open(fixture(asset("A"), asset("B", product_id="P", sku_id="S")))
        self.assertEqual(repo.get("A", expected_product_id=None, expected_sku_id=None)["context_check"], "MATCH")
        self.assertEqual(repo.get("B", expected_product_id="P", expected_sku_id="S")["context_check"], "MATCH")
        self.error("PRODUCT_ID_MISMATCH", lambda: repo.get("B", expected_product_id=None))
        self.error("SKU_ID_MISMATCH", lambda: repo.get("B", expected_sku_id=None))
        self.error("INVALID_QUERY", lambda: repo.get("A", expected_product_id=True))

    def test_T16_no_expansion_or_permission_upgrade(self):
        refs=[dict(root="PRODUCT_ROOT",relative_path="not-read.json",sha256="b"*64)]
        repo=self.open(fixture(asset(source_refs=refs,approval_source="not-read.json")))
        for result in [repo.get("A"), repo.query()]:
            self.assertEqual(result["authorization"], "NOT_EVALUATED")
            self.assertEqual(result["fact_authority"], "NOT_EVALUATED")
            self.assertEqual(result["product_sku_ownership"], "NOT_TESTED")
            self.assertEqual(result["records"][0]["usage_permission"], "DENY")
        self.assertEqual(len(self.reader.calls), 1)

    def test_T17_defensive_input_output(self):
        data=fixture(asset(source_refs=[dict(root="PRODUCT_ROOT",relative_path="a.json",sha256="b"*64)]))
        repo=self.open(data)
        data["assets"][0]["asset_name"]="changed"
        result=repo.get("A");result["records"][0]["source_refs"][0]["relative_path"]="changed"
        result["records"][0]["usage_restrictions"].append("changed")
        repo.query()["records"].clear()
        self.assertEqual(repo.get("A")["records"][0]["asset_name"], "Synthetic")
        self.assertEqual(repo.get("A")["records"][0]["source_refs"][0]["relative_path"], "a.json")
        self.assertEqual(repo.get("A")["records"][0]["usage_restrictions"], [])

    def test_T18_static_snapshot_reopen(self):
        data=fixture(asset());repo=self.open(data)
        data["assets"].append(asset("B"))
        self.assertEqual(repo.get("B")["status"], "NOT_FOUND")
        new=self.open(data)
        self.assertEqual(new.get("B")["status"], "OK")
        self.assertEqual(repo.get("B")["status"], "NOT_FOUND")

    def test_T23_metadata_substitution(self):
        repo=self.open(fixture(asset()))
        class Fake:
            def get(self,*args,**kwargs):return repo.get(*args,**kwargs)
            def query(self,**kwargs):return repo.query(**kwargs)
            def inspect_file(self,*args,**kwargs):raise NotImplementedError("batch B")
        fake: core.AssetRepository = Fake()
        for implementation in [repo,fake]:
            self.assertEqual(implementation.get("A")["records"], [asset()])
            self.assertEqual(len(implementation.query()["records"]), 1)

    def test_explicit_dependencies_and_no_direct_constructor(self):
        with self.assertRaises(TypeError):core.JsonAssetRepository()
        self.error("REGISTRY_MISSING", lambda: core.JsonAssetRepository.open(None,device_config={"roots":{}},reader=Reader(fixture())))
        self.error("CONFIG_INVALID", lambda: core.JsonAssetRepository.open("r",device_config=None,reader=Reader(fixture())))
        self.error("REGISTRY_READ_FAILED", lambda: core.JsonAssetRepository.open("r",device_config={"roots":{}},reader=None))
        self.error("READER_NOT_VALIDATED", lambda: core.JsonAssetRepository.open(REGISTRY_REF,
                   device_config={"roots": {}}, reader=Reader(fixture())))


class FileInspectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / "assets"; self.root.mkdir()
        self.payload = b"synthetic bytes only"
        (self.root / "fixture.png").write_bytes(self.payload)
        self.config = {"device_id": "FIXTURE", "roots": {name: str(self.base) for name in ROOT_NAMES}}
        self.config["roots"]["RESOURCE_ROOT"] = str(self.root)

    def open(self, **changes):
        reader = assembled_reader(self, fixture(asset(sha256=hashlib.sha256(self.payload).hexdigest(), **changes)),
                                  base=self.base, config=self.config)
        return core.JsonAssetRepository.open(REGISTRY_REF, device_config=reader.device_config, reader=reader)

    def test_B_existing_without_hash_never_opens_bytes(self):
        repo = self.open()
        with patch.object(core.os, "open", side_effect=AssertionError("No asset-byte IO allowed")):
            result = repo.inspect_file("A")
        self.assertEqual(result["operation"], "inspect_file")
        self.assertEqual(result["file"]["target_status"], "FILE")
        self.assertEqual(result["file"]["sha_status"], "NOT_CHECKED")
        self.assertEqual(result["integrity"]["status"], "NOT_CHECKED")

    def test_B_hash_match_and_deep_result_copy(self):
        repo = self.open()
        result = repo.inspect_file("A", verify_sha=True)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["integrity"]["status"], "MATCH")
        self.assertEqual(result["file"]["sha_status"], "NOT_CHECKED")
        self.assertEqual(result["authorization"], "NOT_EVALUATED")
        self.assertEqual(result["fact_authority"], "NOT_EVALUATED")
        result["records"][0]["sha256"] = "b" * 64
        result["file"]["resolved_path"] = "changed"
        self.assertEqual(repo.get("A")["records"][0]["sha256"], hashlib.sha256(self.payload).hexdigest())

    def test_B_sha_mismatch_does_not_rewrite_asset_or_registry(self):
        repo = self.open()
        (self.root / "fixture.png").write_bytes(b"drift")
        result = repo.inspect_file("A", verify_sha=True)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["integrity"]["status"], "MISMATCH")
        self.assertEqual(result["errors"][0]["code"], "SHA_MISMATCH")
        self.assertEqual(result["errors"][0]["stage"], "integrity")
        self.assertEqual((self.root / "fixture.png").read_bytes(), b"drift")
        self.assertEqual(repo.get("A")["records"][0]["sha256"], hashlib.sha256(self.payload).hexdigest())

    def test_B_missing_and_directory_are_not_asset_not_found(self):
        repo = self.open()
        (self.root / "fixture.png").unlink()
        for mode in (False, True):
            result = repo.inspect_file("A", verify_sha=mode)
            self.assertEqual(result["file"]["target_status"], "MISSING")
            self.assertEqual(result["integrity"]["status"], "UNAVAILABLE" if mode else "NOT_CHECKED")
        (self.root / "fixture.png").mkdir()
        result = repo.inspect_file("A", verify_sha=True)
        self.assertEqual(result["file"]["target_status"], "DIRECTORY")
        self.assertEqual(result["errors"][0]["code"], "FILE_TYPE_UNSUPPORTED")

    def test_B_unknown_id_and_context_block_before_resolution(self):
        repo = self.open()
        with patch.object(core, "resolve_path", side_effect=AssertionError("Context must precede IO")):
            self.assertEqual(repo.inspect_file("MISSING")["status"], "NOT_FOUND")
            for kwargs,code in [(dict(expected_product_id="P"), "PRODUCT_ID_MISMATCH"),
                                (dict(expected_sku_id="S"), "SKU_ID_MISMATCH")]:
                with self.assertRaises(core.RepositoryError) as caught:repo.inspect_file("A", **kwargs)
                self.assertEqual(caught.exception.code, code)

    def test_B_invalid_hash_flag(self):
        repo = self.open()
        for flag in [None, 1, 0, "True"]:
            with self.assertRaises(core.RepositoryError) as caught:repo.inspect_file("A", verify_sha=flag)
            self.assertEqual((caught.exception.code,caught.exception.stage,caught.exception.location),
                             ("INVALID_QUERY","request","verify_sha"))

    def test_B_roots_snapshot_and_independent_devices(self):
        repo = self.open()
        self.config["roots"]["RESOURCE_ROOT"] = str(self.base / "missing")
        self.assertEqual(repo.inspect_file("A")["file"]["target_status"], "FILE")
        with self.assertRaises(core.RepositoryError) as caught:self.open().inspect_file("A")
        self.assertEqual(caught.exception.upstream["code"], "ROOT_NOT_FOUND")

    def test_B_real_resolver_unconfigured_root(self):
        self.config["roots"] = {}
        with self.assertRaises(core.RepositoryError) as caught:self.open().inspect_file("A")
        self.assertEqual((caught.exception.code,caught.exception.stage), ("CONFIG_INVALID","config"))
        self.assertEqual(caught.exception.upstream["code"], "CONFIG_INCOMPLETE")
        self.assertIsInstance(caught.exception.__cause__, core.PathResolutionError)
        with self.assertRaises(core.PathResolutionError) as direct:
            core.resolve_path("RESOURCE_ROOT", "fixture.png", {})
        self.assertEqual(direct.exception.code, "ROOT_NOT_CONFIGURED")

    def test_B_resolver_failure_chain_preserved(self):
        # Fault forwarding only; not a claim that mocked links are real Junctions.
        repo = self.open()
        for code in ["PATH_ESCAPE","BROKEN_SYMLINK","PATH_LOOP"]:
            original = core.PathResolutionError(code,"fixture", "controlled error")
            with patch.object(core,"resolve_path",side_effect=original):
                with self.assertRaises(core.RepositoryError) as caught:repo.inspect_file("A")
            self.assertIs(caught.exception.__cause__, original)
            self.assertEqual(caught.exception.upstream["code"], code)
            self.assertEqual(caught.exception.location, "fixture")

    def test_B_file_read_error_not_not_found(self):
        repo = self.open()
        original = PermissionError(13,"controlled denied")
        with patch.object(core.os,"open",side_effect=original):
            result = repo.inspect_file("A",verify_sha=True)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["integrity"]["status"], "UNAVAILABLE")
        error = result["errors"][0]
        self.assertEqual((error["code"],error["stage"]), ("FILE_READ_FAILED","integrity"))
        self.assertEqual(error["upstream"]["errno"], 13)
        self.assertIn("controlled denied",error["message"])

    def test_B_detects_replacement_before_read(self):
        repo = self.open();real_open = os.open
        def replace_then_open(path, flags):
            Path(path).unlink();Path(path).write_bytes(b"replacement")
            return real_open(path, flags)
        with patch.object(core.os,"open",side_effect=replace_then_open):
            result = repo.inspect_file("A",verify_sha=True)
        self.assertEqual(result["errors"][0]["code"], "FILE_CHANGED_DURING_READ")
        self.assertEqual(result["integrity"]["status"], "UNAVAILABLE")

    def test_B_real_windows_junctions(self):
        if os.name != "nt":self.skipTest("Windows Junction integration requires Windows")
        inside=self.root / "inside";inside.mkdir();(inside / "asset.bin").write_bytes(self.payload)
        outside=self.base / "outside";outside.mkdir();(outside / "asset.bin").write_bytes(self.payload)
        for name,target,expected in [("inside_link",inside,None),("escape_link",outside,"PATH_ESCAPE"),("broken_link",inside,"BROKEN_SYMLINK")]:
            with self.subTest(junction=name):
                link=self.root/name
                proc=subprocess.run(["cmd","/c","mklink","/J",str(link),str(target)],capture_output=True)
                print("B_JUNCTION",name,"exit",proc.returncode,"stdout",repr(proc.stdout),"stderr",repr(proc.stderr),flush=True)
                self.assertEqual(proc.returncode,0,repr(proc.stderr))
                self.addCleanup(os.rmdir,link)
                self.assertEqual(link.lstat().st_reparse_tag,0xA0000003)
                self.assertTrue(link.lstat().st_file_attributes & 0x10)
                print("B_JUNCTION_VERIFIED",name,link.lstat().st_file_attributes,os.readlink(link),flush=True)
                if expected=="BROKEN_SYMLINK":
                    (inside/"asset.bin").unlink();inside.rmdir()
                repo=self.open(relative_path=name+"/asset.bin")
                if expected:
                    with self.assertRaises(core.RepositoryError) as caught:repo.inspect_file("A",verify_sha=True)
                    self.assertEqual(caught.exception.upstream["code"],expected)
                else:self.assertEqual(repo.inspect_file("A",verify_sha=True)["integrity"]["status"],"MATCH")

    def test_B_detects_mutation_during_read(self):
        repo=self.open();path=self.root/"fixture.png";real_fdopen=os.fdopen
        class ChangingStream:
            def __init__(self,stream):self.stream=stream;self.changed=False
            def __enter__(self):return self
            def __exit__(self,*exc):self.stream.close()
            def fileno(self):return self.stream.fileno()
            def read(self,n):
                data=self.stream.read(n)
                if data and not self.changed:
                    self.changed=True
                    with path.open("ab") as writer:writer.write(b"new bytes")
                return data
        with patch.object(core.os,"fdopen",side_effect=lambda *args:ChangingStream(real_fdopen(*args))):
            result=repo.inspect_file("A",verify_sha=True)
        self.assertEqual(result["status"],"BLOCKED")
        self.assertEqual(result["integrity"]["status"],"UNAVAILABLE")
        self.assertEqual(result["errors"][0]["code"],"FILE_CHANGED_DURING_READ")


if __name__ == "__main__":
    unittest.main()
