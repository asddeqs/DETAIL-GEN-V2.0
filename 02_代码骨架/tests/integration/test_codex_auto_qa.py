"""Automatic per-receipt QA using the real common engine and simulated renders."""

from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from test_codex_order_product_query import LINES
from test_codex_order_receipts import CLI, setup_orders, capture
from test_codex_order_quality_entry import quality_root, planned_sizes
from test_image_receipt_bridge import execute_task
from ecommerce_visual.entrypoints import codex_daily_quality, codex_qa_execution
from ecommerce_visual.entrypoints.codex_auto_qa import configure_codex_order_auto_qa
from ecommerce_visual.entrypoints.codex_daily_quality import submit_codex_order_quality
from ecommerce_visual.entrypoints.codex_qa_summary import summarize_codex_order_quality
from ecommerce_visual.entrypoints.codex_order_receipts import submit_received_codex_execution_receipt, submit_codex_execution_receipt
from ecommerce_visual.entrypoints.pc04_qa_connection import identity_key
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity


def native_attempts(library, identity):
    folder = library / "质检报告" / identity_key(TaskIdentity(**identity))
    return list(folder.glob("pc04-qa-*/pc04-qa-receipt.json"))


class CodexAutoQATests(unittest.TestCase):
    def test_summary_does_not_bind_unstarted_qa_standard(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN",))
            library = quality_root(root)
            child = order["child_orders"][0]
            task = child["tasks"][0]
            run = task["identity"]["run_id"]
            sizes = planned_sizes(order)
            config = dict(pins, quality_root=library, planned_sizes_by_run=sizes,
                          planned_standards_by_run={run: dict(identity=task["identity"], min_dpi=300)})
            configure_codex_order_auto_qa(**config)
            with patch("ecommerce_visual.entrypoints.codex_auto_qa.auto_qa_on_execution_receipt"):
                execute_task(order, pins, child, task, root)
            summary = summarize_codex_order_quality(**pins, quality_root=library, planned_sizes_by_run=sizes)
            self.assertEqual(summary["child_orders"][0]["tasks"][0]["status"], "WAITING_QA_EXECUTION")
            self.assertFalse(list(Path(pins["order_path"]).parent.glob("qa-work-orders/*/standards/*.json")))
            result = configure_codex_order_auto_qa(**config)["qa_result"]["tasks"][0]
            self.assertEqual(result["status"], "RECEIVED_BY_QA")
            self.assertEqual(result["qa_standard"]["declared_plan"]["min_dpi"], 300)

    def test_interrupted_automatic_qa_recovers_its_own_receipt(self):
        from ecommerce_visual.entrypoints.pc04_qa_connection import submit_daily_manifest_to_qa

        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN",))
            library = quality_root(root)
            child = order["child_orders"][0]
            task = child["tasks"][0]
            execute_task(order, pins, child, task, root)
            config = dict(pins, quality_root=library, planned_sizes_by_run=planned_sizes(order))
            original = codex_qa_execution._publish
            def interrupted(path, record):
                if path.name == "completed.json":
                    raise OSError("Interrupted after QA")
                return original(path, record)
            with patch.object(codex_qa_execution, "_publish", side_effect=interrupted):
                submit_codex_order_quality(**config)
            automatic, = native_attempts(library, task["identity"])
            _, _, inputs = codex_daily_quality._prepare_order_quality_standards(**config)
            manual = submit_daily_manifest_to_qa(**inputs[task["identity"]["run_id"]])
            self.assertNotEqual(Path(manual["qa_report"]).parent, automatic.parent)
            recovered = codex_daily_quality.collect_codex_order_quality_results(**config)["tasks"][0]
            self.assertEqual(recovered["status"], "QA_RESULT_COLLECTED")
            self.assertEqual(Path(recovered["qa_receipt"]["qa_report"]).parent, automatic.parent)
            self.assertEqual(len(native_attempts(library, task["identity"])), 2)

    def test_manual_receipt_cannot_complete_interrupted_automatic_qa(self):
        from ecommerce_visual.entrypoints import codex_work_orders
        from ecommerce_visual.entrypoints.pc04_qa_connection import submit_daily_manifest_to_qa

        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("SKU",))
            library = quality_root(root)
            child = order["child_orders"][0]
            task = child["tasks"][0]
            run = task["identity"]["run_id"]
            execute_task(order, pins, child, task, root)
            config = dict(pins, quality_root=library, run_ids=[run])
            original = codex_work_orders._publish_once
            def interrupted(path, raw):
                if path.name == "pc04-qa-receipt.json":
                    raise OSError("Interrupted before atomic receipt publication")
                return original(path, raw)
            with patch.object(codex_work_orders, "_publish_once", side_effect=interrupted):
                failed = submit_codex_order_quality(**config)["tasks"][0]
            self.assertEqual(failed["status"], "QA_ENTRY_BLOCKED")
            self.assertEqual(native_attempts(library, task["identity"]), [])
            _, _, inputs = codex_daily_quality._prepare_order_quality_standards(**config)
            manual = submit_daily_manifest_to_qa(**inputs[run])
            waiting = codex_daily_quality.collect_codex_order_quality_results(**config)["tasks"][0]
            self.assertEqual(waiting["status"], "WAITING_QA_EXECUTION")
            result = submit_codex_order_quality(**config)["tasks"][0]
            self.assertEqual(result["status"], "RECEIVED_BY_QA")
            self.assertFalse(result["qa_execution_reused"])
            self.assertNotEqual(result["qa_receipt"]["receipt_sha256"], manual["receipt_sha256"])
            self.assertEqual(len(native_attempts(library, task["identity"])), 2)

    def test_seven_combinations_trigger_qa_on_each_receipt_and_replay(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            library = quality_root(base)
            groups = [lines for count in range(1, 4) for lines in combinations(LINES, count)]

            def run(lines):
                root = base / "-".join(lines)
                root.mkdir()
                order, pins = setup_orders(root, lines)
                config = dict(pins, quality_root=library, planned_sizes_by_run=planned_sizes(order))
                count = sum(len(child["tasks"]) for child in order["child_orders"])
                enabled = configure_codex_order_auto_qa(**config)
                self.assertEqual(enabled["qa_result"]["counts"], {"WAITING_EXECUTION_RECEIPT": count})
                for child in order["child_orders"]:
                    for task in child["tasks"]:
                        locked, _, completed = execute_task(order, pins, child, task, root)
                        # The actual image receipt publication, not a later QA
                        # command, must have created its native QA report.
                        self.assertEqual(len(native_attempts(library, task["identity"])), 1)
                        self.assertEqual(submit_received_codex_execution_receipt(**pins, locked=locked), completed)
                        self.assertEqual(len(native_attempts(library, task["identity"])), 1)
                replay = configure_codex_order_auto_qa(**config)["qa_result"]
                self.assertEqual(replay["counts"], {"RECEIVED_BY_QA": count})
                for row in replay["tasks"]:
                    self.assertTrue(row["qa_execution_reused"])
                    self.assertEqual(row["qa_execution"]["identity"], row["identity"])
                    self.assertEqual(row["qa_execution"]["standard_sha256"], row["qa_standard"]["record_sha256"])
                    self.assertEqual(row["qa_execution"]["output_sha256"], row["output_sha256"])
                    self.assertFalse(row["qa_passed"])
                return count

            with ThreadPoolExecutor(max_workers=3) as pool:
                self.assertEqual(sum(pool.map(run, groups)), 28)

    def test_report_completed_before_interruption_is_recovered_and_siblings_continue(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, LINES)
            library = quality_root(root)
            sizes = planned_sizes(order)
            main, carousel, sku = [child["tasks"][0] for child in order["child_orders"]]
            # Deliberately wrong per-Run geometry; the resulting image remains
            # saved and its execution receipt is still valid.
            sizes[sku["identity"]["run_id"]] = [5, 5]
            config = dict(pins, quality_root=library, planned_sizes_by_run=sizes)
            configure_codex_order_auto_qa(**config)
            original_publish = codex_qa_execution._publish
            def interrupted(path, record):
                if path.name == "completed.json":
                    raise OSError("Simulated interruption after native QA receipt")
                return original_publish(path, record)
            with patch.object(codex_qa_execution, "_publish", side_effect=interrupted):
                locked, _, main_receipt = execute_task(order, pins, order["child_orders"][0], main, root)
            self.assertEqual(main_receipt["status"], "EXECUTION_RECEIPT_VERIFIED")
            self.assertEqual(len(native_attempts(library, main["identity"])), 1)
            # Continue two different Runs even while the first QA is pending.
            execute_task(order, pins, order["child_orders"][1], carousel, root)
            carousel_two = order["child_orders"][1]["tasks"][1]
            with patch.object(codex_daily_quality, "submit_daily_carousel_work_order_to_qa", side_effect=RuntimeError("Simulated QA crash")):
                _, _, failed_receipt = execute_task(order, pins, order["child_orders"][1], carousel_two, root)
            self.assertEqual(failed_receipt["status"], "EXECUTION_RECEIPT_VERIFIED")
            self.assertEqual(len(native_attempts(library, carousel_two["identity"])), 0)
            execute_task(order, pins, order["child_orders"][2], sku, root)
            self.assertEqual(len(native_attempts(library, carousel["identity"])), 1)
            self.assertEqual(len(native_attempts(library, sku["identity"])), 0)
            with patch("ecommerce_visual.entrypoints.pc04_qa_connection.submit_daily_manifest_to_qa",
                       side_effect=AssertionError("Unexpected MAIN rerun")):
                self.assertEqual(submit_received_codex_execution_receipt(**pins, locked=locked), main_receipt)
            result = configure_codex_order_auto_qa(**config)["qa_result"]
            self.assertEqual(result["counts"], {"RECEIVED_BY_QA": 3, "WAITING_EXECUTION_RECEIPT": 3, "QA_ENTRY_BLOCKED": 1})
            self.assertEqual(len(native_attempts(library, main["identity"])), 1)
            self.assertEqual(len(native_attempts(library, carousel["identity"])), 1)
            self.assertEqual(len(native_attempts(library, carousel_two["identity"])), 1)
            failed = next(row for row in result["tasks"] if row["status"] == "QA_ENTRY_BLOCKED")
            self.assertEqual(failed["identity"], sku["identity"])
            event_dir = Path(configure_codex_order_auto_qa(**config)["configuration_path"]).parent / "events"
            events = [json.loads(path.read_bytes()) for path in event_dir.glob("*.json")]
            self.assertTrue(any(event["identity"] == main["identity"] and event["status"] == "QA_ENTRY_BLOCKED" for event in events))
            self.assertTrue(any(event["identity"] == main["identity"] and event["status"] == "RECEIVED_BY_QA" for event in events))
            # Correct a bad, not-yet-bound plan by explicitly updating the
            # configuration; the already completed QAs remain reused.
            sizes[sku["identity"]["run_id"]] = [4, 4]
            fixed = configure_codex_order_auto_qa(**config)["qa_result"]
            self.assertEqual(fixed["counts"], {"RECEIVED_BY_QA": 4, "WAITING_EXECUTION_RECEIPT": 3})
            self.assertEqual(len(native_attempts(library, sku["identity"])), 1)
            self.assertEqual(len(native_attempts(library, main["identity"])), 1)
            self.assertEqual(len(list(event_dir.parent.joinpath("revisions").glob("*.json"))), 2)

    def test_concurrent_duplicate_and_independent_run_and_legacy_scene(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN", "CAROUSEL"))
            library = quality_root(root)
            main, carousel = [child["tasks"][0] for child in order["child_orders"]]
            # Create final receipts before turning on automatic QA.
            for child in order["child_orders"]:
                execute_task(order, pins, child, child["tasks"][0], root)
            main_run, carousel_run = main["identity"]["run_id"], carousel["identity"]["run_id"]
            entered, release = Event(), Event()
            original = codex_qa_execution.execute_codex_qa_task
            def held_execution(task, args, submit):
                if task["identity"]["run_id"] == main_run:
                    def slow(**kwargs):
                        entered.set()
                        if not release.wait(25):
                            raise TimeoutError("Test deadline")
                        return submit(**kwargs)
                    return original(task, args, slow)
                return original(task, args, submit)
            def run(run_id):
                return submit_codex_order_quality(**pins, quality_root=library, run_ids=[run_id],
                                                  planned_sizes_by_run={run_id: [5, 5]})
            with patch.object(codex_qa_execution, "execute_codex_qa_task", side_effect=held_execution):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    active = pool.submit(run, main_run)
                    try:
                        self.assertTrue(entered.wait(15))
                        summary = summarize_codex_order_quality(**pins, quality_root=library, planned_sizes_by_run=planned_sizes(order))
                        current = next(row for child in summary["child_orders"] for row in child["tasks"]
                                       if row["identity"]["run_id"] == main_run)
                        self.assertEqual(current["status"], "WAITING_QA_EXECUTION")
                        self.assertEqual(current["error"]["code"], "QA_EXECUTION_BUSY")
                        duplicate = run(main_run)["tasks"][0]
                        self.assertEqual(duplicate["error"]["code"], "QA_EXECUTION_BUSY")
                        self.assertEqual(run(carousel_run)["counts"], {"RECEIVED_BY_QA": 1})
                    finally:
                        release.set()
                    self.assertEqual(active.result(timeout=30)["counts"], {"RECEIVED_BY_QA": 1})
            self.assertEqual(len(native_attempts(library, main["identity"])), 1)
            self.assertTrue(run(main_run)["tasks"][0]["qa_execution_reused"])

            # Old file-receipt submission triggers QA only for a final image.
            for scene in (False, True):
                order, pins = setup_orders(root, ("MAIN",))
                child, task = order["child_orders"][0], order["child_orders"][0]["tasks"][0]
                command = [sys.executable, str(CLI), "qa-auto", "--order", str(pins["order_path"]),
                           "--order-sha256", pins["order_sha256"], "--style", str(pins["style_path"]),
                           "--style-sha256", pins["style_sha256"], "--quality-root", str(library)]
                # The legacy synthetic fixture does not freeze dimensions.
                size_file = root / (order["order_id"] + "-sizes.json")
                size_file.write_text(json.dumps(planned_sizes(order)), encoding="utf8")
                command.extend(["--planned-sizes", str(size_file)])
                reply = subprocess.run(command, text=True, capture_output=True, timeout=75)
                self.assertEqual(reply.returncode, 0, reply.stderr)
                self.assertEqual(json.loads(reply.stdout)["status"], "AUTO_QA_CONFIGURED")
                args, _ = capture(order, pins, root, child, task, scene=scene)
                result = submit_codex_execution_receipt(**pins, **args)
                self.assertEqual(result["status"], "SCENE_RECEIPT_VERIFIED" if scene else "EXECUTION_RECEIPT_VERIFIED")
                self.assertEqual(len(native_attempts(library, task["identity"])), int(not scene))


if __name__ == "__main__":
    unittest.main()
