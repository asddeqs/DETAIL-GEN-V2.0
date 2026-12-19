"""Frozen-contract tests: real Validator/Schema, synthetic metadata only."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from ecommerce_visual.models.asset.asset_model import AssetRegistry
from ecommerce_visual.validators.asset.registry_validator import SCHEMA_PATH, validate_registry


def source():
    return {"root": "PRODUCT_ROOT", "relative_path": "测试/来源.json", "sha256": "b" * 64}


def fixture():
    return {"schema_version": "v2.asset-registry/1.0.0", "registry_id": "TEST_ONLY",
            "created_at": "2026-12-09T10:00:00+08:00", "assets": [{
                "asset_id": "FIXTURE", "asset_name": "中文测试", "asset_type": "VISUAL_REFERENCE",
                "category": "测试", "resource_root": "RESOURCE_ROOT", "relative_path": "测试/参考.png",
                "sha256": "a" * 64, "product_id": None, "sku_id": None, "version": "R1",
                "source": "合成夹具", "provenance": "非生产资料", "source_refs": [],
                "status": "CANDIDATE", "evidence_level": "UNVERIFIED", "usage_permission": "DENY",
                "usage_scope": [], "usage_restrictions": [], "created_at": "2026-12-09T02:00:00Z"}]}


def fact(record):
    record.update(product_id="PRODUCT", evidence_level="USER_CONFIRMED_SCOPE",
                  usage_scope=["PRODUCT_FACT"], source_refs=[source()])


class RegistryValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = SCHEMA_PATH.read_bytes()
        if hashlib.sha256(raw).hexdigest() != "d0f64ec17e4e910eebcd4207b2ce2343f559ddba3d0037b04f357c7c2d240bc7":
            raise RuntimeError("Frozen Schema mismatch")
        cls.schema = json.loads(raw)

    def valid(self, data):
        result = validate_registry(data)
        self.assertEqual(result, {"valid": True, "errors": [], "error_count": 0})

    def invalid(self, data, keyword, path=None):
        result = validate_registry(data)
        self.assertFalse(result["valid"])
        self.assertEqual(result["error_count"], len(result["errors"]))
        self.assertTrue(any(e["keyword"] == keyword and (path is None or e["path"] == path)
                            for e in result["errors"]), result)
        self.assertTrue(all(set(e) == {"path", "keyword", "message"} for e in result["errors"]))
        return result

    def test_complete_and_empty_registry(self):
        data = fixture()
        data.update(updated_at="2026-12-09T03:00:00Z")
        data["assets"][0].update(approval_source="approvals/test.json", source_asset_ids=["SOURCE"],
                                  source_asset_sha256="c" * 64, source_refs=[source()])
        self.valid(data)
        data["assets"] = []
        self.valid(data)

    def test_all_frozen_asset_type_enums(self):
        kinds = self.schema["$defs"]["asset"]["properties"]["asset_type"]["enum"]
        for kind in kinds:
            with self.subTest(kind=kind):
                data = fixture()
                data["assets"][0]["asset_type"] = kind
                if kind in {"GENERATED_IMAGE", "GENERATED_IMAGE_REVISION", "AI_GENERATED_PRODUCT_DETAIL"}:
                    data["assets"][0]["evidence_level"] = "AI_GENERATED_NOT_PRODUCT_FACT"
                self.valid(data)

    def test_all_other_frozen_enums(self):
        props = self.schema["$defs"]["asset"]["properties"]
        for key in ("evidence_level", "status", "usage_permission"):
            for value in props[key]["enum"]:
                with self.subTest(field=key, value=value):
                    data = fixture()
                    row = data["assets"][0]
                    row[key] = value
                    if value == "AI_GENERATED_NOT_PRODUCT_FACT": row["asset_type"] = "GENERATED_IMAGE"
                    if key == "usage_permission" and value not in {"DENY", "REVIEW_REQUIRED"}:
                        row.update(usage_scope=["TECHNICAL_PREVIEW"], approval_source="approvals/test.json")
                    self.valid(data)
        for value in props["usage_scope"]["items"]["enum"]:
            data = fixture()
            data["assets"][0]["usage_scope"] = [value]
            if value == "PRODUCT_FACT": fact(data["assets"][0])
            self.valid(data)
        for root in self.schema["$defs"]["sourceRef"]["properties"]["root"]["enum"]:
            data = fixture()
            data["assets"][0]["source_refs"] = [{**source(), "root": root}]
            self.valid(data)

    def test_unknown_enum_values_are_not_mapped(self):
        for key in ("asset_type", "evidence_level", "status", "usage_permission"):
            data = fixture()
            data["assets"][0][key] = "OLD_OR_UNKNOWN"
            self.invalid(data, "enum", "/assets/0/" + key)
        data = fixture()
        data["assets"][0]["usage_scope"] = ["旧用途"]
        self.invalid(data, "enum", "/assets/0/usage_scope/0")
        data = fixture()
        data["assets"][0]["source_refs"] = [{**source(), "root": "UNKNOWN"}]
        self.invalid(data, "enum", "/assets/0/source_refs/0/root")

    def test_const_version_and_resource_root(self):
        self.invalid({**fixture(), "schema_version": "1.0"}, "const", "/schema_version")
        data = fixture()
        data["assets"][0]["resource_root"] = "C:/resources"
        self.invalid(data, "const", "/assets/0/resource_root")

    def test_required_and_null_are_distinct(self):
        self.valid(fixture())
        for key in self.schema["required"]:
            data = fixture(); del data[key]
            self.invalid(data, "required", "/" + key)
        for key in self.schema["$defs"]["asset"]["required"]:
            data = fixture(); del data["assets"][0][key]
            self.invalid(data, "required", "/assets/0/" + key)
        for key in ("product_id", "sku_id"):
            data = fixture(); data["assets"][0][key] = False
            self.invalid(data, "anyOf", "/assets/0/" + key)

    def test_types_and_text_min_length(self):
        for data in (None, [], "text", 1, True): self.invalid(data, "type", "")
        data = fixture(); data["assets"] = {}
        self.invalid(data, "type", "/assets")
        for key in ("asset_id", "asset_name", "version", "source", "provenance", "category"):
            data = fixture(); data["assets"][0][key] = ""
            self.invalid(data, "minLength", "/assets/0/" + key)
        data = fixture(); data["assets"][0]["version"] = None
        self.invalid(data, "type", "/assets/0/version")

    def test_sha_patterns_and_no_repair(self):
        for value in ("A" * 64, "a" * 63, "g" * 64, "a" * 64 + "\n"):
            data = fixture(); data["assets"][0]["sha256"] = value
            self.invalid(data, "pattern", "/assets/0/sha256")
            self.assertEqual(data["assets"][0]["sha256"], value)
        data = fixture(); data["assets"][0]["source_refs"] = [{**source(), "sha256": "bad"}]
        self.invalid(data, "pattern", "/assets/0/source_refs/0/sha256")
        data = fixture(); data["assets"][0]["source_asset_sha256"] = "bad"
        self.invalid(data, "pattern", "/assets/0/source_asset_sha256")

    def test_relative_path_patterns(self):
        for value in ("/a", "C:/a", "//host/a", "a\\b", "../a", "a/../b", "./a", "a//b", "a/", "NUL.png", "a/CoM1.json", "a/LPT².txt", "a/CONIN$.txt", "a. /b", "a\nb", "a:b"):
            data = fixture(); data["assets"][0]["relative_path"] = value
            with self.subTest(value=value): self.invalid(data, "pattern", "/assets/0/relative_path")
        for value in ("中文/参考.png", "a/.hidden", "a/COM10.png"):
            data = fixture(); data["assets"][0]["relative_path"] = value; self.valid(data)
        data = fixture(); data["assets"][0]["approval_source"] = "approval.svg"
        self.invalid(data, "pattern", "/assets/0/approval_source")

    def test_identity_patterns(self):
        for key in ("asset_id", "product_id", "sku_id", "version"):
            data = fixture(); data["assets"][0][key] = " value "
            self.invalid(data, "pattern", "/assets/0/" + key)

    def test_min_items_without_forbidding_empty_registry(self):
        data = fixture(); data["assets"][0]["source_asset_ids"] = []
        self.invalid(data, "minItems", "/assets/0/source_asset_ids")
        data = fixture(); data["assets"][0].update(source_refs=[], usage_scope=[], usage_restrictions=[])
        self.valid(data)

    def test_every_unique_items_array(self):
        for key, value in (("source_asset_ids", ["ID", "ID"]), ("usage_scope", ["STYLE_REFERENCE"] * 2),
                           ("usage_restrictions", ["限制"] * 2), ("source_refs", [source(), source()])):
            data = fixture(); data["assets"][0][key] = value
            self.invalid(data, "uniqueItems", "/assets/0/" + key + "/1")
        data = fixture(); second = dict(reversed(list(data["assets"][0].items())))
        data["assets"].append(second)
        self.invalid(data, "uniqueItems", "/assets/1")

    def test_same_id_with_different_record_is_not_property_uniqueness(self):
        data = fixture(); data["assets"].append({**copy.deepcopy(data["assets"][0]), "asset_name": "不同记录"})
        self.valid(data)

    def test_sku_if_then(self):
        data = fixture(); data["assets"][0]["sku_id"] = "SKU"
        self.invalid(data, "type", "/assets/0/product_id")
        data["assets"][0]["product_id"] = "PRODUCT"; self.valid(data)

    def test_positive_permissions_if_then(self):
        permissions = self.schema["$defs"]["asset"]["allOf"][1]["if"]["properties"]["usage_permission"]["enum"]
        for permission in permissions:
            data = fixture(); row = data["assets"][0]; row["usage_permission"] = permission
            self.invalid(data, "required", "/assets/0/approval_source")
            self.invalid(data, "minItems", "/assets/0/usage_scope")
            row.update(approval_source="approvals/missing-but-not-read.json", usage_scope=["TECHNICAL_PREVIEW"])
            self.valid(data)

    def test_generated_types_and_ai_evidence_conditions(self):
        for kind in ("GENERATED_IMAGE", "GENERATED_IMAGE_REVISION", "AI_GENERATED_PRODUCT_DETAIL"):
            data = fixture(); row = data["assets"][0]; row["asset_type"] = kind
            self.invalid(data, "const", "/assets/0/evidence_level")
            row["evidence_level"] = "AI_GENERATED_NOT_PRODUCT_FACT"; self.valid(data)
            row["usage_scope"] = ["PRODUCT_FACT"]
            self.invalid(data, "not", "/assets/0/usage_scope")
        data = fixture(); data["assets"][0]["evidence_level"] = "AI_GENERATED_NOT_PRODUCT_FACT"
        self.invalid(data, "enum", "/assets/0/asset_type")

    def test_reference_types_do_not_gain_invented_conditions(self):
        for kind in ("VISUAL_REFERENCE", "MATERIAL_PRESENTATION_REFERENCE", "PRODUCT_PRESENTATION_REFERENCE"):
            data = fixture(); data["assets"][0]["asset_type"] = kind; self.valid(data)
            fact(data["assets"][0]); self.valid(data)

    def test_product_fact_if_contains_then(self):
        data = fixture(); row = data["assets"][0]; row["usage_scope"] = ["PRODUCT_FACT"]
        errors = self.invalid(data, "minItems", "/assets/0/source_refs")["errors"]
        self.assertIn("/assets/0/product_id", {e["path"] for e in errors})
        self.assertIn("/assets/0/evidence_level", {e["path"] for e in errors})
        fact(row); self.valid(data)

    def test_valid_dates_preserved(self):
        for value in ("2026-12-09T00:00:00Z", "2026-12-09T12:30:00+08:00", "2026-12-09T12:30:00-05:30", "2000-02-29T23:59:59.123456789Z", "2024-02-29T00:00:00+23:59", "0000-02-29T00:00:00Z"):
            with self.subTest(value=value):
                data = fixture(); data["created_at"] = value; before = copy.deepcopy(data)
                self.valid(data); self.assertEqual(data, before)

    def test_invalid_dates_timezone_and_calendar(self):
        for value in ("2026-12-09", "2026-12-09T12:00:00", "2026-02-29T00:00:00Z", "1900-02-29T00:00:00Z", "2026-04-31T00:00:00Z", "2026-12-09T25:00:00Z", "2026-12-09T12:60:00Z", "2026-12-09T12:00:60Z", "2026-12-09T12:00:00+24:00", "0000-02-30T00:00:00Z"):
            with self.subTest(value=value):
                data = fixture(); data["created_at"] = value
                self.invalid(data, "pattern", "/created_at")
        data = fixture(); data["created_at"] = "2026-02-30T00:00:00Z"
        self.invalid(data, "format", "/created_at")

    def test_unknown_fields_and_json_pointer(self):
        data = fixture(); data["x/y~z"] = True
        self.invalid(data, "additionalProperties", "/x~1y~0z")
        data = fixture(); data["assets"][0]["facts"] = {}
        self.invalid(data, "additionalProperties", "/assets/0/facts")
        data = fixture(); data["assets"][0]["source_refs"] = [{**source(), "unknown": True}]
        self.invalid(data, "additionalProperties", "/assets/0/source_refs/0/unknown")

    def test_multiple_errors_and_multiple_source_refs(self):
        data = fixture(); data["assets"][0]["source_refs"] = [source(), {**source(), "relative_path": "测试/第二.json"}]
        self.valid(data)
        data["assets"][0].update(sha256="bad", status="bad"); data["extra"] = True
        result = self.invalid(data, "pattern", "/assets/0/sha256")
        self.assertGreaterEqual(result["error_count"], 3)

    def test_asset_model_compatibility_and_input_unchanged(self):
        data = fixture(); model = AssetRegistry.from_dict(data); original = copy.deepcopy(data)
        self.valid(model); self.assertEqual(model.to_dict(), original)
        self.valid(data); self.assertEqual(data, original)
        data["assets"][0]["sha256"] = "bad"; changed = copy.deepcopy(data)
        self.invalid(data, "pattern"); self.assertEqual(data, changed)

    def test_only_schema_is_read_no_material_or_approval_io(self):
        original = Path.read_bytes; observed = []
        def tracked(path):
            observed.append(path)
            return original(path)
        with patch.object(Path, "read_bytes", tracked): self.valid(fixture())
        self.assertEqual(observed, [SCHEMA_PATH])

    def test_schema_integrity_failure_is_not_valid(self):
        with patch.object(Path, "read_bytes", return_value=b"{}"):
            self.invalid(fixture(), "schema", "")


if __name__ == "__main__":
    unittest.main()
