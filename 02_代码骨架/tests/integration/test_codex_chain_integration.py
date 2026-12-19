"""End-to-end candidate chain: real intake, isolated native execution fixtures."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from test_codex_order_product_query import LINES, request
from test_codex_order_receipts import native_fixture, setup_orders, submit_process
from test_codex_task_dispatch import make_packets, paths
from test_codex_work_orders import invoke as create_order
from test_codex_order_style import bind
from ecommerce_visual.entrypoints.codex_task_dispatch import dispatch_codex_order, _verify_native_result
from ecommerce_visual.entrypoints.codex_order_receipts import summarize_codex_order_receipts, capture_dispatch_result
from ecommerce_visual.product_facts.content_binding import make_content_binding
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.repositories.product.sku_source import canonical, digest


def fixture_binding(child, task):
    spec = task["specification_request"]
    context = {key: spec[key] for key in ("product_id", "task_id", "run_id", "production_line", "image_slot_id", "sku_id")}
    fingerprint = task.get("sku_evidence", child["product_evidence"])["fingerprints"]
    content = make_content_binding({key: val for key, val in context.items() if key != "image_slot_id"}, fingerprint)
    return dict(work_order=context, content_binding=content, selection_sha256=digest(dict(fixture=context)),
                pc03_host_sha256=digest(dict(fixture_host=context)))


def simulate(order, pins):
    """Inject only the offline native input/output boundary, never an actual approval."""
    style = json.loads(pins["style_path"].read_bytes())
    ref = style["color_style"]["style_reference"]
    rows, packets, pending = {}, {}, []
    for child in order["child_orders"]:
        line = child["order"]["production_line"]
        batch = {task["identity"]["slot"]: task["identity"] for task in child["tasks"]}
        for task in child["tasks"]:
            identity = TaskIdentity(**task["identity"])
            rows[identity.run_id] = (child, task, fixture_binding(child, task))
            if line == "MAIN":
                packets[identity.run_id] = dict(request=dict(identity=identity.to_dict()))
            elif line == "CAROUSEL":
                packets[identity.run_id] = dict(batch=batch, files={})
            else:
                packets[identity.run_id] = dict(owner_facts=None, templates=None, canvas_ratio={}, photo_bytes=b"",
                                                photo_sha256=sha256(b"").hexdigest(), render=None)

    def result_for(identity, root):
        child, task, expected = rows[identity.run_id]
        _, result, receipt, png = native_fixture(task, child, root, native_binding=expected, style_reference=ref)
        if identity.module != "SKU":
            receipt_path = root / "fixture-tool-receipt.json"
            image_path = root / "fixture-output.png"
            receipt_path.write_bytes(canonical(receipt))
            image_path.write_bytes(png)
            pending.append(dict(run_id=identity.run_id, receipt_path=receipt_path,
                                receipt_sha256=sha256(receipt_path.read_bytes()).hexdigest(), image_path=image_path))
        return result

    def main(**args):
        return result_for(TaskIdentity(**args["request"]["identity"]), args["work_root"])

    def carousel(**args):
        return result_for(TaskIdentity(**args["batch"][args["slot"]]), args["manifest_dir"].parent)

    def sku(**args):
        identity = args["identity"]
        assert args["bindings"].resolve(identity) == identity
        assert args["bindings"].style_for(identity).reference() == ref
        return result_for(identity, args["manifest_dir"].parent)

    with patch("ecommerce_visual.entrypoints.codex_task_dispatch._verify_native_packet",
               side_effect=lambda identity, *args: rows[identity.run_id][2]), \
         patch("ecommerce_visual.entrypoints.main_imagegen_daily.prepare_daily_main_imagegen", side_effect=main) as m, \
         patch("ecommerce_visual.entrypoints.carousel_imagegen_handoff.prepare_daily_carousel_imagegen", side_effect=carousel) as c, \
         patch("ecommerce_visual.entrypoints.sku_work_order.render_daily_sku_work_order", side_effect=sku) as s:
        dispatch = dispatch_codex_order(**pins, native_inputs_by_run=packets)
    return dispatch, pending, (m.call_count, c.call_count, s.call_count)


class CodexChainTests(unittest.TestCase):
    def test_seven_combinations_from_intake_through_simulated_execution_receipts(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            jobs = [lines for n in range(1, 4) for lines in combinations(LINES, n)]
            # All parent orders are independently produced in the same directory.
            with ThreadPoolExecutor(max_workers=3) as executor:
                orders = list(executor.map(lambda lines: setup_orders(root, lines), jobs))
            runs = set()
            for lines, (order, pins) in zip(jobs, orders, strict=True):
                with self.subTest(lines=lines):
                    dispatch, pending, calls = simulate(order, pins)
                    self.assertEqual(calls, tuple(count if line in lines else 0 for line, count in zip(LINES, (1, 4, 2))))
                    for child in dispatch["child_orders"]:
                        self.assertTrue(all(row["status"] in ("READY_FOR_CODEX_IMAGEGEN", "READY_FOR_HOST_HANDOFF", "RENDERED_LOCAL_REVIEW")
                                            for row in child["tasks"]), child)
                    with ThreadPoolExecutor(max_workers=4) as executor:
                        received = list(executor.map(lambda args: submit_process(pins, args), pending))
                    self.assertTrue(all(row["status"] == "EXECUTION_RECEIPT_VERIFIED" for row in received))
                    summary = summarize_codex_order_receipts(**pins)
                    self.assertEqual(summary["status"], "EXECUTION_RECEIPTS_VERIFIED")
                    self.assertFalse(summary["qa_passed"] or summary["production_authorized"])
                    for child in summary["child_orders"]:
                        for task in child["tasks"]:
                            run = task["identity"]["run_id"]
                            self.assertNotIn(run, runs)
                            runs.add(run)
                            self.assertEqual(task["execution"]["correlation"]["identity"], task["identity"])
                            self.assertEqual(task["execution"]["correlation"]["dispatcher_selection_sha256"],
                                             task["handoff"]["native_binding"]["selection_sha256"])
            self.assertEqual(len(runs), 28)

    def test_cross_product_pending_style_and_wrong_run_isolated(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            hx57, hx57_pins = setup_orders(root, ("MAIN",))
            hx57_run = hx57["child_orders"][0]["tasks"][0]["identity"]["run_id"]
            # HX28 shares the workspace but has no confirmed MAIN style source
            # in this test. It must neither inherit HX57 nor consume its Runs.
            hx28 = create_order(request("HX28", LINES), root)
            hx28_style = bind(hx28, root, main=False)
            hx28_pins = paths(hx28, hx28_style, root)
            pending = dispatch_codex_order(**hx28_pins, native_inputs_by_run={})
            self.assertTrue(all(row["status"] == "WAITING_MAIN_STYLE_CONFIRMATION"
                                for child in pending["child_orders"] for row in child["tasks"]))
            self.assertEqual(summarize_codex_order_receipts(**hx28_pins)["counts"], {"WAITING_MAIN_STYLE_CONFIRMATION": 7})
            with self.assertRaisesRegex(TaskError, "CODEX_DISPATCH_UNKNOWN_RUN"):
                dispatch_codex_order(**hx28_pins, native_inputs_by_run={hx57_run: {}})
            with self.assertRaisesRegex(TaskError, "CODEX_DISPATCH_ORDER_MISMATCH"):
                summarize_codex_order_receipts(**dict(hx28_pins, style_path=hx57_pins["style_path"], style_sha256=hx57_pins["style_sha256"]))

    def test_same_run_wrong_selection_and_other_line_native_status(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("SKU",))
            style = json.loads(pins["style_path"].read_bytes())
            child = order["child_orders"][0]
            task = child["tasks"][0]
            identity = TaskIdentity(**task["identity"])
            run_root = root / "dispatch-runs" / digest(identity.to_dict())
            expected = fixture_binding(child, task)
            _, result, _, _ = native_fixture(task, child, run_root, native_binding=expected,
                                            style_reference=style["color_style"]["style_reference"])
            with self.assertRaisesRegex(TaskError, "CODEX_RECEIPT_NATIVE_BINDING_MISMATCH"):
                capture_dispatch_result(order=order, order_sha256=pins["order_sha256"], style_sha256=pins["style_sha256"],
                    child=child, identity=identity, root=run_root, result=result,
                    expected_native_binding=dict(expected, selection_sha256="0" * 64))
            changed = dict(result, pc03=dict(result["pc03"], pc03=dict(constraint_manifest=dict(status="CREATED", reference={}))))
            with self.assertRaisesRegex(TaskError, "CODEX_RECEIPT_PC03_RESULT_MISMATCH"):
                capture_dispatch_result(order=order, order_sha256=pins["order_sha256"], style_sha256=pins["style_sha256"],
                    child=child, identity=identity, root=run_root, result=changed, expected_native_binding=expected)
            self.assertFalse((run_root / "receipts" / "handoff.json").exists())
            with self.assertRaisesRegex(TaskError, "CODEX_DISPATCH_NATIVE_STATUS"):
                _verify_native_result(identity, dict(status="READY_FOR_HOST_HANDOFF", receipt_identity=result["receipt"]))

    def test_combined_exact_pc03_binding_replay(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, LINES)
            dispatch, pending, calls = simulate(order, pins)
            self.assertEqual(calls, (1, 4, 2))
            self.assertTrue(all(row["status"] in ("READY_FOR_CODEX_IMAGEGEN", "READY_FOR_HOST_HANDOFF", "RENDERED_LOCAL_REVIEW")
                                for child in dispatch["child_orders"] for row in child["tasks"]))
            with ThreadPoolExecutor(max_workers=4) as executor:
                list(executor.map(lambda args: submit_process(pins, args), pending))
            summary = summarize_codex_order_receipts(**pins)
            self.assertEqual(summary["counts"], {"EXECUTION_RECEIPT_VERIFIED": 7})

    def test_cross_process_reservation_survives_interrupted_worker(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            value = request("HX57", ("SKU",))
            value["orders"][0]["sku_ids"] = value["orders"][0]["sku_ids"][:1]
            order = create_order(value, root)
            style = bind(order, root)
            pins = paths(order, style, root)
            packets = make_packets(order, style, pins)
            run, packet = next(iter(packets.items()))
            packet_file = root / "fixture-packet.json"
            packet_file.write_text(json.dumps(dict(packet, photo_bytes=packet["photo_bytes"].hex())), encoding="utf8")
            marker = root / "worker-entered"
            command = [sys.executable, str(Path(__file__).resolve()), "--reservation-worker", str(packet_file),
                       str(pins["order_path"]), str(pins["style_path"]), run, str(marker)]
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline = monotonic() + 30
                while not marker.exists() and process.poll() is None and monotonic() < deadline:
                    sleep(0.05)
                self.assertTrue(marker.exists(), "Worker did not enter its native boundary")
                competing = dispatch_codex_order(**pins, native_inputs_by_run=packets)
                self.assertEqual(competing["child_orders"][0]["tasks"][0]["error"]["code"], "CODEX_DISPATCH_RUN_RESERVED")
                summary = summarize_codex_order_receipts(**pins)
                self.assertEqual(summary["counts"], {"DISPATCH_RESERVED": 1})
            finally:
                if process.poll() is None:
                    process.terminate()
                process.communicate(timeout=10)
            again = dispatch_codex_order(**pins, native_inputs_by_run=packets)
            self.assertEqual(again["child_orders"][0]["tasks"][0]["error"]["code"], "CODEX_DISPATCH_RUN_RESERVED")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--reservation-worker":
        packet_path, order_path, style_path, run, marker = sys.argv[2:]
        packet = json.loads(Path(packet_path).read_bytes())
        packet["photo_bytes"] = bytes.fromhex(packet["photo_bytes"])
        pins = dict(order_path=Path(order_path), style_path=Path(style_path),
                    order_sha256=sha256(Path(order_path).read_bytes()).hexdigest(), style_sha256=sha256(Path(style_path).read_bytes()).hexdigest())
        def stalled(*args):
            Path(marker).write_text("entered", encoding="utf8")
            sleep(60)
            raise RuntimeError("Simulated interrupted native execution")
        with patch("ecommerce_visual.entrypoints.codex_task_dispatch._call_native", side_effect=stalled):
            dispatch_codex_order(**pins, native_inputs_by_run={run: packet})
    else:
        unittest.main()
