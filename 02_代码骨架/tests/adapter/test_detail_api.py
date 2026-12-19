"""02B统一门面定向测试；临时夹具/Mock均仅用于组件验证。"""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import api
from ecommerce_visual.adapters.legacy.detail.adapter import DetailAdapter, DetailInspectionError
from ecommerce_visual.adapters.legacy.detail.read_model import DetailReadModel, DetailReadModelError


class DetailApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.roots = {"WORKSPACE_ROOT": self.root}
        self.binding = {"product_id": "COMPONENT_FIXTURE", "sku_id": None,
                        "task_refs": {"M02_T01": {"hero": {"original": ["run", "attempt"]}}},
                        "source_refs": [{"untouched": True}], "approval_ref": {"original": True}}
        binding_ref = self.write("binding.json", self.binding)
        self.manifest = {"binding_ref": binding_ref, "unknown": {"keep": [1, 2]}}
        self.write("manifest.json", self.manifest)
        self.job = {"manifest_path": str(self.root / "manifest.json"),
                    "task": {"module_id": "M02_T01", "photo_object_id": "hero", "sku_id": None,
                             "task_id": "COMPONENT_ONLY", "run_id": "RUN_ONLY"},
                    "approval_instructions": [], "unknown": {"TEXT": ["preserve", "segments"]}}
        ref = self.write("job.json", self.job)
        self.options = dict(production_line="DETAIL", roots=self.roots, module="M02_T01",
                            logical_root="WORKSPACE_ROOT", relative_path="job.json", sha256=ref["sha256"])

    def write(self, name, value):
        raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
        file = self.root / name
        file.write_bytes(raw)
        return {"path": str(file), "sha256": hashlib.sha256(raw).hexdigest()}

    def test_normal_source_api_preserves_authority_and_read_only_state(self):
        result = api.inspect_detail_source(production_line="DETAIL", roots=self.roots)
        self.assertEqual(result["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")
        self.assertEqual(result["sha256"], DetailAdapter.NATIVE_SHA256)
        self.assertFalse(result["native_execution"])

    def test_normal_task_api_preserves_nested_originals(self):
        result = api.inspect_detail_task(**self.options)
        self.assertEqual(result["inspection"]["job"], self.job)
        self.assertEqual(result["inspection"]["manifest"], self.manifest)
        self.assertEqual(result["inspection"]["binding"], self.binding)
        self.assertEqual(result["inspection"]["inspection_status"], "READ_ONLY_NOT_PREFLIGHT")
        self.assertTrue({"source_check", "inspection", "read_model"}.issubset(result))
        self.assertIsInstance(result["read_model"], DetailReadModel)
        self.assertEqual(result["read_model"].originals, result["inspection"])

    def test_missing_every_required_task_parameter_rejected(self):
        for key in self.options:
            options = dict(self.options)
            del options[key]
            with self.subTest(key=key), self.assertRaises(TypeError):
                api.inspect_detail_task(**options)

    def test_missing_source_and_config_parameters_rejected(self):
        with self.assertRaises(TypeError):
            api.inspect_detail_source(roots=self.roots)
        with self.assertRaises(TypeError):
            api.inspect_detail_source(production_line="DETAIL")
        config = {k: v for k, v in self.options.items() if k != "module"}
        for key in config:
            options = dict(config)
            del options[key]
            with self.subTest(key=key), self.assertRaises(TypeError):
                api.inspect_detail_configuration(**options)

    def test_wrong_parameter_types_rejected_before_functions(self):
        invalid = {"production_line": None, "roots": [], "module": 1, "logical_root": {},
                   "relative_path": Path("job.json"), "sha256": b"a" * 64}
        with patch("functions.inspect_detail_task") as delegate:
            for key, value in invalid.items():
                with self.subTest(key=key), self.assertRaises(api.DetailApiValidationError):
                    api.inspect_detail_task(**dict(self.options, **{key: value}))
            delegate.assert_not_called()

    def test_empty_values_and_malformed_root_mapping_rejected(self):
        cases = [{key: " "} for key in ("production_line", "module", "logical_root", "relative_path", "sha256")]
        cases += [{"roots": value} for value in ({}, {1: self.root}, {"ROOT": None}, {"ROOT": " "})]
        for overrides in cases:
            with self.subTest(overrides=overrides), self.assertRaises(api.DetailApiValidationError):
                api.inspect_detail_task(**dict(self.options, **overrides))

    def test_non_detail_lines_rejected_by_all_endpoints(self):
        for line in ("MAIN", "CAROUSEL", "SKU", "detail", "M09"):
            with self.subTest(line=line), self.assertRaises(api.DetailApiValidationError):
                api.inspect_detail_source(production_line=line, roots=self.roots)
            with self.assertRaises(api.DetailApiValidationError):
                api.inspect_detail_task(**dict(self.options, production_line=line))
            options = {k: v for k, v in self.options.items() if k != "module"}
            with self.assertRaises(api.DetailApiValidationError):
                api.inspect_detail_configuration(**dict(options, production_line=line))

    def test_m09_variants_rejected_before_business_delegation(self):
        with patch("functions.inspect_detail_task") as delegate:
            for module in ("M09", "M09_R17", "M09-A", "m09"):
                with self.subTest(module=module), self.assertRaisesRegex(
                        api.DetailApiValidationError, "M09_R17_PROTECTED_NO_EXECUTION"):
                    api.inspect_detail_task(**dict(self.options, module=module))
            delegate.assert_not_called()

    def test_original_adapter_exception_object_is_preserved(self):
        error = DetailInspectionError("ORIGINAL_ADAPTER_ERROR")
        with patch("functions.inspect_detail_task", side_effect=error):
            with self.assertRaises(DetailInspectionError) as caught:
                api.inspect_detail_task(**self.options)
        self.assertIs(caught.exception, error)

    def test_original_io_and_json_errors_are_not_converted_to_success(self):
        for error in (FileNotFoundError("component"), json.JSONDecodeError("component", "", 0)):
            with patch("functions.inspect_detail_task", side_effect=error):
                with self.subTest(error=type(error)), self.assertRaises(type(error)) as caught:
                    api.inspect_detail_task(**self.options)
                self.assertIs(caught.exception, error)

    def test_chain_uses_registry_then_source_check_then_task(self):
        from modules.detail import get_detail_adapter
        delegate = get_detail_adapter(production_line="DETAIL", roots=self.roots)
        calls = []
        source = delegate.verify_migrated_source
        task = delegate.inspect_task
        from ecommerce_visual.adapters.legacy.detail.read_model import map_detail_inspection
        def source_call():
            calls.append("source")
            return source()
        def task_call(**kwargs):
            calls.append("task")
            return task(**kwargs)
        def map_call(inspection):
            calls.append("mapping")
            return map_detail_inspection(inspection)
        with patch("functions.get_detail_adapter", return_value=delegate) as factory, \
             patch.object(delegate, "verify_migrated_source", side_effect=source_call), \
             patch.object(delegate, "inspect_task", side_effect=task_call) as task_mock, \
             patch("functions.map_detail_inspection", side_effect=map_call) as mapper:
            api.inspect_detail_task(**self.options)
        factory.assert_called_once_with(production_line="DETAIL", roots=self.roots)
        self.assertEqual(calls, ["source", "task", "mapping"])
        mapper.assert_called_once()
        task_mock.assert_called_once_with(**{k: v for k, v in self.options.items() if k not in {"production_line", "roots"}})

    def test_source_failure_prevents_task_read_through_api(self):
        adapter = Mock()
        error = DetailInspectionError("MIGRATED_SOURCE_SHA_MISMATCH")
        adapter.verify_migrated_source.side_effect = error
        with patch("functions.get_detail_adapter", return_value=adapter):
            with self.assertRaises(DetailInspectionError) as caught:
                api.inspect_detail_task(**self.options)
        self.assertIs(caught.exception, error)
        adapter.inspect_task.assert_not_called()

    def test_return_object_is_not_rebuilt_or_status_upgraded(self):
        real = api.inspect_detail_task(**self.options)
        real["inspection"]["unknown_result"] = {"preserve": True}
        with patch("functions.inspect_detail_task", return_value=real):
            result = api.inspect_detail_task(**self.options)
        self.assertIs(result, real)
        self.assertEqual(result["inspection"]["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")

    def test_bad_return_structure_and_execution_claim_rejected(self):
        valid = api.inspect_detail_task(**self.options)
        wrong_source = copy.deepcopy(valid)
        wrong_source["source_check"]["functions"] = []
        execution = copy.deepcopy(valid)
        execution["inspection"]["native_execution"] = True
        for value in (None, {}, {"source_check": None, "inspection": {}}, wrong_source, execution):
            with patch("functions.inspect_detail_task", return_value=value):
                with self.subTest(value=value), self.assertRaises(api.DetailApiResultError):
                    api.inspect_detail_task(**self.options)

    def test_source_endpoint_return_structure_checked(self):
        with patch("functions.inspect_detail_source", return_value=[]), self.assertRaises(api.DetailApiResultError):
            api.inspect_detail_source(production_line="DETAIL", roots=self.roots)

    def test_three_config_missing_states_preserved_through_api(self):
        refs = [{"path": str(self.root / name), "sha256": "a" * 64}
                for name in ("registry.json", "schema.json", "PrdPrefill.Common.ps1")]
        ref = self.write("config.json", {"asset_source": {"registry_ref": refs[0], "schema_ref": refs[1]},
                                         "field_authorization": {"original_common": refs[2]}})
        result = api.inspect_detail_configuration(production_line="DETAIL", roots=self.roots,
                   logical_root="WORKSPACE_ROOT", relative_path="config.json", sha256=ref["sha256"])
        self.assertEqual([r["status"] for r in result["inspection"]["references"]], ["MISSING_CONFIG_REFERENCE"] * 3)
        self.assertEqual([r["original_ref"] for r in result["inspection"]["references"]], refs)
        self.assertEqual(result["source_check"]["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")
        self.assertFalse(any(Path(r["path"]).exists() for r in refs))

    def test_all_calls_have_no_writes_or_native_execution(self):
        ref = self.write("config.json", {"asset_source": {}, "field_authorization": {}})
        before = {f.name: f.read_bytes() for f in self.root.iterdir()}
        with patch("subprocess.run", side_effect=AssertionError("process")), \
             patch("importlib.util.spec_from_file_location", side_effect=AssertionError("native-import")), \
             patch.object(Path, "write_bytes", side_effect=AssertionError("write")), \
             patch.object(Path, "write_text", side_effect=AssertionError("write")):
            api.inspect_detail_source(production_line="DETAIL", roots=self.roots)
            api.inspect_detail_task(**self.options)
            api.inspect_detail_configuration(production_line="DETAIL", roots=self.roots,
                      logical_root="WORKSPACE_ROOT", relative_path="config.json", sha256=ref["sha256"])
        self.assertEqual(before, {f.name: f.read_bytes() for f in self.root.iterdir()})

    def test_sha_and_path_validation_stays_in_adapter(self):
        with self.assertRaisesRegex(DetailInspectionError, "SHA256_REQUIRED"):
            api.inspect_detail_task(**dict(self.options, sha256="not-a-digest"))
        with self.assertRaisesRegex(DetailInspectionError, "UNKNOWN_LOGICAL_ROOT"):
            api.inspect_detail_task(**dict(self.options, logical_root="UNKNOWN"))

    def test_approval_instructions_still_rejected(self):
        ref = self.write("job.json", dict(self.job, approval_instructions=[{"path": "never-apply"}]))
        with self.assertRaisesRegex(DetailInspectionError, "APPROVAL_WRITE_NOT_AUTHORIZED"):
            api.inspect_detail_task(**dict(self.options, sha256=ref["sha256"]))

    def test_all_three_fields_and_references_are_exact_functions_results(self):
        import functions
        direct = functions.inspect_detail_task(**{k: v for k, v in self.options.items() if k != "production_line"})
        with patch("functions.inspect_detail_task", return_value=direct) as delegate:
            result = api.inspect_detail_task(**self.options)
        self.assertIs(result, direct)
        for name in ("source_check", "inspection", "read_model"):
            self.assertIs(result[name], direct[name])
        delegate.assert_called_once_with(**{k: v for k, v in self.options.items() if k != "production_line"})

    def test_task_return_annotation_requires_the_existing_model_object(self):
        from typing import get_type_hints
        hints = get_type_hints(api.DetailTaskReadOnlyResult)
        self.assertEqual(set(hints), {"source_check", "inspection", "read_model"})
        self.assertIs(hints["read_model"], DetailReadModel)
        self.assertIs(get_type_hints(api.inspect_detail_task)["return"], api.DetailTaskReadOnlyResult)

    def test_missing_or_imitation_read_model_rejected(self):
        valid = api.inspect_detail_task(**self.options)
        without_model = {k: v for k, v in valid.items() if k != "read_model"}
        cases = [without_model]
        for value in (None, {}, valid["read_model"].to_dict(), "TaskEnvelope", []):
            cases.append(dict(valid, read_model=value))
        for result in cases:
            with patch("functions.inspect_detail_task", return_value=result):
                with self.subTest(model=result.get("read_model")), self.assertRaisesRegex(
                        api.DetailApiResultError, "DETAIL_READ_MODEL_OBJECT_REQUIRED"):
                    api.inspect_detail_task(**self.options)

    def test_api_does_not_rebuild_map_or_serialize_read_model(self):
        valid = api.inspect_detail_task(**self.options)
        with patch("functions.inspect_detail_task", return_value=valid), \
             patch("functions.map_detail_inspection", side_effect=AssertionError("API remapped")), \
             patch.object(DetailReadModel, "to_dict", side_effect=AssertionError("API serialized")):
            result = api.inspect_detail_task(**self.options)
        self.assertIs(result["read_model"], valid["read_model"])

    def test_conflicting_mapping_state_is_returned_without_status_upgrade(self):
        binding = dict(self.binding, product_id="OTHER_PRODUCT", sku_id="OTHER_SKU")
        binding_ref = self.write("binding.json", binding)
        self.write("manifest.json", dict(self.manifest, binding_ref=binding_ref))
        job = dict(self.job, task=dict(self.job["task"], product_id="COMPONENT_FIXTURE"))
        ref = self.write("job.json", job)
        result = api.inspect_detail_task(**dict(self.options, sha256=ref["sha256"]))
        self.assertEqual(result["read_model"].mapping_status, "MAPPING_CONFLICT_BLOCKED")
        self.assertEqual({r["field"] for r in result["read_model"].conflicts}, {"product_id", "sku_id"})
        self.assertEqual(result["read_model"].originals, result["inspection"])
        self.assertEqual(result["source_check"]["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")
        self.assertEqual(result["inspection"]["binding"], binding)

    def test_mapping_error_is_original_exception_through_complete_api_chain(self):
        error = DetailReadModelError("ORIGINAL_MAPPING_FAILURE")
        with patch("functions.map_detail_inspection", side_effect=error):
            with self.assertRaises(DetailReadModelError) as caught:
                api.inspect_detail_task(**self.options)
        self.assertIs(caught.exception, error)

    def test_missing_source_or_inspection_rejected_despite_valid_model(self):
        valid = api.inspect_detail_task(**self.options)
        for name in ("source_check", "inspection"):
            value = {k: v for k, v in valid.items() if k != name}
            with patch("functions.inspect_detail_task", return_value=value):
                with self.subTest(name=name), self.assertRaises(api.DetailApiResultError):
                    api.inspect_detail_task(**self.options)

    def test_configuration_return_stays_two_fields_without_task_model(self):
        ref = self.write("config.json", {"asset_source": {}, "field_authorization": {}})
        result = api.inspect_detail_configuration(production_line="DETAIL", roots=self.roots,
                   logical_root="WORKSPACE_ROOT", relative_path="config.json", sha256=ref["sha256"])
        self.assertEqual(set(result), {"source_check", "inspection"})
        self.assertIsNot(getattr(api.DetailReadOnlyResult, "__annotations__", {}).get("read_model"), DetailReadModel)

    def test_model_preserves_unverified_authority_and_native_json_limitation(self):
        result = api.inspect_detail_task(**self.options)
        view = result["read_model"].to_dict()
        self.assertEqual(view["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")
        self.assertEqual(view["native_json_equivalence"], "NOT_VERIFIED")
        self.assertEqual(view["approval_assessment"], "NOT_PERFORMED")
        self.assertFalse(view["native_execution"])




class DetailNativeReadApiTests(unittest.TestCase):
    """02D-2C Mock Functions tests; no real Reader/Adapter/Bridge calls."""

    def setUp(self):
        from contextlib import ExitStack
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.roots = {"WORKSPACE_ROOT": Path("component_root_not_created")}
        self.native_root = Path("native_source_not_created")
        self.options = dict(production_line="DETAIL", roots=self.roots, native_source_root=self.native_root,
                            logical_root="WORKSPACE_ROOT", relative_path="fixture.json")
        self.delegate = self.stack.enter_context(patch("functions.read_detail_native", return_value=None))
        self.guards = []
        targets = (
            "functions.inspect_detail_source", "functions.inspect_detail_task",
            "functions.inspect_detail_configuration", "functions.map_detail_inspection",
            "functions.get_detail_adapter",
            "ecommerce_visual.adapters.legacy.detail.native_read_bridge.NativeReadBridge",
        )
        for target in targets:
            self.guards.append(self.stack.enter_context(patch(target, side_effect=AssertionError(target))))
        for name in ("verify_migrated_source", "inspect_task", "inspect_configuration", "read_native_json"):
            self.guards.append(self.stack.enter_context(
                patch.object(DetailAdapter, name, side_effect=AssertionError(name))))

    def tearDown(self):
        for guard in self.guards:
            guard.assert_not_called()

    def invoke(self, **changes):
        return api.read_detail_native(**dict(self.options, **changes))

    def same_value(self, expected):
        self.delegate.return_value = expected
        result = self.invoke()
        self.assertEqual(set(result), {"native_read", "authority_status", "production_authorized"})
        native = result["native_read"]
        self.assertEqual(set(native), {"status", "logical_root", "relative_path", "value",
                                       "value_type", "native_execution"})
        self.assertIs(native["value"], expected)
        self.assertEqual(native["value_type"], type(expected).__name__)
        self.assertEqual(native["status"], "NATIVE_READ_EXECUTED")
        self.assertEqual(native["logical_root"], "WORKSPACE_ROOT")
        self.assertEqual(native["relative_path"], "fixture.json")
        self.assertIs(native["native_execution"], True)
        self.assertEqual(result["authority_status"], "BLOCKED_AUTHORITY_UNVERIFIED")
        self.assertIs(result["production_authorized"], False)
        for forbidden in ("source_check", "inspection", "read_model", "json_serializable",
                          "sha256_observed", "resolved_path"):
            self.assertNotIn(forbidden, result)
            self.assertNotIn(forbidden, native)
        self.delegate.assert_called_once_with(
            roots=self.roots, native_source_root=self.native_root,
            logical_root="WORKSPACE_ROOT", relative_path="fixture.json", sha256=None,
        )
        self.assertIs(self.delegate.call_args.kwargs["roots"], self.roots)
        self.assertIs(self.delegate.call_args.kwargs["native_source_root"], self.native_root)

    def test_native_dict_value_identity_and_fixed_envelope(self):
        self.same_value({"source_check": "original business field", "nested": [1, True, None]})

    def test_native_list_value_identity(self):
        self.same_value([1, "fixture", None])

    def test_native_string_value_identity(self):
        self.same_value("original mock value")

    def test_native_integer_value_identity(self):
        self.same_value(1001)

    def test_native_float_value_identity(self):
        self.same_value(1.25)

    def test_native_bool_type_is_not_int(self):
        self.same_value(True)

    def test_native_none_type_is_not_missing_result(self):
        self.same_value(None)

    def test_native_infinity_value_identity(self):
        self.same_value(float("inf"))

    def test_native_empty_values_are_not_treated_as_missing(self):
        for value in ({}, [], "", 0, 0.0, False, None):
            with self.subTest(type=type(value).__name__):
                self.delegate.reset_mock()
                self.same_value(value)

    def test_native_path_and_string_source_parameters_are_preserved(self):
        for source in (self.native_root, "another_native_source_not_created"):
            with self.subTest(source=source):
                self.invoke(native_source_root=source)
                self.assertIs(self.delegate.call_args.kwargs["native_source_root"], source)

    def test_native_sha_none_is_explicitly_forwarded(self):
        self.invoke()
        self.invoke(sha256=None)
        self.assertEqual(self.delegate.call_args_list, [
            call(roots=self.roots, native_source_root=self.native_root, logical_root="WORKSPACE_ROOT",
                 relative_path="fixture.json", sha256=None),
            call(roots=self.roots, native_source_root=self.native_root, logical_root="WORKSPACE_ROOT",
                 relative_path="fixture.json", sha256=None),
        ])

    def test_native_nonempty_sha_is_not_validated_or_normalized_here(self):
        for digest in ("AB" * 32, "not-a-digest"):
            with self.subTest(digest=digest):
                self.invoke(sha256=digest)
                self.assertIs(self.delegate.call_args.kwargs["sha256"], digest)

    def rejected(self, code, **changes):
        with self.assertRaisesRegex(api.DetailApiValidationError, "^" + code + "$"):
            self.invoke(**changes)
        self.delegate.assert_not_called()

    def test_native_non_detail_production_lines_rejected(self):
        for line in ("MAIN", "CAROUSEL", "SKU", "detail", "M09"):
            with self.subTest(line=line):
                self.rejected("DETAIL_READ_ONLY_LINE_REQUIRED", production_line=line)

    def test_native_empty_or_wrong_production_line_rejected(self):
        for value in ("", "  ", None, 1):
            with self.subTest(value=value):
                self.rejected("NONEMPTY_STRING_REQUIRED: production_line", production_line=value)

    def test_native_empty_or_invalid_roots_rejected(self):
        for roots in ({}, [], None):
            with self.subTest(roots=roots):
                self.rejected("LOGICAL_ROOTS_MAPPING_REQUIRED", roots=roots)

    def test_native_invalid_root_entries_use_existing_context_rules(self):
        for roots, code in (({1: "root"}, "NONEMPTY_STRING_REQUIRED: logical_root_name"),
                            ({"R": None}, "ROOT_PATH_STRING_OR_PATH_REQUIRED"),
                            ({"R": "  "}, "ROOT_PATH_STRING_OR_PATH_REQUIRED")):
            with self.subTest(roots=roots):
                self.rejected(code, roots=roots)

    def test_native_source_root_empty_or_wrong_type_rejected(self):
        for value in ("", "  ", None, 3, []):
            with self.subTest(value=value):
                self.rejected("NONEMPTY_STRING_REQUIRED: native_source_root", native_source_root=value)

    def test_native_logical_root_empty_or_wrong_type_rejected(self):
        for value in ("", "  ", None, []):
            with self.subTest(value=value):
                self.rejected("NONEMPTY_STRING_REQUIRED: logical_root", logical_root=value)

    def test_native_relative_path_empty_or_wrong_type_rejected(self):
        for value in ("", "  ", None, Path("fixture.json")):
            with self.subTest(value=value):
                self.rejected("NONEMPTY_STRING_REQUIRED: relative_path", relative_path=value)

    def test_native_non_none_sha_must_be_nonempty_string(self):
        for value in ("", "  ", 1, b"abc"):
            with self.subTest(value=value):
                self.rejected("NONEMPTY_STRING_REQUIRED: sha256", sha256=value)

    def test_native_missing_required_and_unknown_keywords_rejected(self):
        for key in self.options:
            values = dict(self.options)
            del values[key]
            with self.subTest(missing=key), self.assertRaises(TypeError):
                api.read_detail_native(**values)
        with self.assertRaises(TypeError):
            api.read_detail_native(**self.options, unknown="not allowed")
        with self.assertRaises(TypeError):
            api.read_detail_native("DETAIL", self.roots, self.native_root, "WORKSPACE_ROOT", "fixture.json")
        self.delegate.assert_not_called()

    def test_native_unsupported_root_values_use_existing_result_error(self):
        for value in (object(), (), set(), b"bytes", complex(1, 2), Path("not-json")):
            with self.subTest(value_type=type(value).__name__):
                self.delegate.return_value = value
                with self.assertRaisesRegex(api.DetailApiResultError, "^NATIVE_READ_VALUE_TYPE_REQUIRED$"):
                    self.invoke()

    def test_native_exact_builtin_types_do_not_admit_arbitrary_subclasses(self):
        class PretendDict(dict):
            pass
        self.delegate.return_value = PretendDict()
        with self.assertRaisesRegex(api.DetailApiResultError, "^NATIVE_READ_VALUE_TYPE_REQUIRED$"):
            self.invoke()

    def test_native_result_helper_is_pure_and_does_not_repeat_delegate(self):
        value = {"fixture": True}
        result = api._native_result(value, logical_root="R", relative_path="input.json")
        self.assertIs(result["native_read"]["value"], value)
        self.delegate.assert_not_called()

    def same_exception(self, error):
        cause = OSError("original mock cause")
        error.__cause__ = cause
        message = str(error)
        self.delegate.side_effect = error
        with self.assertRaises(type(error)) as caught:
            self.invoke()
        self.assertIs(caught.exception, error)
        self.assertIs(caught.exception.__cause__, cause)
        self.assertEqual(str(caught.exception), message)
        self.delegate.assert_called_once()

    def test_native_detail_inspection_error_identity_and_cause(self):
        self.same_exception(DetailInspectionError("MOCK_INSPECTION_FAILURE"))

    def test_native_file_not_found_identity_and_cause(self):
        self.same_exception(FileNotFoundError("MOCK_MISSING"))

    def test_native_read_blocked_identity_and_cause(self):
        from ecommerce_visual.adapters.legacy.detail.native_read_bridge import NativeReadBlocked
        self.same_exception(NativeReadBlocked({"blockers": ["MOCK_BLOCKED"]}))

    def test_native_pseudo_data_error_identity_and_cause(self):
        DataError = type("DataError", (ValueError,), {"__module__": "m01_data_R02"})
        self.same_exception(DataError("JSON_READ: mock-only"))

    def test_native_runtime_error_identity_and_cause(self):
        self.same_exception(RuntimeError("MOCK_RUNTIME_FAILURE"))

    def test_native_has_no_io_hash_parser_process_loader_or_search_path_change(self):
        import sys
        original_path = sys.path[:]
        modules_before = set(sys.modules)
        expected = {"value": "untouched"}
        self.delegate.return_value = expected
        with patch.object(Path, "write_bytes", side_effect=AssertionError("write_bytes")), \
             patch.object(Path, "write_text", side_effect=AssertionError("write_text")), \
             patch.object(Path, "read_bytes", side_effect=AssertionError("read_bytes")), \
             patch.object(Path, "read_text", side_effect=AssertionError("read_text")), \
             patch.object(Path, "resolve", side_effect=AssertionError("resolve")), \
             patch.object(Path, "is_file", side_effect=AssertionError("is_file")), \
             patch("hashlib.sha256", side_effect=AssertionError("SHA computation")), \
             patch("subprocess.run", side_effect=AssertionError("process")), \
             patch("importlib.util.spec_from_file_location", side_effect=AssertionError("native loader")), \
             patch("json.loads", side_effect=AssertionError("JSON parse")), \
             patch("json.dumps", side_effect=AssertionError("JSON serialization")):
            result = self.invoke(sha256="nonempty")
        self.assertIs(result["native_read"]["value"], expected)
        self.assertEqual(sys.path, original_path)
        self.assertFalse(any(name.startswith(("m01_data_R02", "m01_photography", "PIL"))
                             for name in set(sys.modules) - modules_before))

    def test_native_type_is_independent_and_exports_only_public_members(self):
        from typing import get_type_hints
        hints = get_type_hints(api.DetailNativeReadResult)
        self.assertEqual(set(hints), {"native_read", "authority_status", "production_authorized"})
        self.assertIs(hints["authority_status"], str)
        self.assertIs(hints["production_authorized"], bool)
        self.assertNotIn("source_check", hints)
        self.assertEqual(api.__all__, [
            "DetailApiValidationError", "DetailApiResultError", "DetailReadOnlyResult", "DetailTaskReadOnlyResult",
            "inspect_detail_source", "inspect_detail_task", "inspect_detail_configuration",
            "DetailNativeReadResult", "read_detail_native",
        ])
        self.assertNotIn("_native_result", api.__all__)
        self.assertIs(get_type_hints(api.read_detail_native)["return"], api.DetailNativeReadResult)


if __name__ == "__main__":
    unittest.main()
