"""Contract and process-isolation checks for the candidate intake."""

from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
import unittest

from ecommerce_visual.entrypoints.codex_order_intake import normalize_codex_order
from ecommerce_visual.production.candidates.mcs_identity import TaskError


LINES = ("MAIN", "CAROUSEL", "SKU")
CLI = Path(__file__).resolve().parents[2] / "src/ecommerce_visual/entrypoints/cli/codex_order_intake.py"
CLI_COMMAND = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(CLI)]


def request(product, lines):
    return {"product_id": product, "orders": [
        {"production_line": line, "requirements": "Request for " + line}
        for line in lines]}


class CodexOrderIntakeTests(unittest.TestCase):
    def test_all_seven_line_combinations(self):
        for count in range(1, 4):
            for lines in combinations(LINES, count):
                with self.subTest(lines=lines):
                    value = request("HX57", lines)
                    result = normalize_codex_order(value)
                    self.assertEqual(result["orders"], value["orders"])
                    self.assertFalse(result["generation_authorized"])
                    self.assertFalse(result["production_authorized"])

    def test_line_specific_inputs_do_not_leak_or_mutate(self):
        value = request("HX57", LINES)
        value["orders"][2]["sku_ids"] = ["SKU-A", "SKU-B"]
        result = normalize_codex_order(value)
        self.assertNotIn("sku_ids", result["orders"][0])
        self.assertNotIn("sku_ids", result["orders"][1])
        result["orders"][2]["sku_ids"].append("SKU-C")
        self.assertEqual(value["orders"][2]["sku_ids"], ["SKU-A", "SKU-B"])
        self.assertEqual(normalize_codex_order(value)["orders"], value["orders"])

    def test_rejects_invalid_or_cross_line_requests(self):
        invalid = [request("", LINES), request("HX57", ()), request("HX57", ("DETAIL",)),
                   request("HX57", ("MAIN", "MAIN")),
                   {"product_id": "HX57", "orders": [{"production_line": "MAIN", "sku_ids": ["SKU-A"]}]},
                   {"product_id": "HX57", "orders": [{"production_line": "SKU", "sku_ids": ["SKU-A", "SKU-A"]}]},
                   {"product_id": "HX57", "orders": [{"production_line": "SKU", "sku_ids": []}]},
                   {"product_id": "HX57", "orders": [{"production_line": "SKU", "sku_ids": "SKU-A"}]},
                   {"product_id": "HX57", "orders": [{"production_line": "MAIN", "run_id": "other-run"}]}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(TaskError):
                normalize_codex_order(value)

    def test_concurrent_cli_processes_return_without_cross_talk(self):
        jobs = [request(product, lines) for product in ("HX57", "HX28")
                for count in range(1, 4) for lines in combinations(LINES, count)]

        def invoke(value):
            completed = subprocess.run(CLI_COMMAND, input=json.dumps(value),
                                       capture_output=True, text=True, timeout=10, check=True)
            return json.loads(completed.stdout)

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(invoke, jobs))
        for value, result in zip(jobs, results, strict=True):
            self.assertEqual(result, normalize_codex_order(value))

    def test_cli_rejects_duplicate_json_keys(self):
        completed = subprocess.run(CLI_COMMAND,
                                   input='{"product_id":"HX57","product_id":"HX28","orders":[]}',
                                   capture_output=True, text=True, timeout=10)
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(json.loads(completed.stderr)["status"], "REJECTED")


if __name__ == "__main__":
    unittest.main()
