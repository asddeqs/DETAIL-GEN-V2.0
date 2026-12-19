"""01B-1 Schema组件夹具；不读取素材，不实施Repository/Model/预填。

仅使用标准库和已安装的PowerShell Test-Json所带JsonSchema.Net。
不安装依赖，不实现第二个验证器，不以结构通过宣称事实/授权/跨设备通过。
"""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import unittest


SCHEMA_PATH = (Path(__file__).resolve().parents[2] / "src/ecommerce_visual/"
               "schemas/asset/registry.v2.schema.json")

# Input is data on stdin, never interpolated into PowerShell source. All schema
# references are local; no network fetch or native DETAIL module is involved.
ENGINE = r"""
$ErrorActionPreference='Stop'
$request=[Console]::In.ReadToEnd() | ConvertFrom-Json -AsHashtable
$null=Test-Json -Json '{}' -Schema '{"type":"object"}'
$schema=[Json.Schema.JsonSchema]::FromText(($request.schema | ConvertTo-Json -Depth 100 -Compress))
$options=[Json.Schema.EvaluationOptions]::new()
$options.RequireFormatValidation=$true
$options.OutputFormat=[Json.Schema.OutputFormat]::Hierarchical
$results=@(foreach($case in $request.cases) {
    $document=[System.Text.Json.Nodes.JsonNode]::Parse(($case.document | ConvertTo-Json -Depth 100 -Compress))
    $result=$schema.Evaluate($document,$options)
    [ordered]@{name=$case.name;valid=$result.IsValid}
})
[ordered]@{engine=[Json.Schema.JsonSchema].Assembly.FullName;pwsh=$PSVersionTable.PSVersion.ToString();results=$results} | ConvertTo-Json -Depth 10 -Compress
"""


def fixture():
    """Entirely synthetic metadata, never registered or used for production."""
    return {
        "schema_version": "v2.asset-registry/1.0.0", "registry_id": "TEST_ONLY",
        "created_at": "2026-12-09T10:00:00+08:00",
        "assets": [{
            "asset_id": "FIXTURE_ASSET", "asset_name": "组件夹具",
            "asset_type": "REAL_PRODUCT_PHOTO", "category": "TEST_ONLY",
            "resource_root": "RESOURCE_ROOT", "relative_path": "fixtures/photo.png",
            "sha256": "a" * 64, "product_id": "FIXTURE_PRODUCT", "sku_id": None,
            "version": "TEST-1", "source": "synthetic test", "provenance": "not real data",
            "source_refs": [], "status": "CANDIDATE", "evidence_level": "UNVERIFIED",
            "usage_permission": "DENY", "usage_scope": [], "usage_restrictions": [],
            "created_at": "2026-12-09T02:00:00Z",
        }],
    }


class RegistrySchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pwsh = shutil.which("pwsh")
        if not pwsh:
            raise RuntimeError("BLOCKED: installed pwsh JSON Schema engine required; no install attempted")
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        cls.groups = {}
        cases = []

        def add(group, label, valid, mutate):
            doc = fixture()
            mutate(doc)
            name = group + ":" + label
            cls.groups.setdefault(group, []).append((name, valid))
            cases.append({"name": name, "document": doc})

        def asset(group, key, values, valid=False):
            for i, value in enumerate(values):
                add(group, key + str(i), valid,
                    lambda d, k=key, v=value: d["assets"][0].__setitem__(k, v))

        add("valid", "candidate_denied", True, lambda d: None)
        add("valid", "empty_registry", True, lambda d: d.update(assets=[]))
        add("valid", "non_product_reference", True,
            lambda d: d["assets"][0].update(product_id=None, sku_id=None, asset_type="STYLE_REFERENCE"))
        add("valid", "sku_and_product", True, lambda d: d["assets"][0].update(sku_id="SKU_FIXTURE"))
        for key, bad in (("assets", {}), ("assets", None), ("registry_id", "C:/identity"), ("created_at", None)):
            add("root_types", key + repr(bad), False, lambda d, k=key, b=bad: d.__setitem__(k, b))
        for key in cls.schema["required"]:
            add("required", "root_" + key, False, lambda d, k=key: d.pop(k))
        for key in cls.schema["$defs"]["asset"]["required"]:
            add("required", "asset_" + key, False, lambda d, k=key: d["assets"][0].pop(k))
        for key in ("asset_id", "asset_name", "version", "source", "provenance", "category"):
            asset("types", key, [None, 1, True, {}, [], "", "   "])
        for key in ("source_refs", "usage_scope", "usage_restrictions"):
            asset("types", key, [None, "value", {}, True])
        asset("types", "product_id", [1, True, [], "", " product "])
        asset("types", "sku_id", [1, {}, ""])
        asset("enums", "asset_type", ["ALIEN_TYPE"])
        asset("enums", "status", ["AUTO_APPROVED"])
        asset("enums", "evidence_level", ["SHA_IS_TRUTH"])
        asset("enums", "usage_permission", ["AUTO_ALLOW"])
        asset("enums", "usage_scope", [["ANYTHING"]])
        asset("sha", "sha256", ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 64 + "\n", None])
        asset("paths", "relative_path", ["/a.png", "C:/a.png", "//server/a", "a\\b.png", "../a", "a/../b", "./a", "a/./b", "a//b", "a/", "a./b", "a /b", "NUL.png", "a/CON", "a/CoM1.json", "a/LPT².txt", "a/CONIN$.txt", "a\nb", "a?b", "a:b", "a\u007fb"])
        asset("paths_valid", "relative_path", ["产品/图片一.png", "a/.hidden", "a/COM10.png", "a/logo-v1.0.png"], True)
        for key in ("created_at",):
            asset("dates", key, ["2026-12-09", "2026-12-09T02:00:00", "2026-13-09T02:00:00Z", "2026-02-30T02:00:00Z", "2026-12-09T25:00:00Z", "2026-12-09T02:00:00Z\n"])
        asset("dates", "created_at", ["1900-02-29T00:00:00Z", "2100-02-29T00:00:00Z", "2026-04-31T00:00:00Z", "2026-12-09T00:60:00Z", "2026-12-09T00:00:60Z"])
        asset("dates_valid", "created_at", ["2000-02-29T00:00:00Z", "2024-02-29T23:59:59.123+08:00", "2026-04-30T00:00:00-05:30"], True)
        add("unknown", "root", False, lambda d: d.update(product_facts={"color": "guessed"}))
        add("unknown", "asset", False, lambda d: d["assets"][0].update(color="guessed"))
        add("version", "v1_rejected", False, lambda d: d.update(schema_version="1.0"))
        asset("sku", "product_id", [None], True)
        add("sku", "sku_without_product", False, lambda d: d["assets"][0].update(product_id=None, sku_id="SKU"))
        source = {"root": "PRODUCT_ROOT", "relative_path": "fixtures/source.json", "sha256": "b" * 64, "field": "source-field"}
        asset("source", "source_refs", [[source]], True)
        for bad in ({**source, "root": "C:/local"}, {**source, "relative_path": "../x"},
                    {**source, "sha256": "wrong"}, {**source, "extra": True},
                    {k: v for k, v in source.items() if k != "sha256"}):
            asset("source_invalid", "source_refs", [[bad]])
        for permission in cls.schema["$defs"]["asset"]["properties"]["usage_permission"]["enum"]:
            if permission in {"DENY", "REVIEW_REQUIRED"}:
                continue
            add("permission", permission + "_without_evidence", False,
                lambda d, p=permission: d["assets"][0].update(usage_permission=p, usage_scope=["TECHNICAL_PREVIEW"]))
            add("permission", permission + "_declared_only", True,
                lambda d, p=permission: d["assets"][0].update(usage_permission=p, usage_scope=["TECHNICAL_PREVIEW"], approval_source="approvals/fixture.json"))
        asset("permission", "approval_source", ["C:/approval.json", "../approval.json", "approval.svg"])
        for kind in ("GENERATED_IMAGE", "GENERATED_IMAGE_REVISION", "AI_GENERATED_PRODUCT_DETAIL"):
            add("generated", kind + "_not_fact", True,
                lambda d, k=kind: d["assets"][0].update(asset_type=k, evidence_level="AI_GENERATED_NOT_PRODUCT_FACT", usage_scope=["TECHNICAL_PREVIEW"]))
            add("generated", kind + "_false_fact", False,
                lambda d, k=kind: d["assets"][0].update(asset_type=k, evidence_level="DOCUMENTED_VISUAL", usage_scope=["PRODUCT_FACT"]))
        add("generated", "ai_not_real_photo", False, lambda d: d["assets"][0].update(evidence_level="AI_GENERATED_NOT_PRODUCT_FACT"))
        add("generated", "ai_no_fact_purpose", False, lambda d: d["assets"][0].update(asset_type="GENERATED_IMAGE", evidence_level="AI_GENERATED_NOT_PRODUCT_FACT", usage_scope=["PRODUCT_FACT"]))
        add("facts", "declaration_not_approval", True, lambda d: d["assets"][0].update(usage_scope=["PRODUCT_FACT"], evidence_level="USER_CONFIRMED_SCOPE", source_refs=[source]))
        add("facts", "requires_source", False, lambda d: d["assets"][0].update(usage_scope=["PRODUCT_FACT"], evidence_level="USER_CONFIRMED_SCOPE"))
        add("duplicates", "whole_record", False, lambda d: d["assets"].append(copy.deepcopy(d["assets"][0])))

        def duplicate_id(d):
            second = copy.deepcopy(d["assets"][0])
            second["relative_path"] = "fixtures/other.png"
            d["assets"].append(second)
        # Deliberately accepted by standard JSON Schema: explicit boundary,
        # not a claim that production ID uniqueness has been implemented.
        add("runtime_boundary", "same_id_different_record", True, duplicate_id)
        add("runtime_boundary", "unknown_foreign_sku", True, lambda d: d["assets"][0].update(sku_id="EXTERNAL_LOOKUP_NOT_IMPLEMENTED"))
        asset("runtime_boundary", "relative_path", ["fixtures/nonexistent.png"], True)
        before = json.dumps(cases, ensure_ascii=False, sort_keys=True)
        proc = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command", ENGINE],
                              input=json.dumps({"schema": cls.schema, "cases": cases}, ensure_ascii=True),
                              text=True, encoding="utf-8", capture_output=True, timeout=60)
        if proc.returncode:
            raise RuntimeError(proc.stderr)
        cls.engine_result = json.loads(proc.stdout.lstrip("\ufeff"))
        cls.results = {r["name"]: r["valid"] for r in cls.engine_result["results"]}
        cls.input_unchanged = before == json.dumps(cases, ensure_ascii=False, sort_keys=True)
        print("SCHEMA_ENGINE " + cls.engine_result["engine"] + "; pwsh=" + cls.engine_result["pwsh"])
        print("SCHEMA_CASES " + str(len(cases)) + "; synthetic only; runtime boundaries explicitly tested")

    def check_group(self, group):
        for name, expected in self.groups[group]:
            with self.subTest(case=name):
                self.assertEqual(self.results[name], expected, name)

    def test_valid_and_empty_registry(self): self.check_group("valid")
    def test_root_types(self): self.check_group("root_types")
    def test_required_fields(self): self.check_group("required")
    def test_types_null_and_empty(self): self.check_group("types")
    def test_enum_contract(self): self.check_group("enums")
    def test_sha_format_only(self): self.check_group("sha")
    def test_unsafe_paths(self): self.check_group("paths")
    def test_valid_relative_paths(self): self.check_group("paths_valid")
    def test_real_dates_and_timezone(self):
        self.check_group("dates")
        self.check_group("dates_valid")
    def test_unknown_fields_no_second_fact_store(self): self.check_group("unknown")
    def test_independent_v2_version(self): self.check_group("version")
    def test_local_product_sku_constraint(self): self.check_group("sku")
    def test_source_references(self):
        self.check_group("source")
        self.check_group("source_invalid")
    def test_permission_declarations_do_not_grant_authority(self): self.check_group("permission")
    def test_generated_images_never_fact_evidence(self): self.check_group("generated")
    def test_fact_scope_minimum_structure_only(self): self.check_group("facts")
    def test_duplicate_whole_records(self): self.check_group("duplicates")
    def test_runtime_boundaries_remain_unimplemented(self): self.check_group("runtime_boundary")
    def test_input_and_review_status(self):
        self.assertTrue(self.input_unchanged)
        self.assertIn("NOT_FROZEN", self.schema["$comment"])
        self.assertTrue(self.schema["x-runtime-checks"])
        self.assertEqual(self.schema["$schema"], "https://json-schema.org/draft/2020-12/schema")

    def test_review_candidate_field_set_not_derived_from_schema(self):
        # Independently stated review list: deleting a required definition from
        # the schema cannot silently shrink the negative-test input set.
        self.assertEqual(set(self.schema["required"]), {"schema_version", "registry_id", "created_at", "assets"})
        self.assertEqual(set(self.schema["$defs"]["asset"]["required"]), {
            "asset_id", "asset_name", "asset_type", "category", "resource_root",
            "relative_path", "sha256", "product_id", "sku_id", "version", "source",
            "provenance", "source_refs", "status", "evidence_level", "usage_permission",
            "usage_scope", "usage_restrictions", "created_at",
        })


if __name__ == "__main__":
    unittest.main()
