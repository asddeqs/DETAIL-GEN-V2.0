"""End-to-end multiprocess QA stress across two joint orders in one workspace."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from test_codex_order_product_query import LINES
from test_codex_order_receipts import setup_orders
from test_codex_order_quality_entry import quality_root, planned_sizes
from test_codex_auto_qa import native_attempts
from test_image_receipt_bridge import prepare_task
from test_image_execution_stress import worker as image_worker
from ecommerce_visual.entrypoints import codex_qa_execution
from ecommerce_visual.entrypoints.codex_auto_qa import configure_codex_order_auto_qa
from ecommerce_visual.entrypoints.codex_daily_quality import submit_codex_order_quality
from ecommerce_visual.entrypoints.codex_qa_summary import summarize_codex_order_quality
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.repositories.product.sku_source import digest


def worker(root, library, pins, identity, call_sha, mode):
    if mode == "qa":
        row = submit_codex_order_quality(**pins, quality_root=library, run_ids=[identity.run_id])["tasks"][0]
        return dict(identity=row["identity"], status=row["status"], code=row.get("error", {}).get("code"))
    if mode in ("hold-qa", "crash-before-qa"):
        original = codex_qa_execution.execute_codex_qa_task
        def wrapped(task, args, submit):
            def backend(**kwargs):
                if mode == "crash-before-qa":
                    os._exit(77)
                (root / ("entered-" + digest(identity.to_dict()))).touch()
                deadline = time.monotonic() + 90
                while not (root / "release-qa").exists():
                    if time.monotonic() >= deadline:
                        raise TimeoutError("QA test deadline")
                    time.sleep(0.05)
                return submit(**kwargs)
            return original(task, args, backend)
        with patch.object(codex_qa_execution, "execute_codex_qa_task", side_effect=wrapped):
            return image_worker(root, pins, identity, call_sha, "normal")
    if mode == "crash-after-qa":
        original_publish = codex_qa_execution._publish
        def interrupted(path, record):
            if path.name == "completed.json":
                os._exit(77)
            original_publish(path, record)
        with patch.object(codex_qa_execution, "_publish", side_effect=interrupted):
            return image_worker(root, pins, identity, call_sha, "normal")
    return image_worker(root, pins, identity, call_sha, mode)


class CodexQAChainStressTests(unittest.TestCase):
    def test_shared_workspace_two_orders_concurrent_recovery_and_summary(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            library = quality_root(root)
            groups = [setup_orders(root, LINES), setup_orders(root, LINES)]
            prepared = []
            plans = []
            for number, (order, pins) in enumerate(groups):
                rows = {}
                sizes = planned_sizes(order)
                for child in order["child_orders"]:
                    for task in child["tasks"]:
                        identity, _, locked, _ = prepare_task(order, pins, child, task, root)
                        rows[identity.slot] = (pins, identity, locked)
                # A valid execution image must fail QA for the declared wrong
                # geometry of this particular carousel Run only.
                failed = rows["CAR-01" if number == 0 else "CAR-02"][1]
                sizes[failed.run_id] = [6, 5]
                configure_codex_order_auto_qa(**pins, quality_root=library, planned_sizes_by_run=sizes)
                prepared.append(rows)
                plans.append(sizes)

            def launch(job, mode):
                pins, identity, locked = job
                command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(Path(__file__).resolve()),
                    "--worker", str(root), str(library), json.dumps(pins, default=str), json.dumps(identity.to_dict()), locked.call.sha256, mode]
                result = subprocess.run(command, capture_output=True, text=True, timeout=120)
                if mode.startswith("crash-"):
                    self.assertEqual(result.returncode, 77, result.stderr)
                    return dict(status="CRASHED", identity=identity.to_dict())
                self.assertEqual(result.returncode, 0, result.stderr)
                row = json.loads(result.stdout)
                self.assertEqual(row["identity"], identity.to_dict())
                return row

            def summary(index):
                return summarize_codex_order_quality(**groups[index][1], quality_root=library, planned_sizes_by_run=plans[index])

            def image_calls(job):
                return len((job[2].run_directory / "test-backend-calls.txt").read_text().splitlines())

            first, second = prepared
            held = [first[slot] for slot in ("MAIN-01", "CAR-01", "SKU-01")]
            with ThreadPoolExecutor(max_workers=7) as pool:
                active = [pool.submit(launch, job, "hold-qa") for job in held]
                try:
                    deadline = time.monotonic() + 55
                    while not all((root / ("entered-" + digest(job[1].to_dict()))).is_file() for job in held):
                        if time.monotonic() >= deadline:
                            self.fail("Three independent QA workers did not start")
                        time.sleep(0.05)
                    duplicate = [pool.submit(launch, job, "qa") for job in held]
                    crash = pool.submit(launch, second["CAR-01"], "crash-after-qa")
                    for future in duplicate:
                        row = future.result(timeout=45)
                        self.assertEqual(row["code"], "QA_EXECUTION_BUSY")
                        self.assertEqual(row["status"], "WAITING_QA_EXECUTION")
                    self.assertEqual(crash.result(timeout=45)["status"], "CRASHED")
                    self.assertEqual(summary(0)["counts"], {"WAITING_QA_EXECUTION": 3, "WAITING_EXECUTION_RECEIPT": 4})
                    # Summary-only recovers the QA receipt written before the
                    # worker exited; no new native QA or image call is needed.
                    self.assertEqual(summary(1)["counts"], {"QA_WAITING_REVIEW": 1, "WAITING_EXECUTION_RECEIPT": 6})
                    self.assertEqual(len(native_attempts(library, second["CAR-01"][1].to_dict())), 1)
                finally:
                    (root / "release-qa").touch()
                self.assertEqual([future.result(timeout=60)["status"] for future in active], ["RESULT_VERIFIED"] * 3)
                jobs = [(job, "normal") for job in first.values() if job not in held]
                modes = {"MAIN-01": "timeout", "CAR-02": "normal", "CAR-03": "wrong", "CAR-04": "fail",
                         "SKU-01": "retry", "SKU-02": "crash-before-qa"}
                jobs.extend((second[slot], mode) for slot, mode in modes.items())
                expected = {"normal": "RESULT_VERIFIED", "retry": "RESULT_VERIFIED", "timeout": "RECONCILIATION_REQUIRED",
                            "wrong": "IMAGE_TOOL_RETURN_MISMATCH", "fail": "TOOL_FAILED", "crash-before-qa": "CRASHED"}
                self.assertEqual([row["status"] for row in pool.map(lambda pair: launch(*pair), jobs)], [expected[mode] for _, mode in jobs])
                self.assertEqual(summary(1)["counts"], {"QA_WAITING_REVIEW": 2, "QA_FAILED": 1,
                                                          "WAITING_EXECUTION_RECEIPT": 3, "WAITING_QA_EXECUTION": 1})
                recover = [(second["MAIN-01"], "resume"), (second["CAR-03"], "resume"), (second["SKU-02"], "normal")]
                self.assertEqual([row["status"] for row in pool.map(lambda pair: launch(*pair), recover)], ["RESULT_VERIFIED"] * 3)
                self.assertEqual(launch(second["CAR-04"], "normal")["status"], "TOOL_FAILED")
                self.assertEqual([row["status"] for row in pool.map(lambda job: launch(job, "normal"), first.values())], ["RESULT_VERIFIED"] * 7)
            self.assertEqual(summary(0)["counts"], {"QA_FAILED": 1, "QA_WAITING_REVIEW": 6})
            self.assertEqual(summary(1)["counts"], {"QA_FAILED": 1, "QA_WAITING_REVIEW": 5, "WAITING_EXECUTION_RECEIPT": 1})
            self.assertEqual([image_calls(job) for job in first.values()], [1] * 7)
            self.assertEqual({slot: image_calls(job) for slot, job in second.items()},
                {"MAIN-01": 1, "CAR-01": 1, "CAR-02": 1, "CAR-03": 1, "CAR-04": 3, "SKU-01": 2, "SKU-02": 1})
            for jobs in prepared:
                for job in jobs.values():
                    expected = 0 if job == second["CAR-04"] else 1
                    self.assertEqual(len(native_attempts(library, job[1].to_dict())), expected)
            self.assertEqual(len(list((library / "BadCase记录").glob("repair-plan-*/case-*/case.json"))), 2)
            final = [summary(index) for index in range(2)]
            qa_ids = [{task["qa_order_id"] for child in value["child_orders"] for task in child["tasks"] if "qa_order_id" in task} for value in final]
            self.assertEqual([len(ids) for ids in qa_ids], [7, 6])
            self.assertFalse(qa_ids[0] & qa_ids[1])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        print(json.dumps(worker(Path(sys.argv[2]), Path(sys.argv[3]), json.loads(sys.argv[4]),
            TaskIdentity(**json.loads(sys.argv[5])), sys.argv[6], sys.argv[7])))
    else:
        unittest.main()
