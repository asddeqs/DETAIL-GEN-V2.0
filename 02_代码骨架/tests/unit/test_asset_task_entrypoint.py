from dataclasses import replace
import unittest
from unittest.mock import patch

from ecommerce_visual.entrypoints.asset_task import run_asset_task
from ecommerce_visual.services.asset_registry_preflight import RegistryPreflightError
import test_asset_registry_intake as intake_tests
from test_asset_repository import asset, fixture


class AssetTaskEntryTests(unittest.TestCase):
    def setUp(self):
        self.files = intake_tests.RegistryIntakeTests()
        self.addCleanup(self.files.doCleanups)
        self.files.setUp()

    def run_task(self, **changes):
        f = self.files
        settings = dict(library_id="CHARACTER", asset_id="A", registry_file=f.source,
                        registry_ref=f.ref(f.source), device_config=f.config,
                        expected_config_sha256=f.config_sha, expected_device_id="TEST",
                        expected_registry_sha256=f.source_sha, legacy_trial=f.trial)
        return run_asset_task(**(settings | changes))

    def test_v1_trial_returns_existing_adapter_result(self):
        f = self.files
        source = f.source.read_bytes()
        result = self.run_task()
        self.assertEqual(result["operation"], "inspect_asset_ref")
        item = result["items"][0]
        self.assertEqual(item["record"]["asset_id"], "A")
        self.assertEqual(item["integrity"]["status"], "MATCH")
        self.assertEqual(item["authorization"], "NOT_EVALUATED")
        self.assertEqual(f.source.read_bytes(), source)

    def test_v2_task_does_not_convert_or_rewrite(self):
        f = self.files
        f.source_sha = f.write(f.source, fixture(asset(usage_permission="REVIEW_REQUIRED",
                                                       sha256=f.row["sha256"])))
        source = f.source.read_bytes()
        with patch("ecommerce_visual.services.asset_registry_intake.convert_legacy_record") as convert:
            result = self.run_task(legacy_trial=None)
            convert.assert_not_called()
        self.assertEqual(result["items"][0]["integrity"]["status"], "MATCH")
        self.assertEqual(f.source.read_bytes(), source)
        self.assertFalse(f.candidate.exists())

    def test_missing_evidence_stops_before_adapter(self):
        f = self.files
        trial = replace(f.trial, historical_approval_sha256=None)
        with patch("ecommerce_visual.entrypoints.asset_task.inspect_asset_ref") as adapter:
            with self.assertRaises(RegistryPreflightError) as caught:
                self.run_task(legacy_trial=trial)
            adapter.assert_not_called()
        self.assertEqual(caught.exception.code, "APPROVAL_SOURCE_MISSING")
        self.assertFalse(f.candidate.exists())

    def test_wrong_asset_is_rejected_before_assembling_reader(self):
        with patch("ecommerce_visual.entrypoints.asset_task.open_asset_registry") as intake:
            with self.assertRaises(RegistryPreflightError) as caught:
                self.run_task(asset_id="OTHER")
            intake.assert_not_called()
        self.assertEqual(caught.exception.code, "LEGACY_TASK_ASSET_MISMATCH")
