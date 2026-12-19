import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref
from ecommerce_visual.services.asset_registry_preflight import (
    RegistryPreflightError, inspect_registry_file, open_checked_v2_registry,
)
from test_asset_repository import ROOT_NAMES, asset, fixture


class RegistryPreflightTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path = self.root / "registry.json"
        self.ref = {"root": "PROJECT_ROOT", "relative_path": self.path.name}
        self.config = self.root / "device.json"
        self.config.write_text(json.dumps({
            "device_id": "TEST",
            "roots": {name: str(self.root) for name in ROOT_NAMES},
        }), encoding="utf-8")

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def open_ready(self, check, ref=None):
        return open_checked_v2_registry(
            check, registry_ref=self.ref if ref is None else ref, device_config=self.config,
            expected_config_sha256=hashlib.sha256(self.config.read_bytes()).hexdigest(),
            expected_device_id="TEST",
        )

    def reject(self, code, operation):
        with self.assertRaises(RegistryPreflightError) as caught:
            operation()
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_v1_is_pending_and_cannot_enter_reader(self):
        self.write({"schema_version": "1.0", "registry_id": "LEGACY", "assets": [{"asset_id": "A"}]})
        original = self.path.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        result = inspect_registry_file(self.path, expected_sha256=digest)
        self.assertEqual((result.route, result.schema_version, result.record_count),
                         ("V1_PENDING_CONVERSION", "1.0", 1))
        self.reject("REGISTRY_CONVERSION_PENDING", lambda: self.open_ready(result))
        self.assertEqual(self.path.read_bytes(), original)

    def test_v2_uses_original_file_and_existing_adapter(self):
        data = b"synthetic reference bytes"
        (self.root / "fixture.png").write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        self.write(fixture(asset(sha256=digest, usage_permission="REVIEW_REQUIRED")))
        original = self.path.read_bytes()
        result = inspect_registry_file(self.path)
        self.assertEqual(result.route, "V2_PASS_THROUGH")
        repo = self.open_ready(result)
        selected = inspect_asset_ref(repository=repo, library_id="CHARACTER", asset_id="A",
                                     expected_version="R1", expected_sha256=digest, verify_sha=True)
        self.assertEqual(selected["status"], "OK")
        self.assertEqual(selected["items"][0]["record"]["asset_id"], "A")
        self.assertEqual(selected["repository_evidence"][-1]["integrity"]["status"], "MATCH")
        self.assertEqual(selected["repository_evidence"][-1]["authorization"], "NOT_EVALUATED")
        self.assertEqual(self.path.read_bytes(), original)

    def test_bad_json_and_duplicate_json_keys(self):
        for raw in (b"{", b'{"schema_version":"1.0","schema_version":"2.0"}',
                    b'{"x":1e999}', b"\xff"):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                self.reject("REGISTRY_JSON_INVALID", lambda: inspect_registry_file(self.path))

    def test_unknown_version_and_invalid_v1_shape(self):
        self.write(dict(fixture(), schema_version="9"))
        self.reject("REGISTRY_VERSION_UNSUPPORTED", lambda: inspect_registry_file(self.path))
        self.write(dict(fixture(), schema_version="1.0", assets={"asset_id": "A"}))
        self.reject("REGISTRY_STRUCTURE_INVALID", lambda: inspect_registry_file(self.path))

    def test_relabelled_v1_is_rejected_as_invalid_v2(self):
        self.write(dict(fixture(), root_relative_path="."))
        error = self.reject("REGISTRY_V2_INVALID", lambda: inspect_registry_file(self.path))
        self.assertIn("/root_relative_path", {item["path"] for item in error.details})

    def test_duplicate_asset_ids_are_rejected_for_v2(self):
        self.write(fixture(asset(), asset(version="R2")))
        self.reject("DUPLICATE_ASSET_ID", lambda: inspect_registry_file(self.path))

    def test_wrong_pin_and_post_check_change_are_rejected(self):
        self.write(fixture())
        self.reject("REGISTRY_SHA_MISMATCH",
                    lambda: inspect_registry_file(self.path, expected_sha256="0" * 64))
        result = inspect_registry_file(self.path)
        self.write(dict(fixture(), registry_id="SWAPPED"))
        self.reject("REGISTRY_SHA_MISMATCH", lambda: self.open_ready(result))

    def test_reader_cannot_use_another_path_with_equal_bytes(self):
        self.write(fixture())
        result = inspect_registry_file(self.path)
        (self.root / "other.json").write_bytes(self.path.read_bytes())
        self.reject("REGISTRY_PATH_MISMATCH",
                    lambda: self.open_ready(result, dict(self.ref, relative_path="other.json")))

    def test_missing_file_and_non_file_are_rejected(self):
        self.reject("REGISTRY_READ_FAILED", lambda: inspect_registry_file(self.path))
        self.path.mkdir()
        self.reject("REGISTRY_NOT_FILE", lambda: inspect_registry_file(self.path))
