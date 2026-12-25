"""Offline M02 contract tests with synthetic facts, never production approval."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest import TestCase

from ecommerce_visual.production.main.prompt_r01.registry import Blocked, digest, invoke


class ProductOnlyM02Tests(TestCase):
    def packet(self, product_id="HX28", sku_id=None):
        task = dict(product_id=product_id, task_id="TEST-" + product_id,
                    image_slot_id="MAIN-01", scenario="ordinary",
                    purpose="Synthetic test only", width=800, height=800, ratio="1:1")
        facts = dict(structure="fixture structure", materials="fixture material",
                     appearance="fixture appearance", color="fixture color",
                     proportion="fixture proportion", logo_position="fixture logo",
                     key_structures=["fixture part"])
        if sku_id is not None:
            task["sku_id"] = sku_id
            facts["sku_spec"] = sku_id
        master = dict(product_id=product_id, task_id=task["task_id"],
                      run_id="RUN-" + product_id, production_line="MAIN",
                      image_slot_id="MAIN-01", verified_facts=facts,
                      fact_states=dict.fromkeys(facts, "VERIFIED"),
                      unresolved_fields=[], validation_status="VERIFIED_SYNTHETIC",
                      production_status="BLOCKED", source_sha256=digest(product_id),
                      fact_sources={"scope": "SYNTHETIC_TEST_ONLY"})
        return task, dict(product=dict(master=master, assets={"fixture": digest("fixture")},
                                       gate="SIMULATED_CONSTRAINTS_NOT_PC01_PC02"))

    def run_m02(self, task, packet):
        master = packet["product"]["master"]
        master["snapshot_sha256"] = digest({key: value for key, value in master.items()
                                             if key != "snapshot_sha256"})
        return invoke("M02", packet, {"M01": invoke("M01", task, {})})

    def test_product_only_accepts_absent_and_explicit_null_sku(self):
        task, packet = self.packet()
        original = self.run_m02(task, packet)
        self.assertNotIn("sku_spec", original["facts"])
        master = packet["product"]["master"]
        master["verified_facts"]["sku_spec"] = None
        master["fact_states"]["sku_spec"] = "VERIFIED"
        result = self.run_m02(task, packet)
        self.assertEqual(result["facts"], original["facts"])
        self.assertNotIn("sku_spec", result["evidence"]["fact_hashes"])
        self.assertIsNone(master["verified_facts"]["sku_spec"])

    def test_explicit_sku_retains_exact_match(self):
        task, packet = self.packet(sku_id="TEST-SKU")
        self.assertEqual(self.run_m02(task, packet)["facts"]["sku_spec"], "TEST-SKU")
        for wrong in (None, "OTHER-SKU"):
            packet["product"]["master"]["verified_facts"]["sku_spec"] = wrong
            with self.assertRaisesRegex(Blocked, "SKU_EVIDENCE"):
                self.run_m02(task, packet)

    def test_product_only_rejects_foreign_sku(self):
        task, packet = self.packet()
        packet["product"]["master"]["verified_facts"]["sku_spec"] = "OLD-SKU"
        with self.assertRaisesRegex(Blocked, "SKU_EVIDENCE"):
            self.run_m02(task, packet)

    def test_missing_product_fact_and_evidence_still_block(self):
        task, packet = self.packet()
        for missing in ("materials", "proportion"):
            candidate = deepcopy(packet)
            del candidate["product"]["master"]["verified_facts"][missing]
            with self.assertRaisesRegex(Blocked, "MISSING_FACT"):
                self.run_m02(task, candidate)
        for missing in ("assets", "gate"):
            candidate = deepcopy(packet)
            candidate["product"][missing] = None
            with self.assertRaisesRegex(Blocked, "SKU_EVIDENCE"):
                self.run_m02(task, candidate)

    def test_parallel_product_orders_and_foreign_master(self):
        first = self.packet()
        second = self.packet("TEST-OTHER", "TEST-SKU")
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(self.run_m02, *first)
            b = pool.submit(self.run_m02, *second)
            self.assertEqual(a.result()["evidence"]["run_id"], "RUN-HX28")
            self.assertEqual(b.result()["facts"]["sku_spec"], "TEST-SKU")
        with self.assertRaisesRegex(Blocked, "PRODUCT_SCOPE"):
            self.run_m02(first[0], second[1])

    def test_changed_snapshot_rejected(self):
        task, packet = self.packet()
        self.run_m02(task, packet)
        packet["product"]["master"]["verified_facts"]["color"] = "changed"
        with self.assertRaisesRegex(Blocked, "PRODUCT_DRIFT"):
            invoke("M02", packet, {"M01": invoke("M01", task, {})})
