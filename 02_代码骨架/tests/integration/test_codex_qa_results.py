"""Verify automatic BAD CASE archives and independent read-only QA result recovery."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from test_codex_order_product_query import LINES
from test_codex_order_receipts import CLI, setup_orders, png_bytes, create_order, bind, paths
from test_codex_order_quality_entry import quality_root, planned_sizes
from test_codex_auto_qa import native_attempts
from test_image_receipt_bridge import prepare_task, execute_task, mock_sku
from ecommerce_visual.adapters.image_generation.native_adapters import invoke_locked_image_tool
from ecommerce_visual.entrypoints import codex_qa_results
from ecommerce_visual.entrypoints.codex_auto_qa import configure_codex_order_auto_qa
from ecommerce_visual.entrypoints.codex_daily_quality import collect_codex_order_quality_results
from ecommerce_visual.entrypoints.codex_qa_summary import summarize_codex_order_quality, _collected_disposition, _status
from ecommerce_visual.entrypoints.codex_order_receipts import capture_dispatch_result, summarize_codex_order_receipts
from ecommerce_visual.repositories.product.sku_source import canonical


def image_with_dpi(size):
    stream = BytesIO()
    Image.new("RGB", size, "white").save(stream, format="PNG", dpi=(72, 72))
    return stream.getvalue()


def execute_low_dpi(order, pins, child, task, root):
    identity, context, locked, manifest_dir = prepare_task(order, pins, child, task, root)
    if identity.module == "SKU":
        def render(*args):
            return dict(mock_sku(manifest_dir)(*args), png=image_with_dpi((4, 4)))
        result = invoke_locked_image_tool(locked, backends={"SKU": render})
        return capture_dispatch_result(**context, result=dict(status="RENDERED_LOCAL_REVIEW", frozen=locked.call.frozen,
                                                                  receipt=result["native_receipt"]))
    def host(binding, args):
        png = image_with_dpi((5, 5))
        return dict(binding, status="SUCCEEDED", output_reference="low-dpi.png", output_sha256=sha256(png).hexdigest()), png
    return invoke_locked_image_tool(locked, backends={identity.module: host}, receipt_context=pins)["receipt_submission"]


class CodexQAResultTests(unittest.TestCase):
    def test_summary_pending_sku_selection_and_formal_pass_semantics(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            library = quality_root(root)
            order = create_order(dict(product_id="HX57", orders=[dict(production_line="MAIN"), dict(production_line="SKU")]), root)
            pins = paths(order, bind(order, root), root)
            summary = summarize_codex_order_quality(**pins, quality_root=library)
            self.assertEqual(summary["status"], "QA_INCOMPLETE")
            self.assertEqual(summary["counts"], {"WAITING_EXECUTION_RECEIPT": 1})
            sku = next(child for child in summary["child_orders"] if child["production_line"] == "SKU")
            self.assertEqual(sku["execution_status"], "NEEDS_SKU_SELECTION")
            self.assertEqual(sku["expected_tasks"], 0)
            self.assertFalse(sku["qa_passed"] or summary["qa_passed"])
        # Pure classification checks; no formal review evidence is manufactured.
        pending = dict(qa_passed=False, quality_status="PASS", disposition="RETAIN_UNCHANGED")
        synthetic = dict(qa_passed=False, decision="SYNTHETIC_QA_PASS", product_facts_verified=False)
        self.assertEqual(_collected_disposition(pending, synthetic), "QA_WAITING_REVIEW")
        self.assertEqual(_collected_disposition(dict(pending, qa_passed=True),
            dict(qa_passed=True, decision="FORMAL_QA_PASS", product_facts_verified=True)), "QA_PASSED")
        with self.assertRaisesRegex(ValueError, "QA_SUMMARY_PASS_MISMATCH"):
            _collected_disposition(dict(pending, qa_passed=True), synthetic)
        self.assertEqual(_status({"QA_PASSED": 1}, 1, has_empty_child=True), "QA_INCOMPLETE")

    def test_seven_combinations_archive_only_failed_images_and_recover_results(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            library = quality_root(base)
            groups = [lines for count in range(1, 4) for lines in combinations(LINES, count)]

            def run(lines):
                root = base / "-".join(lines)
                root.mkdir()
                order, pins = setup_orders(root, lines)
                failed = {child["tasks"][0]["identity"]["run_id"]: child["tasks"][0]["identity"] for child in order["child_orders"]}
                plans = {run_id: dict(identity=identity, min_dpi=300) for run_id, identity in failed.items()}
                configure_codex_order_auto_qa(**pins, quality_root=library, planned_sizes_by_run=planned_sizes(order),
                                               planned_standards_by_run=plans)
                expected = {}
                for child in order["child_orders"]:
                    for task in child["tasks"]:
                        run_id = task["identity"]["run_id"]
                        if run_id in failed:
                            complete = execute_low_dpi(order, pins, child, task, root)
                        else:
                            _, _, complete = execute_task(order, pins, child, task, root)
                        expected[run_id] = complete
                recovered = collect_codex_order_quality_results(**pins, quality_root=library)
                self.assertEqual(recovered["counts"], {"QA_RESULT_COLLECTED": len(expected)}, recovered)
                self.assertEqual(recovered, collect_codex_order_quality_results(**pins, quality_root=library))
                summary = summarize_codex_order_quality(**pins, quality_root=library)
                self.assertEqual(summary["status"], "QA_REPAIR_REQUIRED")
                self.assertEqual(summary["expected_tasks"], len(expected))
                self.assertEqual(summary["collected_tasks"], len(expected))
                self.assertEqual(summary["counts"].get("QA_FAILED", 0), len(failed))
                self.assertEqual(summary["counts"].get("QA_WAITING_REVIEW", 0), len(expected) - len(failed))
                self.assertEqual([child["production_line"] for child in summary["child_orders"]], list(lines))
                self.assertEqual(summary, summarize_codex_order_quality(**pins, quality_root=library))
                self.assertEqual((root / ("QA-SUMMARY-" + summary["record_sha256"] + ".json")).read_bytes(), canonical(summary))
                summarized = {task["identity"]["run_id"]: task for child in summary["child_orders"] for task in child["tasks"]}
                case_ids = set()
                for task in recovered["tasks"]:
                    identity = task["identity"]
                    original = expected[identity["run_id"]]
                    result = task["qa_result"]
                    self.assertEqual(result["identity"], original["identity"])
                    self.assertEqual(result["output_sha256"], original["output_sha256"])
                    self.assertEqual(result["execution_record_sha256"], original["record_sha256"])
                    self.assertEqual(result["qa_execution_sha256"], task["qa_execution"]["record_sha256"])
                    self.assertEqual(summarized[identity["run_id"]]["qa_result_sha256"], result["record_sha256"])
                    self.assertEqual(summarized[identity["run_id"]]["identity"], identity)
                    self.assertEqual(Path(task["qa_result_path"]).read_bytes(), canonical(result))
                    self.assertFalse(result["render_authorized"] or result["delivery_authorized"] or result["production_authorized"])
                    self.assertEqual(len(native_attempts(library, identity)), 1)
                    if identity["run_id"] in failed:
                        self.assertEqual(result["quality_status"], "FAIL")
                        self.assertEqual(result["disposition"], "REPAIR_DRAFT")
                        repair = result["repair"]
                        self.assertEqual(repair["repair_mode"], "METADATA_ONLY")
                        self.assertFalse(repair["new_run_required"])
                        self.assertIsNone(repair["new_run_id"])
                        self.assertIn("dpi", [row["rule_id"] for row in repair["failed_checks"]])
                        case = library / repair["archive_case_relative_path"]
                        self.assertEqual(sha256((case / "original.png").read_bytes()).hexdigest(), original["output_sha256"])
                        draft = json.loads((case / "repair-draft.json").read_bytes())
                        self.assertEqual(draft["original_identity"], identity)
                        self.assertEqual(draft["previous_run_id"], identity["run_id"])
                        case_ids.add(repair["archive_case"])
                    else:
                        self.assertEqual(result["disposition"], "WAIT_FOR_EVIDENCE")
                        self.assertEqual(result["quality_status"], "BLOCKED")
                        self.assertIsNone(result["repair"])
                return len(expected), case_ids

            with ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(run, groups))
            self.assertEqual(sum(count for count, _ in results), 28)
            self.assertEqual(len(set().union(*(cases for _, cases in results))), 12)
            self.assertEqual(len(list((library / "BadCase记录").glob("repair-plan-*/case-*/case.json"))), 12)

    def test_recovery_after_collection_interruption_and_archive_tamper_isolation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            library = quality_root(root)
            order, pins = setup_orders(root, LINES)
            tasks = [child["tasks"][0] for child in order["child_orders"]]
            plans = {task["identity"]["run_id"]: dict(identity=task["identity"], min_dpi=300) for task in tasks}
            targeted = order["child_orders"][1]["tasks"][1]
            sizes = planned_sizes(order)
            sizes[targeted["identity"]["run_id"]] = [6, 5]
            configure_codex_order_auto_qa(**pins, quality_root=library, planned_sizes_by_run=sizes,
                                           planned_standards_by_run=plans)
            # The native QA and BAD CASE files are durable, but the result
            # record's publication is interrupted for MAIN.
            with patch.object(codex_qa_results, "_publish_once", side_effect=OSError("Simulated result write interruption")):
                complete = execute_low_dpi(order, pins, order["child_orders"][0], tasks[0], root)
            self.assertEqual(complete["status"], "EXECUTION_RECEIPT_VERIFIED")
            for child, task in zip(order["child_orders"][1:], tasks[1:]):
                execute_low_dpi(order, pins, child, task, root)
            execute_task(order, pins, order["child_orders"][1], targeted, root)
            tasks.append(targeted)
            selected = [task["identity"]["run_id"] for task in tasks]
            with patch("ecommerce_visual.entrypoints.pc04_qa_connection.submit_daily_manifest_to_qa",
                       side_effect=AssertionError("Result recovery must not execute QA")):
                recovered = collect_codex_order_quality_results(**pins, quality_root=library, run_ids=selected)
            self.assertEqual(recovered["counts"], {"QA_RESULT_COLLECTED": 4})
            self.assertTrue(all(len(native_attempts(library, task["identity"])) == 1 for task in tasks))
            targeted_result = next(row["qa_result"] for row in recovered["tasks"] if row["identity"] == targeted["identity"])
            self.assertEqual(targeted_result["repair"]["repair_mode"], "TARGETED_REVIEW")
            self.assertTrue(targeted_result["repair"]["new_run_required"])
            self.assertIsNone(targeted_result["repair"]["new_run_id"])
            main = next(row for row in recovered["tasks"] if row["identity"]["module"] == "MAIN")
            sku = next(row for row in recovered["tasks"] if row["identity"]["module"] == "SKU")
            # A correctly archived receipt from another line/Run must be rejected
            # even when both images belong to the same parent order.
            with self.assertRaisesRegex(ValueError, "QA_RESULT_RUN_MISMATCH"):
                codex_qa_results.collect_qa_run_result(main, dict(quality_root=library), sku["qa_receipt"], main["qa_execution"])
            original_summary = summarize_codex_order_quality(**pins, quality_root=library)
            self.assertEqual(original_summary["counts"], {"QA_FAILED": 4, "WAITING_EXECUTION_RECEIPT": 3})
            self.assertEqual(original_summary["expected_tasks"], 7)
            self.assertEqual(original_summary["collected_tasks"], 4)
            # Substitute only the nested SKU result under the MAIN Run key.
            # A summary must reject that row without affecting other children.
            mixed = deepcopy(collect_codex_order_quality_results(**pins, quality_root=library))
            main_row = next(row for row in mixed["tasks"] if row["identity"]["module"] == "MAIN")
            main_row["qa_result"] = deepcopy(sku["qa_result"])
            with patch("ecommerce_visual.entrypoints.codex_qa_summary.collect_codex_order_quality_results", return_value=mixed):
                rejected = summarize_codex_order_quality(**pins, quality_root=library)
            self.assertEqual(rejected["counts"], {"QA_RESULT_BLOCKED": 1, "QA_FAILED": 3, "WAITING_EXECUTION_RECEIPT": 3})
            main_summary = next(child for child in rejected["child_orders"] if child["production_line"] == "MAIN")
            self.assertEqual(main_summary["tasks"][0]["error"]["code"], "QA_SUMMARY_RUN_MISMATCH")
            case = library / main["qa_result"]["repair"]["archive_case_relative_path"]
            (case / "original.png").write_bytes(png_bytes("black"))
            after = collect_codex_order_quality_results(**pins, quality_root=library, run_ids=selected)
            self.assertEqual(after["counts"], {"QA_RESULT_BLOCKED": 1, "QA_RESULT_COLLECTED": 3})
            blocked = next(row for row in after["tasks"] if row["status"] == "QA_RESULT_BLOCKED")
            self.assertEqual(blocked["identity"], main["identity"])
            self.assertIn("BADCASE_ARCHIVE_CONFLICT", blocked["error"]["message"])
            summary = summarize_codex_order_quality(**pins, quality_root=library)
            self.assertEqual(summary["counts"], {"QA_RESULT_BLOCKED": 1, "QA_FAILED": 3, "WAITING_EXECUTION_RECEIPT": 3})
            self.assertEqual(summary["collected_tasks"], 3)
            self.assertFalse(summary["qa_passed"] or summary["delivery_authorized"])
            self.assertEqual(summarize_codex_order_receipts(**pins)["counts"], {"EXECUTION_RECEIPT_VERIFIED": 4, "WAITING_DISPATCH": 3})
            command = [sys.executable, str(CLI), "qa-results", "--order", str(pins["order_path"]),
                       "--order-sha256", pins["order_sha256"], "--style", str(pins["style_path"]),
                       "--style-sha256", pins["style_sha256"], "--quality-root", str(library), "--run-id", sku["identity"]["run_id"]]
            response = subprocess.run(command, capture_output=True, text=True, timeout=75)
            self.assertEqual(response.returncode, 0, response.stderr)
            self.assertEqual(json.loads(response.stdout)["tasks"][0]["qa_result"], sku["qa_result"])
            command[2] = "qa-summary"
            command = command[:-2]
            response = subprocess.run(command, capture_output=True, text=True, timeout=75)
            self.assertEqual(response.returncode, 0, response.stderr)
            self.assertEqual(json.loads(response.stdout), summary)


if __name__ == "__main__":
    unittest.main()
