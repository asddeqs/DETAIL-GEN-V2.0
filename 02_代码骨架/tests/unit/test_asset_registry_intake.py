from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref
from ecommerce_visual.services.asset_registry_intake import LegacyAssetTrial, open_asset_registry
from ecommerce_visual.services.asset_registry_preflight import RegistryPreflightError
from test_asset_registry_legacy_conversion import legacy_identity, mapping_for
from test_asset_repository import ROOT_NAMES, asset, fixture


class RegistryIntakeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.config = self.root / "device.json"
        self.config_sha = self.write(self.config, {"device_id": "TEST",
                                                   "roots": {k: str(self.root) for k in ROOT_NAMES}})
        self.source = self.root / "source.json"
        self.candidate = self.root / "candidate.json"
        self.asset_bytes = b"style image"
        (self.root / "fixture.png").write_bytes(self.asset_bytes)
        self.row = asset(sha256=sha256(self.asset_bytes).hexdigest(), usage_permission="ALLOW_SCOPE",
                         usage_scope=["original test"], approval_source="approval.json")
        for field in ("category", "resource_root", "source_refs"):
            del self.row[field]
        self.approval_sha = self.write(self.root / "approval.json", {"scope": "historical only"})
        self.make_v1()

    @staticmethod
    def write(path, value):
        raw = json.dumps(value).encode()
        path.write_bytes(raw)
        return sha256(raw).hexdigest()

    @staticmethod
    def ref(path):
        return {"root": "PROJECT_ROOT", "relative_path": path.name}

    def make_v1(self):
        self.source_sha = self.write(self.source, {
            "schema_version": "1.0", "registry_id": "LEGACY", "assets": [self.row],
        })
        identity = legacy_identity(self.row, archive_sha256="a"*64, member_path="source.json",
                                   member_sha256=self.source_sha, registry_id="LEGACY", pointer="/assets/0")
        source_ref = dict(self.ref(self.source), sha256=self.source_sha)
        decision = self.root / "decision.json"
        decision_sha = self.write(decision, {"category": "CHARACTER"})
        decisions = mapping_for(identity, category="CHARACTER", source_ref=source_ref,
                                 decision_ref=dict(self.ref(decision), sha256=decision_sha),
                                 config_sha256=self.config_sha, device_id="TEST", relative_path="fixture.png")
        self.trial = LegacyAssetTrial("A", identity, decisions, self.ref(self.candidate),
                                      "LEGACY-TRIAL", "2026-12-15T08:00:00+08:00", self.approval_sha)

    def open(self, **overrides):
        args = dict(source_path=self.source, registry_ref=self.ref(self.source), device_config=self.config,
                    expected_config_sha256=self.config_sha, expected_device_id="TEST",
                    expected_source_sha256=self.source_sha, legacy_trial=self.trial)
        return open_asset_registry(**(args | overrides))

    def reject(self, code, **overrides):
        with patch("ecommerce_visual.services.asset_registry_intake.open_checked_v2_registry") as handoff:
            with self.assertRaises(RegistryPreflightError) as caught:
                self.open(**overrides)
            self.assertEqual(caught.exception.code, code)
            handoff.assert_not_called()
        return caught.exception

    def test_v1_conversion_reads_same_asset_through_existing_adapter(self):
        old = self.source.read_bytes()
        result = self.open()
        self.assertEqual((result.source.route, result.active.route),
                         ("V1_PENDING_CONVERSION", "V2_PASS_THROUGH"))
        item = inspect_asset_ref(repository=result.repository, library_id="CHARACTER",
                                 asset_id="A", verify_sha=True)["items"][0]
        self.assertEqual(item["integrity"]["status"], "MATCH")
        self.assertEqual(item["permission_status"], "REVIEW_REQUIRED")
        self.assertEqual(self.source.read_bytes(), old)

    def test_v2_uses_original_bytes_without_calling_converter(self):
        self.source_sha = self.write(self.source, fixture(asset()))
        old = self.source.read_bytes()
        with patch("ecommerce_visual.services.asset_registry_intake.convert_legacy_record") as convert:
            result = self.open()
            convert.assert_not_called()
        self.assertIs(result.source, result.active)
        self.assertEqual(result.repository.get("A")["status"], "OK")
        self.assertEqual(self.source.read_bytes(), old)
        self.assertFalse(self.candidate.exists())

    def test_missing_mapping_does_not_publish_or_open_candidate(self):
        decisions = {k: v for k, v in self.trial.field_decisions.items() if k != "category"}
        error = self.reject("LEGACY_CONVERSION_BLOCKED",
                            legacy_trial=replace(self.trial, field_decisions=decisions))
        self.assertIn("CATEGORY_UNRESOLVED", {d["code"] for d in error.details})
        self.assertFalse(self.candidate.exists())

    def test_missing_legacy_field_reports_field_name(self):
        del self.row["usage_scope"]
        self.make_v1()
        error = self.reject("LEGACY_FIELD_MISSING")
        self.assertEqual(str(error), "usage_scope")
        self.assertFalse(self.candidate.exists())

    def test_missing_or_changed_approval_stops_before_publish(self):
        self.reject("APPROVAL_SOURCE_MISSING", legacy_trial=replace(self.trial, historical_approval_sha256=None))
        self.write(self.root / "approval.json", {"scope": "different bytes"})
        self.reject("LEGACY_EVIDENCE_SHA_MISMATCH")
        self.assertFalse(self.candidate.exists())

    def test_unverified_source_pin_stops(self):
        self.reject("LEGACY_SOURCE_PIN_MISSING", expected_source_sha256=None)
        self.assertFalse(self.candidate.exists())

    def test_changed_asset_does_not_publish(self):
        (self.root / "fixture.png").write_bytes(b"changed")
        error = self.reject("LEGACY_CONVERSION_BLOCKED")
        self.assertIn("ASSET_SHA_MISMATCH", {d["code"] for d in error.details})
        self.assertFalse(self.candidate.exists())

    def test_candidate_does_not_overwrite_existing_file(self):
        self.candidate.write_bytes(b"previous candidate")
        self.reject("LEGACY_CANDIDATE_EXISTS")
        self.assertEqual(self.candidate.read_bytes(), b"previous candidate")
