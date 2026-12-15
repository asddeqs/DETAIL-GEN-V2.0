"""Unit checks for the MAIN output-to-QA handoff, with local test doubles."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import main_output_qa as handoff
from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.quality.engine_r01.profiles import TECHNICAL


class MainOutputHandoffTests(unittest.TestCase):
    def setUp(self):
        owner = TemporaryDirectory(prefix="main-output-qa-unit-")
        self.addCleanup(owner.cleanup)
        root = Path(owner.name)
        self.target = root / "image" / "MAIN-01.png"
        self.report_dir = root / "reports"
        self.identity = TaskIdentity("UNIT-PRODUCT", "UNIT-TASK", "UNIT-RUN", "MAIN", "MAIN-01")
        self.request = "a" * 64
        self.worker_request = "b" * 64
        self.commit = "c" * 40
        self.png_sha = "d" * 64
        self.profile = {"width": 800, "height": 800}
        expected = self.identity.to_dict()
        self.result = {
            "ok": True, "engine_id": "MAIN-GEN-C03", "identity": expected.copy(),
            "request_sha256": self.worker_request, "target_path": str(self.target),
            "code_commit": self.commit, "supervision": {"job_empty_verified": True},
            "verified_png_sha256": self.png_sha,
        }
        self.receipt = {
            "identity": expected.copy(), "request_sha256": self.request,
            "attempt": "UNIT-ATTEMPT", "target_path": str(self.target),
            "manual_reconciliation_required": False, "result": self.result,
        }
        self.record = {
            "state": "COMPLETED", "manual_reconciliation_required": False, "identity": expected.copy(),
            "run_id": self.identity.run_id, "task_id": self.identity.task_id, "request_sha": self.request,
            "attempt": "UNIT-ATTEMPT", "target": str(self.target), "receipt": self.receipt,
        }
        self.inputs = {
            "run_record": self.record, "expected_identity": self.identity,
            "request_sha256": self.request, "candidate_commit": self.commit,
            "expected_profile": self.profile, "expected_target": self.target, "report_directory": self.report_dir,
        }
        self.rules = [{"rule_id": rule, "status": "PASS"} for rule in TECHNICAL]
        self.report = {
            "report_path": str(self.report_dir / "qa.json"), "overall_status": "BLOCKED",
            "assets": [{"rule_results": self.rules + [{"rule_id": "product_structure", "status": "BLOCKED"}]}],
        }
        self.check_evidence = self.start_patch("check_render_evidence")
        self.verify_png = self.start_patch("verify_png", return_value=self.png_sha)
        self.run_qa = self.start_patch("run_qa", return_value=self.report)
        self.check_current = self.start_patch("is_report_current", return_value=True)

    def start_patch(self, method, **kwargs):
        stub = patch.object(handoff, method, **kwargs)
        self.addCleanup(stub.stop)
        return stub.start()

    def run_handoff(self):
        return handoff.assess_completed_main_output(**self.inputs)

    def blocked(self, code):
        with self.assertRaisesRegex(handoff.MainHandoffError, f"^{code}$"):
            self.run_handoff()
        self.run_qa.assert_not_called()

    def test_completed_run_passes_exact_asset_and_binding_to_qa(self):
        result = self.run_handoff()
        self.check_evidence.assert_called_once_with(self.result, self.profile)
        self.verify_png.assert_called_once_with(self.target, self.result, self.profile)
        self.run_qa.assert_called_once()
        context, assets, qa_profile = self.run_qa.call_args.args
        self.check_current.assert_called_once_with(self.report, context, assets, qa_profile)
        self.assertEqual(context["run_id"], self.identity.run_id)
        self.assertEqual(context["c03_evidence"], {
            "attempt": "UNIT-ATTEMPT", "request_sha256": self.request,
            "worker_request_sha256": self.worker_request, "code_commit": self.commit,
            "output_sha256": self.png_sha,
        })
        self.assertEqual(assets, [{
            "asset_id": "UNIT-RUN--MAIN-01", "slot_id": "MAIN-01", "product_id": "UNIT-PRODUCT",
            "image_path": str(self.target), "expected_sha256": self.png_sha,
        }])
        self.assertEqual(qa_profile.expected_size, (800, 800))
        self.assertEqual(qa_profile.allowed_formats, ("PNG",))
        self.assertEqual(qa_profile.rule_modes()["product_structure"], "required")
        self.assertTrue(result["file_checks_pass"])
        self.assertEqual(result["qa_status"], "BLOCKED")
        self.assertFalse(result["release_authorized"])

    def test_wrong_production_line_blocked(self):
        self.inputs["expected_identity"] = TaskIdentity("UNIT-PRODUCT", "UNIT-TASK", "UNIT-RUN", "CAROUSEL", "CAR-01")
        self.blocked("MAIN_01_REQUIRED")

    def test_unknown_execution_blocked(self):
        self.record["state"] = "UNKNOWN_EXECUTION"
        self.blocked("COMPLETED_RUN_REQUIRED")

    def test_wrong_run_blocked(self):
        self.record["run_id"] = "OTHER-RUN"
        self.blocked("RUN_IDENTITY_MISMATCH")

    def test_wrong_slot_in_worker_receipt_blocked(self):
        self.result["identity"]["slot"] = "CAR-01"
        self.blocked("RECEIPT_IDENTITY_MISMATCH")

    def test_wrong_approved_request_blocked(self):
        self.receipt["request_sha256"] = "e" * 64
        self.blocked("RECEIPT_REQUEST_MISMATCH")

    def test_wrong_attempt_blocked(self):
        self.receipt["attempt"] = "OTHER-ATTEMPT"
        self.blocked("ATTEMPT_MISMATCH")

    def test_wrong_candidate_blocked(self):
        self.result["code_commit"] = "e" * 40
        self.blocked("CANDIDATE_MISMATCH")

    def test_worker_cleanup_unverified_blocked(self):
        self.result["supervision"]["job_empty_verified"] = False
        self.blocked("WORKER_EXIT_UNVERIFIED")

    def test_wrong_receipt_target_blocked(self):
        self.result["target_path"] = str(self.target.with_name("OTHER.png"))
        self.blocked("TARGET_MISMATCH")
        self.verify_png.assert_not_called()

    def test_report_directory_overlap_blocked(self):
        self.inputs["report_directory"] = self.target.parent / "reports"
        self.blocked("QA_OUTPUT_PATH_OVERLAP")
        self.verify_png.assert_not_called()

    def test_file_verification_rejection_propagates(self):
        self.verify_png.side_effect = Edge61Error("OUTPUT_SHA_MISMATCH", "TEST_ONLY")
        with self.assertRaises(Edge61Error) as error:
            self.run_handoff()
        self.assertEqual(error.exception.code, "OUTPUT_SHA_MISMATCH")
        self.run_qa.assert_not_called()

    def test_parent_digest_must_match_verified_file(self):
        self.result["verified_png_sha256"] = "e" * 64
        self.blocked("PARENT_PNG_SHA_MISMATCH")

    def test_stale_qa_report_cannot_pass_file_checks(self):
        self.check_current.return_value = False
        result = self.run_handoff()
        self.assertFalse(result["report_current"])
        self.assertFalse(result["file_checks_pass"])

    def test_unpersisted_qa_report_cannot_pass_file_checks(self):
        self.report["report_path"] = None
        self.assertFalse(self.run_handoff()["file_checks_pass"])

    def test_unchecked_technical_rule_cannot_pass_file_checks(self):
        self.rules[0]["status"] = "NOT_CHECKED"
        self.assertFalse(self.run_handoff()["file_checks_pass"])

    def test_qa_pass_does_not_authorize_release(self):
        self.report["overall_status"] = "PASS"
        self.report["assets"][0]["rule_results"] = self.rules
        result = self.run_handoff()
        self.assertEqual(result["qa_status"], "PASS")
        self.assertFalse(result["release_authorized"])
