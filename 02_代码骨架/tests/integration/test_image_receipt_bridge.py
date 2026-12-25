"""Connect receiver snapshots to the actual Codex order ledger with mock output."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from test_codex_order_product_query import LINES
from test_codex_order_receipts import native_fixture, setup_orders, png_bytes
from ecommerce_visual.adapters.image_generation.native_adapters import prepare_locked_imagegen_handoff, invoke_locked_image_tool
from ecommerce_visual.entrypoints.codex_order_receipts import (
    capture_dispatch_result, summarize_codex_order_receipts, submit_received_codex_execution_receipt,
    submit_codex_execution_receipt,
)
from ecommerce_visual.entrypoints.daily_manifest_order import load_daily_manifest
from ecommerce_visual.entrypoints.codex_task_dispatch import dispatch_codex_order
from ecommerce_visual.execution.image_generation.execution_lock import lock_image_tool_execution
from ecommerce_visual.execution.image_generation.tool_contract import prepare_sku_tool_call
from ecommerce_visual.execution.image_generation.tool_contract import normalize_tool_return, tool_return_binding
from ecommerce_visual.production.candidates.constraint_receipt import execution_receipt_identity
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.repositories.product.sku_source import canonical, digest


def mock_host(binding, args):
    png = png_bytes("white")
    if not all(Path(path).is_file() and "snapshot-" in path for path in args["referenced_image_paths"]):
        raise AssertionError("Expected locked references")
    return dict(binding, status="SUCCEEDED", output_reference="fixture-image.png", output_sha256=sha256(png).hexdigest()), png


def mock_sku(manifest_dir):
    def render(frozen, template, photo):
        inputs = frozen.read()["inputs"]
        if sha256(template).hexdigest() != inputs["template_sha256"] or sha256(photo).hexdigest() != inputs["photo_sha256"]:
            raise AssertionError("SKU input changed")
        stream = BytesIO()
        Image.new("RGB", (4, 4), "white").save(stream, format="PNG")
        return dict(execution_receipt_identity(frozen=frozen, expected_frozen_sha256=frozen.sha256,
                                                **load_daily_manifest(frozen, manifest_dir)), png=stream.getvalue())
    return render


def prepare_task(order, pins, child, task, root, qa_task_type=None):
    identity = TaskIdentity(**task["identity"])
    run_root = root / "dispatch-runs" / digest(identity.to_dict())
    _, native, _, _ = native_fixture(task, child, run_root, tool_inputs=True, qa_task_type=qa_task_type)
    manifest_dir = run_root / "manifests"
    context = dict(order=order, order_sha256=pins["order_sha256"], style_sha256=pins["style_sha256"],
                   child=child, identity=identity, root=run_root)
    if identity.module == "SKU":
        call = prepare_sku_tool_call(frozen=native["frozen"], template_bytes=b"synthetic SKU SVG fixture",
            photo_bytes=(run_root / "fixture-reference.png").read_bytes(), manifest_dir=manifest_dir)
        locked = lock_image_tool_execution(call, work_root=root)
    else:
        capture_dispatch_result(**context, result=native)
        locked = prepare_locked_imagegen_handoff(expected_identity=identity, native_result=native,
                                                manifest_dir=manifest_dir, work_root=root)
    return identity, context, locked, manifest_dir


def execute_task(order, pins, child, task, root, qa_task_type=None):
    identity, context, locked, manifest_dir = prepare_task(order, pins, child, task, root, qa_task_type=qa_task_type)
    if identity.module == "SKU":
        result = invoke_locked_image_tool(locked, backends={"SKU": mock_sku(manifest_dir)})
        completed = capture_dispatch_result(**context, result=dict(status="RENDERED_LOCAL_REVIEW", frozen=locked.call.frozen,
                                                                   receipt=result["native_receipt"]))
    else:
        result = invoke_locked_image_tool(locked, backends={identity.module: mock_host}, receipt_context=pins)
        completed = result["receipt_submission"]
    return locked, result, completed


class ImageReceiptBridgeTests(unittest.TestCase):
    def test_completed_receipt_without_receiver_link_stays_pending_until_resume(self):
        from ecommerce_visual.entrypoints import codex_order_receipts

        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN",))
            child = order["child_orders"][0]
            _, _, locked, _ = prepare_task(order, pins, child, child["tasks"][0], root)
            publish = codex_order_receipts._publish
            def interrupted_publish(path, raw):
                if path.name == "receiver-link.json":
                    raise OSError("Interrupted after completed receipt")
                publish(path, raw)
            with patch.object(codex_order_receipts, "_publish", side_effect=interrupted_publish):
                with self.assertRaises(OSError):
                    invoke_locked_image_tool(locked, backends={"MAIN": mock_host}, receipt_context=pins)
            self.assertEqual(summarize_codex_order_receipts(**pins)["counts"], {"RESULT_SAVED_PENDING_RECEIPT": 1})
            never_generate = Mock(side_effect=AssertionError("Committed image must be reused"))
            invoke_locked_image_tool(locked, backends={"MAIN": never_generate}, receipt_context=pins)
            never_generate.assert_not_called()
            self.assertEqual(summarize_codex_order_receipts(**pins)["counts"], {"EXECUTION_RECEIPT_VERIFIED": 1})

    def test_manual_receipt_and_automatic_invocation_share_run_mutex(self):
        from ecommerce_visual.entrypoints import codex_order_receipts

        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN",))
            child = order["child_orders"][0]
            identity, _, locked, _ = prepare_task(order, pins, child, child["tasks"][0], root)
            returned, png = mock_host(tool_return_binding(locked.call), locked.invocation_arguments())
            raw = canonical(normalize_tool_return(locked.call, returned, png)["native_receipt"])
            receipt_path, image_path = root / "manual.json", root / "manual.png"
            receipt_path.write_bytes(raw)
            image_path.write_bytes(png)
            manual = dict(pins, run_id=identity.run_id, receipt_path=receipt_path,
                          receipt_sha256=sha256(raw).hexdigest(), image_path=image_path)
            entered, release = Event(), Event()
            def host(binding, args):
                entered.set()
                if not release.wait(20):
                    raise TimeoutError("Test worker deadline")
                return mock_host(binding, args)
            with ThreadPoolExecutor(max_workers=1) as pool:
                active = pool.submit(invoke_locked_image_tool, locked, backends={"MAIN": host}, receipt_context=pins)
                try:
                    self.assertTrue(entered.wait(15))
                    with self.assertRaisesRegex(TaskError, "IMAGE_EXECUTION_BUSY"):
                        submit_codex_execution_receipt(**manual)
                finally:
                    release.set()
                result = active.result(timeout=25)
            self.assertEqual(submit_codex_execution_receipt(**manual), result["receipt_submission"])

            # The opposite ordering: the external receipt completes just after
            # initial adapter validation, but before the tool invocation lock.
            order, pins = setup_orders(root, ("MAIN",))
            child = order["child_orders"][0]
            identity, _, locked, _ = prepare_task(order, pins, child, child["tasks"][0], root)
            returned, png = mock_host(tool_return_binding(locked.call), locked.invocation_arguments())
            raw = canonical(normalize_tool_return(locked.call, returned, png)["native_receipt"])
            receipt_path.write_bytes(raw)
            image_path.write_bytes(png)
            manual = dict(pins, run_id=identity.run_id, receipt_path=receipt_path,
                          receipt_sha256=sha256(raw).hexdigest(), image_path=image_path)
            verify = codex_order_receipts.verify_codex_receiver_handoff
            completed = False
            def intervening_receipt(**kwargs):
                nonlocal completed
                checked = verify(**kwargs)
                if not completed:
                    completed = True
                    submit_codex_execution_receipt(**manual)
                return checked
            never_generate = Mock(side_effect=AssertionError("External receipt already completed"))
            with patch.object(codex_order_receipts, "verify_codex_receiver_handoff", side_effect=intervening_receipt):
                with self.assertRaisesRegex(TaskError, "CODEX_RECEIVER_ALREADY_COMPLETED"):
                    invoke_locked_image_tool(locked, backends={"MAIN": never_generate}, receipt_context=pins)
            never_generate.assert_not_called()
            self.assertFalse((locked.run_directory / "invocation" / "journal.json").exists())
            self.assertEqual(summarize_codex_order_receipts(**pins)["counts"], {"EXECUTION_RECEIPT_VERIFIED": 1})

    def test_summary_during_receipt_publication_uses_consistent_markers(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN", "SKU"))
            for child in order["child_orders"]:
                task = child["tasks"][0]
                identity, context, locked, manifest_dir = prepare_task(order, pins, child, task, root)
                line = identity.module
                backend = mock_host if line == "MAIN" else mock_sku(manifest_dir)
                result = invoke_locked_image_tool(locked, backends={line: backend})
                marker = context["root"] / "receipts" / ("completed.json" if line == "MAIN" else "handoff.json")
                original_is_file = Path.is_file
                published = False
                def publish_after_absence(path):
                    nonlocal published
                    if path == marker and not published:
                        published = True
                        self.assertFalse(original_is_file(path))
                        if line == "MAIN":
                            submit_received_codex_execution_receipt(**pins, locked=locked)
                        else:
                            capture_dispatch_result(**context, result=dict(status="RENDERED_LOCAL_REVIEW", frozen=locked.call.frozen,
                                                                          receipt=result["native_receipt"]))
                        return False
                    return original_is_file(path)
                with patch.object(Path, "is_file", publish_after_absence):
                    summary = summarize_codex_order_receipts(**pins)
                self.assertTrue(published)
                self.assertNotIn("RECEIPT_INVALID", summary["counts"])
            self.assertEqual(summarize_codex_order_receipts(**pins)["counts"], {"EXECUTION_RECEIPT_VERIFIED": 2, "WAITING_DISPATCH": 1})

    def test_conflicting_external_receipt_does_not_publish_extra_files(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN",))
            child = order["child_orders"][0]
            identity, context, locked, _ = prepare_task(order, pins, child, child["tasks"][0], root)
            result = invoke_locked_image_tool(locked, backends={"MAIN": mock_host})
            alternate = png_bytes("black")
            returned = dict(tool_return_binding(locked.call), status="SUCCEEDED", output_reference="different.png",
                            output_sha256=sha256(alternate).hexdigest())
            alternate_result = normalize_tool_return(locked.call, returned, alternate)
            raw = canonical(alternate_result["native_receipt"])
            image_path, receipt_path = root / "alternate.png", root / "alternate.json"
            image_path.write_bytes(alternate)
            receipt_path.write_bytes(raw)
            # The saved image is authoritative even before the order ledger is
            # complete. A different external receipt cannot win the race.
            with self.assertRaisesRegex(TaskError, "CODEX_RECEIPT_CONFLICT"):
                submit_codex_execution_receipt(**pins, run_id=identity.run_id, receipt_path=receipt_path,
                    receipt_sha256=sha256(raw).hexdigest(), image_path=image_path)
            folder = context["root"] / "receipts"
            self.assertFalse((folder / "completed.json").exists())
            self.assertEqual(len(list(folder.glob("output-*.png"))), 0)
            saved = result["received"]
            completed = submit_codex_execution_receipt(**pins, run_id=identity.run_id, receipt_path=saved["receipt_path"],
                receipt_sha256=saved["native_receipt_sha256"], image_path=saved["image_path"])
            self.assertEqual(submit_received_codex_execution_receipt(**pins, locked=locked), completed)
            with self.assertRaisesRegex(TaskError, "CODEX_RECEIPT_CONFLICT"):
                submit_codex_execution_receipt(**pins, run_id=identity.run_id, receipt_path=receipt_path,
                    receipt_sha256=sha256(raw).hexdigest(), image_path=image_path)
            self.assertEqual(len(list(folder.glob("output-*.png"))), 1)
            self.assertEqual(len(list(folder.glob("execution-*.json"))), 1)
            self.assertEqual(summarize_codex_order_receipts(**pins)["child_orders"][0]["tasks"][0]["execution"], completed)

    def test_sku_dispatch_reopens_reserved_run_and_reuses_result(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("SKU",))
            child = order["child_orders"][0]
            identity, _, locked, manifest_dir = prepare_task(order, pins, child, child["tasks"][0], root)
            call = locked.call
            def native(**kwargs):
                receipt = kwargs["render"](call.frozen, call.template_bytes, call.photo_bytes)
                return dict(status="RENDERED_LOCAL_REVIEW", frozen=call.frozen, receipt=receipt)
            renderer = Mock(side_effect=TimeoutError("Interrupted SKU"))
            with patch("ecommerce_visual.entrypoints.codex_task_dispatch._verify_native_packet", return_value=None), \
                 patch("ecommerce_visual.entrypoints.sku_work_order.render_daily_sku_work_order", side_effect=native):
                first = dispatch_codex_order(**pins, native_inputs_by_run={identity.run_id: dict(render=renderer)})
                self.assertEqual(first["child_orders"][0]["tasks"][0]["status"], "RECONCILIATION_REQUIRED")
                png = mock_sku(manifest_dir)(call.frozen, call.template_bytes, call.photo_bytes)["png"]
                def lookup(binding, attempt):
                    return dict(binding, status="SUCCEEDED", output_reference="sku-" + call.frozen.sha256 + ".png",
                                output_sha256=sha256(png).hexdigest()), png
                packet = dict(render=renderer, reconcile=lookup)
                second = dispatch_codex_order(**pins, native_inputs_by_run={identity.run_id: packet})
                third = dispatch_codex_order(**pins, native_inputs_by_run={identity.run_id: packet})
                self.assertEqual(second["child_orders"][0]["tasks"][0]["status"], "RENDERED_LOCAL_REVIEW")
                self.assertEqual(second["child_orders"][0]["tasks"][0]["dispatch_receipt"], third["child_orders"][0]["tasks"][0]["dispatch_receipt"])
                renderer.assert_called_once()
            self.assertEqual(summarize_codex_order_receipts(**pins)["counts"], {"EXECUTION_RECEIPT_VERIFIED": 1, "WAITING_DISPATCH": 1})

    def test_joint_resume_after_timeout_and_saved_image_before_receipt(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, LINES)
            for child in order["child_orders"]:
                for task in child["tasks"]:
                    line = task["identity"]["module"]
                    if line == "MAIN":
                        _, _, main, _ = prepare_task(order, pins, child, task, root)
                        with patch("ecommerce_visual.entrypoints.codex_order_receipts.submit_received_codex_execution_receipt",
                                   side_effect=OSError("Simulated failure after image save")):
                            with self.assertRaises(OSError):
                                invoke_locked_image_tool(main, backends={line: mock_host}, receipt_context=pins)
                    elif line == "CAROUSEL" and task["identity"]["slot"] == "CAR-01":
                        _, _, carousel, _ = prepare_task(order, pins, child, task, root)
                        timeout = Mock(side_effect=TimeoutError("Unknown tool outcome"))
                        invoke_locked_image_tool(carousel, backends={line: timeout}, receipt_context=pins)
                    else:
                        execute_task(order, pins, child, task, root)
            before = summarize_codex_order_receipts(**pins)
            self.assertEqual(before["counts"], {"RESULT_SAVED_PENDING_RECEIPT": 1, "RECONCILIATION_REQUIRED": 1,
                                                 "EXECUTION_RECEIPT_VERIFIED": 5})
            never_generate = Mock(side_effect=AssertionError("Must reuse existing output"))
            invoke_locked_image_tool(main, backends={"MAIN": never_generate}, receipt_context=pins)
            invoke_locked_image_tool(carousel, backends={"CAROUSEL": never_generate}, receipt_context=pins,
                                     reconcile=lambda binding, attempt: mock_host(binding, carousel.invocation_arguments()))
            never_generate.assert_not_called()
            after = summarize_codex_order_receipts(**pins)
            self.assertEqual(after["counts"], {"EXECUTION_RECEIPT_VERIFIED": 7})

    def test_independent_and_joint_auto_link_every_received_output(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            groups = [lines for count in range(1, 4) for lines in combinations(LINES, count)]
            total = 0
            for lines in groups:
                with self.subTest(lines=lines):
                    root = base / "-".join(lines)
                    root.mkdir()
                    order, pins = setup_orders(root, lines)
                    jobs = [(child, task) for child in order["child_orders"] for task in child["tasks"]]
                    with ThreadPoolExecutor(max_workers=4) as executor:
                        outputs = list(executor.map(lambda job: execute_task(order, pins, *job, root), jobs))
                    for locked, result, completed in outputs:
                        self.assertEqual(completed["status"], "EXECUTION_RECEIPT_VERIFIED")
                        self.assertEqual(completed["output_sha256"], result["received"]["output_sha256"])
                        self.assertEqual(submit_received_codex_execution_receipt(**pins, locked=locked), completed)
                    summary = summarize_codex_order_receipts(**pins)
                    self.assertEqual(summary["status"], "EXECUTION_RECEIPTS_VERIFIED")
                    self.assertEqual(summary["counts"], {"EXECUTION_RECEIPT_VERIFIED": len(jobs)})
                    self.assertFalse(summary["production_authorized"] or summary["qa_passed"])
                    for child in summary["child_orders"]:
                        for row in child["tasks"]:
                            self.assertEqual(row["received_result"]["execution_record_sha256"], row["execution"]["record_sha256"])
                            self.assertEqual(row["received_result"]["identity"], row["identity"])
                    total += len(jobs)
            self.assertEqual(total, 28)

    def test_failures_are_linked_without_blocking_other_runs(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, LINES)
            for child in order["child_orders"]:
                for task in child["tasks"]:
                    line = task["identity"]["module"]
                    if line == "SKU" or (line == "CAROUSEL" and task["identity"]["slot"] != "CAR-01"):
                        execute_task(order, pins, child, task, root)
                        continue
                    identity, _, locked, _ = prepare_task(order, pins, child, task, root)
                    if line == "MAIN":
                        def backend(binding, args):
                            return dict(binding, status="FAILED", error=dict(code="MOCK_FAILURE", message="Offline test")), None
                    else:
                        def backend(binding, args):
                            raise TimeoutError("Offline timeout")
                    result = invoke_locked_image_tool(locked, backends={line: backend}, receipt_context=pins)
                    self.assertEqual(result["receipt_submission"]["identity"], identity.to_dict())
                    self.assertNotIn("output_sha256", result["receipt_submission"])
            summary = summarize_codex_order_receipts(**pins)
            self.assertEqual(summary["counts"], {"TOOL_FAILED": 1, "RECONCILIATION_REQUIRED": 1, "EXECUTION_RECEIPT_VERIFIED": 5})
            self.assertEqual(summary["status"], "REQUIRES_ATTENTION")

    def test_wrong_parent_and_tampered_receiver_do_not_pass(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN", "CAROUSEL"))
            other, other_pins = setup_orders(root, ("MAIN",))
            child = order["child_orders"][0]
            _, _, locked, _ = prepare_task(order, pins, child, child["tasks"][0], root)
            mocked = Mock(side_effect=mock_host)
            with self.assertRaisesRegex(TaskError, "CODEX_RECEIPT_UNKNOWN_RUN"):
                invoke_locked_image_tool(locked, backends={"MAIN": mocked}, receipt_context=other_pins)
            mocked.assert_not_called()
            result = invoke_locked_image_tool(locked, backends={"MAIN": mocked}, receipt_context=pins)
            saved = result["received"]
            old_api = submit_codex_execution_receipt(**pins, run_id=locked.call.read()["receipt_identity"]["identity"]["run_id"],
                receipt_path=saved["receipt_path"], receipt_sha256=saved["native_receipt_sha256"], image_path=saved["image_path"])
            self.assertEqual(old_api, result["receipt_submission"])
            for task in order["child_orders"][1]["tasks"]:
                execute_task(order, pins, order["child_orders"][1], task, root)
            Path(saved["image_path"]).write_bytes(png_bytes("black"))
            with self.assertRaisesRegex(TaskError, "IMAGE_RECEIVE_OUTPUT_CHANGED"):
                submit_received_codex_execution_receipt(**pins, locked=locked)
            summary = summarize_codex_order_receipts(**pins)
            self.assertEqual(summary["counts"], {"RECEIPT_INVALID": 1, "EXECUTION_RECEIPT_VERIFIED": 4})
            self.assertEqual(summarize_codex_order_receipts(**other_pins)["counts"], {"WAITING_DISPATCH": 1})


if __name__ == "__main__":
    unittest.main()
