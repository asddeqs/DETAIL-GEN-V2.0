from copy import deepcopy
from hashlib import sha256
import json
import unittest

from ecommerce_visual.adapters.resources.library_refs import DECISION_VERSION
from ecommerce_visual.services.asset_registry_legacy_conversion import convert_legacy_record
from test_asset_repository import asset


def legacy_identity(record, *, archive_sha256, member_path, member_sha256, registry_id, pointer):
    payload = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False).encode("utf-8")
    return {
        "archive_sha256": archive_sha256, "member_path": member_path, "member_sha256": member_sha256,
        "registry_id": registry_id, "record_pointer": pointer, "asset_id": record["asset_id"],
        "version": record["version"], "asset_sha256": record["sha256"],
        "legacy_record_payload_sha256": sha256(payload).hexdigest(),
    }


def mapping_for(identity, *, category, source_ref, decision_ref, config_sha256, device_id, relative_path):
    return {
        "contract_version": DECISION_VERSION,
        "subject": {
            "registry_member_sha256": identity["member_sha256"],
            "record_pointer": identity["record_pointer"],
            "record_payload_sha256": identity["legacy_record_payload_sha256"],
            "asset_id": identity["asset_id"], "version": identity["version"],
            "asset_sha256": identity["asset_sha256"],
        },
        "category": {"value": category, "decision_ref": decision_ref},
        "resource_root": {
            "value": "RESOURCE_ROOT", "decision_ref": decision_ref,
            "locator": {"expected_device_id": device_id, "config_sha256": config_sha256,
                        "logical_root": "RESOURCE_ROOT", "relative_path": relative_path},
        },
        "source_refs": {"value": [source_ref], "decision_ref": decision_ref},
    }


class LegacyConversionTests(unittest.TestCase):
    def setUp(self):
        self.data = b"asset file"
        self.row = asset(sha256=sha256(self.data).hexdigest(), usage_permission="ALLOW_SCOPE",
                         usage_scope=["historical sample only"])
        for field in ("category", "resource_root", "source_refs"):
            del self.row[field]
        self.identity = legacy_identity(self.row, archive_sha256="a"*64, member_path="registry.json",
                                        member_sha256="b"*64, registry_id="LEGACY", pointer="/assets/0")
        self.ref = dict(root="PROJECT_ROOT", relative_path="legacy.json", sha256="b"*64)
        self.decisions = mapping_for(self.identity, category="CHARACTER", source_ref=self.ref,
                                     decision_ref=self.ref, config_sha256="c"*64, device_id="TEST",
                                     relative_path=self.row["relative_path"])

    def convert(self, **kwargs):
        inputs = dict(legacy_record=self.row, legacy_identity=self.identity,
                      field_decisions=self.decisions, asset_bytes=self.data,
                      registry_id="REVIEW", created_at="2026-12-15T08:00:00+08:00")
        return convert_legacy_record(**(inputs | kwargs))

    def test_preserves_identity_and_reports_missing_permission_evidence(self):
        original = deepcopy(self.row)
        result = self.convert()
        candidate = result["registry"]["assets"][0]
        for key in ("asset_id", "sha256", "version", "relative_path", "asset_type"):
            self.assertEqual(candidate[key], original[key])
        self.assertEqual(candidate["usage_permission"], "REVIEW_REQUIRED")
        self.assertEqual(candidate["usage_scope"], [])
        self.assertEqual(result["historical_permission"]["usage_scope"], original["usage_scope"])
        self.assertNotIn("approval_source", candidate)
        self.assertIn("APPROVAL_SOURCE_MISSING", {x["code"] for x in result["diagnostics"]})
        self.assertEqual(self.row, original)

    def test_missing_mapping_does_not_make_registry(self):
        decisions = {k: v for k, v in self.decisions.items() if k != "source_refs"}
        result = self.convert(field_decisions=decisions)
        self.assertIsNone(result["registry"])
        self.assertIn("SOURCE_REFS_UNRESOLVED", {x["code"] for x in result["diagnostics"]})

    def test_changed_bytes_do_not_make_registry(self):
        result = self.convert(asset_bytes=b"changed")
        self.assertIsNone(result["registry"])
        self.assertIn("ASSET_SHA_MISMATCH", {x["code"] for x in result["diagnostics"]})

    def test_resealed_decisions_for_another_record_are_rejected(self):
        decisions = deepcopy(self.decisions)
        decisions["subject"]["asset_id"] = "OTHER"
        result = self.convert(field_decisions=decisions)
        self.assertIsNone(result["registry"])
        self.assertIn("FIELD_DECISION_CONFLICT", {x["code"] for x in result["diagnostics"]})

    def test_existing_deny_is_preserved(self):
        row = dict(self.row, usage_permission="DENY", usage_scope=[])
        identity = legacy_identity(row, archive_sha256="a"*64, member_path="registry.json",
                                   member_sha256="b"*64, registry_id="LEGACY", pointer="/assets/0")
        decisions = mapping_for(identity, category="CHARACTER", source_ref=self.ref,
                                decision_ref=self.ref, config_sha256="c"*64, device_id="TEST",
                                relative_path=row["relative_path"])
        result = self.convert(legacy_record=row, legacy_identity=identity, field_decisions=decisions)
        self.assertEqual(result["registry"]["assets"][0]["usage_permission"], "DENY")
