from copy import deepcopy
from hashlib import sha256
import json
import unittest

from ecommerce_visual.entrypoints.visual_asset_selection import prepare_visual_selection
import test_visual_asset_search as search_tests


class VisualAssetSelectionTests(unittest.TestCase):
    def setUp(self):
        self.files = search_tests.VisualAssetSearchTests()
        self.addCleanup(self.files.doCleanups)
        self.files.setUp()
        self.task = {"task_id": "REVIEW-A", "product_id": "P", "production_line": "MAIN",
                     "image_slot_id": "MAIN-01"}
        self.asset = {k: self.files.assets[0][k] for k in ("asset_id", "version", "sha256")}

    def prepare(self, **overrides):
        kwargs = dict(task=self.task, selected_asset=self.asset, allowed_uses=["tone", "lighting"],
                      search_options=self.files.args)
        return prepare_visual_selection(**(kwargs | overrides))

    def approval(self, document):
        file = self.files.base / "approval.json"
        raw = json.dumps(document).encode()
        file.write_bytes(raw)
        return {"approval_file": file, "expected_approval_sha256": sha256(raw).hexdigest()}

    def test_selection_is_saved_pending_without_current_approval(self):
        result = self.prepare()
        self.assertEqual(result["status"], "PENDING_APPROVAL")
        self.assertEqual(result["diagnostics"][0]["code"], "CURRENT_TASK_APPROVAL_MISSING")
        self.assertEqual(result["selection"]["task"], self.task)
        self.assertEqual(result["selection"]["asset"], self.asset)
        self.assertEqual(result["selection"]["uses"], ["lighting", "tone"])
        self.assertEqual(result["selection"]["production_handoff"], "BLOCKED")

    def test_historical_approval_does_not_cover_new_task(self):
        result = self.prepare(**self.approval({"product_id": "P", "scope": "historical sample"}))
        self.assertEqual(result["status"], "PENDING_APPROVAL")
        self.assertEqual(result["diagnostics"][0]["code"], "APPROVAL_DOES_NOT_BIND_CURRENT_TASK")

    def test_matching_evidence_reaches_review_only(self):
        binding = dict(task=self.task, asset=self.asset, role="light", uses=["lighting", "tone"])
        result = self.prepare(**self.approval({"status": "APPROVED", "binding": binding}))
        self.assertEqual(result["status"], "READY_FOR_REVIEW")
        self.assertEqual(result["selection"]["approval_evidence"], "BINDING_MATCHED")
        self.assertEqual(result["selection"]["production_handoff"], "BLOCKED")

    def test_approval_for_another_task_slot_asset_or_use_is_rejected(self):
        base = dict(task=self.task, asset=self.asset, role="light", uses=["lighting", "tone"])
        for delta in (
            {"task": self.task | {"task_id": "OTHER"}},
            {"task": self.task | {"image_slot_id": "MAIN-02"}},
            {"asset": self.asset | {"sha256": "0"*64}},
            {"uses": ["lighting"]},
        ):
            with self.subTest(delta=delta):
                result = self.prepare(**self.approval({"status": "APPROVED", "binding": deepcopy(base | delta)}))
                self.assertEqual(result["status"], "BLOCKED")
                self.assertEqual(result["diagnostics"][0]["code"], "APPROVAL_BINDING_MISMATCH")

    def test_wrong_approval_sha_and_nonapproved_status_are_rejected(self):
        kwargs = self.approval({"status": "DENIED", "binding": {}})
        self.assertEqual(self.prepare(**kwargs)["diagnostics"][0]["code"], "APPROVAL_STATUS_NOT_APPROVED")
        kwargs["expected_approval_sha256"] = "0"*64
        self.assertEqual(self.prepare(**kwargs)["diagnostics"][0]["code"], "APPROVAL_SHA_MISMATCH")

    def test_selection_cannot_change_pinned_asset_or_use_role(self):
        for changes, code in (
            ({"selected_asset": self.asset | {"version": "OTHER"}}, "SELECTION_ASSET_CHANGED"),
            ({"selected_asset": self.asset | {"asset_id": "OTHER"}}, "SELECTION_NOT_A_CANDIDATE"),
            ({"allowed_uses": ["lighting", "layout"]}, "SELECTION_USE_UNSUPPORTED"),
        ):
            with self.subTest(code=code):
                self.assertEqual(self.prepare(**changes)["diagnostics"][0]["code"], code)

    def test_modified_image_cannot_be_selected(self):
        self.files.write_bytes("fixture.png", b"modified before selection")
        result = self.prepare()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIsNone(result["selection"])
        self.assertIn("CANDIDATE_FILE_UNVERIFIED", {d["code"] for d in result["diagnostics"]})
