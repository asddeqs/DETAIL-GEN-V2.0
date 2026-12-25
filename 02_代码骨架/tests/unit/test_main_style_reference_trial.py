from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from ecommerce_visual.entrypoints import main_style_reference_trial as trial
import test_visual_asset_selection as selection_tests


class MainStyleReferenceTrialTests(unittest.TestCase):
    def setUp(self):
        self.fixture = selection_tests.VisualAssetSelectionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.task = self.fixture.task | {"task_id": "SYN-STYLE-TRIAL"}
        self.asset = self.fixture.asset
        self.grant = {
            "mode": "SYNTHETIC_TEST_ONLY", "status": "APPROVED", "revoked": False,
            "valid_from": "2026-12-14T00:00:00Z", "expires_at": "2026-12-16T00:00:00Z",
            "binding": {"task": self.task, "asset": self.asset, "role": "light",
                        "uses": ["lighting", "tone"]},
        }
        self.now = datetime(2026, 12, 15, tzinfo=timezone.utc)

    def run_trial(self, grant=None, **changes):
        evidence = self.fixture.approval(self.grant if grant is None else grant)
        inputs = dict(task=self.task, selected_asset=self.asset, allowed_uses=["lighting", "tone"],
                      search_options=self.fixture.files.args, now=self.now, **evidence)
        return trial.probe_main_style_handoff(**(inputs | changes))

    def reject(self, code, grant=None, **changes):
        with patch.object(trial, "invoke") as invoke:
            result = self.run_trial(grant, **changes)
            invoke.assert_not_called()
        self.assertEqual(result["diagnostics"][0]["code"], code)
        self.assertEqual(result["main_reference_calls"], 0)
        self.assertFalse(result["production_authorized"])
        return result

    def test_existing_m03_accepts_verified_style_reference(self):
        result = self.run_trial()
        self.assertEqual(result["status"], "MAIN_REFERENCE_ACCEPTED_TEST_ONLY")
        self.assertEqual(result["main_reference"],
                         {"asset_id": self.asset["asset_id"], "sha256": self.asset["sha256"],
                          "role": "light", "inherit": ["lighting", "tone"]})
        self.assertEqual(result["main_reference_calls"], 1)
        self.assertFalse(result["production_authorized"])

    def test_rejects_expiry_boundary_revocation_and_future_start(self):
        for code, changes in (
            ("TRIAL_APPROVAL_EXPIRED", {"expires_at": self.now.isoformat()}),
            ("TRIAL_APPROVAL_INACTIVE", {"revoked": True}),
            ("TRIAL_APPROVAL_NOT_YET_VALID", {"valid_from": "2026-12-15T00:00:01Z"}),
            ("TRIAL_APPROVAL_WINDOW_INVALID", {"valid_from": "2026-12-15T00:00:00"}),
        ):
            with self.subTest(code=code):
                self.reject(code, self.grant | changes)

    def test_rejects_unpinned_or_nontrial_inputs(self):
        self.reject("APPROVAL_SHA_MISMATCH", expected_approval_sha256="0"*64)
        self.reject("TRIAL_TASK_REQUIRED", task=self.task | {"task_id": "PRODUCTION"})
        self.reject("TRIAL_APPROVAL_MODE_REQUIRED", self.grant | {"mode": "PRODUCTION"})
        self.reject("TRIAL_APPROVAL_REQUIRED", approval_file=None)

    def test_selection_scope_mismatch_never_reaches_main(self):
        result = self.reject("SELECTION_NOT_READY", task=self.task | {"image_slot_id": "MAIN-02"})
        self.assertIn("APPROVAL_BINDING_MISMATCH",
                      {reason["code"] for reason in result["diagnostics"][0]["reasons"]})

    def test_image_rechecked_at_handoff(self):
        inspect = trial.run_asset_task

        def replace_after_inspection(**kwargs):
            result = inspect(**kwargs)
            self.fixture.files.write_bytes("fixture.png", b"changed after inspection")
            return result

        with patch.object(trial, "run_asset_task", side_effect=replace_after_inspection):
            self.reject("TRIAL_ASSET_BYTES_CHANGED")
