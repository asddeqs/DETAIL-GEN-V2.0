"""Exercise independent image invocations across processes and parent orders."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest

from test_codex_order_product_query import LINES
from test_codex_order_receipts import setup_orders
from test_image_receipt_bridge import mock_host, mock_sku, prepare_task
from ecommerce_visual.adapters.image_generation.native_adapters import invoke_locked_image_tool
from ecommerce_visual.entrypoints.codex_order_receipts import capture_dispatch_result, summarize_codex_order_receipts
from ecommerce_visual.execution.image_generation.execution_lock import load_locked_image_execution
from ecommerce_visual.execution.image_generation.tool_contract import tool_return_binding
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.repositories.product.sku_source import digest


def worker(root, pins, identity, call_sha, mode):
    locked = load_locked_image_execution(work_root=root, identity=identity, call_sha256=call_sha)
    run_root = root / "dispatch-runs" / digest(identity.to_dict())
    calls = locked.run_directory / "test-backend-calls.txt"
    line = identity.module

    def invoke(*args):
        with calls.open("a", encoding="utf8") as stream:
            stream.write(mode + "\n")
        count = len(calls.read_text().splitlines())
        if mode == "hold":
            deadline = time.monotonic() + 40
            while not (root / "release-workers").exists():
                if time.monotonic() >= deadline:
                    raise TimeoutError("Test hold deadline")
                time.sleep(0.05)
        if mode == "crash":
            os._exit(77)
        if mode == "timeout":
            raise TimeoutError("Simulated unknown outcome")
        if mode == "fail" or (mode == "retry" and count == 1):
            if line == "SKU":
                raise TaskError("SKU_RENDER_FAILED", "Confirmed terminal failure")
            return dict(args[0], status="FAILED", error=dict(code="MOCK_FAILED", message="Confirmed terminal failure")), None
        if mode == "resume":
            raise AssertionError("Reconciliation must not start another generation")
        if line == "SKU":
            return mock_sku(run_root / "manifests")(*args)
        result, png = mock_host(*args)
        if mode == "wrong":
            result["identity"] = dict(result["identity"], run_id="OTHER-RUN")
        return result, png

    def lookup(binding, attempt):
        if binding != tool_return_binding(locked.call) or attempt != 1:
            raise AssertionError("Lookup must target the original invocation")
        if line == "SKU":
            call = locked.call
            png = mock_sku(run_root / "manifests")(call.frozen, call.template_bytes, call.photo_bytes)["png"]
            return dict(binding, status="SUCCEEDED", output_reference="sku-" + call.frozen.sha256 + ".png",
                        output_sha256=sha256(png).hexdigest()), png
        return mock_host(binding, locked.invocation_arguments())

    try:
        result = invoke_locked_image_tool(locked, backends={line: invoke},
            receipt_context=None if line == "SKU" else pins, reconcile=lookup if mode == "resume" else None)
        if line == "SKU" and result["status"] == "RESULT_VERIFIED":
            order = json.loads(Path(pins["order_path"]).read_bytes())
            child = next(child for child in order["child_orders"] if any(task["identity"] == identity.to_dict() for task in child["tasks"]))
            capture_dispatch_result(order=order, order_sha256=pins["order_sha256"], style_sha256=pins["style_sha256"],
                child=child, identity=identity, root=run_root, result=dict(status="RENDERED_LOCAL_REVIEW", frozen=locked.call.frozen,
                                                                          receipt=result["native_receipt"]))
        return dict(status=result["status"], identity=identity.to_dict())
    except TaskError as error:
        return dict(status=error.code, identity=identity.to_dict())


class ImageExecutionStressTests(unittest.TestCase):
    def test_two_joint_orders_shared_workspace_multiprocess_anomalies(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            groups = [setup_orders(root, LINES), setup_orders(root, LINES)]
            prepared = []
            for order, pins in groups:
                rows = {}
                for child in order["child_orders"]:
                    for task in child["tasks"]:
                        identity, _, locked, _ = prepare_task(order, pins, child, task, root)
                        rows[identity.slot] = (pins, identity, locked)
                prepared.append(rows)
            self.assertEqual(len({job[1].run_id for rows in prepared for job in rows.values()}), 14)

            def launch(job, mode):
                pins, identity, locked = job
                command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(Path(__file__).resolve()),
                    "--worker", str(root), json.dumps(pins, default=str), json.dumps(identity.to_dict()), locked.call.sha256, mode]
                completed = subprocess.run(command, capture_output=True, text=True, timeout=65)
                if mode == "crash":
                    self.assertEqual(completed.returncode, 77, completed.stderr)
                    return "CRASHED"
                self.assertEqual(completed.returncode, 0, completed.stderr)
                result = json.loads(completed.stdout)
                self.assertEqual(result["identity"], identity.to_dict())
                return result["status"]

            def count(job):
                return len((job[2].run_directory / "test-backend-calls.txt").read_text().splitlines())

            first, second = prepared
            held = [first[slot] for slot in ("MAIN-01", "CAR-01", "SKU-01")]
            with ThreadPoolExecutor(max_workers=7) as pool:
                active = [pool.submit(launch, job, "hold") for job in held]
                try:
                    deadline = time.monotonic() + 25
                    while not all((job[2].run_directory / "test-backend-calls.txt").is_file() for job in held):
                        if time.monotonic() >= deadline:
                            self.fail("Workers did not enter their backend")
                        time.sleep(0.05)
                    duplicate = [pool.submit(launch, job, "normal") for job in held]
                    other = pool.submit(launch, second["CAR-01"], "crash")
                    self.assertEqual([future.result(timeout=25) for future in duplicate], ["IMAGE_EXECUTION_BUSY"] * 3)
                    self.assertEqual(other.result(timeout=25), "CRASHED")
                finally:
                    (root / "release-workers").touch()
                self.assertEqual([future.result(timeout=45) for future in active], ["RESULT_VERIFIED"] * 3)
                jobs = [(first[slot], "normal") for slot in first if first[slot] not in held]
                modes = {"MAIN-01": "timeout", "CAR-02": "retry", "CAR-03": "wrong", "CAR-04": "fail",
                         "SKU-01": "retry", "SKU-02": "timeout"}
                jobs.extend((second[slot], mode) for slot, mode in modes.items())
                results = list(pool.map(lambda pair: launch(*pair), jobs))
                expected = {"normal": "RESULT_VERIFIED", "retry": "RESULT_VERIFIED", "timeout": "RECONCILIATION_REQUIRED",
                            "fail": "TOOL_FAILED", "wrong": "IMAGE_TOOL_RETURN_MISMATCH"}
                self.assertEqual(results, [expected[mode] for _, mode in jobs])
                summary = summarize_codex_order_receipts(**groups[1][1])
                self.assertEqual(summary["counts"], {"RECONCILIATION_REQUIRED": 4, "TOOL_FAILED": 1, "EXECUTION_RECEIPT_VERIFIED": 2})
                recovery = [second[slot] for slot in ("MAIN-01", "CAR-01", "CAR-03", "SKU-02")]
                self.assertEqual(list(pool.map(lambda job: launch(job, "resume"), recovery)), ["RESULT_VERIFIED"] * 4)
                self.assertEqual(launch(second["CAR-04"], "normal"), "TOOL_FAILED")
                replay = list(pool.map(lambda job: launch(job, "normal"), first.values()))
                self.assertEqual(replay, ["RESULT_VERIFIED"] * 7)
            self.assertEqual([count(job) for job in first.values()], [1] * 7)
            self.assertEqual({slot: count(job) for slot, job in second.items()},
                {"MAIN-01": 1, "CAR-01": 1, "CAR-02": 2, "CAR-03": 1, "CAR-04": 3, "SKU-01": 2, "SKU-02": 1})
            self.assertEqual(summarize_codex_order_receipts(**groups[0][1])["counts"], {"EXECUTION_RECEIPT_VERIFIED": 7})
            self.assertEqual(summarize_codex_order_receipts(**groups[1][1])["counts"], {"EXECUTION_RECEIPT_VERIFIED": 6, "TOOL_FAILED": 1})
            self.assertEqual(len(list((root / "image-runs").glob("*/tool-results/committed/received.json"))), 13)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        print(json.dumps(worker(Path(sys.argv[2]), json.loads(sys.argv[3]), TaskIdentity(**json.loads(sys.argv[4])), sys.argv[5], sys.argv[6])))
    else:
        unittest.main()
