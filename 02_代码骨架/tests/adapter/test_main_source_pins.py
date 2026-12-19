"""B1 static protection tests; all writable fixtures use the system temp dir."""

from dataclasses import FrozenInstanceError, replace
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ecommerce_visual.adapters.legacy.main.source_pins import (
    AssetPin, SOURCE_PINS, VerificationReport, verify_asset, verify_sources,
)


EXPECTED_PATHS = (
    "api.py", "functions.py", "modules/template_io.py", "modules/image_fill.py",
    "modules/text_fill.py", "modules/composition.py", "modules/browser_render.py",
    "modules/png_output.py", "templates/main/MAIN-01.svg",
    "templates/carousel/CAR-01.svg", "templates/carousel/CAR-02.svg",
    "templates/carousel/CAR-03.svg", "templates/carousel/CAR-04.svg",
    "HarmonyOS_Sans_SC_Regular.ttf", "HarmonyOS_Sans_SC_Bold.ttf", "LICENSE.txt",
)
# Independent transcription of the reviewed digest sequence, never read from V1.
EXPECTED_DIGESTS = (
    "e0c630c2624b2bc682c42457af7c942b8e331a37750812a099fddaf6040684ee",
    "bd8378b67914d35f45f6a50879d48f71436a86e4da6accba318be085defd0b30",
    "c0f1e4fd3b9b29df1fe417e4b27c4988c1b20d08d4341a9b3d767bf252727bba",
    "47d124a4726ff42c14bc3229bbeff15daf408f68f572be1947cf4bc1e673297b",
    "abd732501cf1e498eff897ecfe5cd712320d2278ee82bd6037b16abfa207b309",
    "d97b3ce0f76eeaab00ac86c2c087830e8f97d1524f3810b4917795fce52e8b57",
    "2b0aaf75314c808bea812790aba0723e020ba380021d14a4c047497a2d77dc1d",
    "e6398e03714190a480ecf4f0268da6f8c9c2320e5ecb0a26b63921a10fead30d",
    "fba74134f4cc62cffe98116b6fbe5089c81d8c54ef0f4d1c8e7ae7b3df42b488",
    "1fb9384b5216a11de54e90159eaf00ee2268ab649030176ef47de0db88ab84c2",
    "2cf052af4db79327c88211d07272d16dd16839e72b4702830929320de897002b",
    "a09eeea534a39dc6ec3ce61f1ebdc248e369eb48e6692a21eb0049c62165a1bf",
    "bfbdc5aadbec445955888c9c5241cac9f55dbae490bbf01a2efca20c834eb203",
    "297b088424be212207df2ce8b98e335468b782aa6b96832af0b8b773d711e2b1",
    "43a424b85e47fb53a17b3b32026a71801f86f8e022ca6798d186b47d39fa5f01",
    "b2ffec0e6269ee41c3b5fc0345ab37600b46d66ebea6c9c58ff37f517bdfa164",
)


class MainSourcePinsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="b1-source-pins-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "root"
        self.root.mkdir()
        self.data = b"synthetic B1 fixture\n"
        (self.root / "asset.bin").write_bytes(self.data)
        self.pin = AssetPin("test:asset", "source", "asset.bin",
                            hashlib.sha256(self.data).hexdigest())

    def test_manifest_exactly_matches_reviewed_assets(self):
        self.assertEqual(len(SOURCE_PINS), 16)
        self.assertEqual(tuple(p.relative_path for p in SOURCE_PINS), EXPECTED_PATHS)
        self.assertEqual(tuple(p.expected_sha256 for p in SOURCE_PINS), EXPECTED_DIGESTS)
        self.assertEqual(tuple(p.root_kind for p in SOURCE_PINS),
                         ("source",) * 8 + ("svg",) * 5 + ("font",) * 3)

    def test_identities_and_paths_are_unique(self):
        self.assertEqual(len({p.asset_id for p in SOURCE_PINS}), 16)
        self.assertEqual(len({(p.root_kind, p.relative_path) for p in SOURCE_PINS}), 16)
        for pin in SOURCE_PINS:
            self.assertFalse(Path(pin.relative_path).is_absolute())
            self.assertEqual(pin.asset_id.split(":", 1)[0], pin.root_kind)

    def test_expected_hash_format(self):
        for pin in SOURCE_PINS:
            with self.subTest(asset=pin.asset_id):
                self.assertRegex(pin.expected_sha256, r"\A[0-9a-f]{64}\Z")

    def test_manifest_is_immutable(self):
        self.assertIsInstance(SOURCE_PINS, tuple)
        with self.assertRaises(FrozenInstanceError):
            SOURCE_PINS[0].expected_sha256 = "0" * 64

    def test_matching_hash(self):
        result = verify_asset(self.pin, self.root)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.actual_sha256, self.pin.expected_sha256)
        self.assertEqual(result.asset_id, self.pin.asset_id)
        self.assertEqual(result.relative_path, self.pin.relative_path)
        self.assertEqual(result.expected_sha256, self.pin.expected_sha256)
        with self.assertRaises(FrozenInstanceError):
            result.status = "PASS"

    def test_wrong_hash_fails_without_updating_pin(self):
        (self.root / "asset.bin").write_bytes(b"changed")
        result = verify_asset(self.pin, self.root)
        self.assertEqual(result.status, "SHA_MISMATCH")
        self.assertEqual(result.actual_sha256, hashlib.sha256(b"changed").hexdigest())
        self.assertEqual(result.expected_sha256, hashlib.sha256(self.data).hexdigest())

    def test_missing_file(self):
        result = verify_asset(replace(self.pin, relative_path="missing.bin"), self.root)
        self.assertEqual(result.status, "MISSING")
        self.assertIsNone(result.actual_sha256)

    def test_traversal_and_absolute_paths_are_rejected_before_reading(self):
        for path in ("../asset.bin", "nested/../../asset.bin", "/asset.bin",
                     "C:/asset.bin", "C:asset.bin", "\\\\host\\share\\asset.bin",
                     "..\\asset.bin", "asset.bin:stream", ""):
            with self.subTest(path=path), patch.object(Path, "open") as opened:
                result = verify_asset(replace(self.pin, relative_path=path), self.root)
                self.assertEqual(result.status, "PATH_ESCAPE")
                self.assertIsNone(result.actual_sha256)
                opened.assert_not_called()

    def test_resolved_link_escape_is_rejected_before_reading(self):
        outside = self.base / "outside.bin"
        outside.write_bytes(self.data)
        original_resolve = Path.resolve

        def resolve(path, *args, **kwargs):
            if path == self.root / "asset.bin":
                return outside
            return original_resolve(path, *args, **kwargs)

        # Deterministic Windows test of a resolved symlink/junction target,
        # without requiring the OS privilege needed to create a symlink.
        with patch.object(Path, "resolve", resolve), patch.object(Path, "open") as opened:
            self.assertEqual(verify_asset(self.pin, self.root).status, "PATH_ESCAPE")
            opened.assert_not_called()

    def test_unreadable_file_and_directory_fail(self):
        with patch.object(Path, "open", side_effect=PermissionError("denied")):
            self.assertEqual(verify_asset(self.pin, self.root).status, "READ_ERROR")
        (self.root / "directory").mkdir()
        result = verify_asset(replace(self.pin, relative_path="directory"), self.root)
        self.assertEqual(result.status, "READ_ERROR")
        self.assertIsNone(result.actual_sha256)

    def test_three_roots_and_all_results_are_preserved(self):
        roots = {kind: self.base / kind for kind in ("source", "svg", "font")}
        for root in roots.values():
            root.mkdir()
        for pin in SOURCE_PINS:
            target = roots[pin.root_kind] / pin.relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.data)
        with patch("ecommerce_visual.adapters.legacy.main.source_pins.hashlib.file_digest") as digest:
            digest.return_value.hexdigest.side_effect = EXPECTED_DIGESTS
            report = verify_sources(source_root=roots["source"], svg_root=roots["svg"],
                                    font_root=roots["font"])
        self.assertEqual(report.status, "PASS")
        self.assertEqual(len(report.results), 16)
        self.assertEqual(tuple(r.asset_id for r in report.results),
                         tuple(p.asset_id for p in SOURCE_PINS))
        # One failed asset must block the aggregate, in every position.
        for index in range(16):
            with self.subTest(index=index):
                results = list(report.results)
                results[index] = replace(results[index], status="SHA_MISMATCH")
                self.assertEqual(VerificationReport(tuple(results)).status, "BLOCKED")
        self.assertEqual(VerificationReport(()).status, "BLOCKED")

    def test_real_reads_do_not_short_circuit_on_missing_asset(self):
        report = verify_sources(source_root=self.root, svg_root=self.root,
                                font_root=self.root)
        self.assertEqual(report.status, "BLOCKED")
        self.assertEqual(len(report.results), 16)
        self.assertTrue(all(r.status == "MISSING" for r in report.results))


if __name__ == "__main__":
    unittest.main()
