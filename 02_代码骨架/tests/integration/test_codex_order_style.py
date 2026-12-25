"""Style inheritance with the actual HX57 MAIN R04 and catalog references."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_codex_order_product_query import ROOT, LINES, request
from test_codex_work_orders import invoke as create_order
from ecommerce_visual.production.candidates.carousel_batch import prepare_carousel_batch
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings, SkuStyleAssignment


CATALOG = ROOT / "01_项目骨架/04_风格与视觉知识库/catalog.style.r02.json"
CATALOG_PIN = "fa5c7f8b0524fb32f6ec2ff5eac06c093ca213fb39f927cc8f000a8262690b04"
MAIN_ROOT = ROOT / "03_交付产物/MAIN_M07_STYLE_RENDER_R01/HX57_M07_REVIEW_BINDING_R01"
REVIEW = MAIN_ROOT / "review-task.json"
REVIEW_PIN = "504cd3ac31cb6b0333bdd9058f7529ef64652b2cc97898a826f9682be73ceb32"
M07 = MAIN_ROOT / "HX57-MAIN01-R04-STYLE-F1BBBFC4426A/m07-output.json"
CLI = ROOT / "02_代码骨架/src/ecommerce_visual/entrypoints/cli/codex_order_style.py"
PALETTE = dict(color_system="中性", primary_colors=["浅灰"], secondary_colors=["白色"])


def bind(order, root, *, main=True, check=True, m07=M07):
    path = root / (order["order_id"] + ".json")
    command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(CLI), "--order", str(path),
               "--order-sha256", sha256(path.read_bytes()).hexdigest(), "--catalog", str(CATALOG),
               "--catalog-sha256", CATALOG_PIN]
    if main:
        command += ["--main-review", str(REVIEW), "--main-review-sha256", REVIEW_PIN, "--main-m07", str(m07)]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=90, check=check)
    return json.loads(completed.stdout) if check else completed


class CodexOrderStyleTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def test_seven_combinations_inherit_exact_main_style_independently(self):
        jobs = [request("HX57", lines) for count in range(1, 4) for lines in combinations(LINES, count)]

        def run(value):
            order = create_order(value, self.root)
            return order, bind(order, self.root)

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(run, jobs))
        for order, result in results:
            self.assertEqual(result["status"], "STYLE_REFERENCES_MATCHED")
            self.assertEqual(result["color_style"]["palette"], PALETTE)
            self.assertEqual(result["color_style"]["style_reference"]["version"], "R04")
            self.assertFalse(result["production_authorized"])
            self.assertFalse(result["generation_authorized"])
            for original, child in zip(order["child_orders"], result["child_orders"], strict=True):
                self.assertEqual(child["child_order_id"], original["child_order_id"])
                self.assertEqual(child["status"], "STYLE_REFERENCE_MATCHED")
                for source, task in zip(original["tasks"], child["tasks"], strict=True):
                    self.assertEqual(task["identity"], source["identity"])
                    self.assertEqual(task["color_style"], result["color_style"])
                    self.assertEqual(task["style_requirement"]["uses"], ["tone"])
                    self.assertIn(task["style_use_status"], ("REVIEW_REQUIRED", "OFFLINE_SCOPE_MATCH"))
                    if child["production_line"] in ("MAIN", "CAROUSEL"):
                        self.assertEqual(task["style_use_status"], "REVIEW_REQUIRED")
                        self.assertIsNone(task["style_approval_ref"])
                    self.assertNotIn("shooting", task["color_style"])
                if child["production_line"] == "CAROUSEL":
                    identities = [TaskIdentity(**row["identity"]) for row in child["tasks"]]
                    inputs = {identity.slot: {"shooting": {"iso": 100 * index}}
                              for index, identity in enumerate(identities, 1)}
                    batch = prepare_carousel_batch(product_id="HX57", identities=identities, inputs_by_slot=inputs,
                        style_reference=result["color_style"]["style_reference"], color_style=result["color_style"])
                    self.assertEqual([task.read()["inputs"]["shooting"]["iso"] for task in batch.tasks], [100, 200, 300, 400])
                if child["production_line"] == "SKU":
                    identities = [TaskIdentity(**row["identity"]) for row in child["tasks"]]
                    styles = {identity.run_id: SkuStyleAssignment(**row["color_style"]["style_reference"],
                              production_lines=("SKU",)) for identity, row in zip(identities, child["tasks"], strict=True)}
                    bindings = SkuRunBindings(identities, styles=styles)
                    for identity in identities:
                        self.assertEqual(bindings.style_for(identity).reference(), result["color_style"]["style_reference"])

    def test_pending_style_and_cross_product_source(self):
        order = create_order(request("HX28", ("MAIN", "CAROUSEL", "SKU")), self.root)
        pending = bind(order, self.root, main=False)
        self.assertEqual(pending["status"], "REQUIRES_ATTENTION")
        self.assertTrue(all(child["status"] == "WAITING_MAIN_STYLE_CONFIRMATION" for child in pending["child_orders"]))
        rejected = bind(order, self.root, check=False)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(json.loads(rejected.stderr)["code"], "CODEX_MAIN_STYLE_SCOPE")

    def test_changed_m07_and_repeat_binding(self):
        order = create_order(request("HX57", ("CAROUSEL",)), self.root)
        modified = self.root / "changed-m07.json"
        modified.write_bytes(M07.read_bytes() + b" ")
        rejected = bind(order, self.root, check=False, m07=modified)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(json.loads(rejected.stderr)["code"], "CODEX_STYLE_SOURCE_CHANGED")
        first = bind(order, self.root)
        self.assertEqual(bind(order, self.root), first)
        self.assertEqual(len(list(self.root.glob("STYLE-*.json"))), 1)

    def test_one_line_style_failure_does_not_block_other_lines(self):
        from ecommerce_visual.entrypoints.codex_order_style import bind_codex_order_style
        from ecommerce_visual.entrypoints.style_query import query_style, StyleQueryError

        order = create_order(request("HX57", LINES), self.root)
        path = self.root / (order["order_id"] + ".json")

        def fail_one_line(**kwargs):
            if kwargs["task_context"]["production_line"] == "SKU":
                raise StyleQueryError("STYLE_NO_MATCH", "Injected SKU-only failure")
            return query_style(**kwargs)

        with patch("ecommerce_visual.entrypoints.codex_order_style.query_style", side_effect=fail_one_line):
            result = bind_codex_order_style(order_path=path, order_sha256=sha256(path.read_bytes()).hexdigest(),
                catalog_path=CATALOG, catalog_sha256=CATALOG_PIN, main_review_path=REVIEW,
                main_review_sha256=REVIEW_PIN, main_m07_path=M07)
        self.assertEqual([child["status"] for child in result["child_orders"]],
                         ["STYLE_REFERENCE_MATCHED", "STYLE_REFERENCE_MATCHED", "BLOCKED"])
        self.assertEqual(result["status"], "REQUIRES_ATTENTION")


if __name__ == "__main__":
    unittest.main()
