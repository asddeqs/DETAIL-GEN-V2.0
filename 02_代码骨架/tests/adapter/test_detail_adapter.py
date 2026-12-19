"""只读Adapter定向测试；全部临时数据是组件夹具，不是生产输入。"""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ecommerce_visual.adapters.legacy.detail.adapter import DetailAdapter, DetailInspectionError


class DetailAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.adapter = DetailAdapter({"WORKSPACE_ROOT": self.root})
        self.binding = {"product_id": "COMPONENT_FIXTURE", "sku_id": None,
                        "task_refs": {"M02_T01": {"hero": {"path": "unchanged", "sha256": "a" * 64}}},
                        "unknown": {"source_refs": ["preserve"], "attempt": 7}}
        binding_ref = self.write("binding.json", self.binding)
        self.manifest = {"binding_ref": binding_ref, "templates": {"M02_T01": {"version": "fixture"}},
                         "unknown_list": [1, {"request_refs": ["untouched"]}]}
        self.write("manifest.json", self.manifest)
        self.job = {"manifest_path": str(self.root / "manifest.json"),
                    "task": {"task_id": "COMPONENT_ONLY", "run_id": "RUN_FIXTURE", "sku_id": None,
                             "module_id": "M02_T01", "photo_object_id": "hero", "attempt_id": "fixture-attempt"},
                    "approval_instructions": [], "unknown": {"slots": {"STYLE": ["first", "second"]}}}
        self.job_ref = self.write("job.json", self.job)

    def write(self, name, value):
        raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
        target = self.root / name
        target.write_bytes(raw)
        return {"path": str(target), "sha256": hashlib.sha256(raw).hexdigest()}

    def inspect(self, **overrides):
        options = dict(module="M02_T01", logical_root="WORKSPACE_ROOT", relative_path="job.json",
                       sha256=self.job_ref["sha256"])
        options.update(overrides)
        return self.adapter.inspect_task(**options)

    def test_preserves_nested_identity_unknown_fields_and_lists(self):
        result = self.inspect()
        self.assertEqual(result["job"], self.job)
        self.assertEqual(result["manifest"], self.manifest)
        self.assertEqual(result["binding"], self.binding)
        self.assertEqual(result["inspection_status"], "READ_ONLY_NOT_PREFLIGHT")
        self.assertFalse(result["native_execution"])

    def test_read_does_not_write_and_never_calls_process_or_native_loader(self):
        before = {f.name: f.read_bytes() for f in self.root.iterdir()}
        with patch("subprocess.run", side_effect=AssertionError("process called")), \
             patch("importlib.util.spec_from_file_location", side_effect=AssertionError("native import")):
            self.inspect()
            result = self.adapter.verify_migrated_source()
        self.assertEqual(before, {f.name: f.read_bytes() for f in self.root.iterdir()})
        self.assertIn("prepare", result["functions"])
        self.assertEqual(result["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")

    def test_migrated_source_pinned_and_parsed_without_import(self):
        result = self.adapter.verify_migrated_source()
        self.assertEqual(result["sha256"], DetailAdapter.NATIVE_SHA256)
        self.assertIn("stage='post'", result["functions"]["prepare"])

    def test_migrated_source_tamper_rejected(self):
        with patch.object(Path, "read_bytes", return_value=b"raise RuntimeError('do not run')"):
            with self.assertRaisesRegex(DetailInspectionError, "MIGRATED_SOURCE_SHA_MISMATCH"):
                self.adapter.verify_migrated_source()

    def test_bad_job_sha_rejected(self):
        with self.assertRaisesRegex(DetailInspectionError, "REFERENCE_SHA_MISMATCH"):
            self.inspect(sha256="0" * 64)

    def test_missing_sha_rejected(self):
        with self.assertRaisesRegex(DetailInspectionError, "SHA256_REQUIRED"):
            self.inspect(sha256="")

    def test_binding_tamper_rejected(self):
        self.write("binding.json", {"changed": True})
        with self.assertRaisesRegex(DetailInspectionError, "REFERENCE_SHA_MISMATCH"):
            self.inspect()

    def test_manifest_edge_is_observed_not_fabricated_as_pinned(self):
        result = self.inspect()
        self.assertEqual(result["observed_sources"]["manifest"]["pin_status"], "OBSERVED_ONLY_NOT_PINNED_BY_JOB")

    def test_m09_variants_and_other_lines_rejected_before_file_read(self):
        for module in ("M09", "M09_R17", "M09-A", "MAIN-01", "CAROUSEL-01", "SKU-01", "M05"):
            with self.subTest(module=module), self.assertRaises(DetailInspectionError):
                self.inspect(module=module, relative_path="does-not-exist.json")

    def test_approval_write_instructions_rejected_without_modification(self):
        job = copy.deepcopy(self.job)
        job["approval_instructions"] = [{"path": "do-not-consume", "sha256": "0" * 64}]
        ref = self.write("job.json", job)
        with self.assertRaisesRegex(DetailInspectionError, "APPROVAL_WRITE_NOT_AUTHORIZED"):
            self.inspect(sha256=ref["sha256"])
        self.assertEqual(json.loads((self.root / "job.json").read_text()), job)

    def test_malformed_approval_instructions_not_ignored(self):
        job = dict(self.job, approval_instructions=None)
        ref = self.write("job.json", job)
        with self.assertRaisesRegex(DetailInspectionError, "APPROVAL_INSTRUCTIONS_LIST_REQUIRED"):
            self.inspect(sha256=ref["sha256"])

    def test_job_module_cannot_hide_m09_or_cross_line_identity(self):
        for module in ("M09", "M09_R17", "MAIN-01", "M03_T01"):
            job = copy.deepcopy(self.job)
            job["task"]["module_id"] = module
            ref = self.write("job.json", job)
            with self.subTest(module=module), self.assertRaisesRegex(
                    DetailInspectionError, "DETAIL_MODULE_IDENTITY_MISMATCH"):
                self.inspect(sha256=ref["sha256"])

    def test_task_object_required_without_inventing_fields(self):
        job = dict(self.job, task=None)
        ref = self.write("job.json", job)
        with self.assertRaisesRegex(DetailInspectionError, "NATIVE_TASK_OBJECT_REQUIRED"):
            self.inspect(sha256=ref["sha256"])

    def test_bad_configuration_section_rejected(self):
        ref = self.write("config.json", {"asset_source": []})
        with self.assertRaisesRegex(DetailInspectionError, "CONFIG_SECTION_OBJECT_REQUIRED"):
            self.adapter.inspect_configuration(logical_root="WORKSPACE_ROOT", relative_path="config.json",
                                               sha256=ref["sha256"])

    def test_relative_native_manifest_path_not_guessed(self):
        ref = self.write("job.json", dict(self.job, manifest_path="manifest.json"))
        with self.assertRaisesRegex(DetailInspectionError, "NATIVE_MANIFEST_ABSOLUTE_PATH_REQUIRED"):
            self.inspect(sha256=ref["sha256"])

    def test_root_escape_rejected_even_if_another_root_is_allowed(self):
        outside = self.root / "second"
        outside.mkdir()
        ref = self.write("outside.json", {})
        adapter = DetailAdapter({"FIRST": outside, "SECOND": self.root})
        with self.assertRaisesRegex(DetailInspectionError, "LOGICAL_ROOT_ESCAPE"):
            adapter.read_document(logical_root="FIRST", relative_path="../outside.json", sha256=ref["sha256"])

    def test_missing_three_config_refs_reported_separately_and_not_created(self):
        paths = [str(self.root / name) for name in ("registry.json", "schema.json", "PrdPrefill.Common.ps1")]
        refs = [{"path": name, "sha256": "1" * 64} for name in paths]
        config = {"asset_source": {"registry_ref": refs[0], "schema_ref": refs[1]},
                  "field_authorization": {"original_common": refs[2]}}
        ref = self.write("config.json", config)
        result = self.adapter.inspect_configuration(logical_root="WORKSPACE_ROOT", relative_path="config.json",
                                                     sha256=ref["sha256"])
        self.assertEqual([r["status"] for r in result["references"]], ["MISSING_CONFIG_REFERENCE"] * 3)
        self.assertEqual([r["original_ref"] for r in result["references"]], refs)
        self.assertFalse(any(Path(name).exists() for name in paths))

    def test_two_logical_root_bindings_read_equivalent_json(self):
        # 两个本机目录的组件测试，不声称公司/家庭实际运行。
        with tempfile.TemporaryDirectory() as other:
            raw = (self.root / "binding.json").read_bytes()
            (Path(other) / "binding.json").write_bytes(raw)
            second = DetailAdapter({"WORKSPACE_ROOT": other})
            result, _ = second.read_document(logical_root="WORKSPACE_ROOT", relative_path="binding.json",
                                            sha256=hashlib.sha256(raw).hexdigest())
        self.assertEqual(result, self.binding)

    def test_non_object_json_rejected(self):
        ref = self.write("list.json", [])
        with self.assertRaisesRegex(DetailInspectionError, "JSON_OBJECT_REQUIRED"):
            self.adapter.read_document(logical_root="WORKSPACE_ROOT", relative_path="list.json", sha256=ref["sha256"])




class DetailAdapterNativeReadTests(unittest.TestCase):
    """Mock-only Adapter boundary tests; never loads V1 or imports Pillow."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.native_root = self.root / "native_fixture"
        self.native_root.mkdir()
        self.target = self.root / "independent_fixture.json"
        self.raw = b'{"fixture": true}'
        self.target.write_bytes(self.raw)
        self.adapter = DetailAdapter({"WORKSPACE_ROOT": self.root})
        self.options = dict(native_source_root=self.native_root, logical_root="WORKSPACE_ROOT",
                            relative_path=self.target.name)
        self.bridge_patch = patch(
            "ecommerce_visual.adapters.legacy.detail.native_read_bridge.NativeReadBridge",
            autospec=True,
        )
        self.bridge_class = self.bridge_patch.start()
        self.addCleanup(self.bridge_patch.stop)
        self.bridge = self.bridge_class.return_value

    def call(self, **changes):
        return self.adapter.read_native_json(**dict(self.options, **changes))

    def same_value(self, expected):
        self.bridge.read_native.return_value = expected
        actual = self.call()
        self.assertIs(actual, expected)
        self.assertIs(type(actual), type(expected))
        self.bridge_class.assert_called_once_with(candidate_root=self.native_root)
        self.bridge.read_native.assert_called_once_with(self.target.resolve(strict=True))

    def test_native_returns_dict_identity(self):
        self.same_value({"items": [1, True, None]})

    def test_native_returns_list_identity(self):
        self.same_value([1, "fixture"])

    def test_native_returns_string_identity(self):
        self.same_value("independent fixture value")

    def test_native_returns_int_identity(self):
        self.same_value(1001)

    def test_native_returns_float_identity(self):
        self.same_value(1.25)

    def test_native_returns_bool_identity(self):
        self.same_value(True)

    def test_native_returns_none_identity(self):
        self.same_value(None)

    def test_native_returns_infinity_without_serializing(self):
        self.same_value(float("inf"))

    def test_native_delegates_string_source_and_normalized_target(self):
        self.bridge.read_native.return_value = {"sentinel": "unchanged"}
        self.call(native_source_root=str(self.native_root), relative_path="./" + self.target.name)
        self.bridge_class.assert_called_once_with(candidate_root=str(self.native_root))
        self.bridge.read_native.assert_called_once_with(self.target.resolve(strict=True))

    def same_exception(self, error):
        cause = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "fixture cause")
        error.__cause__ = cause
        message = str(error)
        self.bridge.read_native.side_effect = error
        with self.assertRaises(type(error)) as caught:
            self.call()
        self.assertIs(caught.exception, error)
        self.assertIs(caught.exception.__cause__, cause)
        self.assertEqual(str(caught.exception), message)

    def test_native_detail_inspection_exception_identity(self):
        self.same_exception(DetailInspectionError("MOCK_DELEGATE_FAILURE"))

    def test_native_pseudo_data_error_identity_and_cause(self):
        # Deliberate unit-test stand-in, never presented as real V1 evidence.
        DataError = type("DataError", (ValueError,), {"__module__": "m01_data_R02"})
        self.same_exception(DataError("JSON_READ: mock fixture"))

    def test_native_blocked_exception_identity_and_cause(self):
        from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBlocked
        self.same_exception(NativeReadBlocked({"blockers": ["MOCK_SOURCE_BLOCKED"]}))

    def test_native_file_not_found_from_bridge_identity(self):
        self.same_exception(FileNotFoundError("MOCK_READER_MISSING"))

    def test_native_other_exception_identity(self):
        self.same_exception(RuntimeError("MOCK_OTHER_FAILURE"))

    def test_native_constructor_exception_identity(self):
        error = ValueError("MOCK_CONSTRUCTOR_ERROR")
        error.__cause__ = OSError("MOCK_CAUSE")
        self.bridge_class.side_effect = error
        with self.assertRaises(ValueError) as caught:
            self.call()
        self.assertIs(caught.exception, error)
        self.assertIs(caught.exception.__cause__, error.__cause__)
        self.bridge.read_native.assert_not_called()

    def rejected(self, code, **changes):
        with self.assertRaisesRegex(DetailInspectionError, "^" + code + "$"):
            self.call(**changes)
        self.bridge_class.assert_not_called()
        self.bridge.read_native.assert_not_called()

    def test_native_unknown_logical_root(self):
        for root in ("UNKNOWN", "", None, []):
            with self.subTest(root=root):
                self.rejected("UNKNOWN_LOGICAL_ROOT", logical_root=root)

    def test_native_relative_path_required(self):
        for path in ("", "   ", None, self.target, str(self.target), "\\rooted.json", "C:drive_relative.json"):
            with self.subTest(path=path):
                self.rejected("RELATIVE_PATH_REQUIRED", relative_path=path)

    def test_native_root_escape_rejected_even_when_other_root_is_allowed(self):
        inside = self.root / "first"
        inside.mkdir()
        self.adapter = DetailAdapter({"WORKSPACE_ROOT": inside, "SECOND": self.root})
        self.rejected("LOGICAL_ROOT_ESCAPE", relative_path="../" + self.target.name)

    def test_native_normalized_relative_path_stays_within_root(self):
        sub = self.root / "sub"
        sub.mkdir()
        self.call(relative_path="sub/../" + self.target.name)
        self.bridge.read_native.assert_called_once_with(self.target.resolve(strict=True))

    def test_native_missing_target_is_bare_file_not_found(self):
        with self.assertRaises(FileNotFoundError) as caught:
            self.call(relative_path="missing.json")
        self.assertIs(type(caught.exception), FileNotFoundError)
        self.bridge_class.assert_not_called()
        self.assertFalse((self.root / "missing.json").exists())

    def test_native_target_directory_rejected(self):
        self.rejected("REFERENCE_NOT_FILE", relative_path=self.native_root.name)

    def test_native_source_root_required(self):
        for root in ("", "  ", None, 3):
            with self.subTest(root=root):
                self.rejected("NATIVE_SOURCE_ROOT_REQUIRED", native_source_root=root)

    def test_native_source_root_must_be_directory(self):
        for root in (self.target, self.root / "missing_source"):
            with self.subTest(root=root):
                self.rejected("NATIVE_SOURCE_ROOT_NOT_DIRECTORY", native_source_root=root)

    def test_native_no_sha_does_not_read_extra_bytes(self):
        with patch.object(Path, "read_bytes", side_effect=AssertionError("unexpected SHA read")):
            self.call()
        self.bridge.read_native.assert_called_once_with(self.target.resolve(strict=True))

    def test_native_correct_sha(self):
        self.call(sha256=hashlib.sha256(self.raw).hexdigest().upper())
        self.bridge.read_native.assert_called_once_with(self.target.resolve(strict=True))

    def test_native_wrong_sha(self):
        self.rejected("REFERENCE_SHA_MISMATCH", sha256="0" * 64)

    def test_native_invalid_sha_format(self):
        for digest in ("", "abc", "g" * 64, 1):
            with self.subTest(digest=digest):
                self.rejected("SHA256_REQUIRED", sha256=digest)

    def test_native_no_writes_process_loader_or_real_reader(self):
        import sys
        before = {p.relative_to(self.root).as_posix(): p.read_bytes()
                  for p in self.root.rglob("*") if p.is_file()}
        loaded = set(sys.modules)
        with patch.object(Path, "write_bytes", side_effect=AssertionError("write_bytes called")), \
             patch.object(Path, "write_text", side_effect=AssertionError("write_text called")), \
             patch("subprocess.run", side_effect=AssertionError("process called")), \
             patch("importlib.util.spec_from_file_location", side_effect=AssertionError("loader called")), \
             patch.object(DetailAdapter, "verify_migrated_source", side_effect=AssertionError("source_check called")), \
             patch("json.loads", side_effect=AssertionError("JSON algorithm duplicated")):
            self.call()
            self.call(sha256=hashlib.sha256(self.raw).hexdigest())
        after = {p.relative_to(self.root).as_posix(): p.read_bytes()
                 for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertFalse(any(name.startswith(("m01_data_R02", "m01_photography", "PIL"))
                             for name in set(sys.modules) - loaded))


if __name__ == "__main__":
    unittest.main()
