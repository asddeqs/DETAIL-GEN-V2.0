"""R02 supplemental tests. Original R01 test sources/assertions remain unchanged."""
import importlib.util
import json
from pathlib import Path
import re
import sys
import unittest
from dataclasses import replace
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(BASE / "src"))
legacy_path = Path(__file__).resolve().parents[1] / "qa_delivery_r01/test_workflow.py"
spec = importlib.util.spec_from_file_location("r01_fixture_for_r02", legacy_path)
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)
from ecommerce_visual.services.qa_delivery_r01 import workflow
from ecommerce_visual.delivery.engine_r01 import core as delivery_core


def chained_error():
    try:
        try:
            try:
                raise OSError(13, "synthetic leaf denied", "synthetic-input.png")
            except OSError as leaf:
                raise ValueError("synthetic middle") from leaf
        except ValueError as middle:
            raise RuntimeError("synthetic outer") from middle
    except RuntimeError as outer:
        return outer


class NoCopyError(RuntimeError):
    def __deepcopy__(self, memo):
        raise AssertionError("Original exceptions must not be deep-copied")


class UnprintableError(RuntimeError):
    def __str__(self):
        raise ValueError("synthetic formatting failure")


class ExceptionChainTests(unittest.TestCase):
    def setUp(self):
        self.f = legacy.IntegrationTests("runTest")
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def checked(self):
        session = self.f.session()
        result = session.check(self.f.artifacts)
        self.assertEqual(result["delivery_status"], "QA_PASS", result["errors"])
        return session, result

    def prepared(self):
        return self.f.prepared()

    def assert_recorded(self, session, result, original, stage):
        self.assertEqual(result["delivery_status"], "BLOCKED")
        error = result["errors"][-1]
        self.assertEqual(error["stage"], stage)
        self.assertIn("exception_ref", error, "P2: original exception must have an accessible reference")
        self.assertIs(session.exception_for(result["ticket_id"], error["exception_ref"]), original)
        diagnostic = error["exception"]
        nodes = {n["id"]: n for n in diagnostic["nodes"]}
        actual, reference, seen, order = original, diagnostic["root"], set(), []
        while actual is not None and id(actual) not in seen:
            seen.add(id(actual))
            node = nodes[reference]
            self.assertEqual(node["type"], type(actual).__module__ + "." + type(actual).__qualname__)
            self.assertEqual(node["suppress_context"], actual.__suppress_context__)
            order.append(reference)
            if actual.__cause__ is None:
                self.assertIsNone(node["cause"])
            else:
                self.assertEqual(nodes[node["cause"]]["type"], type(actual.__cause__).__module__ + "." + type(actual.__cause__).__qualname__)
            if actual.__context__ is None:
                self.assertIsNone(node["context"])
            else:
                self.assertEqual(nodes[node["context"]]["type"], type(actual.__context__).__module__ + "." + type(actual.__context__).__qualname__)
            actual, reference = actual.__cause__, node["cause"]
        self.assertEqual(diagnostic["cause_chain"], order)
        self.assertEqual(diagnostic["cause_cycle_at"], reference if actual is not None else None)
        json.dumps(result, allow_nan=False)  # Public views stay JSON-compatible.
        return error, nodes

    def test_01_native_regex_cause_preserved(self):
        self.f.profiles["images"] = replace(self.f.profiles["images"], filename_pattern="[")
        session = self.f.session()
        original = workflow.qa_api.run_qa
        caught = []
        def observe(*args, **kwargs):
            try:
                return original(*args, **kwargs)
            except Exception as exc:
                caught.append(exc)
                raise
        with patch.object(workflow.qa_api, "run_qa", observe):
            result = session.check(self.f.artifacts)
        self.assertEqual(len(caught), 1)
        self.assertIsInstance(caught[0], ValueError)
        self.assertIsInstance(caught[0].__cause__, re.error)
        error, _ = self.assert_recorded(session, result, caught[0], "QA")
        self.assertEqual(len(error["exception"]["cause_chain"]), 2)

    def test_02_qa_call_multilayer_identity_and_errno(self):
        session = self.f.session()
        original = chained_error()
        with patch.object(workflow.qa_api, "run_qa", side_effect=original), patch.object(workflow.delivery_api, "prepare_delivery") as prepare:
            result = session.check(self.f.artifacts)
        prepare.assert_not_called()
        error, nodes = self.assert_recorded(session, result, original, "QA")
        leaf = nodes[error["exception"]["cause_chain"][-1]]
        self.assertEqual(leaf["errno"], 13)
        self.assertEqual(leaf["filename"], "synthetic-input.png")
        self.assertEqual(len(error["exception"]["cause_chain"]), 3)

    def test_03_freshness_exception_during_check(self):
        session = self.f.session()
        original = chained_error()
        with patch.object(workflow.qa_api, "is_report_current", side_effect=original):
            result = session.check(self.f.artifacts)
        self.assert_recorded(session, result, original, "QA")

    def test_04_freshness_exception_during_prepare(self):
        session, checked = self.checked()
        original = chained_error()
        with patch.object(workflow.qa_api, "is_report_current", side_effect=original), patch.object(workflow.delivery_api, "prepare_delivery") as prepare:
            result = session.prepare(checked["ticket_id"])
        prepare.assert_not_called()
        self.assert_recorded(session, result, original, "PREPARE")

    def test_05_freshness_exception_during_commit(self):
        session, prepared = self.prepared()
        original = chained_error()
        with patch.object(workflow.qa_api, "is_report_current", side_effect=original), patch.object(workflow.delivery_api, "commit_delivery") as commit:
            result = session.commit(prepared["ticket_id"], self.f.grant(prepared))
        commit.assert_not_called()
        self.assert_recorded(session, result, original, "COMMIT")

    def test_06_persisted_report_freshness_second_call(self):
        session, checked = self.checked()
        original = chained_error()
        with patch.object(workflow.qa_api, "is_report_current", side_effect=[True, original]):
            result = session.prepare(checked["ticket_id"])
        self.assert_recorded(session, result, original, "PREPARE")

    def test_07_initial_report_sha_read_exception(self):
        session = self.f.session()
        original = chained_error()
        with patch.object(workflow, "file_digest", side_effect=original):
            result = session.check(self.f.artifacts)
        self.assertTrue(result["qa_reports"])  # Actual returned QA evidence is not discarded.
        self.assert_recorded(session, result, original, "QA")

    def test_08_report_sha_read_during_prepare(self):
        session, checked = self.checked()
        original = chained_error()
        with patch.object(workflow, "file_digest", side_effect=original):
            result = session.prepare(checked["ticket_id"])
        self.assert_recorded(session, result, original, "PREPARE")

    def test_09_report_sha_read_during_commit(self):
        session, prepared = self.prepared()
        original = chained_error()
        with patch.object(workflow, "file_digest", side_effect=original):
            result = session.commit(prepared["ticket_id"], self.f.grant(prepared))
        self.assert_recorded(session, result, original, "COMMIT")

    def test_10_report_sha_second_read_exception(self):
        session, checked = self.checked()
        original = chained_error()
        sha = checked["unified_contexts"][0]["qa_report_sha256"]
        with patch.object(workflow, "file_digest", side_effect=[sha.upper(), original]):
            result = session.prepare(checked["ticket_id"])
        self.assert_recorded(session, result, original, "PREPARE")

    def test_11_report_bytes_read_exception(self):
        session, checked = self.checked()
        original = chained_error()
        path = Path(checked["unified_contexts"][0]["qa_report_ref"])
        reader = Path.read_bytes
        def read(p, *args, **kwargs):
            if p == path:
                raise original
            return reader(p, *args, **kwargs)
        with patch.object(workflow, "file_digest", return_value=checked["unified_contexts"][0]["qa_report_sha256"]), patch.object(Path, "read_bytes", read):
            result = session.prepare(checked["ticket_id"])
        self.assert_recorded(session, result, original, "PREPARE")

    def test_12_json_parser_cause_exception(self):
        session, checked = self.checked()
        original = chained_error()
        with patch.object(workflow.json, "loads", side_effect=original):
            result = session.prepare(checked["ticket_id"])
        self.assert_recorded(session, result, original, "PREPARE")

    def test_13_native_prepare_exception(self):
        session, checked = self.checked()
        original = chained_error()
        with patch.object(workflow.delivery_api, "prepare_delivery", side_effect=original):
            result = session.prepare(checked["ticket_id"])
        self.assert_recorded(session, result, original, "PREPARE")

    def test_14_native_commit_exception(self):
        session, prepared = self.prepared()
        original = chained_error()
        with patch.object(workflow.delivery_api, "commit_delivery", side_effect=original):
            result = session.commit(prepared["ticket_id"], self.f.grant(prepared))
        self.assertFalse(result["delivery_attempts"])
        self.assert_recorded(session, result, original, "COMMIT")

    def test_15_native_inspect_exception(self):
        session, prepared, _ = self.f.complete()
        original = chained_error()
        with patch.object(workflow.delivery_api, "inspect_delivery", side_effect=original):
            result = session.inspect(prepared["ticket_id"])
        self.assert_recorded(session, result, original, "INSPECT")

    def test_16_post_commit_inspect_error_never_final_committed(self):
        session, prepared = self.prepared()
        original = chained_error()
        with patch.object(workflow.delivery_api, "inspect_delivery", side_effect=original):
            result = session.commit(prepared["ticket_id"], self.f.grant(prepared))
        self.assertEqual(result["delivery_attempts"][-1]["delivery_status"], "COMMITTED")
        self.assert_recorded(session, result, original, "INSPECT")

    def test_17_native_zip_error_dto_is_not_fabricated_exception(self):
        session, prepared = self.prepared()
        original = chained_error()
        with patch.object(delivery_core, "verify_zip", side_effect=original):
            result = session.commit(prepared["ticket_id"], self.f.grant(prepared))
        self.assertEqual(result["delivery_status"], "FAILED")
        native = result["delivery_attempts"][-1]
        entry = result["errors"][-1]
        self.assertEqual(entry["native_errors"], native["errors"])
        self.assertFalse(entry["exception_object_available"])
        self.assertEqual(entry["cause_availability"], "NOT_PROVIDED_BY_NATIVE_API")
        self.assertNotIn("exception_ref", entry)

    def test_18_policy_rejection_has_real_gate_error_no_invented_cause(self):
        self.f.profiles["images"] = replace(self.f.profiles["images"], modes={"dpi": "required"})
        session = self.f.session()
        result = session.check(self.f.artifacts)
        self.assertEqual(result["qa_reports"][0]["overall_status"], "BLOCKED")
        entry = result["errors"][-1]
        original = session.exception_for(result["ticket_id"], entry["exception_ref"])
        self.assertIsInstance(original, workflow.IntegrationError)
        self.assertIsNone(original.__cause__)
        self.assert_recorded(session, result, original, "QA")
        with patch.object(workflow.delivery_api, "prepare_delivery") as prepare:
            self.assertEqual(session.prepare(result["ticket_id"])["delivery_status"], "BLOCKED")
        prepare.assert_not_called()

    def test_19_original_objects_are_not_deepcopied(self):
        session = self.f.session()
        original = NoCopyError("synthetic no-copy")
        original.__cause__ = chained_error()
        with patch.object(workflow.qa_api, "run_qa", side_effect=original):
            result = session.check(self.f.artifacts)
        self.assert_recorded(session, result, original, "QA")

    def test_20_explicit_rethrow_preserves_identity_and_cause(self):
        session = self.f.session()
        original = chained_error()
        with patch.object(workflow.qa_api, "run_qa", side_effect=original):
            result = session.check(self.f.artifacts)
        reference = result["errors"][-1]["exception_ref"]
        middle = original.__cause__
        with self.assertRaises(RuntimeError) as raised:
            session.raise_exception(result["ticket_id"], reference)
        self.assertIs(raised.exception, original)
        self.assertIs(raised.exception.__cause__, middle)

    def test_21_suppressed_context_not_lost(self):
        session = self.f.session()
        original = ValueError("synthetic from-none")
        original.__context__ = OSError(2, "hidden context", "synthetic.json")
        original.__suppress_context__ = True
        with patch.object(workflow.qa_api, "run_qa", side_effect=original):
            result = session.check(self.f.artifacts)
        error, nodes = self.assert_recorded(session, result, original, "QA")
        root = nodes[error["exception"]["root"]]
        self.assertIsNone(root["cause"])
        self.assertIsNotNone(root["context"])
        self.assertTrue(root["suppress_context"])

    def test_22_cyclic_chain_is_reference_graph_not_recursion_loss(self):
        session = self.f.session()
        original = RuntimeError("outer-cycle")
        leaf = ValueError("leaf-cycle")
        original.__cause__, leaf.__cause__ = leaf, original
        with patch.object(workflow.qa_api, "run_qa", side_effect=original):
            result = session.check(self.f.artifacts)
        error, nodes = self.assert_recorded(session, result, original, "QA")
        self.assertEqual(len(nodes), 2)
        self.assertEqual(error["exception"]["cause_cycle_at"], error["exception"]["root"])

    def test_23_long_cause_chain_is_complete(self):
        session = self.f.session()
        original = RuntimeError("leaf-0")
        for i in range(1, 128):
            outer = RuntimeError(f"layer-{i}")
            outer.__cause__ = original
            original = outer
        with patch.object(workflow.qa_api, "run_qa", side_effect=original):
            result = session.check(self.f.artifacts)
        error, _ = self.assert_recorded(session, result, original, "QA")
        self.assertEqual(len(error["exception"]["cause_chain"]), 128)

    def test_24_unprintable_exception_keeps_original_reference(self):
        session = self.f.session()
        original = UnprintableError("synthetic-unprintable")
        original.__cause__ = OSError(5, "synthetic leaf")
        with patch.object(workflow.qa_api, "run_qa", side_effect=original):
            result = session.check(self.f.artifacts)
        entry, _ = self.assert_recorded(session, result, original, "QA")
        self.assertTrue(entry["diagnostic_exception_refs"])
        self.assertIsInstance(session.exception_for(result["ticket_id"], entry["diagnostic_exception_refs"][0]), ValueError)

    def test_25_constructor_and_unissued_exits_propagate_original(self):
        original = chained_error()
        with patch.object(type(self.f.dp), "descriptor", side_effect=original):
            with self.assertRaises(RuntimeError) as raised:
                self.f.session()
        self.assertIs(raised.exception, original)
        session = self.f.session()
        for method, args in ((session.prepare, ("missing",)), (session.commit, ("missing", None)), (session.inspect, ("missing",))):
            with self.subTest(method=method.__name__):
                with self.assertRaises(workflow.IntegrationError) as error:
                    method(*args)
                self.assertEqual(error.exception.code, "UNISSUED_TICKET")

    def test_26_reference_lookup_cannot_fabricate_native_exception(self):
        session, checked = self.checked()
        with self.assertRaises(workflow.IntegrationError) as error:
            session.exception_for(checked["ticket_id"], "not-present")
        self.assertEqual(error.exception.code, "EXCEPTION_REFERENCE_NOT_FOUND")


if __name__ == "__main__":
    unittest.main(verbosity=2)
