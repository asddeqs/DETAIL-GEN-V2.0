"""Offline composition of reviewed product facts, the CORE product port, and M02."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import sample
from ecommerce_visual.entrypoints.main_product_facts import (
    REQUIRED_FACTS, REVIEW_VERSION, prepare_main_product_facts,
)
from ecommerce_visual.production.main.prompt_r01 import upstream
from ecommerce_visual.production.main.prompt_r01.registry import Blocked, digest, invoke


class MainProductFactsIntegrationTests(TestCase):
    def setUp(self):
        fixture = sample.SKUAuthorityTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.build([{"id": "P", "payload": sample.MASTER}])
        self.task = {"task_id": "SYN-FACTS-MAIN", "run_id": "SYN-FACTS-RUN", "product_id": "P",
                     "production_line": "MAIN", "image_slot_id": "MAIN-01", "sku_id": "S1"}
        scope = {key: self.task[key] for key in ("task_id", "run_id")}
        sku = fixture.sku_source(records=[{"product_id": "P", "sku_id": "S1", "color": sample.MASTER["color"],
                                          "task_scope": scope}])
        self.repository = fixture.repo(sku_source=sku)
        self.fixture = fixture
        self.master = self.repository.get("P", expected_snapshot_id=self.repository.snapshot_id)["product"]
        self.sku = self.repository.resolve_sku("P", "S1", expected_snapshot_id=self.repository.snapshot_id,
                                               task_scope=scope)
        self.values = sample.MASTER | {"sku_spec": "S1", "size": self.sku["size_or_spec"],
                                       "package_quantity": self.sku["packaging"]}
        self.review = {
            "version": REVIEW_VERSION, "mode": "SYNTHETIC_TEST_ONLY", "status": "APPROVED",
            "task": dict(self.task),
            "product_source": {"repository_snapshot_id": self.repository.snapshot_id,
                               "master_ref": self.master["master_ref"]},
            "facts": {key: {"status": "VERIFIED", "value": self.values[key]} for key in REQUIRED_FACTS},
        }

    def prepare(self, review):
        review_ref = self.fixture.ref("main_review.json", review, REVIEW_VERSION) if review else None
        return prepare_main_product_facts(
            task=self.task, repository=self.repository, expected_snapshot_id=self.repository.snapshot_id,
            review_ref=review_ref, synthetic_review_pins=frozenset({review_ref}) if review_ref else frozenset(),
            review_device_binding=self.fixture.binding,
        )

    def core_master(self, prepared):
        if prepared["status"] != "PRODUCT_FACTS_READY_TEST_ONLY":
            return None
        # Fixture evidence for the additional fields required by the existing CORE port.
        extras = ("component_colors", "function", "package_quantity", "size")
        fact_digests = {key: digest(self.values[key]) for key in extras}
        fact_digests.update({key: digest(entry["value"]) for key, entry in prepared["facts"].items()})
        source = prepared["product_source"]
        context = (prepared["task"] | {"mode": "SYNTHETIC_ONLY", "product_version": source["master_ref"]["version"],
                                       "sku": prepared["task"]["sku_id"]})
        request = {"requested_task_id": context["task_id"], "product_id": context["product_id"],
                   "product_version": context["product_version"], "requested_scope": "PRODUCT_FACTS",
                   "production_line": "MAIN"}
        evidence = {"mode": context["mode"], "snapshot_id": source["repository_snapshot_id"],
                    "source_sha256": source["master_ref"]["sha256"],
                    "sku_sha256": self.sku["source"]["sha256"], "facts": fact_digests}
        return upstream.verified_master(context, self.repository, request, evidence)

    def invoke_m02(self, master):
        task = {key: self.task[key] for key in ("task_id", "product_id", "sku_id", "image_slot_id")}
        task.update(scenario="ordinary", purpose="offline integration", width=800, height=1000, ratio="4:5")
        task_result = invoke("M01", task, {})
        return invoke("M02", {"product": {"master": master, "assets": sample.ASSETS,
                                         "gate": "SIMULATED_CONSTRAINTS_NOT_PC01_PC02"}},
                      {"M01": task_result})

    def test_reviewed_product_reaches_m02_with_same_facts_and_identity(self):
        prepared = self.prepare(self.review)
        master = self.core_master(prepared)
        self.assertIsNotNone(master, prepared)
        result = self.invoke_m02(master)
        self.assertEqual(result["evidence"]["snapshot"], master["snapshot_sha256"])
        self.assertEqual(result["evidence"]["run_id"], self.task["run_id"])
        self.assertEqual(result["evidence"]["master"], self.master["master_ref"]["sha256"])
        for field in REQUIRED_FACTS:
            self.assertEqual(result["facts"][field], self.values[field])
            self.assertEqual(result["evidence"]["fact_hashes"][field], digest(self.values[field]))
        self.assertFalse(prepared["production_authorized"])
        self.assertEqual(master["production_status"], "BLOCKED")

    def test_missing_or_incomplete_review_stops_before_core(self):
        incomplete = deepcopy(self.review)
        del incomplete["facts"]["materials"]
        with patch.object(upstream, "verified_master") as core:
            for review in (None, incomplete):
                prepared = self.prepare(review)
                self.assertEqual(prepared["status"], "BLOCKED")
                self.assertIsNone(self.core_master(prepared))
            core.assert_not_called()

    def test_review_value_conflicting_with_master_stops_at_core(self):
        conflicting = deepcopy(self.review)
        conflicting["facts"]["color"]["value"] = "different color"
        prepared = self.prepare(conflicting)
        self.assertEqual(prepared["status"], "PRODUCT_FACTS_READY_TEST_ONLY")
        with self.assertRaisesRegex(Blocked, "MASTER_UNRESOLVED"):
            self.core_master(prepared)

    def test_master_from_other_task_stops_at_m02(self):
        master = self.core_master(self.prepare(self.review))
        master["task_id"] = "SYN-OTHER"
        master["snapshot_sha256"] = digest({key: value for key, value in master.items()
                                            if key != "snapshot_sha256"})
        with self.assertRaisesRegex(Blocked, "PRODUCT_SCOPE"):
            self.invoke_m02(master)
