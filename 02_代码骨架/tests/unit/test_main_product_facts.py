from copy import deepcopy
from unittest.mock import patch

from ecommerce_visual.entrypoints import main_product_facts
from ecommerce_visual.entrypoints.main_product_facts import REVIEW_VERSION, prepare_main_product_facts
import test_product_repository


class MainProductFactsTests(test_product_repository.ProductFixture):
    def setUp(self):
        super().setUp()
        self.repository = self.repo()
        self.main_task = {"task_id": "SYN-TASK1", "run_id": "SYN-RUN1", "product_id": "P",
                          "production_line": "MAIN", "image_slot_id": "MAIN-01", "sku_id": "S"}
        self.review = {
            "version": REVIEW_VERSION, "mode": "SYNTHETIC_TEST_ONLY", "status": "APPROVED",
            "task": deepcopy(self.main_task),
            "product_source": {"repository_snapshot_id": self.repository.snapshot_id,
                               "master_ref": self.get(self.repository)["product"]["master_ref"]},
            "facts": {field: {"status": "VERIFIED", "value": value} for field, value in {
                "structure": {"upper_band": "double stripe"}, "materials": "textile",
                "appearance": "knit", "color": "black", "proportion": "fixture proportions",
                "logo_position": "no mark", "key_structures": ["upper band"], "sku_spec": "S",
            }.items()},
        }

    def prepare(self, **kwargs):
        options = {"task": self.main_task, "repository": self.repository,
                   "expected_snapshot_id": self.repository.snapshot_id,
                   "review_device_binding": self.binding}
        result = prepare_main_product_facts(**(options | kwargs))
        self.assertFalse(result["production_authorized"])
        return result

    def reviewed(self, **kwargs):
        ref = self.ref("main_review.json", self.review, REVIEW_VERSION)
        return self.prepare(**({"review_ref": ref, "synthetic_review_pins": frozenset({ref})} | kwargs))

    def blocked(self, result, code):
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], code)

    def test_complete_review_preserves_source_and_task(self):
        result = self.reviewed()
        self.assertEqual(result["status"], "PRODUCT_FACTS_READY_TEST_ONLY")
        self.assertEqual(result["task"], self.main_task)
        self.assertEqual(result["product_source"], self.review["product_source"])
        self.assertEqual(result["facts"]["color"], {"value": "black", "evidence_field": "/facts/color"})
        self.assertEqual(result["blockers"], [])

    def test_missing_field_cannot_be_filled_from_raw_master(self):
        del self.review["facts"]["color"]
        result = self.reviewed()
        self.blocked(result, "PRODUCT_FACT_UNVERIFIED")
        self.assertEqual(result["blockers"][0]["field"], "color")
        self.assertNotIn("color", result["facts"])

    def test_review_for_other_product_or_run_is_rejected(self):
        for field in ("product_id", "run_id"):
            with self.subTest(field=field):
                self.review["task"] = self.main_task | {field: "OTHER"}
                self.blocked(self.reviewed(), "PRODUCT_FACT_REVIEW_MISMATCH")

    def test_old_review_cannot_be_used_after_master_changes(self):
        self.build([{"id": "P", "color": "blue"}])
        self.repository = self.repo()
        self.blocked(self.reviewed(), "PRODUCT_FACT_REVIEW_MISMATCH")

    def test_ambiguous_product_master_stops_before_review(self):
        self.build([{"id": "P", "color": "black"}, {"id": "P", "color": "blue"}])
        self.repository = self.repo()
        self.blocked(self.reviewed(), "AMBIGUOUS_PRODUCT_MASTER")

    def test_missing_or_unpinned_review_is_rejected(self):
        self.blocked(self.prepare(), "PRODUCT_FACT_REVIEW_REQUIRED")
        self.blocked(self.reviewed(synthetic_review_pins=frozenset()), "PRODUCT_FACT_REVIEW_UNTRUSTED")

    def test_review_file_edit_after_pinning_is_rejected(self):
        ref = self.ref("main_review.json", self.review, REVIEW_VERSION)
        (self.root / "main_review.json").write_bytes(b"{}")
        self.blocked(self.prepare(review_ref=ref, synthetic_review_pins=frozenset({ref})),
                     "SOURCE_SHA_MISMATCH")

    def test_wrong_sku_value_is_rejected(self):
        self.review["facts"]["sku_spec"]["value"] = "OTHER"
        result = self.reviewed()
        self.blocked(result, "PRODUCT_FACT_INVALID")
        self.assertEqual(result["blockers"][0]["field"], "sku_spec")

    def test_non_synthetic_run_stops(self):
        self.blocked(self.prepare(task=self.main_task | {"run_id": "REAL-RUN"}),
                     "SYNTHETIC_MAIN_PRODUCT_TASK_REQUIRED")

    def test_approval_and_scope_declarations_must_match(self):
        for change in ({"status": "PENDING"}, {"mode": "PRODUCTION"}):
            with self.subTest(change=change):
                original = self.review
                try:
                    self.review = original | change
                    self.blocked(self.reviewed(), "PRODUCT_FACT_REVIEW_MISMATCH")
                finally:
                    self.review = original

    def test_pinned_invalid_json_returns_diagnostic(self):
        ref = self.ref("main_review.json", b"{invalid", REVIEW_VERSION)
        result = self.prepare(review_ref=ref, synthetic_review_pins=frozenset({ref}))
        self.blocked(result, "JSON_INVALID")
        self.assertEqual(result["blockers"][0]["stage"], "review")

    def test_pinned_missing_review_file_returns_diagnostic(self):
        ref = self.ref("main_review.json", self.review, REVIEW_VERSION)
        (self.root / "main_review.json").unlink()
        result = self.prepare(review_ref=ref, synthetic_review_pins=frozenset({ref}))
        self.blocked(result, "SOURCE_UNAVAILABLE")
        self.assertEqual(result["blockers"][0]["stage"], "review")

    def test_master_change_during_review_does_not_return_facts(self):
        read_review = main_product_facts.verified_object

        def read_then_change_master(reader, ref):
            verified = read_review(reader, ref)
            (self.root / "master_0.json").write_bytes(b'{"id":"P","color":"blue"}')
            return verified

        with patch.object(main_product_facts, "verified_object", side_effect=read_then_change_master):
            result = self.reviewed()
        self.blocked(result, "SOURCE_SHA_MISMATCH")
        self.assertEqual(result["blockers"][0]["stage"], "product_recheck")
        self.assertEqual(result["facts"], {})

    def test_unknown_product_stops_before_review(self):
        self.blocked(self.prepare(task=self.main_task | {"product_id": "MISSING"}), "NOT_FOUND")

    def test_wrong_snapshot_stops_before_review(self):
        self.blocked(self.prepare(expected_snapshot_id="other-snapshot"), "SNAPSHOT_MISMATCH")
