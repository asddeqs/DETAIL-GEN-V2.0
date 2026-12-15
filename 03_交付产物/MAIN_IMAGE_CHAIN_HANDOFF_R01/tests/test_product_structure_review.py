"""Candidate structure review tests with fictional facts and review observations."""

from dataclasses import replace
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image, ImageDraw

from ecommerce_visual.quality.engine_r01 import MAIN_QA_PROFILE, run_qa
from product_structure_review import EvidencePin, ProductStructureReview


class ProductStructureReviewTests(unittest.TestCase):
    def setUp(self):
        owner = TemporaryDirectory(prefix="main-structure-test-")
        self.addCleanup(owner.cleanup)
        self.root = Path(owner.name)
        self.image = self.root / "MAIN-01.png"
        image = Image.new("RGB", (80, 80), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((25, 12, 55, 67), fill="navy")
        draw.rectangle((12, 25, 67, 30), fill="orange")
        draw.rectangle((12, 48, 67, 53), fill="orange")
        image.save(self.image)
        self.image_sha = hashlib.sha256(self.image.read_bytes()).hexdigest()
        self.ctx = {
            "product_id": "TEST-BRACE", "task_id": "TEST-TASK", "run_id": "TEST-RUN",
            "production_line": "MAIN", "slot_id": "MAIN-01",
            "c03_evidence": {"attempt": "TEST-ATTEMPT", "request_sha256": "d" * 64},
        }
        self.assets = [{
            "asset_id": "TEST-RUN--MAIN-01", "slot_id": "MAIN-01", "product_id": "TEST-BRACE",
            "image_path": str(self.image), "expected_sha256": self.image_sha,
        }]
        self.profile = replace(MAIN_QA_PROFILE, expected_slots=("MAIN-01",), expected_size=(80, 80),
                               min_pixels=6400, allowed_formats=("PNG",), filename_pattern=r"MAIN-01\.png",
                               delivery_root=str(self.root), report_dir=str(self.root / "QA"))
        self.fact_data = {
            "schema": "main-structure-facts/1", "status": "APPROVED", "source_ref": "TEST_ONLY_PRODUCT_FACTS",
            "approval_ref": "TEST_ONLY_FACT_APPROVAL",
            "record": {"product_id": self.ctx["product_id"], "structure_requirements": {
                "BODY": "One continuous brace body", "STRAPS": "Two distinct straps",
            }},
        }
        self.fact_pin = self.write_pin("facts.json", self.fact_data)
        facts = ProductStructureReview(facts=self.fact_pin).task_facts(self.ctx["product_id"])
        self.review_data = {
            "schema": "main-structure-review/1", "status": "SIGNED_OFF", "reviewer": "TEST_ONLY_REVIEWER",
            "review_authority_ref": "TEST_ONLY_REVIEW_PERMISSION",
            "binding": {
                **{key: self.ctx[key] for key in ("product_id", "task_id", "run_id", "production_line", "slot_id")},
                "input_sha256": self.image_sha, **self.ctx["c03_evidence"],
                "facts_file_sha256": self.fact_pin.sha256, "facts_record_sha256": facts["record_sha256"],
            },
            "findings": {
                "BODY": {"status": "MATCH", "observation": "One blue body visible in test drawing"},
                "STRAPS": {"status": "MATCH", "observation": "Two orange straps visible in test drawing"},
            },
        }

    def write_pin(self, name, document):
        path = self.root / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return EvidencePin(path, hashlib.sha256(path.read_bytes()).hexdigest())

    def evaluate(self, detector):
        ctx = dict(self.ctx)
        facts = detector.task_facts(ctx["product_id"])
        if facts is not None:
            ctx["facts"] = facts
        profile = replace(self.profile, detectors={"product_structure": detector})
        report = run_qa(ctx, self.assets, profile)
        rule = next(item for item in report["assets"][0]["rule_results"]
                    if item["rule_id"] == "product_structure")
        self.assertFalse(report["release_authorized"])
        self.assertEqual(rule["mode"], "required")
        return report, rule

    def with_review(self):
        return self.evaluate(ProductStructureReview(self.fact_pin, self.write_pin("review.json", self.review_data)))

    def test_valid_review_lets_structure_check_pass_without_release_permission(self):
        report, rule = self.with_review()
        self.assertEqual((rule["status"], rule["code"]), ("PASS", "STRUCTURE_REVIEW_MATCH"))
        self.assertEqual(rule["evidence"]["method"], "HUMAN_REVIEW")
        self.assertEqual(report["overall_status"], "PASS")

    def test_missing_facts_is_blocked(self):
        _, rule = self.evaluate(ProductStructureReview())
        self.assertEqual((rule["status"], rule["code"]), ("BLOCKED", "FORMAL_FACTS_REQUIRED"))

    def test_missing_review_is_blocked(self):
        _, rule = self.evaluate(ProductStructureReview(self.fact_pin))
        self.assertEqual((rule["status"], rule["code"]), ("BLOCKED", "STRUCTURE_REVIEW_REQUIRED"))

    def test_pinned_draft_facts_do_not_count_as_approved(self):
        draft = self.write_pin("draft-facts.json", {**self.fact_data, "status": "PENDING_APPROVAL"})
        _, rule = self.evaluate(ProductStructureReview(draft))
        self.assertEqual((rule["status"], rule["code"]), ("BLOCKED", "FORMAL_FACTS_REQUIRED"))

    def test_pinned_pending_review_does_not_count_as_signed(self):
        self.review_data["status"] = "PENDING_REVIEW"
        _, rule = self.with_review()
        self.assertEqual((rule["status"], rule["code"]), ("BLOCKED", "STRUCTURE_REVIEW_PENDING"))

    def test_wrong_run_image_attempt_request_and_facts_are_blocked(self):
        for key in ("run_id", "input_sha256", "attempt", "request_sha256", "facts_file_sha256", "facts_record_sha256"):
            with self.subTest(key=key):
                original = self.review_data["binding"][key]
                self.review_data["binding"][key] = "WRONG"
                _, rule = self.with_review()
                self.assertEqual((rule["status"], rule["code"]), ("BLOCKED", "STRUCTURE_REVIEW_MISMATCH"))
                self.review_data["binding"][key] = original

    def test_checklist_missing_component_does_not_pass(self):
        del self.review_data["findings"]["STRAPS"]
        _, rule = self.with_review()
        self.assertEqual((rule["status"], rule["code"]), ("BLOCKED", "STRUCTURE_CHECKLIST_INCOMPLETE"))

    def test_invisible_component_is_blocked(self):
        self.review_data["findings"]["STRAPS"].update(status="NOT_VISIBLE", observation="Second strap hidden")
        _, rule = self.with_review()
        self.assertEqual((rule["status"], rule["code"]), ("BLOCKED", "STRUCTURE_NOT_VISIBLE"))

    def test_wrong_component_is_failed(self):
        self.review_data["findings"]["STRAPS"].update(status="MISMATCH", observation="Only one strap present")
        _, rule = self.with_review()
        self.assertEqual((rule["status"], rule["code"]), ("FAIL", "STRUCTURE_MISMATCH"))

    def test_review_authority_reference_is_required(self):
        self.review_data["review_authority_ref"] = ""
        _, rule = self.with_review()
        self.assertEqual((rule["status"], rule["code"]), ("BLOCKED", "STRUCTURE_REVIEW_AUTHORITY_REQUIRED"))

    def test_review_changed_after_pinning_does_not_pass(self):
        review = self.write_pin("review.json", self.review_data)
        with review.path.open("a", encoding="utf-8") as stream:
            stream.write(" ")
        _, rule = self.evaluate(ProductStructureReview(self.fact_pin, review))
        self.assertEqual((rule["status"], rule["code"]), ("BLOCKED", "DETECTOR_ERROR"))
