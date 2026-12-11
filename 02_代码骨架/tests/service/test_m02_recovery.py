"""Recovery rejects unverified input before writing the destination."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import warnings
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from b01_m02_recover import recover, member


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="b01_recovery_test_")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.package = self.base / "package.zip"
        self.target = self.base / "new"

    def test_hash_mismatch_writes_nothing(self):
        with zipfile.ZipFile(self.package, "w") as z:
            z.writestr("PACKAGE_SHA256.json", json.dumps([
                {"relative_path": "file", "bytes": 1, "sha256": "0" * 64}]))
            z.writestr("file", b"x")
        with self.assertRaisesRegex(ValueError, "PACKAGE_SHA_MISMATCH"):
            recover(self.package, self.target)
        self.assertFalse(self.target.exists())

    def test_existing_directory_is_never_overwritten(self):
        self.target.mkdir()
        sentinel = self.target / "original"
        sentinel.write_bytes(b"protected")
        with self.assertRaisesRegex(ValueError, "NEW_RECOVERY_DIRECTORY_REQUIRED"):
            recover(self.package, self.target)
        self.assertEqual(sentinel.read_bytes(), b"protected")

    def test_duplicate_zip_members_are_rejected(self):
        with warnings.catch_warnings(), zipfile.ZipFile(self.package, "w") as z:
            warnings.simplefilter("ignore", UserWarning)
            z.writestr("same", b"a")
            z.writestr("same", b"b")
        with self.assertRaisesRegex(ValueError, "DUPLICATE_ARCHIVE_MEMBERS"):
            recover(self.package, self.target)
        self.assertFalse(self.target.exists())

    def test_unsafe_archive_names_are_rejected(self):
        with zipfile.ZipFile(self.package, "w"):
            pass
        with zipfile.ZipFile(self.package) as z:
            for name in ("../escape", "/absolute", "C:/drive", "a\\b"):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "UNSAFE_ARCHIVE_MEMBER"):
                    member(z, name)
