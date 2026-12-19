"""Read-only intake integration against the pinned local migration catalog."""

from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "01_项目骨架/13_跨设备与运行环境/公司电脑/device.company.product.local-r05.json"
PIN = "259990a80cbdef95e9b0c99d3ad890d1d4de833b66ec36c99f5a7064105906ec"
CLI = ROOT / "02_代码骨架/src/ecommerce_visual/entrypoints/cli/codex_order_intake.py"
LINES = ("MAIN", "CAROUSEL", "SKU")
SKUS = {"HX57": ["HX57-M-1PC", "HX57-M-2PC"],
        "HX28": ["HX28-BLUE-M-1PC", "HX28-BLUE-M-2PC"]}


def request(product, lines):
    orders = [dict(production_line=line) for line in lines]
    for order in orders:
        if order["production_line"] == "SKU":
            order["sku_ids"] = SKUS[product]
    return dict(product_id=product, orders=orders)


def invoke(value, pin=PIN):
    command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(CLI),
               "--config", str(CONFIG), "--config-sha256", pin]
    result = subprocess.run(command, input=json.dumps(value), capture_output=True,
                            text=True, timeout=90, check=True)
    return json.loads(result.stdout)


class CodexProductIntakeTests(unittest.TestCase):
    def test_independent_and_joint_orders(self):
        jobs = [request(product, lines) for product in SKUS
                for count in range(1, 4) for lines in combinations(LINES, count)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(invoke, jobs))
        for value, result in zip(jobs, results, strict=True):
            with self.subTest(request=value):
                self.assertEqual(result["status"], "PRODUCT_QUERIES_CHECKED")
                self.assertFalse(result["production_authorized"])
                self.assertFalse(result["generation_authorized"])
                self.assertEqual([row["order"] for row in result["query_results"]], value["orders"])
                for row in result["query_results"]:
                    self.assertEqual(row["product_query"]["product_id"], value["product_id"])
                    self.assertIsNone(row["product_query"]["sku"])
                    if row["order"]["production_line"] == "SKU":
                        self.assertEqual(row["status"], "SPECIFICATIONS_CHECKED")
                        facts = [item["sku"] for item in row["selected_skus"]]
                        self.assertEqual([item["sku_id"] for item in facts], SKUS[value["product_id"]])
                        self.assertEqual([item["size_or_spec"] for item in facts], ["M", "M"])
                        self.assertEqual([item["packaging"]["pieces_per_sales_unit"] for item in facts], [1, 2])
                        self.assertTrue(all(item["color"] for item in facts))
                    else:
                        self.assertEqual(row["status"], "PRODUCT_CHECKED")
                        self.assertNotIn("selected_skus", row)

    def test_invalid_sku_does_not_block_other_lines(self):
        value = request("HX57", LINES)
        value["orders"][-1]["sku_ids"] = [SKUS["HX28"][0]]
        result = invoke(value)
        self.assertEqual(result["status"], "REQUIRES_ATTENTION")
        self.assertEqual([row["status"] for row in result["query_results"]],
                         ["PRODUCT_CHECKED", "PRODUCT_CHECKED", "BLOCKED"])

    def test_unspecified_sku_lists_choices_without_guessing(self):
        result = invoke(dict(product_id="HX57", orders=[dict(production_line="SKU")]))
        row = result["query_results"][0]
        self.assertEqual(row["status"], "NEEDS_SKU_SELECTION")
        self.assertEqual(row["selected_skus"], [])
        self.assertTrue(row["specifications"]["matches"])
        self.assertTrue(set(SKUS["HX57"]) <= {item["sku_id"] for item in row["available_skus"]})

    def test_wrong_catalog_pin_blocks_each_requested_line(self):
        result = invoke(request("HX57", LINES), pin="0" * 64)
        self.assertEqual([row["status"] for row in result["query_results"]], ["BLOCKED"] * 3)
        self.assertTrue(all(row["error"]["code"] == "PRODUCT_QUERY_CONFIG_CHANGED" for row in result["query_results"]))


if __name__ == "__main__":
    unittest.main()
