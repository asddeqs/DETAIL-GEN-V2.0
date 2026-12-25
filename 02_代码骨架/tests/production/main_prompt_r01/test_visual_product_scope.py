"""Offline product-only visual integration and unchanged SKU ledger constraints."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import sys
from unittest import TestCase

import sample

sys.path.insert(0, str(sample.OUT / "ASSET_DISPATCHER_MAIN_M03_M07_R04"))
import test_main_style as existing

from ecommerce_visual.production.main.prompt_r01 import upstream
from ecommerce_visual.production.main.prompt_r01.registry import Blocked, digest
from ecommerce_visual.production.main.prompt_r01.visual_product_scope import snapshot
from ecommerce_visual.product_constraints.evidence import na
import binding_rules
import profile_rules


class MainProductScopeTests(TestCase):
    def product_only(self):
        task, args, _ = existing.fixture_for("HX28")
        product = args["product"]
        # The existing HX28 fixture has a deliberately artificial SKU. Remove its
        # SKU-derived values for this product-only synthetic test.
        for key in ("sku_spec", "size", "package_quantity"):
            product["verified_facts"].pop(key, None)
            product["fact_states"].pop(key, None)
        self.reseal(product)
        return task, args

    @staticmethod
    def reseal(product):
        product["snapshot_sha256"] = digest({
            key: value for key, value in product.items() if key != "snapshot_sha256"
        })

    def snapshot_args(self, args):
        task, context = args["task"], args["context"]
        brief, style, _ = upstream._dispatcher_style(
            task, context, args["brief"], args["style_bytes"],
            args["dispatcher"], args["selection"], args["rehearsal"])
        request = upstream._bind_style_visual_request(
            task, args["assets"], brief, args["visual_request"], style, args["tick"])
        return context, args["product"], request, style, args["tick"]

    def test_hx28_visual_ledger_and_m02_without_sku(self):
        task, args = self.product_only()
        original = deepcopy(args["product"])
        visual, ledger = snapshot(*self.snapshot_args(args))
        facts = ledger.read()["facts"]
        for field in ("size", "sku_spec", "package_quantity"):
            self.assertTrue(na(facts[field]))
            self.assertNotIn(field, args["product"]["verified_facts"])
        self.assertEqual(facts["source_ref"], original["snapshot_sha256"])
        self.assertEqual(visual["product_snapshot_sha256"], original["snapshot_sha256"])
        self.assertEqual(args["product"], original)
        # The preserved ledger forbids two live heads for the same scope.
        with self.assertRaisesRegex(ValueError, "AMBIGUOUS_CURRENT"):
            upstream.bind_preview(**args)
        del ledger
        source = upstream.bind_preview(**args)
        self.assertEqual(source.read(task)["inputs"]["M02"]["product"]["master"], original)
        self.assertEqual(source.read(task)["inputs"]["M07"]["visual"]["snapshot"]["production_status"], "BLOCKED")

    def test_product_only_and_explicit_sku_run_concurrently(self):
        _, a = self.product_only()
        _, b, _ = existing.fixture_for("HX57")
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(snapshot, *self.snapshot_args(a))
            second = pool.submit(snapshot, *self.snapshot_args(b))
            va, la = first.result()
            vb, lb = second.result()
        self.assertEqual(va["product_id"], "HX28")
        self.assertEqual(vb["product_id"], "HX57")
        self.assertTrue(na(la.read()["facts"]["sku_spec"]))
        self.assertEqual(lb.read()["facts"]["sku_spec"], b["context"]["sku"])
        self.assertNotEqual(va["product_snapshot_sha256"], vb["product_snapshot_sha256"])
        with self.assertRaisesRegex(Blocked, "PRODUCT_SCOPE"):
            snapshot(a["context"], b["product"], *self.snapshot_args(a)[2:])

    def test_foreign_sku_missing_material_and_changed_snapshot_block(self):
        _, args = self.product_only()
        context, original, request, style, tick = self.snapshot_args(args)
        foreign = deepcopy(original)
        foreign["verified_facts"]["sku_spec"] = "FOREIGN-SKU"
        self.reseal(foreign)
        with self.assertRaisesRegex(Blocked, "SKU_EVIDENCE"):
            snapshot(context, foreign, request, style, tick)
        missing = deepcopy(original)
        del missing["verified_facts"]["materials"]
        self.reseal(missing)
        with self.assertRaisesRegex(Blocked, "MISSING_FACT materials"):
            snapshot(context, missing, request, style, tick)
        changed = deepcopy(original)
        changed["verified_facts"]["color"] = "changed"
        with self.assertRaisesRegex(Blocked, "PRODUCT_DRIFT"):
            snapshot(context, changed, request, style, tick)
        with self.assertRaisesRegex(Blocked, "PRODUCT_SCOPE"):
            snapshot(dict(context, run_id="FOREIGN-RUN"), original, request, style, tick)
        with self.assertRaisesRegex(ValueError, "REFERENCE_SCOPE"):
            snapshot(context, original, request, b"changed-style", tick)

    def test_native_sku_ledger_still_requires_matching_specification(self):
        fixture = profile_rules.line_case("SKU")
        facts = fixture["facts"]
        ledger = binding_rules.Ledger(fixture["scope"], fixture["parameters"], facts=facts)
        self.assertEqual(ledger.read()["facts"]["sku_spec"], fixture["scope"]["sku_id"])
        for wrong in (None, "FOREIGN-SKU", {"status": "NOT_APPLICABLE", "basis": "MAIN only"}):
            with self.assertRaisesRegex(ValueError, "FACT_BINDING"):
                binding_rules.Ledger(fixture["scope"], fixture["parameters"],
                                     facts=dict(facts, sku_spec=wrong))
        missing = dict(facts)
        del missing["package_quantity"]
        with self.assertRaisesRegex(ValueError, "FACT_BINDING"):
            binding_rules.Ledger(fixture["scope"], fixture["parameters"], facts=missing)
