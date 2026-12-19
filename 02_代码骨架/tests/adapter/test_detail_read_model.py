"""02C-1纯映射测试。所有输入为组件夹具，不是生产资料。"""
import copy
import hashlib
import json
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

from ecommerce_visual.adapters.legacy.detail.read_model import (
    DetailReadModelError, map_detail_inspection,
)
from ecommerce_visual.adapters.legacy.detail.adapter import DetailAdapter


class DetailReadModelTests(unittest.TestCase):
    def setUp(self):
        self.inspection = {
            "inspection_status": "READ_ONLY_NOT_PREFLIGHT", "module_selection": "M02_T01",
            "job": {"task": {"product_id": "COMPONENT_ONLY", "sku_id": None, "module_id": "M02_T01",
                             "photo_object_id": "hero", "task_id": "T_COMPONENT", "run_id": "R_COMPONENT",
                             "attempt_id": "A_COMPONENT", "unknown_task": [1, {"preserve": True}]},
                    "manifest_path": "ORIGINAL_LOCATION_ONLY", "approval_instructions": [],
                    "source_refs": [{"path": "original", "sha256": "original-pin"}]},
            "manifest": {"binding_ref": {"path": "binding-original", "sha256": "binding-original-pin"},
                         "templates": {"M02_T01": {"object_id": "hero"}}, "unknown_manifest": [None, 1]},
            "binding": {"product_id": "COMPONENT_ONLY", "sku_id": None,
                        "task_refs": {"M02_T01": {"hero": {"path": "first", "sha256": "first-pin"}},
                                      "M04_T01": {"hero": {"path": "second", "sha256": "second-pin"},
                                                  "detail": {"path": "third", "sha256": "third-pin"}}},
                        "request_refs": {"M02_T01": {"hero": {"request": {"path": "request", "sha256": "pin"}}}},
                        "photo_uses": {"M02_T01": {"hero": {"source_task": {"task_id": "T_OTHER", "run_id": "R_OTHER"},
                                                           "execution_records": {"path": "never-open"}}}},
                        "approval_ref": {"path": "not-checked", "status": "APPROVED"},
                        "unknown_binding": {"slots": ["one", "two"]}},
            "observed_sources": {"job": {"sha256": "observed-input-pin"},
                                 "manifest": {"sha256": "observed-only", "pin_status": "OBSERVED_ONLY_NOT_PINNED_BY_JOB"},
                                 "binding": {"sha256": "binding-original-pin"}},
            "authority_status": "BLOCKED_AUTHORITY_UNVERIFIED", "native_execution": False,
            "unknown_outer": {"missing_config_count": 3, "unrecorded_sha_count": 12},
        }

    def find(self, result, pointer):
        return next(row for row in result["identity_observations"] if row["pointer"] == pointer)

    def test_complete_original_inspection_and_unknown_fields_preserved(self):
        result = map_detail_inspection(self.inspection)
        self.assertEqual(result.originals, self.inspection)
        self.assertEqual(result.originals["job"]["task"]["unknown_task"], [1, {"preserve": True}])
        self.assertEqual(result.originals["unknown_outer"], self.inspection["unknown_outer"])

    def test_consumes_actual_existing_adapter_output_from_component_fixture(self):
        # 文件操作只在夹具准备与既有Adapter读取阶段发生；映射仍没有IO。
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            def write(name, value):
                raw = json.dumps(value).encode("utf-8")
                (root / name).write_bytes(raw)
                return {"path": str(root / name), "sha256": hashlib.sha256(raw).hexdigest()}
            binding_ref = write("binding.json", self.inspection["binding"])
            write("manifest.json", {"binding_ref": binding_ref})
            job = copy.deepcopy(self.inspection["job"])
            job["manifest_path"] = str(root / "manifest.json")
            job_ref = write("job.json", job)
            inspection = DetailAdapter({"WORKSPACE_ROOT": root}).inspect_task(
                module="M02_T01", logical_root="WORKSPACE_ROOT", relative_path="job.json",
                sha256=job_ref["sha256"])
            before = {f.name: f.read_bytes() for f in root.iterdir()}
            with patch("builtins.open", side_effect=AssertionError("mapping IO")), \
                 patch.object(Path, "open", side_effect=AssertionError("mapping IO")), \
                 patch("json.loads", side_effect=AssertionError("mapping parse")), \
                 patch("hashlib.sha256", side_effect=AssertionError("mapping hash")):
                view = map_detail_inspection(inspection)
                self.assertEqual(view.originals, inspection)
            self.assertEqual(before, {f.name: f.read_bytes() for f in root.iterdir()})

    def test_all_nested_references_preserved_without_dereference(self):
        result = map_detail_inspection(self.inspection).to_dict()
        self.assertEqual(result["original_inspection"]["binding"], self.inspection["binding"])
        self.assertTrue(all(row["reference_status"] == "NOT_DEREFERENCED" for row in result["relations"]))
        self.assertEqual(len(result["relations"]), 5)

    def test_null_sku_is_distinct_from_missing_sku_and_actual_value(self):
        for mode in ("NULL", "MISSING", "VALUE"):
            data = copy.deepcopy(self.inspection)
            for owner in (data["job"]["task"], data["binding"]):
                if mode == "MISSING":
                    del owner["sku_id"]
                elif mode == "VALUE":
                    owner["sku_id"] = "SKU_COMPONENT"
            result = map_detail_inspection(data).to_dict()
            row = self.find(result, "/job/task/sku_id")
            self.assertEqual(row["presence"], mode)
            self.assertEqual("value" in row, mode != "MISSING")
            if mode == "NULL":
                self.assertIsNone(row["value"])
            self.assertFalse(result["conflicts"])

    def test_multiple_module_and_object_indexes_do_not_merge(self):
        rows = [r for r in map_detail_inspection(self.inspection).to_dict()["relations"] if r["kind"] == "task_refs"]
        self.assertEqual([(r["module_key"], r["object_key"]) for r in rows],
                         [("M02_T01", "hero"), ("M04_T01", "hero"), ("M04_T01", "detail")])
        self.assertNotEqual(rows[0]["original_value"], rows[1]["original_value"])

    def test_run_and_attempt_present_or_missing_are_not_invented(self):
        result = map_detail_inspection(self.inspection).to_dict()
        self.assertEqual(self.find(result, "/job/task/run_id")["value"], "R_COMPONENT")
        self.assertEqual(self.find(result, "/job/task/attempt_id")["value"], "A_COMPONENT")
        data = copy.deepcopy(self.inspection)
        for key in ("task_id", "run_id", "attempt_id"):
            del data["job"]["task"][key]
        result = map_detail_inspection(data).to_dict()
        for key in ("task_id", "run_id", "attempt_id"):
            row = self.find(result, "/job/task/" + key)
            self.assertEqual(row["presence"], "MISSING")
            self.assertNotIn("value", row)

    def test_same_context_product_and_sku_conflicts_block_mapping(self):
        data = copy.deepcopy(self.inspection)
        data["binding"].update(product_id="OTHER", sku_id="OTHER_SKU")
        view = map_detail_inspection(data)
        self.assertEqual(view.mapping_status, "MAPPING_CONFLICT_BLOCKED")
        self.assertEqual({r["field"] for r in view.conflicts}, {"product_id", "sku_id"})
        self.assertTrue(all(r["resolution"] == "UNRESOLVED_NO_VALUE_SELECTED" for r in view.conflicts))
        self.assertEqual(view.originals, data)

    def test_module_selection_conflict_keeps_both_source_locations(self):
        data = copy.deepcopy(self.inspection)
        data["module_selection"] = "M03_T01"
        result = map_detail_inspection(data).to_dict()
        self.assertEqual([r["pointer"] for r in result["conflicts"][0]["sources"]],
                         ["/module_selection", "/job/task/module_id"])

    def test_missing_vs_null_is_not_silently_reconciled(self):
        data = copy.deepcopy(self.inspection)
        del data["binding"]["sku_id"]
        result = map_detail_inspection(data).to_dict()
        self.assertEqual(self.find(result, "/job/task/sku_id")["presence"], "NULL")
        self.assertEqual(self.find(result, "/binding/sku_id")["presence"], "MISSING")
        self.assertEqual(result["conflicts"], [])  # 不将缺字段补成null，也不推断不同scope身份。

    def test_values_are_type_sensitive_when_reporting_conflicts(self):
        data = copy.deepcopy(self.inspection)
        data["job"]["task"]["sku_id"] = 1
        data["binding"]["sku_id"] = True
        self.assertEqual(map_detail_inspection(data).mapping_status, "MAPPING_CONFLICT_BLOCKED")

    def test_different_scoped_run_ids_are_preserved_without_false_global_merge(self):
        result = map_detail_inspection(self.inspection).to_dict()
        self.assertEqual(result["conflicts"], [])
        self.assertEqual(result["original_inspection"]["binding"]["photo_uses"]["M02_T01"]["hero"]["source_task"]["run_id"], "R_OTHER")

    def test_input_is_not_modified_and_returned_copies_are_isolated(self):
        before = copy.deepcopy(self.inspection)
        view = map_detail_inspection(self.inspection)
        snapshot = view.to_dict()
        snapshot["original_inspection"]["job"]["task"]["unknown_task"].append("changed")
        original = view.originals
        original["binding"]["task_refs"].clear()
        self.assertEqual(self.inspection, before)
        self.assertEqual(view.originals, before)
        self.inspection["unknown_outer"].clear()
        self.assertEqual(view.originals, before)
        with self.assertRaises(FrozenInstanceError):
            view._snapshot = {}

    def test_conflict_access_returns_defensive_copy(self):
        data = copy.deepcopy(self.inspection)
        data["binding"]["sku_id"] = "OTHER"
        view = map_detail_inspection(data)
        view.conflicts.clear()
        self.assertEqual(len(view.conflicts), 1)

    def test_no_io_json_parse_hash_or_execution(self):
        # 导入与测试夹具准备已完成；只对被测映射调用阻断这些能力。
        with patch("builtins.open", side_effect=AssertionError("file IO")), \
             patch("pathlib.Path.open", side_effect=AssertionError("file IO")), \
             patch("pathlib.Path.read_bytes", side_effect=AssertionError("read")), \
             patch("pathlib.Path.read_text", side_effect=AssertionError("read")), \
             patch("pathlib.Path.write_bytes", side_effect=AssertionError("write")), \
             patch("pathlib.Path.write_text", side_effect=AssertionError("write")), \
             patch("json.loads", side_effect=AssertionError("JSON parse")), \
             patch("hashlib.sha256", side_effect=AssertionError("hash")), \
             patch("subprocess.run", side_effect=AssertionError("execute")):
            result = map_detail_inspection(self.inspection).to_dict()
        self.assertFalse(result["native_execution"])

    def test_source_location_and_observed_only_sha_not_promoted(self):
        result = map_detail_inspection(self.inspection).to_dict()
        self.assertEqual(result["source_locations"], self.inspection["observed_sources"])
        self.assertEqual(result["source_locations"]["manifest"]["pin_status"], "OBSERVED_ONLY_NOT_PINNED_BY_JOB")
        self.assertNotIn("historical_sha256", result)

    def test_approval_is_preserved_but_never_evaluated(self):
        result = map_detail_inspection(self.inspection).to_dict()
        self.assertEqual(result["original_inspection"]["binding"]["approval_ref"]["status"], "APPROVED")
        self.assertEqual(result["approval_assessment"], "NOT_PERFORMED")
        self.assertNotIn("approval_valid", result)

    def test_blockers_and_native_json_limitation_preserved(self):
        result = map_detail_inspection(self.inspection).to_dict()
        self.assertEqual(result["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")
        self.assertEqual(result["original_inspection"]["unknown_outer"]["missing_config_count"], 3)
        self.assertEqual(result["original_inspection"]["unknown_outer"]["unrecorded_sha_count"], 12)
        self.assertEqual(result["native_json_equivalence"], "NOT_VERIFIED")

    def test_pointer_escaping_does_not_rename_original_module_object_keys(self):
        data = copy.deepcopy(self.inspection)
        data["binding"]["task_refs"] = {"M/~": {"Object/~": {"unchanged": True}}}
        result = map_detail_inspection(data).to_dict()
        row = next(r for r in result["relations"] if r["kind"] == "task_refs")
        self.assertEqual(row["pointer"], "/binding/task_refs/M~1~0/Object~1~0")
        self.assertEqual((row["module_key"], row["object_key"]), ("M/~", "Object/~"))

    def test_reference_null_missing_and_non_index_values_preserved(self):
        for value in (None, [], "ORIGINAL_REFERENCE_ONLY"):
            data = copy.deepcopy(self.inspection)
            data["binding"]["task_refs"] = value
            result = map_detail_inspection(data).to_dict()
            self.assertEqual(result["original_inspection"]["binding"]["task_refs"], value)
            self.assertFalse(any(r["kind"] == "task_refs" for r in result["relations"]))

    def test_invalid_inputs_are_not_misrepresented_as_mapped(self):
        for data in (None, {}, {"inspection_status": "PASS_PRODUCTION"}):
            with self.subTest(data=data), self.assertRaises(DetailReadModelError):
                map_detail_inspection(data)
        for field in ("job", "manifest", "binding", "observed_sources"):
            data = copy.deepcopy(self.inspection)
            data[field] = None
            with self.subTest(field=field), self.assertRaises(DetailReadModelError):
                map_detail_inspection(data)

    def test_native_execution_true_rejected(self):
        with self.assertRaisesRegex(DetailReadModelError, "READ_ONLY_INSPECTION_REQUIRED"):
            map_detail_inspection(dict(self.inspection, native_execution=True))


if __name__ == "__main__":
    unittest.main()
