"""Tests of B01.3 dependency-probe boundaries, not native Task acceptance."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from b013_m02_contract_probe import registry_data, scene_input, execution_gate, run, save


class ContractProbeTests(unittest.TestCase):
    def test_new_registry_denies_use_and_has_distinct_origin(self):
        value = registry_data("a" * 64)
        self.assertIn("GENERATED_TEST_ONLY", value["registry_id"])
        row = value["assets"][0]
        self.assertEqual(row["usage_permission"], "DENY")
        self.assertEqual(row["status"], "CANDIDATE")
        self.assertEqual(row["evidence_level"], "UNVERIFIED")
        self.assertEqual(row["usage_scope"], [])
        self.assertIn("NO_APPROVAL_INHERITANCE", row["usage_restrictions"])

    def test_scene_is_explicitly_synthetic_and_unsent(self):
        value = scene_input()
        self.assertTrue(value["task_id"].startswith("GENERATED_TEST_ONLY"))
        self.assertEqual(value["page_id"], "M02_T01")
        self.assertIn("unsent", value["base_prompt"])
        self.assertEqual(value["scene_binding"]["objects"][0]["quantity"], 1)

    def test_missing_contracts_cannot_open_integration(self):
        with self.assertRaisesRegex(ValueError, "ALL_NECESSARY_CONTRACTS_REQUIRED"):
            execution_gate({"v1_registry": "PASS"})

    def test_unverified_contract_cannot_open_integration(self):
        checks = dict.fromkeys(["v1_registry", "prdprefill", "scene_task_adaptation", "native_task_contract", "fixture_integrity"], "PASS")
        checks["native_task_contract"] = "BLOCKED_UNVERIFIED"
        with self.assertRaisesRegex(ValueError, "ALL_NECESSARY_CONTRACTS_REQUIRED"):
            execution_gate(checks)

    def test_unknown_check_cannot_substitute_required_contract(self):
        checks = dict.fromkeys(["v1_registry", "prdprefill", "scene_task_adaptation", "native_task_contract", "fixture_integrity", "shortcut"], "PASS")
        with self.assertRaisesRegex(ValueError, "ALL_NECESSARY_CONTRACTS_REQUIRED"):
            execution_gate(checks)

    def test_claimed_passes_are_never_execution_permission(self):
        checks = dict.fromkeys(["v1_registry", "prdprefill", "scene_task_adaptation", "native_task_contract", "fixture_integrity"], "PASS")
        result = execution_gate(checks)
        self.assertFalse(result["production_authorized"])
        self.assertFalse(result["native_execution"])
        self.assertIn("REVIEW_REQUIRED", result["status"])

    def test_changed_authority_stops_before_output_or_subprocess(self):
        with tempfile.TemporaryDirectory(prefix="b013_pin_") as d:
            root = Path(d); wrong = root / "wrong.json"; wrong.write_text("{}")
            out = root / "new"
            with patch("subprocess.run", side_effect=AssertionError("Process must not execute")):
                with self.assertRaisesRegex(ValueError, "AUTHORITY_SOURCE_SHA_MISMATCH"):
                    run(schema=wrong, native_validator=wrong, scene_gate=wrong, scene_schema=wrong,
                        scene_root=root, powershell=wrong, test_image=wrong, output=out)
            self.assertFalse(out.exists())

    def test_existing_dataset_is_never_overwritten(self):
        with tempfile.TemporaryDirectory(prefix="b013_existing_") as d:
            root = Path(d); sentinel = root / "sentinel"; sentinel.write_bytes(b"protected")
            with self.assertRaisesRegex(ValueError, "NEW_DATASET_DIRECTORY_REQUIRED"):
                run(schema=None, native_validator=None, scene_gate=None, scene_schema=None,
                    scene_root=root, powershell=None, test_image=None, output=root)
            self.assertEqual(sentinel.read_bytes(), b"protected")

    def test_new_file_writer_refuses_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="b013_file_") as d:
            p = Path(d) / "new.json"
            save(p, {"data_origin": "GENERATED_TEST_ONLY"})
            before = p.read_bytes()
            with self.assertRaises(FileExistsError):
                save(p, {"changed": True})
            self.assertEqual(before, p.read_bytes())
            self.assertEqual(json.loads(before)["data_origin"], "GENERATED_TEST_ONLY")
