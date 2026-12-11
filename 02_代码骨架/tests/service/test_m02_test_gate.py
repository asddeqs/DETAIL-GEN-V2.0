"""Negative integration tests using real files; no native success is simulated."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ecommerce_visual.production.detail.m02_test_gate import inspect_m02_test


class M02GateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="b01_m02_gate_")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root / "runtime_v1"
        (self.runtime / "engine").mkdir(parents=True)
        self.binding = {"mode": "MOCK_TEST", "product_id": "TEST_PRODUCT_001"}
        binding = self.write("binding.json", self.binding)
        self.write("manifest.json", {"binding_ref": binding})
        self.job = {"task": {"module_id": "M02_T01", "is_mock": True},
                    "manifest_path": str(self.runtime / "manifest.json"), "approval_instructions": []}
        self.input_ref = self.write("input.json", self.job)

    def write(self, name, value):
        raw = json.dumps(value).encode()
        path = self.runtime / name
        path.write_bytes(raw)
        return {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}

    def inspect(self, **changes):
        args = dict(config_path=self.root / "missing.json", config_sha256="0" * 64,
                    preparation_root=self.root, routing_root=self.root,
                    input_relative_path="input.json", input_sha256=self.input_ref["sha256"])
        args.update(changes)
        with patch("subprocess.run", side_effect=AssertionError("native process forbidden")), \
             patch("importlib.import_module", side_effect=AssertionError("native import forbidden")):
            return inspect_m02_test(**args)

    def test_missing_dependencies_block_without_execution(self):
        result = self.inspect()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["checks"]["task_inspection"]["status"], "RETURNED")
        self.assertEqual(result["checks"]["native_bridge"]["value"]["status"], "BLOCKED")
        self.assertFalse(result["production_authorized"])
        self.assertFalse(result["native_execution"])
        self.assertEqual(result["model_calls"], 0)
        self.assertIsNone(result["svg"])
        self.assertIsNone(result["png"])
        json.dumps(result)  # Evidence remains serializable on partial failure.

    def test_other_modules_rejected_before_io(self):
        for module in ("M09", "M02", "M01-A", "M03_T01", None):
            with self.subTest(module=module), self.assertRaisesRegex(ValueError, "B01_M02_ONLY"):
                self.inspect(module=module)

    def test_approval_instructions_not_consumed(self):
        self.job["approval_instructions"] = [{"path": "not-executed"}]
        self.input_ref = self.write("input.json", self.job)
        result = self.inspect()
        self.assertIn("APPROVAL_WRITE_NOT_AUTHORIZED", result["checks"]["task_inspection"]["message"])

    def test_non_mock_input_cannot_be_authorized(self):
        self.job["task"]["is_mock"] = False
        self.input_ref = self.write("input.json", self.job)
        result = self.inspect()
        self.assertTrue(any(b.get("message") == "TEST_ONLY_REQUIRED" for b in result["blockers"]))

    def test_changed_input_hash_is_blocked(self):
        result = self.inspect(input_sha256="0" * 64)
        self.assertIn("REFERENCE_SHA_MISMATCH", result["checks"]["task_inspection"]["message"])

    def test_task_binding_reference_tampering_is_blocked(self):
        self.write("binding.json", {"mode": "REAL_TASK"})
        result = self.inspect()
        self.assertIn("REFERENCE_SHA_MISMATCH", result["checks"]["task_inspection"]["message"])

    def test_wrong_module_binding_is_blocked(self):
        self.job["task"]["module_id"] = "M04_T01"
        self.input_ref = self.write("input.json", self.job)
        result = self.inspect()
        self.assertIn("DETAIL_MODULE_IDENTITY_MISMATCH", result["checks"]["task_inspection"]["message"])

    def test_escape_is_blocked(self):
        result = self.inspect(input_relative_path="../outside.json")
        self.assertEqual(result["checks"]["task_inspection"]["status"], "ERROR")


if __name__ == "__main__":
    unittest.main()
