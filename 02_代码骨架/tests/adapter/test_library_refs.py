"""39 approved obligations: synthetic data, real Factory/Repository integration.

Boundary fault injections below are not claimed as real Junction execution.
Original real Junction regression is run separately, unchanged, in the 91 suite.
"""
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

CODE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CODE / "src"))
from ecommerce_visual.adapters.resources import library_refs as adapter
from ecommerce_visual.adapters.resources.template_refs import TemplateAdapter
from ecommerce_visual.entrypoints.sku_render_trial import read_sku_style_reference
from ecommerce_visual.repositories.asset import registry as core
from ecommerce_visual.repositories.asset.reader import ReaderFactory
from ecommerce_visual.infrastructure.paths.path_resolver import PathResolutionError
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.production.candidates.sku_run_bindings import SkuStyleAssignment

ROOTS = ("PROJECT_ROOT", "RESOURCE_ROOT", "PRODUCT_ROOT", "TEMPLATE_ROOT", "RULE_ROOT",
         "WORKSPACE_ROOT", "OUTPUT_ROOT", "LOG_ROOT", "CACHE_ROOT")
REF = dict(root="PROJECT_ROOT", relative_path="registry.json")
LIBRARIES = ("CHARACTER", "PHOTOGRAPHY", "ACTION", "SCENE", "PRODUCT_ASSET", "STYLE",
             "DESIGN_ELEMENT", "HISTORICAL_OUTPUT")


def asset(identity="A", category="STYLE", **changes):
    value = dict(asset_id=identity, asset_name="Synthetic 合成", asset_type="VISUAL_REFERENCE",
                 category=category, resource_root="RESOURCE_ROOT", relative_path="asset.bin", sha256=hashlib.sha256(b"test").hexdigest(),
                 product_id=None, sku_id=None, version="R1", source="synthetic", provenance="test only",
                 source_refs=[], status="CANDIDATE", evidence_level="UNVERIFIED", usage_permission="REVIEW_REQUIRED",
                 usage_scope=[], usage_restrictions=["Not production approval"], created_at="2026-12-11T00:00:00Z")
    value.update(changes)
    return value


def registry(*records):
    return dict(schema_version="v2.asset-registry/1.0.0", registry_id="SYNTHETIC",
                created_at="2026-12-11T00:00:00Z", assets=list(records))


class Spy:
    """Test-only forwarding boundary; never a replacement backend claim."""
    def __init__(self, repository):self.repository, self.calls = repository, []
    def get(self, *args, **kwargs):
        self.calls.append(("get", args, deepcopy(kwargs)))
        return self.repository.get(*args, **kwargs)
    def query(self, **kwargs):
        self.calls.append(("query", (), deepcopy(kwargs)))
        return self.repository.query(**kwargs)
    def inspect_file(self, *args, **kwargs):
        self.calls.append(("inspect_file", args, deepcopy(kwargs)))
        return self.repository.inspect_file(*args, **kwargs)


class LibraryRefTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=CODE.parent
        paths=[root/p for p in ('.gitattributes','.gitignore','02_代码骨架/src/ecommerce_visual/repositories/asset/registry.py',
            '02_代码骨架/src/ecommerce_visual/repositories/asset/reader.py','02_代码骨架/src/ecommerce_visual/infrastructure/paths/path_resolver.py',
            '02_代码骨架/src/ecommerce_visual/models/asset/asset_model.py','02_代码骨架/src/ecommerce_visual/validators/asset/registry_validator.py',
            '02_代码骨架/src/ecommerce_visual/schemas/asset/registry.v2.schema.json')]
        cls.protection_before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.devices = {}
        for name in ("DEVICE_A", "DEVICE_B"):
            base = self.base / name; base.mkdir()
            roots = {}
            for key in ROOTS:
                path = base / key.lower(); path.mkdir(); roots[key] = str(path)
            config = dict(device_id=name, roots=roots)
            path = base / "device.json"; path.write_bytes(json.dumps(config).encode())
            (Path(roots["RESOURCE_ROOT"]) / "asset.bin").write_bytes(b"test")
            self.devices[name] = dict(config=config, path=path, roots=roots)

    def reader(self, name="DEVICE_A", **changes):
        d = self.devices[name]
        args = dict(device_config=d["path"], registry_ref=deepcopy(REF),
                    expected_config_sha256=hashlib.sha256(d["path"].read_bytes()).hexdigest(), expected_device_id=name)
        args.update(changes)
        return ReaderFactory.create(**args)

    def repo(self, *records, name="DEVICE_A"):
        d = self.devices[name]
        (Path(d["roots"]["PROJECT_ROOT"]) / "registry.json").write_bytes(json.dumps(registry(*records), ensure_ascii=False).encode())
        self.last_reader = self.reader(name)
        return core.JsonAssetRepository.open(REF, device_config=self.last_reader.device_config, reader=self.last_reader)

    def query(self, repo, **kwargs):return adapter.query_assets(repository=repo, library_id="STYLE", **kwargs)
    def get(self, repo, **kwargs):return adapter.get_asset_ref(repository=repo, library_id="STYLE", asset_id="A", **kwargs)
    def inspect(self, repo, **kwargs):return adapter.inspect_asset_ref(repository=repo, library_id="STYLE", asset_id="A", **kwargs)

    def test_sku_reads_shared_style_reference_and_checks_sha(self):
        record = asset(category="STYLE_REFERENCE", product_id="P",
                       usage_scope=["STYLE_REFERENCE"], usage_permission="APPROVED",
                       approval_source="synthetic-style-approval.json")
        self.repo(record)
        reader_a = self.last_reader
        templates_a = TemplateAdapter(reader=reader_a, device_config=reader_a.device_config, registry_ref=REF)
        self.repo(name="DEVICE_B")
        reader_b = self.last_reader
        templates_b = TemplateAdapter(reader=reader_b, device_config=reader_b.device_config, registry_ref=REF)
        ref = {key: record[key] for key in ("asset_id", "version", "sha256")}
        sku = TaskIdentity("P", "TASK", "RUN", "SKU", "SKU-01", "S")
        assignment = SkuStyleAssignment(**ref, production_lines=("MAIN", "CAROUSEL", "SKU"))
        self.assertEqual(read_sku_style_reference(sku, templates_a, assignment), ref)
        with self.assertRaisesRegex(TaskError, "SKU_STYLE_REFERENCE_BLOCKED"):
            read_sku_style_reference(sku, templates_b, assignment)
        path = Path(self.devices["DEVICE_A"]["roots"]["RESOURCE_ROOT"]) / record["relative_path"]
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(TaskError, "SKU_STYLE_REFERENCE_BLOCKED"):
            read_sku_style_reference(sku, templates_a, assignment)

    def error(self, kind, code, stage, location, call):
        with self.assertRaises(kind) as caught:call()
        e = caught.exception
        self.assertEqual(e.code, code); self.assertEqual(e.stage, stage); self.assertEqual(e.location, location)
        return e

    def legacy(self, **changes):
        record = asset(**changes)
        for k in ("category", "resource_root", "source_refs"):record.pop(k)
        raw = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
        identity = dict(archive_sha256="a"*64, member_path="portable_review/legacy.json", member_sha256="b"*64,
                        declared_original_source_sha256="c"*64, registry_id="LEGACY", record_pointer="/assets/0",
                        asset_id=record["asset_id"], version=record["version"], asset_sha256=record["sha256"],
                        legacy_record_payload_sha256=hashlib.sha256(raw).hexdigest())
        ref = dict(root="PROJECT_ROOT", relative_path="evidence.json", sha256="d"*64)
        subject = dict(registry_member_sha256=identity["member_sha256"], record_pointer="/assets/0",
                       record_payload_sha256=identity["legacy_record_payload_sha256"], asset_id=record["asset_id"],
                       version=record["version"], asset_sha256=record["sha256"])
        decisions = dict(contract_version=adapter.DECISION_VERSION, subject=subject,
            category=dict(value="STYLE", decision_ref=deepcopy(ref)),
            resource_root=dict(value="RESOURCE_ROOT", decision_ref=deepcopy(ref), locator=dict(
                expected_device_id="DEVICE_A", config_sha256="e"*64, logical_root="RESOURCE_ROOT", relative_path=record["relative_path"])),
            source_refs=dict(value=[dict(ref, field="/assets/0")], decision_ref=deepcopy(ref)))
        return record, identity, decisions

    def proposal(self, values):
        a,b,c = values
        return adapter.plan_legacy_record(legacy_record=a, legacy_identity=b, field_decisions=c)

    def test_Q01_eight_categories_real_repository(self):
        repo = self.repo(*(asset(str(i), category) for i,category in enumerate(LIBRARIES)))
        for i,category in enumerate(LIBRARIES):
            with self.subTest(category=category):
                out = adapter.query_library(repository=repo, library_id=category)
                self.assertEqual(out["status"], "OK")
                self.assertEqual([x["record"]["asset_id"] for x in out["items"]], [str(i)])
        self.assertEqual(len(self.last_reader.calls), 1)

    def test_Q02_types_are_forwarded_not_inferred(self):
        spy = Spy(self.repo(asset("A", asset_type="CAMERA_REFERENCE"), asset("B", asset_type="ACTION_REFERENCE")))
        self.assertEqual(len(self.query(spy)["items"]), 2)
        out = self.query(spy, asset_type="ACTION_REFERENCE")
        self.assertEqual(out["items"][0]["record"]["asset_id"], "B")
        self.assertEqual(spy.calls[-1][2]["asset_type"], "ACTION_REFERENCE")

    def test_Q03_unicode_case_and_category_schema(self):
        repo = self.repo(asset("模特甲"), asset("a"), asset("A"))
        for identity in ("模特甲", "a", "A"):
            out = adapter.get_asset_ref(repository=repo, library_id="STYLE", asset_id=identity)
            self.assertEqual(out["items"][0]["record"]["asset_id"], identity)
        for invalid in ("style", "TEMPLATE", None, [], ""):
            self.error(adapter.LibraryAdapterError, "ADAPTER_INVALID_LIBRARY", "request", "library_id",
                       lambda: adapter.query_assets(repository=repo, library_id=invalid))
        schema = adapter._schema()
        schema["$defs"]["asset"]["properties"]["category"] = dict(type="string", enum=["ONLY_OTHER"])
        with patch.object(adapter, "_schema", return_value=schema):
            self.error(adapter.LibraryAdapterError,"ADAPTER_CATEGORY_UNSUPPORTED","request","category",lambda:self.query(repo))
        invalid=self.base/"invalid-schema.json";invalid.write_bytes(b"{}")
        with patch.object(adapter,"SCHEMA_PATH",invalid):
            error=self.error(core.RepositoryError,"SCHEMA_INVALID","schema",str(invalid),lambda:self.query(repo))
        self.assertIsNotNone(error.__cause__)
        self.assertEqual(adapter.classify_failure(error)["category"],"SCHEMA_INVALID")

    def test_Q04_none_and_omission(self):
        spy = Spy(self.repo(asset("A"), asset("B", product_id="P", sku_id="S")))
        self.assertEqual(len(self.query(spy)["items"]), 2)
        self.assertNotIn("sku_id", spy.calls[-1][2])
        self.assertEqual(len(self.query(spy, sku_id=None)["items"]), 1)
        self.assertIsNone(spy.calls[-1][2]["sku_id"])
        self.assertEqual(self.query(spy, product_id="P", sku_id="S")["items"][0]["record"]["asset_id"], "B")

    def test_Q05_contiguous_pagination_and_exhaustion(self):
        repo = self.repo(*(asset(str(n)) for n in (4,1,3,0,2)))
        ids = []
        for offset in (0,2,4):ids.extend(x["record"]["asset_id"] for x in self.query(repo, offset=offset, limit=2)["items"])
        self.assertEqual(ids, ["0","1","2","3","4"])
        self.assertEqual(self.query(repo, offset=6, limit=2)["status"], "PAGE_EXHAUSTED")

    def test_Q06_empty_registry_and_empty_library(self):
        for records in ([], [asset(category="SCENE")]):
            out = self.query(self.repo(*records))
            self.assertEqual(out["status"], "EMPTY_LIBRARY"); self.assertEqual(out["items"], [])
            self.assertEqual(out["diagnostics"], [])

    def test_Q07_no_match(self):
        out = self.query(self.repo(asset(product_id="P")), product_id="OTHER")
        self.assertEqual(out["status"], "NO_MATCH"); self.assertEqual(out["items"], [])

    def test_Q08_probe_bound_and_no_fake_totals(self):
        spy = Spy(self.repo(asset(category="SCENE", product_id="P")))
        out = adapter.query_assets(repository=spy, library_id="SCENE", product_id="OTHER", offset=5)
        self.assertEqual(len(spy.calls), 3)
        self.assertEqual([x[2]["limit"] for x in spy.calls], [100,1,1])
        self.assertIsNone(out["pagination"]["total"]); self.assertIsNone(out["pagination"]["has_more"])

    def test_style_alias_preserves_category_and_merges_pages(self):
        repo = self.repo(asset("B", category="STYLE_REFERENCE", product_id="P"),
                         asset("A", product_id="P"), asset("C", product_id="P"),
                         asset("D", category="SCENE", product_id="P"))
        first = self.query(repo, product_id="P", limit=2)
        second = self.query(repo, product_id="P", offset=2, limit=2)
        self.assertEqual([item["record"]["asset_id"] for item in first["items"]], ["A", "B"])
        self.assertEqual(first["items"][1]["record"]["category"], "STYLE_REFERENCE")
        self.assertEqual([item["record"]["asset_id"] for item in second["items"]], ["C"])
        self.assertEqual(self.query(repo, product_id="OTHER")["status"], "NO_MATCH")
        checked = adapter.inspect_asset_ref(repository=repo, library_id="STYLE", asset_id="B",
                                            expected_product_id="P", verify_sha=True)
        self.assertEqual(checked["status"], "OK")
        self.assertEqual(checked["items"][0]["integrity"]["status"], "MATCH")
        other = adapter.get_asset_ref(repository=repo, library_id="SCENE", asset_id="B")
        self.assertEqual(other["diagnostics"][0]["code"], "LIBRARY_MISMATCH")

    def test_Q09_invalid_queries_and_unknown_exception(self):
        repo = self.repo(asset())
        for kwargs in (dict(offset=-1),dict(offset=True),dict(limit=0),dict(limit=1001),dict(limit=True)):
            self.error(adapter.LibraryAdapterError,"ADAPTER_INVALID_REQUEST","request","pagination",lambda:self.query(repo,**kwargs))
        self.error(core.RepositoryError,"INVALID_QUERY","request","asset_type",lambda:self.query(repo,asset_type=""))
        fault = RuntimeError("unknown test fault")
        with patch.object(Spy,"query",side_effect=fault):
            with self.assertRaises(RuntimeError) as caught:self.query(Spy(repo))
        self.assertIs(caught.exception, fault)
        self.assertEqual(adapter.classify_failure(fault)["category"], "UNKNOWN_ERROR")

    def test_G01_get_and_not_found_keep_fields(self):
        spy = Spy(self.repo(asset()))
        out = self.get(spy)
        self.assertEqual(out["items"][0]["record"], asset())
        self.assertEqual(spy.calls[0],("get",("A",),{}))
        absent = adapter.inspect_library_item(repository=spy, library_id="STYLE", asset_id="MISSING",verify_sha=True)
        self.assertEqual(absent["status"],"NOT_FOUND"); self.assertEqual(spy.calls[-1][0],"get")
        self.assertEqual(absent["checks"]["version"],"NOT_CHECKED")

    def test_G02_context_mismatch_and_original_cause(self):
        repo = self.repo(asset(product_id="P",sku_id="S"))
        for kw,code,location in [(dict(expected_product_id="OTHER"),"PRODUCT_ID_MISMATCH","product_id"),
                                 (dict(expected_sku_id="OTHER"),"SKU_ID_MISMATCH","sku_id")]:
            exc=self.error(core.RepositoryError,code,"context",location,lambda:self.get(repo,**kw))
            self.assertIsNotNone(exc.__cause__)
        out=adapter.get_asset_ref(repository=repo,library_id="SCENE",asset_id="A")
        self.assertEqual(out["diagnostics"][0]["code"],"LIBRARY_MISMATCH")
        self.assertEqual((out["diagnostics"][0]["stage"],out["diagnostics"][0]["location"]),("context","category"))
        self.assertEqual(out["status"],"BLOCKED")

    def test_G03_versions_and_metadata_hash_are_not_file_integrity(self):
        repo=self.repo(asset())
        out=self.get(repo,expected_version="R1",expected_sha256=asset()["sha256"])
        self.assertEqual(out["checks"],dict(version="MATCH",metadata_sha="MATCH"))
        self.assertEqual(out["items"][0]["integrity"]["status"],"NOT_CHECKED")
        for kw,code in [(dict(expected_version="r1"),"VERSION_MISMATCH"),(dict(expected_sha256="0"*64),"EXPECTED_SHA_MISMATCH")]:
            out=self.get(repo,**kw);self.assertEqual(out["diagnostics"][0]["code"],code);self.assertEqual(out["items"],[])
            self.assertEqual((out["diagnostics"][0]["stage"],out["diagnostics"][0]["location"]),
                             ("context","version" if code=="VERSION_MISMATCH" else "sha256"))
        for kw,key in [(dict(expected_version=None),"expected_version"),(dict(expected_sha256="ABC"),"expected_sha256")]:
            self.error(adapter.LibraryAdapterError,"ADAPTER_INVALID_REQUEST","request",key,lambda:self.get(repo,**kw))

    def test_G04_deep_copy_and_snapshot_isolation(self):
        row=asset(source_refs=[dict(root="PROJECT_ROOT",relative_path="evidence.json",sha256="a"*64)])
        repo=self.repo(row);first=self.get(repo);first["items"][0]["record"]["source_refs"][0]["root"]="CACHE_ROOT"
        first["repository_evidence"][0]["records"][0]["usage_restrictions"].append("mutation")
        (Path(self.devices["DEVICE_A"]["roots"]["PROJECT_ROOT"])/"registry.json").write_text(json.dumps(registry(asset("B"))))
        self.assertEqual(self.get(repo)["items"][0]["record"],row)
        self.assertEqual(self.get(self.repo(asset("B")))["status"],"NOT_FOUND")

    def test_I01_no_hash_and_explicit_permission_denial(self):
        repo=self.repo(asset())
        with patch.object(core.os,"open",side_effect=AssertionError("asset bytes must not be read")):
            out=self.inspect(repo)
        self.assertEqual(out["items"][0]["integrity"]["status"],"NOT_CHECKED")
        spy=Spy(self.repo(asset(usage_permission="DENY")))
        self.assertEqual(self.get(spy)["items"][0]["permission_status"],"DENY")
        self.assertEqual(self.query(spy)["items"][0]["permission_diagnostics"][0]["code"],"PERMISSION_DENIED")
        out=self.inspect(spy,verify_sha=True)
        self.assertEqual(out["status"],"BLOCKED");self.assertEqual(out["diagnostics"][0]["code"],"PERMISSION_DENIED")
        self.assertEqual((out["diagnostics"][0]["stage"],out["diagnostics"][0]["location"]),("permission","usage_permission"))
        self.assertFalse(any(c[0]=="inspect_file" for c in spy.calls))

    def test_I02_real_file_hash_match_and_mismatch(self):
        repo=self.repo(asset());out=self.inspect(repo,verify_sha=True)
        self.assertEqual(out["items"][0]["integrity"]["status"],"MATCH")
        file=Path(self.devices["DEVICE_A"]["roots"]["RESOURCE_ROOT"])/"asset.bin";file.write_bytes(b"changed")
        out=self.inspect(repo,verify_sha=True)
        self.assertEqual(out["status"],"BLOCKED")
        self.assertEqual(out["repository_evidence"][-1]["errors"][0]["code"],"SHA_MISMATCH")
        self.assertEqual(file.read_bytes(),b"changed")

    def test_I03_missing_directory_read_errors(self):
        repo=self.repo(asset());file=Path(self.devices["DEVICE_A"]["roots"]["RESOURCE_ROOT"])/"asset.bin";file.unlink()
        out=self.inspect(repo,verify_sha=True);self.assertEqual(out["repository_evidence"][-1]["errors"][0]["code"],"FILE_UNAVAILABLE")
        file.mkdir();out=self.inspect(repo,verify_sha=True)
        self.assertEqual(out["repository_evidence"][-1]["errors"][0]["code"],"FILE_TYPE_UNSUPPORTED")
        file.rmdir();file.write_bytes(b"test")
        with patch.object(core.os,"open",side_effect=PermissionError("injected read fault")):
            out=self.inspect(repo,verify_sha=True)
        self.assertEqual(out["repository_evidence"][-1]["errors"][0]["code"],"FILE_READ_FAILED")
        self.assertEqual(out["repository_evidence"][-1]["errors"][0]["stage"],"integrity")

    def test_I04_failed_precheck_never_inspects(self):
        spy=Spy(self.repo(asset()));out=self.inspect(spy,expected_version="wrong",verify_sha=True)
        self.assertEqual(out["status"],"BLOCKED");self.assertEqual([c[0] for c in spy.calls],["get"])
        self.error(adapter.LibraryAdapterError,"ADAPTER_INVALID_REQUEST","request","verify_sha",lambda:self.inspect(spy,verify_sha=1))

    def test_I05_resolution_error_chain_is_same_exception(self):
        repo=self.repo(asset())
        for code in ("PATH_ESCAPE","BROKEN_SYMLINK"):
            cause=PathResolutionError(code,"synthetic-boundary","test only; not a real Junction")
            with patch.object(core,"resolve_path",side_effect=cause):
                with self.assertRaises(core.RepositoryError) as caught:self.inspect(repo,verify_sha=True)
            e=caught.exception;self.assertIs(e.__cause__,cause);self.assertEqual(e.upstream["code"],code)
            self.assertEqual(e.stage,"resolve");self.assertEqual(e.location,"synthetic-boundary")
            self.assertEqual(adapter.classify_failure(e)["category"],"PATH_RESOLUTION_FAILED")
        injected=core.RepositoryError("PATH_RESOLUTION_FAILED","resolve","p","fault")
        with patch.object(Spy,"inspect_file",side_effect=injected):
            with self.assertRaises(core.RepositoryError) as caught:self.inspect(Spy(repo))
        self.assertIs(caught.exception,injected)

    def test_I06_inconsistent_inspection_identity_rejected(self):
        repo=self.repo(asset());wrong=repo.inspect_file("A");wrong["records"][0]["version"]="R2"
        with patch.object(Spy,"inspect_file",return_value=wrong):out=self.inspect(Spy(repo))
        self.assertEqual(out["diagnostics"][0]["code"],"RESULT_IDENTITY_CHANGED")
        self.assertEqual(out["status"],"BLOCKED")

    def test_D01_real_devices_different_roots(self):
        for name in self.devices:
            repo=self.repo(asset(asset_name=name),name=name)
            out=self.inspect(repo,verify_sha=True)
            self.assertEqual(out["items"][0]["record"]["asset_name"],name)
            self.assertTrue(Path(out["items"][0]["file"]["resolved_path"]).is_relative_to(Path(self.devices[name]["roots"]["RESOURCE_ROOT"])))

    def test_D02_cross_readers_and_wrong_config_pin(self):
        self.repo(asset());a=self.last_reader;self.repo(asset(),name="DEVICE_B");b=self.last_reader
        for reader,config in [(a,b.device_config),(b,a.device_config)]:
            self.error(core.RepositoryError,"CONFIG_IDENTITY_MISMATCH","bind","device_config",
                       lambda:core.JsonAssetRepository.open(REF,device_config=config,reader=reader))
        self.error(core.RepositoryError,"CONFIG_SHA_MISMATCH","config",str(self.devices["DEVICE_A"]["path"]),
                   lambda:self.reader(expected_config_sha256="0"*64))

    def test_D03_config_change_during_empty_probe_not_empty(self):
        repo=self.repo(asset());spy=Spy(repo);original=spy.query
        def changed(**kwargs):
            result=original(**kwargs)
            self.devices["DEVICE_A"]["path"].write_text("{}")
            return result
        with patch.object(spy,"query",side_effect=changed):
            with self.assertRaises(core.RepositoryError) as caught:self.query(spy,product_id="NO")
        self.assertEqual(caught.exception.code,"CONFIG_CHANGED")
        self.assertEqual(adapter.classify_failure(caught.exception)["category"],"CONFIG_ERROR")

    def test_D04_invalid_roots_placeholder_and_registry_boundary(self):
        self.repo(asset());d=self.devices["DEVICE_A"]
        self.error(core.RepositoryError,"PATH_RESOLUTION_FAILED","resolve",str(self.base/"outside.json"),
                   lambda:self.reader(registry_ref=self.base/"outside.json"))
        for mutate in (lambda c:c["roots"].pop("RESOURCE_ROOT"),lambda c:c["roots"].update(RESOURCE_ROOT="<RESOURCE>")):
            c=deepcopy(d["config"]);mutate(c);d["path"].write_text(json.dumps(c))
            with self.assertRaises(core.RepositoryError) as caught:self.reader()
            self.assertEqual(caught.exception.code,"CONFIG_INVALID");self.assertIsNotNone(caught.exception.__cause__)

    def test_D05_traversal_rejected_without_second_resolver(self):
        self.error(core.RepositoryError,"REGISTRY_INVALID","validate","",lambda:self.repo(asset(relative_path="../device_b/asset.bin")))

    def test_L01_complete_field_proposal_is_not_admission(self):
        out=self.proposal(self.legacy())
        self.assertEqual(out["status"],"PROPOSED");self.assertFalse(out["runtime_readable"])
        self.assertEqual(set(out["proposed_fields"]),{"category","resource_root","source_refs"})
        self.assertEqual(out["full_registry_validation"],"NOT_RUN");self.assertNotIn("assets",out)
        self.assertEqual(out["field_evidence"]["category"]["integrity"],"DECLARED_NOT_VERIFIED")
        a,b,c=self.legacy()
        self.assertEqual(adapter.propose_legacy_mapping(a,legacy_identity=b,field_decisions=c),out)

    def test_L02_missing_conflicting_and_non_asset_classifications(self):
        values=self.legacy();values[2].pop("category");out=self.proposal(values)
        self.assertIn("category",out["unresolved_fields"])
        self.assertEqual(out["diagnostics"][0],dict(code="CATEGORY_UNRESOLVED",stage="legacy_mapping",location="category",message="Explicit consistent field evidence required"))
        values=self.legacy();values[2]["subject"]["asset_id"]="B"
        self.assertEqual(self.proposal(values)["status"],"CONFLICT")
        a,b,c=self.legacy();c={k:v for k,v in c.items() if k in {"contract_version","subject"}}
        c["out_of_scope"]=dict(reason="Prompt template is a separate module",decision_ref=dict(root="PROJECT_ROOT",relative_path="decision.json",sha256="d"*64))
        self.assertEqual(self.proposal((a,b,c))["status"],"NOT_APPLICABLE")

    def test_L03_resource_requires_locator_and_no_path_repair(self):
        for mutate in (lambda d:d.pop("resource_root"),lambda d:d["resource_root"].update(value="TEMPLATE_ROOT"),
                       lambda d:d["resource_root"]["locator"].update(relative_path="other.bin")):
            a,b,c=self.legacy();mutate(c);out=self.proposal((a,b,c))
            self.assertIn("resource_root",out["unresolved_fields"])
            self.assertEqual(out["legacy_record"]["relative_path"],"asset.bin")

    def test_L04_source_refs_not_fabricated(self):
        for path in ("package.zip!member","../escape.json","C:/absolute.json"):
            a,b,c=self.legacy();c["source_refs"]["value"][0]["relative_path"]=path
            self.assertIn("source_refs",self.proposal((a,b,c))["unresolved_fields"])
        a,b,c=self.legacy();c["source_refs"]["value"]=[];out=self.proposal((a,b,c))
        self.assertEqual(out["proposed_fields"]["source_refs"],[]);self.assertIn("source_refs",out["unresolved_fields"])
        out=adapter.propose_legacy_mapping(a)
        self.assertEqual(out["status"],"INSUFFICIENT_EVIDENCE");self.assertFalse(out["runtime_readable"])

    def test_L05_original_and_derivative_digest_separation(self):
        a,b,c=self.legacy();out=self.proposal((a,b,c))
        self.assertNotEqual(out["legacy_identity"]["member_sha256"],out["legacy_identity"]["declared_original_source_sha256"])
        c["subject"]["registry_member_sha256"]=b["declared_original_source_sha256"]
        self.assertEqual(self.proposal((a,b,c))["status"],"CONFLICT")

    def test_L06_record_and_decision_pins_rejected(self):
        for key in ("asset_id","version","sha256"):
            a,b,c=self.legacy();a[key]="mutation"
            self.error(adapter.LibraryAdapterError,"ADAPTER_LEGACY_INPUT_INVALID","legacy_input","legacy_record_payload_sha256",lambda:self.proposal((a,b,c)))
        a,b,c=self.legacy();c["validated"]=True
        self.error(adapter.LibraryAdapterError,"ADAPTER_LEGACY_INPUT_INVALID","legacy_input","field_decisions",lambda:self.proposal((a,b,c)))

    def test_L07_other_old_differences_are_preserved(self):
        a,b,c=self.legacy(version=None,created_at="2026-11-11",usage_scope=["OLD UNMAPPED SCOPE"])
        out=self.proposal((a,b,c));self.assertEqual(out["status"],"NEEDS_REVIEW")
        self.assertEqual(out["legacy_record"],a);self.assertIsNone(out["legacy_record"]["version"])
        self.assertEqual(out["full_registry_validation"],"NOT_RUN")

    def test_L08_no_permission_or_fact_promotion(self):
        for permission in ("DENY","UNKNOWN","USER_APPROVED_M04_T01_USE"):
            a,b,c=self.legacy(usage_permission=permission,evidence_level="AI_GENERATED_NOT_PRODUCT_FACT")
            out=self.proposal((a,b,c))
            self.assertEqual(out["legacy_record"]["usage_permission"],permission)
            self.assertEqual(out["legacy_record"]["evidence_level"],"AI_GENERATED_NOT_PRODUCT_FACT")
            self.assertEqual(out["authorization"],"NOT_EVALUATED")

    def test_L09_proposal_does_not_mutate_nested_inputs(self):
        values=self.legacy();before=deepcopy(values);out=self.proposal(values)
        self.assertEqual(values,before)
        values[2]["source_refs"]["value"][0]["root"]="CACHE_ROOT"
        self.assertEqual(out["proposed_fields"]["source_refs"][0]["root"],"PROJECT_ROOT")
        out["legacy_record"]["usage_restrictions"].append("changed")
        self.assertEqual(values[0],before[0])

    def test_L10_legacy_and_fake_reader_never_bypass_core(self):
        old,_,_=self.legacy()
        self.error(core.RepositoryError,"REGISTRY_INVALID","validate","",lambda:self.repo(old))
        self.error(core.RepositoryError,"READER_NOT_VALIDATED","bind","reader",lambda:core.JsonAssetRepository.open(
            REF,device_config=self.last_reader.device_config,reader=lambda _:registry(old)))

    def test_R01_existing_regression_method_set_retained(self):
        for name,count in [("test_asset_model.py",25),("test_asset_repository.py",33),("test_asset_reader_binding.py",33)]:
            tree=ast.parse((CODE/"tests/unit"/name).read_text("utf-8-sig"))
            methods=[n.name for c in tree.body if isinstance(c,ast.ClassDef) for n in c.body if isinstance(n,ast.FunctionDef) and n.name.startswith("test_")]
            self.assertEqual(len(methods),count)

    def test_R02_original_junction_scenarios_retained(self):
        tree=ast.parse((CODE/"tests/unit/test_asset_repository.py").read_text("utf-8-sig"))
        method=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=="test_B_real_windows_junctions")
        literals={n.value for n in ast.walk(method) if isinstance(n,ast.Constant) and isinstance(n.value,str)}
        self.assertTrue({"inside_link","escape_link","broken_link","PATH_ESCAPE","BROKEN_SYMLINK"}<=literals)
        self.assertTrue({"mklink","/J"}<=literals)

    def test_R03_critical_checks_survive_optimized_mode(self):
        self.assertIs(adapter.query_library,adapter.query_assets)
        self.assertIs(adapter.get_library_item,adapter.get_asset_ref)
        self.assertIs(adapter.inspect_library_item,adapter.inspect_asset_ref)
        tree=ast.parse(Path(adapter.__file__).read_text("utf-8-sig"))
        self.assertFalse(any(isinstance(n,ast.Assert) for n in ast.walk(tree)))
        self.error(adapter.LibraryAdapterError,"ADAPTER_INVALID_LIBRARY","request","library_id",lambda:adapter.query_assets(repository=self.repo(),library_id="bad"))

    def test_P01_approved_pins_not_replaced(self):
        # Exact approved 16 pins are additionally gated by the batch runner.
        for path,expected in self.protection_before.items():
            with self.subTest(path=str(path)):self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),expected)

    def test_P02_pure_proposal_and_no_cross_module_side_effects(self):
        values=self.legacy()
        with patch.object(Path,"read_bytes",side_effect=AssertionError("pure proposal must not read files")),patch.object(Path,"write_bytes",side_effect=AssertionError("no writes")):
            out=self.proposal(values)
        self.assertEqual(out["status"],"PROPOSED")
        tree=ast.parse(Path(adapter.__file__).read_text("utf-8-sig"))
        modules=[n.module for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
        self.assertFalse(any(s and any(part in s for part in ("quality","delivery","prompt","production")) for s in modules))


if __name__ == "__main__":unittest.main(verbosity=2)
