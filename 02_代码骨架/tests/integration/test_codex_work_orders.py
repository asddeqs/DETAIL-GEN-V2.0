"""Create and correlate candidate orders using the real pinned local catalog."""

from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_codex_order_product_query import CLI, CONFIG, PIN, LINES, SKUS, request
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity, validate_batch


def invoke(value, root, intent=None, *, check=True):
    command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(CLI),
               "--config", str(CONFIG), "--config-sha256", PIN, "--work-root", str(root)]
    if intent is not None:
        command.extend(["--intent-id", intent])
    completed = subprocess.run(command, input=json.dumps(value), capture_output=True,
                               text=True, timeout=90, check=check)
    return json.loads(completed.stdout) if check else completed


class CodexWorkOrderTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def test_all_seven_combinations_for_two_products_and_fresh_identities(self):
        jobs = [request(product, lines) for product in SKUS
                for count in range(1, 4) for lines in combinations(LINES, count)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lambda value: invoke(value, self.root), jobs))
        parent_ids, child_ids, task_ids, run_ids = set(), set(), set(), set()
        for value, result in zip(jobs, results, strict=True):
            with self.subTest(request=value):
                self.assertEqual(result["status"], "WAITING_PREFLIGHT")
                self.assertFalse(result["generation_authorized"])
                self.assertFalse(result["production_authorized"])
                self.assertNotIn(result["order_id"], parent_ids)
                parent_ids.add(result["order_id"])
                stored = json.loads((self.root / (result["order_id"] + ".json")).read_bytes())
                self.assertEqual(stored, result)
                self.assertEqual([child["order"] for child in result["child_orders"]], value["orders"])
                identities = []
                for child in result["child_orders"]:
                    line = child["order"]["production_line"]
                    self.assertEqual(child["parent_order_id"], result["order_id"])
                    self.assertEqual(child["product_id"], value["product_id"])
                    self.assertNotIn(child["child_order_id"], child_ids)
                    child_ids.add(child["child_order_id"])
                    expected_slots = {"MAIN": ["MAIN-01"], "CAROUSEL": [f"CAR-0{i}" for i in range(1, 5)],
                                      "SKU": ["SKU-01", "SKU-02"]}[line]
                    self.assertEqual([task["identity"]["slot"] for task in child["tasks"]], expected_slots)
                    for task in child["tasks"]:
                        identity = TaskIdentity(**task["identity"])
                        identities.append(identity)
                        self.assertEqual(identity.product_id, value["product_id"])
                        self.assertEqual(identity.module, line)
                        self.assertNotIn(identity.task_id, task_ids)
                        self.assertNotIn(identity.run_id, run_ids)
                        task_ids.add(identity.task_id)
                        run_ids.add(identity.run_id)
                        spec = task["specification_request"]
                        self.assertEqual(spec["run_id"], identity.run_id)
                        self.assertEqual(spec["task_id"], identity.task_id)
                        if line == "SKU":
                            self.assertIn(identity.sku_id, SKUS[value["product_id"]])
                            self.assertEqual(spec["size_or_spec"], "M")
                            self.assertEqual(spec["pieces_per_sales_unit"], int(identity.slot[-2:]))
                        else:
                            self.assertIsNone(identity.sku_id)
                            self.assertNotIn("sku_evidence", task)
                validate_batch(identities)
        self.assertEqual(len(parent_ids), 14)
        self.assertEqual(len(task_ids), 56)
        self.assertEqual(len(list(self.root.glob("*.json"))), 14)
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_same_intent_concurrent_retry_and_conflict(self):
        value = request("HX57", ("MAIN", "CAROUSEL"))
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: invoke(value, self.root, "same-intent"), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(invoke(value, self.root, "same-intent"), results[0])
        bad = invoke(request("HX28", ("MAIN",)), self.root, "same-intent", check=False)
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(json.loads(bad.stderr)["code"], "CODEX_ORDER_INTENT_CONFLICT")
        self.assertEqual(len(list(self.root.glob("*.json"))), 1)
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_invalid_sku_isolated_and_no_unverified_tasks(self):
        value = request("HX57", LINES)
        value["orders"][-1]["sku_ids"] = [SKUS["HX28"][0]]
        result = invoke(value, self.root)
        self.assertEqual(result["status"], "REQUIRES_ATTENTION")
        self.assertEqual([child["status"] for child in result["child_orders"]],
                         ["WAITING_PREFLIGHT", "WAITING_PREFLIGHT", "BLOCKED"])
        self.assertEqual([len(child["tasks"]) for child in result["child_orders"]], [1, 4, 0])

    def test_unspecified_sku_preserves_pending_child(self):
        result = invoke(dict(product_id="HX57", orders=[dict(production_line="SKU")]), self.root)
        child = result["child_orders"][0]
        self.assertEqual(child["status"], "NEEDS_SKU_SELECTION")
        self.assertEqual(child["tasks"], [])
        self.assertTrue(child["available_skus"])

    def test_sku_slot_follows_quantity_and_native_specification_accepts_identity(self):
        from ecommerce_visual.entrypoints.specification_work_order import prepare_specification_work_order

        value = request("HX57", ("SKU",))
        value["orders"][0]["sku_ids"] = ["HX57-M-2PC", "HX57-S-1PC", "HX57-M-1PC"]
        result = invoke(value, self.root)
        tasks = result["child_orders"][0]["tasks"]
        self.assertEqual([task["identity"]["slot"] for task in tasks], ["SKU-02", "SKU-01", "SKU-01"])
        self.assertEqual(len({task["identity"]["run_id"] for task in tasks}), 3)
        for task in tasks:
            prepared = prepare_specification_work_order(config_path=CONFIG, config_sha256=PIN,
                work_root=self.root, **task["specification_request"])
            self.assertEqual(prepared["identity"], task["identity"])
            self.assertEqual(prepared["expected_specification"]["pieces_per_sales_unit"],
                             task["specification_request"]["pieces_per_sales_unit"])


if __name__ == "__main__":
    unittest.main()
