"""B01.1 recovery tests; synthetic files never act as recovered project files."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from b011_m02_find_exact import find_exact
from b011_m02_environment import build, unpack, PYTHON_FILE


class DependencyRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="b011_test_")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.sources = self.base / "sources"
        self.sources.mkdir()
        self.raw = b'{"test_only":true}\n'
        self.expected = hashlib.sha256(self.raw).hexdigest()
        self.inventory = self.base / "inventory.json"
        self.inventory.write_text(json.dumps({"copies": [{
            "status": "REVIEW_ONLY_NOT_RUNTIME", "destination": "review_only/fixtures/input.json",
            "expected_original_sha256": self.expected}]}), encoding="utf-8")
        self.output = self.base / "result"

    def scan(self):
        return find_exact(self.inventory, [self.sources], self.output)

    def test_exact_loose_file_is_copied_without_modification(self):
        source = self.sources / "input.json"
        source.write_bytes(self.raw)
        result = self.scan()
        self.assertEqual(result["recovered_count"], 1)
        self.assertEqual((self.output / "exact/fixtures/input.json").read_bytes(), self.raw)
        self.assertEqual(source.read_bytes(), self.raw)

    def test_exact_zip_member_is_recovered(self):
        with zipfile.ZipFile(self.sources / "source.zip", "w") as z:
            z.writestr("historical/input.json", self.raw)
        result = self.scan()
        self.assertEqual(result["recovered_count"], 1)
        self.assertEqual(result["archive_members_hashed"], 1)
        self.assertFalse(result["production_authorized"])

    def test_redacted_or_changed_bytes_are_not_restored(self):
        (self.sources / "input.json").write_bytes(b'{"DEVICE_PATH_REMOVED":true}')
        result = self.scan()
        self.assertEqual(result["recovered_count"], 0)
        self.assertFalse((self.output / "exact").exists())

    def test_case_variant_zip_and_windows_member_path_are_found(self):
        with zipfile.ZipFile(self.sources / "SOURCE.ZIP", "w") as z:
            z.writestr("historical\\Input.JSON", self.raw)
        result = self.scan()
        self.assertEqual(result["recovered_count"], 1)
        self.assertEqual((self.output / "exact/fixtures/input.json").read_bytes(), self.raw)

    def test_existing_output_is_not_overwritten(self):
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "NEW_OUTPUT_REQUIRED"):
            self.scan()

    def test_corrupt_archive_records_incomplete_search(self):
        (self.sources / "bad.zip").write_bytes(b"not an archive")
        result = self.scan()
        self.assertFalse(result["search_complete"])
        self.assertEqual(result["errors"][0]["type"], "BadZipFile")

    def test_unsafe_recovery_destination_is_rejected(self):
        self.inventory.write_text(json.dumps({"copies": [{
            "status": "REVIEW_ONLY_NOT_RUNTIME", "destination": "review_only/../escape",
            "expected_original_sha256": self.expected}]}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "UNSAFE_TARGET"):
            self.scan()
        self.assertFalse(self.output.exists())

    def test_changed_interpreter_download_cannot_be_executed(self):
        (self.sources / PYTHON_FILE).write_bytes(b"untrusted")
        with self.assertRaisesRegex(ValueError, "DOWNLOAD_SHA_MISMATCH"):
            build(self.sources, self.output)
        self.assertFalse(self.output.exists())

    def test_environment_archive_escape_writes_nothing(self):
        archive = self.sources / "escape.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("../escape", b"do not write")
        with self.assertRaisesRegex(ValueError, "UNSAFE_ARCHIVE_MEMBER"):
            unpack(archive, self.output)
        self.assertFalse(self.output.exists())
