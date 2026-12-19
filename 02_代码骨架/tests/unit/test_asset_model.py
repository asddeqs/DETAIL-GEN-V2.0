"""Real model conversion tests; synthetic metadata, no production asset IO."""
import copy
from dataclasses import MISSING, fields
import hashlib
import json
from pathlib import Path
import unittest

from ecommerce_visual.models.asset.asset_model import Asset, AssetRegistry, AssetSourceRef, SCHEMA_VERSION


def source(field=False):
    result = {"root": "PRODUCT_ROOT", "relative_path": "组件/来源.json", "sha256": "b" * 64}
    if field:
        result["field"] = "商品说明.来源"
    return result


def asset(full=False):
    result = {
        "asset_id": "FIXTURE_ONLY", "asset_name": "中文素材说明", "asset_type": "STYLE_REFERENCE",
        "category": "测试分类", "relative_path": "组件/参考.png", "resource_root": "RESOURCE_ROOT",
        "sha256": "a" * 64, "product_id": None, "sku_id": None, "version": "R1",
        "source": "合成测试来源", "provenance": "非真实商品资料", "status": "CANDIDATE",
        "evidence_level": "UNVERIFIED", "usage_permission": "DENY", "usage_scope": [],
        "usage_restrictions": ["仅测试"], "created_at": "2026-12-09T10:20:30.120+08:00",
        "source_refs": [source(), source(True)],
    }
    if full:
        result.update(approval_source="approvals/fixture.json", source_asset_ids=["SOURCE_1", "SOURCE_2"],
                      source_asset_sha256="c" * 64)
    return result


def registry(full=False):
    result = {"schema_version": SCHEMA_VERSION, "registry_id": "TEST_REGISTRY", "created_at": "2026-12-09T02:20:30Z", "assets": [asset(full)]}
    if full:
        result["updated_at"] = "2026-12-09T12:00:00+08:00"
    return result


class AssetModelTests(unittest.TestCase):
    def test_source_direct_construction(self):
        self.assertEqual(AssetSourceRef(**source()).to_dict(), source())

    def test_asset_direct_construction(self):
        values = asset()
        values["source_refs"] = [AssetSourceRef.from_dict(r) for r in values["source_refs"]]
        self.assertEqual(Asset(**values).to_dict(), asset())

    def test_registry_direct_construction(self):
        r = AssetRegistry(SCHEMA_VERSION, "TEST", "2026-12-09T00:00:00Z", [Asset.from_dict(asset())])
        self.assertIsInstance(r.assets[0], Asset)
        self.assertEqual(r.schema_version, SCHEMA_VERSION)

    def test_empty_registry(self):
        data = registry()
        data["assets"] = []
        self.assertEqual(AssetRegistry.from_dict(data).to_dict(), data)

    def test_multiple_assets_and_sources(self):
        data = registry(True)
        data["assets"].append({**asset(), "asset_id": "SECOND"})
        model = AssetRegistry.from_dict(data)
        self.assertEqual(len(model.assets), 2)
        self.assertEqual(len(model.assets[0].source_refs), 2)
        self.assertIsInstance(model.assets[0].source_refs[1], AssetSourceRef)
        self.assertEqual(model.to_dict(), data)

    def test_product_and_sku_null_are_explicit(self):
        model = Asset.from_dict(asset())
        self.assertIsNone(model.product_id)
        self.assertIsNone(model.sku_id)
        self.assertIn("product_id", model.to_dict())
        self.assertIn("sku_id", model.to_dict())

    def test_product_and_sku_strings(self):
        data = asset()
        data.update(product_id="PRODUCT_1", sku_id="SKU_1")
        self.assertEqual(Asset.from_dict(data).to_dict(), data)

    def test_optional_omission_at_every_level(self):
        data = registry()
        output = AssetRegistry.from_dict(data).to_dict()
        self.assertNotIn("updated_at", output)
        for key in ("approval_source", "source_asset_ids", "source_asset_sha256"):
            self.assertNotIn(key, output["assets"][0])
        self.assertNotIn("field", output["assets"][0]["source_refs"][0])
        self.assertEqual(output, data)

    def test_all_optional_fields_preserved(self):
        data = registry(True)
        self.assertEqual(AssetRegistry.from_dict(data).to_dict(), data)

    def test_complete_json_serializable_roundtrip(self):
        data = registry(True)
        result = AssetRegistry.from_dict(data).to_dict()
        self.assertEqual(json.loads(json.dumps(result, ensure_ascii=False)), data)
        self.assertEqual(AssetRegistry.from_dict(result).to_dict(), data)

    def test_chinese_sha_time_and_enum_unchanged(self):
        data = registry(True)
        result = AssetRegistry.from_dict(data).to_dict()
        for key in ("asset_name", "source", "sha256", "created_at", "asset_type", "usage_permission"):
            self.assertEqual(result["assets"][0][key], data["assets"][0][key])
        self.assertEqual(result["created_at"], data["created_at"])

    def test_empty_arrays_not_filled(self):
        data = registry()
        data["assets"][0].update(source_refs=[], usage_restrictions=[])
        self.assertEqual(AssetRegistry.from_dict(data).to_dict(), data)

    def test_does_not_mutate_input_or_keep_input_containers(self):
        data = registry(True)
        original = copy.deepcopy(data)
        model = AssetRegistry.from_dict(data)
        self.assertEqual(data, original)
        data["assets"][0]["source_refs"][0]["root"] = "CHANGED"
        data["assets"][0]["source_asset_ids"].append("CHANGED")
        data["assets"].clear()
        self.assertEqual(model.to_dict(), original)

    def test_output_containers_are_detached(self):
        model = AssetRegistry.from_dict(registry(True))
        output = model.to_dict()
        output["assets"][0]["source_refs"][0]["root"] = "CHANGED"
        output["assets"][0]["usage_restrictions"].clear()
        self.assertEqual(model.to_dict(), registry(True))

    def test_direct_list_inputs_are_copied(self):
        values = asset(True)
        values["source_refs"] = [AssetSourceRef.from_dict(source())]
        model = Asset(**values)
        values["source_asset_ids"].clear()
        values["source_refs"].clear()
        self.assertEqual(model.source_asset_ids, ["SOURCE_1", "SOURCE_2"])
        self.assertEqual(len(model.source_refs), 1)

    def test_unknown_fields_rejected_at_each_level(self):
        for cls, data in ((AssetRegistry, registry()), (Asset, asset()), (AssetSourceRef, source())):
            with self.subTest(model=cls.__name__):
                with self.assertRaisesRegex(ValueError, "unknown fields"):
                    cls.from_dict({**data, "unapproved_field": "value"})
        data = registry()
        data["assets"][0]["source_refs"][0]["unknown"] = True
        with self.assertRaises(ValueError):
            AssetRegistry.from_dict(data)

    def test_missing_required_including_nullable_fields(self):
        for cls, data in ((AssetRegistry, registry()), (Asset, asset()), (AssetSourceRef, source())):
            for key in data:
                if any(f.name == key and f.default is MISSING for f in fields(cls)):
                    with self.subTest(model=cls.__name__, field=key):
                        incomplete = dict(data)
                        del incomplete[key]
                        with self.assertRaisesRegex(ValueError, "missing fields"):
                            cls.from_dict(incomplete)

    def test_scalar_types_and_null_rules(self):
        for key, value in asset(True).items():
            if type(value) is str:
                for bad in (None, 1, True, {}, []):
                    with self.subTest(field=key, bad=bad):
                        with self.assertRaises(TypeError):
                            Asset.from_dict({**asset(True), key: bad})
        for key in ("product_id", "sku_id"):
            with self.assertRaises(TypeError):
                Asset.from_dict({**asset(), key: 42})
        for cls, data, key in ((AssetRegistry, registry(), "updated_at"), (AssetSourceRef, source(), "field")):
            with self.assertRaises(TypeError):
                cls.from_dict({**data, key: None})

    def test_container_and_item_type_errors(self):
        for key in ("usage_scope", "usage_restrictions", "source_asset_ids", "source_refs"):
            for bad in (None, {}, "text", ("tuple",), [1]):
                with self.subTest(field=key, bad=bad):
                    with self.assertRaises(TypeError):
                        Asset.from_dict({**asset(), key: bad})
        for bad in (None, {}, "text", [1]):
            with self.assertRaises(TypeError):
                AssetRegistry.from_dict({**registry(), "assets": bad})
        with self.assertRaises(TypeError):
            AssetRegistry(SCHEMA_VERSION, "ID", "time", [asset()])

    def test_not_dict_input_rejected(self):
        for cls in (AssetSourceRef, Asset, AssetRegistry):
            for bad in (None, [], "text", 1):
                with self.assertRaises(TypeError):
                    cls.from_dict(bad)

    def test_fixed_version_no_upgrade_or_default(self):
        for version in ("1.0", "v2.asset-registry/2.0.0", ""):
            with self.assertRaises(ValueError):
                AssetRegistry.from_dict({**registry(), "schema_version": version})
        data = registry()
        del data["schema_version"]
        with self.assertRaises(ValueError):
            AssetRegistry.from_dict(data)

    def test_schema_validation_is_deliberately_not_implemented(self):
        # Wrong semantic values are retained as raw strings, not coerced into
        # valid values. Caller must validate through the future Validator.
        data = asset()
        data.update(asset_type="UNVALIDATED_ENUM", sha256="UNVALIDATED_SHA", created_at="UNVALIDATED_TIME")
        self.assertEqual(Asset.from_dict(data).to_dict(), data)

    def test_no_authorization_facts_or_unique_id_side_effects(self):
        data = registry()
        data["assets"].append(copy.deepcopy(data["assets"][0]))
        output = AssetRegistry.from_dict(data).to_dict()
        self.assertEqual(output, data)
        self.assertEqual(output["assets"][0]["usage_permission"], "DENY")
        self.assertEqual(output["assets"][0]["evidence_level"], "UNVERIFIED")

    def test_schema_fields_and_required_sets_match_frozen_contract(self):
        path = Path(__file__).resolve().parents[2] / "src/ecommerce_visual/schemas/asset/registry.v2.schema.json"
        raw = path.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), "d0f64ec17e4e910eebcd4207b2ce2343f559ddba3d0037b04f357c7c2d240bc7")
        schema = json.loads(raw)
        for cls, definition in ((AssetRegistry, schema), (Asset, schema["$defs"]["asset"]), (AssetSourceRef, schema["$defs"]["sourceRef"])):
            with self.subTest(model=cls.__name__):
                self.assertEqual({f.name for f in fields(cls)}, set(definition["properties"]))
                self.assertEqual({f.name for f in fields(cls) if f.default is MISSING}, set(definition["required"]))

    def test_logical_identity_no_device_resolution(self):
        data = registry()
        first = AssetRegistry.from_dict(data)
        second = AssetRegistry.from_dict(copy.deepcopy(data))
        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertEqual(first.assets[0].resource_root, "RESOURCE_ROOT")
        self.assertEqual(first.assets[0].relative_path, "组件/参考.png")


if __name__ == "__main__":
    unittest.main()
