"""Connect verified order receipts to the real shared QA using simulated images."""

from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_codex_order_product_query import LINES
from test_codex_order_receipts import CLI, setup_orders, png_bytes, capture
from test_image_receipt_bridge import execute_task
from ecommerce_visual.entrypoints.codex_daily_quality import read_codex_order_quality_standards, submit_codex_order_quality
from ecommerce_visual.entrypoints.codex_order_receipts import summarize_codex_order_receipts, submit_codex_execution_receipt
from ecommerce_visual.entrypoints.codex_qa_work_orders import create_codex_qa_work_orders
from ecommerce_visual.repositories.product.sku_source import canonical, digest


# Explicit synthetic source-manifest task types exercise different existing
# PC04 projections. They are test inputs, not new production rules.
TASK_TYPES = {"MAIN-01": "MAIN", "CAR-01": "MATERIAL_FEATURE", "CAR-02": "COLOR_DISPLAY",
              "CAR-03": "STRUCTURE_MATERIAL_COLOR", "CAR-04": "STRUCTURE_MATERIAL", "SKU-01": "SKU_SINGLE", "SKU-02": "SKU_PAIR"}


def quality_root(root):
    library = root / "quality"
    (library / "BadCase记录").mkdir(parents=True)
    return library


def planned_sizes(order):
    # These are the declared synthetic fixture dimensions, independent of output bytes.
    return {task["identity"]["run_id"]: [5, 5] for child in order["child_orders"] for task in child["tasks"]
            if task["identity"]["module"] != "SKU"}


class CodexOrderQualityEntryTests(unittest.TestCase):
    def test_standard_selection_wrong_run_and_changed_rules_are_isolated(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, LINES)
            library = quality_root(root)
            ready = {}
            for child in order["child_orders"]:
                task = child["tasks"][0]
                execute_task(order, pins, child, task, root, qa_task_type=TASK_TYPES[task["identity"]["slot"]])
                ready[task["identity"]["module"]] = task["identity"]
            main, carousel, sku = (ready[line] for line in LINES)
            selected = [main["run_id"], carousel["run_id"], sku["run_id"]]
            wrong = read_codex_order_quality_standards(**pins, quality_root=library, run_ids=selected,
                planned_standards_by_run={carousel["run_id"]: dict(identity=sku, expected_size=[5, 5], min_dpi=150)})
            self.assertEqual(wrong["counts"], {"QA_STANDARD_READY": 2, "QA_ENTRY_BLOCKED": 1})
            blocked = next(task for task in wrong["tasks"] if task["status"] == "QA_ENTRY_BLOCKED")
            self.assertEqual(blocked["identity"], carousel)
            self.assertEqual(blocked["error"]["code"], "QA_STANDARD_RUN_MISMATCH")
            self.assertNotIn("qa_standard", blocked)
            # A later joint call may restate a frozen size without changing
            # the previously selected standard or making another record.
            redundant = read_codex_order_quality_standards(**pins, quality_root=library, run_ids=[main["run_id"]],
                                                           planned_sizes_by_run={main["run_id"]: [5, 5]})
            self.assertEqual(redundant["tasks"][0]["qa_standard"], wrong["tasks"][0]["qa_standard"])

            declared = {carousel["run_id"]: dict(identity=carousel, expected_size=[5, 5], min_dpi=150)}
            correct = read_codex_order_quality_standards(**pins, quality_root=library, run_ids=[carousel["run_id"]],
                                                         planned_standards_by_run=declared)
            self.assertEqual(correct["counts"], {"QA_STANDARD_READY": 1})
            task = correct["tasks"][0]
            self.assertEqual(task["qa_standard"]["profile"]["min_dpi"], 150)
            self.assertEqual(list(library.rglob("*.json")), [])  # Reading standards does not run QA.
            command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(CLI), "qa-standards",
                       "--order", str(pins["order_path"]), "--order-sha256", pins["order_sha256"],
                       "--style", str(pins["style_path"]), "--style-sha256", pins["style_sha256"],
                       "--quality-root", str(library), "--run-id", carousel["run_id"]]
            response = subprocess.run(command, capture_output=True, text=True, timeout=75)
            self.assertEqual(response.returncode, 0, response.stderr)
            self.assertEqual(json.loads(response.stdout), correct)

            declared[carousel["run_id"]]["min_dpi"] = 300
            conflict = read_codex_order_quality_standards(**pins, quality_root=library, run_ids=selected,
                                                         planned_standards_by_run=declared)
            self.assertEqual(conflict["counts"], {"QA_STANDARD_READY": 2, "QA_ENTRY_BLOCKED": 1})
            self.assertEqual(next(row for row in conflict["tasks"] if row["status"] == "QA_ENTRY_BLOCKED")["error"]["code"],
                             "QA_STANDARD_CONFLICT")
            path = Path(task["qa_standard_path"])
            self.assertEqual(path.read_bytes(), canonical(task["qa_standard"]))
            changed = dict(task["qa_standard"], identity=sku)
            changed["record_sha256"] = digest({key: value for key, value in changed.items() if key != "record_sha256"})
            path.write_bytes(canonical(changed))
            after = submit_codex_order_quality(**pins, quality_root=library, run_ids=selected)
            self.assertEqual(after["counts"], {"RECEIVED_BY_QA": 2, "QA_ENTRY_BLOCKED": 1})
            self.assertEqual(next(row for row in after["tasks"] if row["status"] == "QA_ENTRY_BLOCKED")["identity"], carousel)

    def test_seven_independent_and_joint_combinations_enter_real_qa(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            library = quality_root(base)
            groups = [lines for count in range(1, 4) for lines in combinations(LINES, count)]

            def run(lines):
                root = base / "-".join(lines)
                root.mkdir()
                order, pins = setup_orders(root, lines)
                expected = {}
                plans = {}
                for child in order["child_orders"]:
                    for task in child["tasks"]:
                        identity = task["identity"]
                        _, result, completed = execute_task(order, pins, child, task, root, qa_task_type=TASK_TYPES[identity["slot"]])
                        expected[task["identity"]["run_id"]] = completed
                        if identity["module"] != "SKU":
                            plans[identity["run_id"]] = dict(identity=identity, min_dpi=300 if identity["module"] == "MAIN" else 96)
                            if identity["slot"] == "CAR-04":
                                plans[identity["run_id"]]["required_visual_rules"] = ["product_details"]
                prepared = create_codex_qa_work_orders(**pins)
                self.assertEqual(prepared["counts"], {"WAITING_QA": len(expected)})
                self.assertEqual(create_codex_qa_work_orders(**pins), prepared)
                qa_orders = {task["identity"]["run_id"]: task for task in prepared["tasks"]}
                self.assertEqual(len(list((root / "qa-work-orders").glob("*/*.json"))), len(expected))
                standards = read_codex_order_quality_standards(**pins, quality_root=library,
                    planned_sizes_by_run=planned_sizes(order), planned_standards_by_run=plans)
                self.assertEqual(standards["counts"], {"QA_STANDARD_READY": len(expected)}, standards)
                by_run = {row["identity"]["run_id"]: row["qa_standard"] for row in standards["tasks"]}
                self.assertEqual(read_codex_order_quality_standards(**pins, quality_root=library), standards)
                self.assertEqual(len(list((root / "qa-work-orders").glob("*/standards/*.json"))), len(expected))
                result = submit_codex_order_quality(**pins, quality_root=library)
                self.assertEqual(result["status"], "RECEIVED_BY_QA", result)
                self.assertEqual(result["counts"], {"RECEIVED_BY_QA": len(expected)})
                for row in result["tasks"]:
                    original = expected[row["identity"]["run_id"]]
                    qa = row["qa_receipt"]
                    prepared_task = qa_orders[row["identity"]["run_id"]]
                    qa_order = row["qa_work_order"]
                    standard = row["qa_standard"]
                    self.assertEqual(standard, by_run[row["identity"]["run_id"]])
                    self.assertEqual(standard["qa_order_sha256"], qa_order["record_sha256"])
                    self.assertEqual(standard["identity"], original["identity"])
                    self.assertEqual(standard["output_sha256"], original["output_sha256"])
                    line, slot = row["identity"]["module"], row["identity"]["slot"]
                    self.assertEqual(standard["profile"]["name"], line + "_QA_PROFILE")
                    self.assertEqual(standard["profile"]["expected_slots"], [slot])
                    self.assertEqual(standard["profile"]["expected_size"], [4, 4] if line == "SKU" else [5, 5])
                    self.assertEqual(standard["geometry_source"], {"MAIN": "MAIN_FROZEN_OUTPUT", "CAROUSEL": "DECLARED_RUN_PLAN",
                                                                  "SKU": "SKU_TEMPLATE_CANVAS"}[line])
                    self.assertEqual(standard["profile"]["min_dpi"], {"MAIN": 300, "CAROUSEL": 96, "SKU": None}[line])
                    self.assertEqual(standard["profile"]["modes"]["dpi"], "optional" if line == "SKU" else "required")
                    self.assertEqual(standard["profile"]["modes"]["product_details"], "required" if slot == "CAR-04" else "optional")
                    self.assertEqual(standard["pc04"]["task_type"], TASK_TYPES[slot])
                    expected_locks = {"MAIN": ["LOCK-01", "LOCK-02", "LOCK-03", "LOCK-04"],
                                      "MATERIAL_FEATURE": ["LOCK-01", "LOCK-02", "LOCK-03"],
                                      "COLOR_DISPLAY": ["LOCK-01", "LOCK-04"],
                                      "STRUCTURE_MATERIAL_COLOR": ["LOCK-01", "LOCK-02", "LOCK-03", "LOCK-04"],
                                      "STRUCTURE_MATERIAL": ["LOCK-01", "LOCK-02", "LOCK-03"],
                                      "SKU_SINGLE": ["LOCK-01", "LOCK-05"], "SKU_PAIR": ["LOCK-01", "LOCK-05"]}
                    self.assertEqual(standard["pc04"]["required_locks"], expected_locks[TASK_TYPES[slot]])
                    report = json.loads(Path(qa["qa_report"]).read_bytes())
                    dpi = next(rule for rule in report["assets"][0]["rule_results"] if rule["rule_id"] == "dpi")
                    self.assertEqual(dpi["status"], "NOT_CHECKED" if line == "SKU" else "BLOCKED")
                    self.assertEqual(qa_order, prepared_task["qa_work_order"])
                    self.assertEqual(Path(row["qa_order_path"]).read_bytes(), canonical(qa_order))
                    self.assertEqual(qa_order["identity"], original["identity"])
                    self.assertEqual(qa_order["parent_order_id"], order["order_id"])
                    self.assertEqual(qa_order["source"]["execution_record_sha256"], original["record_sha256"])
                    self.assertEqual(qa_order["source"]["execution_receipt_sha256"], original["execution_receipt_sha256"])
                    self.assertEqual(qa_order["source"]["output_sha256"], original["output_sha256"])
                    self.assertEqual(Path(row["qa_order_path"]).parent.name, original["identity"]["module"])
                    self.assertEqual(row["identity"], original["identity"])
                    self.assertEqual(row["execution_record_sha256"], original["record_sha256"])
                    self.assertEqual(qa["output_sha256"], original["output_sha256"])
                    self.assertEqual(qa["identity"], original["identity"])
                    self.assertFalse(qa["qa_passed"] or qa["delivery_authorized"] or qa["production_ready"])
                    self.assertTrue(Path(qa["qa_report"]).is_relative_to(library))
                    self.assertTrue(Path(qa["quality_report"]).is_file())
                return len(expected), {row["identity"]["run_id"] for row in result["tasks"]}, {row["qa_work_order"]["qa_order_id"] for row in result["tasks"]}

            with ThreadPoolExecutor(max_workers=3) as pool:
                completed = list(pool.map(run, groups))
            self.assertEqual(sum(count for count, _, _ in completed), 28)
            self.assertEqual(len(set().union(*(runs for _, runs, _ in completed))), 28)
            self.assertEqual(len(set().union(*(qa_orders for _, _, qa_orders in completed))), 28)

    def test_incomplete_wrong_run_and_geometry_are_isolated_with_cli(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, LINES)
            other, other_pins = setup_orders(root, ("MAIN",))
            library = quality_root(root)
            ready = {}
            for child in order["child_orders"]:
                task = child["tasks"][0]
                _, _, completed = execute_task(order, pins, child, task, root)
                ready[child["order"]["production_line"]] = completed
            foreign = other["child_orders"][0]["tasks"][0]["identity"]["run_id"]
            with self.assertRaisesRegex(ValueError, "DAILY_QUALITY_UNKNOWN_RUN"):
                submit_codex_order_quality(**pins, quality_root=library, run_ids=[foreign])
            scene_child = other["child_orders"][0]
            scene_args, _ = capture(other, other_pins, root, scene_child, scene_child["tasks"][0], scene=True)
            submit_codex_execution_receipt(**other_pins, **scene_args)
            scene = submit_codex_order_quality(**other_pins, quality_root=library)
            self.assertEqual(scene["counts"], {"WAITING_EXECUTION_RECEIPT": 1})
            self.assertEqual(scene["tasks"][0]["execution_status"], "SCENE_RECEIPT_VERIFIED")
            self.assertNotIn("qa_work_order", scene["tasks"][0])
            sizes = planned_sizes(order)
            sku_run = ready["SKU"]["identity"]["run_id"]
            sizes[sku_run] = [5, 5]
            result = submit_codex_order_quality(**pins, quality_root=library, planned_sizes_by_run=sizes)
            self.assertEqual(result["counts"], {"RECEIVED_BY_QA": 2, "WAITING_EXECUTION_RECEIPT": 4, "QA_ENTRY_BLOCKED": 1})
            failed = next(row for row in result["tasks"] if row["status"] == "QA_ENTRY_BLOCKED")
            self.assertEqual(failed["identity"]["run_id"], sku_run)
            self.assertIn("DAILY_QUALITY_PLAN_MISMATCH", failed["error"]["message"])
            # The existing receipt CLI is the normal entry, with an exact selected Run.
            command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(CLI), "qa",
                       "--order", str(pins["order_path"]), "--order-sha256", pins["order_sha256"],
                       "--style", str(pins["style_path"]), "--style-sha256", pins["style_sha256"],
                       "--quality-root", str(library), "--run-id", sku_run]
            response = subprocess.run(command, capture_output=True, text=True, timeout=75)
            self.assertEqual(response.returncode, 0, response.stderr)
            report = json.loads(response.stdout)
            self.assertEqual(report["counts"], {"RECEIVED_BY_QA": 1})
            self.assertEqual(report["tasks"][0]["identity"], ready["SKU"]["identity"])
            self.assertFalse(report["tasks"][0]["qa_passed"])
            # A corrupted ledger image must never be submitted to QA, while a
            # completed sibling can still use its independently frozen canvas.
            carousel_run = ready["CAROUSEL"]["identity"]["run_id"]
            summary = summarize_codex_order_receipts(**pins)
            carousel = next(row for child in summary["child_orders"] for row in child["tasks"]
                            if row["identity"]["run_id"] == carousel_run)
            Path(carousel["image_path"]).write_bytes(png_bytes("black"))
            after = submit_codex_order_quality(**pins, quality_root=library, run_ids=[carousel_run, sku_run],
                                                planned_sizes_by_run={carousel_run: [5, 5]})
            self.assertEqual(after["counts"], {"QA_ENTRY_BLOCKED": 1, "RECEIVED_BY_QA": 1})
            rejected = next(row for row in after["tasks"] if row["status"] == "QA_ENTRY_BLOCKED")
            self.assertEqual(rejected["identity"]["run_id"], carousel_run)
            self.assertNotIn("qa_receipt", rejected)
            self.assertNotIn("qa_work_order", rejected)

    def test_same_run_concurrent_creation_and_tampered_work_order_are_isolated(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, LINES)
            other, other_pins = setup_orders(root, ("SKU",))
            library = quality_root(root)
            for parent, parent_pins in ((order, pins), (other, other_pins)):
                for child in parent["child_orders"]:
                    if child["order"]["production_line"] == "CAROUSEL":
                        continue
                    execute_task(parent, parent_pins, child, child["tasks"][0], root)
            with ThreadPoolExecutor(max_workers=4) as pool:
                batches = list(pool.map(lambda config: create_codex_qa_work_orders(**config), [pins, pins, pins, other_pins]))
            self.assertEqual(batches[0], batches[1])
            self.assertEqual(batches[0], batches[2])
            first_ready = [task for task in batches[0]["tasks"] if task["status"] == "WAITING_QA"]
            other_ready = [task for task in batches[3]["tasks"] if task["status"] == "WAITING_QA"]
            self.assertEqual(len(first_ready), 2)
            self.assertEqual(len(other_ready), 1)
            self.assertEqual(len(list((root / "qa-work-orders").glob("*/*.json"))), 3)
            sku = next(task for task in first_ready if task["identity"]["module"] == "SKU")
            main = next(task for task in first_ready if task["identity"]["module"] == "MAIN")
            foreign = other_ready[0]
            self.assertEqual(sku["identity"]["sku_id"], foreign["identity"]["sku_id"])
            self.assertEqual(sku["identity"]["slot"], foreign["identity"]["slot"])
            self.assertNotEqual(sku["qa_work_order"]["qa_order_id"], foreign["qa_work_order"]["qa_order_id"])
            with self.assertRaisesRegex(ValueError, "DAILY_QUALITY_UNKNOWN_RUN"):
                create_codex_qa_work_orders(**pins, run_ids=[foreign["identity"]["run_id"]])
            path = Path(sku["qa_order_path"])
            altered = dict(sku["qa_work_order"], identity=foreign["identity"])
            altered["record_sha256"] = digest({key: value for key, value in altered.items() if key != "record_sha256"})
            path.write_bytes(canonical(altered))
            selected = [main["identity"]["run_id"], sku["identity"]["run_id"]]
            result = submit_codex_order_quality(**pins, quality_root=library, run_ids=selected,
                planned_sizes_by_run={main["identity"]["run_id"]: [5, 5]})
            self.assertEqual(result["counts"], {"RECEIVED_BY_QA": 1, "QA_ENTRY_BLOCKED": 1})
            blocked = next(task for task in result["tasks"] if task["status"] == "QA_ENTRY_BLOCKED")
            self.assertEqual(blocked["identity"], sku["identity"])
            self.assertEqual(blocked["error"]["code"], "QA_WORK_ORDER_CONFLICT")
            self.assertEqual(Path(foreign["qa_order_path"]).read_bytes(), canonical(foreign["qa_work_order"]))
            # The independent creation command can reopen a single original Run.
            command = [sys.executable, str(CLI), "qa-orders", "--order", str(other_pins["order_path"]),
                       "--order-sha256", other_pins["order_sha256"], "--style", str(other_pins["style_path"]),
                       "--style-sha256", other_pins["style_sha256"], "--run-id", foreign["identity"]["run_id"]]
            response = subprocess.run(command, capture_output=True, text=True, timeout=75)
            self.assertEqual(response.returncode, 0, response.stderr)
            self.assertEqual(json.loads(response.stdout)["tasks"][0], foreign)


if __name__ == "__main__":
    unittest.main()
