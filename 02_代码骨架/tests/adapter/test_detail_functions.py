"""批次02A注册/编排定向测试；临时组件夹具不构成正式任务。"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from functions import inspect_detail_configuration, inspect_detail_source, inspect_detail_task
from modules.detail import DETAIL_REGISTRY, get_detail_adapter
from ecommerce_visual.adapters.legacy.detail.adapter import DetailAdapter, DetailInspectionError
from ecommerce_visual.adapters.legacy.detail.read_model import DetailReadModel, DetailReadModelError


class DetailFunctionsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.roots = {"WORKSPACE_ROOT": self.root}
        binding = {"product_id": "COMPONENT_ONLY", "sku_id": None,
                   "task_refs": {"M02_T01": {"hero": {"original": ["task", "run", "attempt"]}}},
                   "unknown": {"approval_ref": {"untouched": True}}}
        binding_ref = self.write("binding.json", binding)
        manifest = {"binding_ref": binding_ref, "unknown": [1, 2]}
        self.write("manifest.json", manifest)
        self.job = {"manifest_path": str(self.root / "manifest.json"),
                    "task": {"module_id": "M02_T01", "photo_object_id": "hero",
                             "task_id": "COMPONENT_ONLY", "run_id": "RUN_ONLY", "sku_id": None},
                    "approval_instructions": [], "unknown": {"TEXT": ["preserve", "segments"]}}
        ref = self.write("job.json", self.job)
        self.options = dict(roots=self.roots, module="M02_T01", logical_root="WORKSPACE_ROOT",
                            relative_path="job.json", sha256=ref["sha256"])

    def write(self, name, value):
        raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
        file = self.root / name
        file.write_bytes(raw)
        return {"path": str(file), "sha256": hashlib.sha256(raw).hexdigest()}

    def test_registry_uses_existing_adapter_and_is_immutable(self):
        self.assertIs(DETAIL_REGISTRY["DETAIL"], DetailAdapter)
        self.assertIsInstance(get_detail_adapter(production_line="DETAIL", roots=self.roots), DetailAdapter)
        with self.assertRaises(TypeError):
            DETAIL_REGISTRY["MAIN"] = DetailAdapter

    def test_registry_rejects_other_lines_and_m09(self):
        for line in ("MAIN", "CAROUSEL", "SKU", "M09", "detail", "", None, []):
            with self.subTest(line=line), self.assertRaisesRegex(DetailInspectionError, "DETAIL_READ_ONLY_LINE_REQUIRED"):
                get_detail_adapter(production_line=line, roots=self.roots)

    def test_source_only_reports_original_authority_unverified(self):
        result = inspect_detail_source(roots=self.roots)
        self.assertEqual(result["status"], "SOURCE_BYTES_AND_AST_ONLY")
        self.assertEqual(result["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")
        self.assertFalse(result["native_execution"])

    def test_task_delegation_preserves_original_result(self):
        direct = DetailAdapter(self.roots).inspect_task(**{k: v for k, v in self.options.items() if k != "roots"})
        result = inspect_detail_task(**self.options)
        self.assertEqual(result["inspection"], direct)
        self.assertEqual(result["inspection"]["job"], self.job)
        self.assertEqual(result["inspection"]["inspection_status"], "READ_ONLY_NOT_PREFLIGHT")

    def test_source_check_precedes_task_and_arguments_are_unchanged(self):
        adapter = Mock()
        adapter.verify_migrated_source.return_value = {"source": "component-mock-only"}
        adapter.inspect_task.return_value = {"result": "component-mock-only"}
        model = object()
        with patch("functions.get_detail_adapter", return_value=adapter) as factory, \
             patch("functions.map_detail_inspection", return_value=model) as mapper:
            result = inspect_detail_task(**self.options)
        factory.assert_called_once_with(production_line="DETAIL", roots=self.roots)
        self.assertEqual(adapter.mock_calls, [call.verify_migrated_source(),
                         call.inspect_task(**{k: v for k, v in self.options.items() if k != "roots"})])
        self.assertIs(result["inspection"], adapter.inspect_task.return_value)
        mapper.assert_called_once_with(adapter.inspect_task.return_value)
        self.assertIs(result["read_model"], model)

    def test_source_failure_prevents_downstream_read(self):
        adapter = Mock()
        adapter.verify_migrated_source.side_effect = DetailInspectionError("MIGRATED_SOURCE_SHA_MISMATCH")
        with patch("functions.get_detail_adapter", return_value=adapter), \
             self.assertRaisesRegex(DetailInspectionError, "MIGRATED_SOURCE_SHA_MISMATCH"):
            inspect_detail_task(**self.options)
        adapter.inspect_task.assert_not_called()

    def test_adapter_exception_identity_is_not_replaced_by_success(self):
        adapter = Mock()
        error = DetailInspectionError("ORIGINAL_COMPONENT_ERROR")
        adapter.inspect_task.side_effect = error
        with patch("functions.get_detail_adapter", return_value=adapter):
            with self.assertRaises(DetailInspectionError) as caught:
                inspect_detail_task(**self.options)
        self.assertIs(caught.exception, error)

    def test_m09_task_rejected_in_delegated_chain(self):
        for module in ("M09", "M09_R17", "MAIN-01"):
            with self.subTest(module=module), self.assertRaises(DetailInspectionError):
                inspect_detail_task(**dict(self.options, module=module))

    def test_approval_write_instruction_rejected_in_chain(self):
        job = dict(self.job, approval_instructions=[{"path": "never-apply"}])
        ref = self.write("job.json", job)
        with self.assertRaisesRegex(DetailInspectionError, "APPROVAL_WRITE_NOT_AUTHORIZED"):
            inspect_detail_task(**dict(self.options, sha256=ref["sha256"]))

    def test_three_missing_config_refs_preserve_blockers(self):
        refs = [{"path": str(self.root / name), "sha256": "a" * 64}
                for name in ("registry.json", "schema.json", "PrdPrefill.Common.ps1")]
        config = {"asset_source": {"registry_ref": refs[0], "schema_ref": refs[1]},
                  "field_authorization": {"original_common": refs[2]}}
        ref = self.write("config.json", config)
        result = inspect_detail_configuration(roots=self.roots, logical_root="WORKSPACE_ROOT",
                                               relative_path="config.json", sha256=ref["sha256"])
        self.assertEqual([r["status"] for r in result["inspection"]["references"]],
                         ["MISSING_CONFIG_REFERENCE"] * 3)
        self.assertEqual([r["original_ref"] for r in result["inspection"]["references"]], refs)
        self.assertFalse(any(Path(r["path"]).exists() for r in refs))

    def test_configuration_order_and_argument_delegation(self):
        adapter = Mock()
        options = dict(roots=self.roots, logical_root="WORKSPACE_ROOT", relative_path="config.json", sha256="a" * 64)
        with patch("functions.get_detail_adapter", return_value=adapter):
            inspect_detail_configuration(**options)
        self.assertEqual(adapter.mock_calls, [call.verify_migrated_source(),
                         call.inspect_configuration(**{k: v for k, v in options.items() if k != "roots"})])

    def test_no_writes_no_native_dynamic_import_and_no_process_call(self):
        before = {f.name: f.read_bytes() for f in self.root.iterdir()}
        with patch("subprocess.run", side_effect=AssertionError("process")), \
             patch("importlib.util.spec_from_file_location", side_effect=AssertionError("native-loader")):
            inspect_detail_source(roots=self.roots)
            inspect_detail_task(**self.options)
        self.assertEqual(before, {f.name: f.read_bytes() for f in self.root.iterdir()})

    def test_unknown_root_and_bad_sha_remain_errors(self):
        for overrides in ({"logical_root": "UNKNOWN"}, {"sha256": ""}, {"sha256": "0" * 64}):
            with self.subTest(overrides=overrides), self.assertRaises(DetailInspectionError):
                inspect_detail_task(**dict(self.options, **overrides))

    def test_mapping_model_preserves_source_and_inspection_relations(self):
        adapter = get_detail_adapter(production_line="DETAIL", roots=self.roots)
        source = adapter.verify_migrated_source()
        inspection = adapter.inspect_task(**{k: v for k, v in self.options.items() if k != "roots"})
        with patch.object(adapter, "verify_migrated_source", return_value=source), \
             patch.object(adapter, "inspect_task", return_value=inspection), \
             patch("functions.get_detail_adapter", return_value=adapter):
            result = inspect_detail_task(**self.options)
        self.assertIs(result["source_check"], source)
        self.assertIs(result["inspection"], inspection)
        self.assertIsInstance(result["read_model"], DetailReadModel)
        self.assertEqual(result["read_model"].originals, inspection)
        self.assertEqual(result["read_model"].to_dict()["source_locations"], inspection["observed_sources"])

    def test_registry_source_task_and_mapping_order(self):
        inspection = DetailAdapter(self.roots).inspect_task(**{k: v for k, v in self.options.items() if k != "roots"})
        adapter = Mock()
        adapter.verify_migrated_source.return_value = {"component_source": True}
        adapter.inspect_task.return_value = inspection
        events = Mock()
        events.attach_mock(adapter, "adapter")
        from ecommerce_visual.adapters.legacy.detail.read_model import map_detail_inspection
        with patch("functions.get_detail_adapter", return_value=adapter) as factory, \
             patch("functions.map_detail_inspection", wraps=map_detail_inspection) as mapper:
            events.attach_mock(factory, "factory")
            events.attach_mock(mapper, "mapper")
            result = inspect_detail_task(**self.options)
        self.assertEqual(events.mock_calls, [
            call.factory(production_line="DETAIL", roots=self.roots),
            call.adapter.verify_migrated_source(),
            call.adapter.inspect_task(**{k: v for k, v in self.options.items() if k != "roots"}),
            call.mapper(inspection),
        ])
        self.assertEqual(result["read_model"].originals, inspection)

    def test_mapping_conflicts_are_returned_without_reconciliation(self):
        binding = {"product_id": "OTHER_PRODUCT", "sku_id": "OTHER_SKU", "unknown": ["preserve"]}
        binding_ref = self.write("binding.json", binding)
        self.write("manifest.json", {"binding_ref": binding_ref})
        job = dict(self.job, task=dict(self.job["task"], product_id="COMPONENT_PRODUCT"))
        ref = self.write("job.json", job)
        result = inspect_detail_task(**dict(self.options, sha256=ref["sha256"]))
        self.assertEqual(result["read_model"].mapping_status, "MAPPING_CONFLICT_BLOCKED")
        self.assertEqual({r["field"] for r in result["read_model"].conflicts}, {"product_id", "sku_id"})
        self.assertEqual(result["inspection"]["binding"], binding)
        self.assertEqual(result["read_model"].originals, result["inspection"])

    def test_unknown_fields_and_nested_module_run_attempt_are_retained(self):
        binding = {"sku_id": None, "task_refs": {
            "M02_T01": {"hero": {"path": "unopened-original", "run_id": "R1", "attempt_id": "A1"}},
            "M04_T01": {"hero": {"path": "other-unopened", "run_id": "R2", "attempt_id": "A2"}},
        }, "source_refs": [{"unknown": {"values": [None, True, 3]}}]}
        binding_ref = self.write("binding.json", binding)
        self.write("manifest.json", {"binding_ref": binding_ref, "unknown": {"preserve": [1, 2]}})
        job = dict(self.job, task=dict(self.job["task"], attempt_id="A_COMPONENT"))
        ref = self.write("job.json", job)
        result = inspect_detail_task(**dict(self.options, sha256=ref["sha256"]))
        original = result["read_model"].originals
        self.assertEqual(original, result["inspection"])
        self.assertEqual(original["job"]["task"]["attempt_id"], "A_COMPONENT")
        self.assertEqual(original["binding"], binding)
        self.assertEqual(original["job"]["unknown"], job["unknown"])
        self.assertEqual(len(result["read_model"].to_dict()["relations"]), 2)

    def test_mapping_exception_is_not_swallowed_or_wrapped(self):
        error = DetailReadModelError("COMPONENT_MAPPING_ERROR")
        with patch("functions.map_detail_inspection", side_effect=error):
            with self.assertRaises(DetailReadModelError) as caught:
                inspect_detail_task(**self.options)
        self.assertIs(caught.exception, error)

    def test_source_and_adapter_failures_never_call_mapper(self):
        for method in ("verify_migrated_source", "inspect_task"):
            adapter = Mock()
            error = DetailInspectionError("COMPONENT_STOP")
            getattr(adapter, method).side_effect = error
            with patch("functions.get_detail_adapter", return_value=adapter), \
                 patch("functions.map_detail_inspection") as mapper:
                with self.assertRaises(DetailInspectionError) as caught:
                    inspect_detail_task(**self.options)
                self.assertIs(caught.exception, error)
                mapper.assert_not_called()

    def test_mapping_and_input_copies_are_isolated_after_orchestration(self):
        result = inspect_detail_task(**self.options)
        original = result["read_model"].originals
        result["inspection"]["job"]["unknown"].clear()
        self.assertEqual(result["read_model"].originals, original)
        external = result["read_model"].to_dict()
        external["original_inspection"]["binding"].clear()
        self.assertEqual(result["read_model"].originals, original)

    def test_task_mapping_keeps_blockers_and_does_not_claim_native_equivalence(self):
        result = inspect_detail_task(**self.options)
        self.assertEqual(result["source_check"]["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")
        view = result["read_model"].to_dict()
        self.assertEqual(view["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")
        self.assertEqual(view["native_json_equivalence"], "NOT_VERIFIED")
        self.assertEqual(view["approval_assessment"], "NOT_PERFORMED")
        self.assertFalse(view["native_execution"])

    def test_source_and_configuration_do_not_run_task_mapping(self):
        refs = [{"path": str(self.root / name), "sha256": "a" * 64}
                for name in ("registry.json", "schema.json", "PrdPrefill.Common.ps1")]
        ref = self.write("config.json", {"asset_source": {"registry_ref": refs[0], "schema_ref": refs[1]},
                                         "field_authorization": {"original_common": refs[2]}})
        with patch("functions.map_detail_inspection", side_effect=AssertionError("unexpected mapping")):
            inspect_detail_source(roots=self.roots)
            result = inspect_detail_configuration(roots=self.roots, logical_root="WORKSPACE_ROOT",
                       relative_path="config.json", sha256=ref["sha256"])
        self.assertNotIn("read_model", result)
        self.assertEqual([r["status"] for r in result["inspection"]["references"]], ["MISSING_CONFIG_REFERENCE"] * 3)

    def test_mapped_task_chain_does_not_write_files_or_execute_process(self):
        before = {f.name: f.read_bytes() for f in self.root.iterdir()}
        with patch.object(Path, "write_bytes", side_effect=AssertionError("write")), \
             patch.object(Path, "write_text", side_effect=AssertionError("write")), \
             patch("subprocess.run", side_effect=AssertionError("execute")), \
             patch("importlib.util.spec_from_file_location", side_effect=AssertionError("native import")):
            result = inspect_detail_task(**self.options)
        self.assertIsInstance(result["read_model"], DetailReadModel)
        self.assertEqual(before, {f.name: f.read_bytes() for f in self.root.iterdir()})




class DetailNativeReadFunctionsTests(unittest.TestCase):
    """02D-2B Mock-only tests; no V1/Pillow/Reader fixtures required."""

    def setUp(self):
        self.roots = {"WORKSPACE_ROOT": Path("component_root_not_created")}
        self.native_root = Path("native_root_not_created")
        self.options = dict(roots=self.roots, native_source_root=self.native_root,
                            logical_root="WORKSPACE_ROOT", relative_path="fixture.json")
        self.adapter = Mock(spec=DetailAdapter)
        self.adapter.verify_migrated_source.side_effect = AssertionError("unexpected source_check")
        self.adapter.inspect_task.side_effect = AssertionError("unexpected task inspection")
        self.adapter.inspect_configuration.side_effect = AssertionError("unexpected configuration inspection")
        self.factory_patch = patch("functions.get_detail_adapter", return_value=self.adapter)
        self.factory = self.factory_patch.start()
        self.addCleanup(self.factory_patch.stop)
        self.mapper_patch = patch("functions.map_detail_inspection", side_effect=AssertionError("unexpected mapping"))
        self.mapper = self.mapper_patch.start()
        self.addCleanup(self.mapper_patch.stop)

    def tearDown(self):
        self.adapter.verify_migrated_source.assert_not_called()
        self.adapter.inspect_task.assert_not_called()
        self.adapter.inspect_configuration.assert_not_called()
        self.mapper.assert_not_called()

    def invoke(self, **changes):
        from functions import read_detail_native
        return read_detail_native(**dict(self.options, **changes))

    def same_value(self, expected):
        self.adapter.read_native_json.return_value = expected
        result = self.invoke()
        self.assertIs(result, expected)
        self.assertIs(type(result), type(expected))
        self.factory.assert_called_once_with(production_line="DETAIL", roots=self.roots)
        self.assertIs(self.factory.call_args.kwargs["roots"], self.roots)
        self.adapter.read_native_json.assert_called_once_with(
            native_source_root=self.native_root, logical_root="WORKSPACE_ROOT",
            relative_path="fixture.json", sha256=None,
        )

    def test_native_dict_identity_without_envelope(self):
        self.same_value({"nested": [1, True, None], "original": "mock-only"})

    def test_native_list_identity(self):
        self.same_value([1, "fixture", None])

    def test_native_string_identity(self):
        self.same_value("original mock string")

    def test_native_int_identity(self):
        self.same_value(1001)

    def test_native_float_identity(self):
        self.same_value(1.25)

    def test_native_bool_identity(self):
        self.same_value(True)

    def test_native_none_identity(self):
        self.same_value(None)

    def test_native_infinity_identity_without_serialization(self):
        self.same_value(float("inf"))

    def test_native_factory_then_read_only_order(self):
        events = Mock()
        events.attach_mock(self.factory, "factory")
        events.attach_mock(self.adapter, "adapter")
        value = {"object": "unchanged"}
        self.adapter.read_native_json.return_value = value
        self.assertIs(self.invoke(), value)
        self.assertEqual(events.mock_calls, [
            call.factory(production_line="DETAIL", roots=self.roots),
            call.adapter.read_native_json(native_source_root=self.native_root,
                logical_root="WORKSPACE_ROOT", relative_path="fixture.json", sha256=None),
        ])

    def test_native_explicit_none_and_omitted_sha_both_forward_none(self):
        self.invoke()
        self.invoke(sha256=None)
        self.assertEqual(self.adapter.read_native_json.call_args_list, [
            call(native_source_root=self.native_root, logical_root="WORKSPACE_ROOT",
                 relative_path="fixture.json", sha256=None),
            call(native_source_root=self.native_root, logical_root="WORKSPACE_ROOT",
                 relative_path="fixture.json", sha256=None),
        ])

    def test_native_nonempty_sha_passed_without_normalization(self):
        digest = "AB" * 32
        self.invoke(sha256=digest)
        self.assertIs(self.adapter.read_native_json.call_args.kwargs["sha256"], digest)

    def test_native_path_and_string_source_are_not_coerced(self):
        for source in (self.native_root, "another_native_root_not_created"):
            with self.subTest(source=source):
                self.invoke(native_source_root=source)
                self.assertIs(self.adapter.read_native_json.call_args.kwargs["native_source_root"], source)

    def test_native_parameters_are_not_validated_by_functions(self):
        # Validation is Adapter's responsibility; unit stand-in only records values.
        roots = {}
        self.invoke(roots=roots, native_source_root="", logical_root="", relative_path="", sha256="bad")
        self.assertIs(self.factory.call_args.kwargs["roots"], roots)
        self.adapter.read_native_json.assert_called_once_with(
            native_source_root="", logical_root="", relative_path="", sha256="bad",
        )

    def same_exception(self, error):
        cause = OSError("mock original cause")
        error.__cause__ = cause
        message = str(error)
        self.adapter.read_native_json.side_effect = error
        with self.assertRaises(type(error)) as caught:
            self.invoke()
        self.assertIs(caught.exception, error)
        self.assertIs(caught.exception.__cause__, cause)
        self.assertEqual(str(caught.exception), message)
        self.adapter.read_native_json.assert_called_once()

    def test_native_detail_inspection_error_identity_and_cause(self):
        self.same_exception(DetailInspectionError("MOCK_INSPECTION_FAILURE"))

    def test_native_pseudo_data_error_identity_and_cause(self):
        DataError = type("DataError", (ValueError,), {"__module__": "m01_data_R02"})
        self.same_exception(DataError("JSON_READ: mock-only"))

    def test_native_read_blocked_identity_and_cause(self):
        from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBlocked
        self.same_exception(NativeReadBlocked({"blockers": ["MOCK_BLOCKED"]}))

    def test_native_file_not_found_identity_and_cause(self):
        self.same_exception(FileNotFoundError("MOCK_MISSING"))

    def test_native_other_exception_identity_and_cause(self):
        self.same_exception(RuntimeError("MOCK_OTHER"))

    def test_native_factory_failure_prevents_read(self):
        error = DetailInspectionError("MOCK_FACTORY_FAILURE")
        cause = OSError("MOCK_FACTORY_CAUSE")
        error.__cause__ = cause
        self.factory.side_effect = error
        with self.assertRaises(DetailInspectionError) as caught:
            self.invoke()
        self.assertIs(caught.exception, error)
        self.assertIs(caught.exception.__cause__, cause)
        self.factory.assert_called_once()
        self.adapter.read_native_json.assert_not_called()

    def test_native_required_keyword_and_unknown_keyword_errors(self):
        from functions import read_detail_native
        for missing in ("roots", "native_source_root", "logical_root", "relative_path"):
            options = dict(self.options)
            del options[missing]
            with self.subTest(missing=missing), self.assertRaises(TypeError):
                read_detail_native(**options)
        with self.assertRaises(TypeError):
            read_detail_native(**self.options, unknown="not accepted")
        with self.assertRaises(TypeError):
            read_detail_native(self.roots, self.native_root, "WORKSPACE_ROOT", "fixture.json")
        self.factory.assert_not_called()

    def test_native_has_no_writes_process_loader_or_json_parser(self):
        import sys
        modules_before = set(sys.modules)
        expected = {"same": "object"}
        self.adapter.read_native_json.return_value = expected
        with patch.object(Path, "write_bytes", side_effect=AssertionError("write_bytes")), \
             patch.object(Path, "write_text", side_effect=AssertionError("write_text")), \
             patch("subprocess.run", side_effect=AssertionError("process")), \
             patch("json.loads", side_effect=AssertionError("JSON parser")), \
             patch("importlib.util.spec_from_file_location", side_effect=AssertionError("native loader")):
            self.assertIs(self.invoke(), expected)
        self.assertFalse(any(name.startswith(("m01_data_R02", "m01_photography", "PIL"))
                             for name in set(sys.modules) - modules_before))


if __name__ == "__main__":
    unittest.main()
