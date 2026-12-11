"""Synthetic boundary tests only. No network, product images, or model calls."""
from dataclasses import replace
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import struct
import zlib
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from PIL import Image, ImageFile
from ecommerce_visual.quality.engine_r01 import (
    run_qa, is_report_current, QAConfigError, MAIN_QA_PROFILE,
    CAROUSEL_QA_PROFILE, SKU_QA_PROFILE, DETAIL_QA_PROFILE,
)
from ecommerce_visual.quality.engine_r01.core import canonical
from ecommerce_visual.quality.engine_r01.legacy_image_details import _image_details


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class SyntheticDetector:
    """Test double, never installed in the shipped profile defaults."""
    descriptor = {"id": "synthetic-only", "version": "test-1", "code_sha256": "a" * 64}

    def __init__(self, state="PASS", change=None):
        self.state, self.change, self.calls = state, change, 0

    def check(self, rule_id, snapshot, task_context, binding):
        self.calls += 1
        result = {"status": self.state, "code": "SYNTHETIC_ONLY", "reason": "Synthetic contract exercise, not a visual assessment",
                  **{k: snapshot[k] for k in ("input_sha256", "asset_id", "slot_id")}, **binding,
                  "evidence": {"synthetic": True, "rule": rule_id}}
        if self.change:
            self.change(result, snapshot, task_context)
        return result


class UnifiedQATests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="qa-r01-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.images = self.root / "delivery"
        self.images.mkdir()
        self.ctx = {"task_id": "SYNTH-TASK-01", "product_id": "SYNTH-PRODUCT-01", "production_line": "MAIN"}
        self.profile = replace(MAIN_QA_PROFILE, expected_slots=("MAIN-01",), expected_size=(100, 100),
            min_pixels=10000, filename_pattern=r"SYNTH_MAIN_01\.(png|jpg)", delivery_root=str(self.images),
            report_dir=str(self.root / "reports"), modes={"product_structure": "optional"})
        self.asset = self.make_asset()

    def make_asset(self, name="SYNTH_MAIN_01.png", size=(100, 100), slot="MAIN-01", asset_id="SYNTH-ASSET-01", **options):
        path = self.images / name
        fmt = options.pop("format", "JPEG" if path.suffix == ".jpg" else "PNG")
        Image.new("RGB", size, (45, 100, 170)).save(path, format=fmt, **options)
        return {"asset_id": asset_id, "slot_id": slot, "product_id": self.ctx["product_id"],
                "image_path": str(path), "expected_sha256": digest(path.read_bytes())}

    def run_one(self, profile=None, asset=None, context=None):
        return run_qa(self.ctx if context is None else context, [self.asset if asset is None else asset], profile or self.profile)

    def rule(self, report, name):
        return next(x for x in report["assets"][0]["rule_results"] if x["rule_id"] == name)

    def group(self, report, name):
        return next(x for x in report["rule_results"] if x["rule_id"] == name)

    def test_01_correct_dimensions_and_report(self):
        before = Path(self.asset["image_path"]).read_bytes()
        report = self.run_one()
        self.assertEqual(report["overall_status"], "PASS")
        self.assertEqual(self.rule(report, "dimensions")["status"], "PASS")
        self.assertGreater(report["not_checked_count"], 0)
        self.assertEqual(report["input_sha256"], digest(before))
        self.assertEqual(json.loads(Path(report["report_path"]).read_bytes()), report)
        self.assertEqual(Path(self.asset["image_path"]).read_bytes(), before)
        self.assertFalse(report["release_authorized"])
        self.assertFalse(report["usage_authorized"])
        self.assertTrue(is_report_current(report, self.ctx, [self.asset], self.profile))

    def test_02_wrong_dimensions(self):
        asset = self.make_asset(size=(90, 100))
        report = self.run_one(asset=asset)
        self.assertEqual(self.rule(report, "dimensions")["status"], "FAIL")
        self.assertEqual(report["overall_status"], "FAIL")

    def test_03_wrong_aspect_independent_of_size(self):
        report = self.run_one(replace(self.profile, aspect_ratio=(4, 3)))
        self.assertEqual(self.rule(report, "dimensions")["status"], "PASS")
        self.assertEqual(self.rule(report, "aspect")["status"], "FAIL")

    def test_04_low_resolution(self):
        report = self.run_one(replace(self.profile, min_pixels=20000))
        self.assertEqual(self.rule(report, "resolution")["code"], "RESOLUTION_TOO_LOW")

    def test_05_missing_file(self):
        asset = {**self.asset, "image_path": str(self.images / "absent.png")}
        report = self.run_one(asset=asset)
        self.assertEqual(self.rule(report, "exists")["code"], "FILE_MISSING")
        self.assertNotEqual(report["overall_status"], "PASS")
        self.assertIsNone(report["input_sha256"])

    def test_06_corrupt_image(self):
        Path(self.asset["image_path"]).write_bytes(b"not an image")
        asset = {**self.asset, "expected_sha256": digest(b"not an image")}
        report = self.run_one(asset=asset)
        self.assertEqual(self.rule(report, "integrity")["status"], "FAIL")
        self.assertEqual(self.rule(report, "dimensions")["status"], "BLOCKED")

    def test_07_sha_mismatch(self):
        report = self.run_one(asset={**self.asset, "expected_sha256": "0" * 64})
        self.assertEqual(self.rule(report, "sha256")["status"], "FAIL")

    def test_08_bad_name(self):
        asset = self.make_asset(name="bad.png")
        self.assertEqual(self.rule(self.run_one(asset=asset), "filename")["status"], "FAIL")

    def test_09_missing_product(self):
        report = self.run_one(context={"task_id": "SYNTH", "production_line": "MAIN"})
        self.assertEqual(self.rule(report, "identity")["status"], "BLOCKED")

    def test_10_sku_mismatch(self):
        profile = replace(self.profile, name="SKU_QA_PROFILE", production_line="SKU", expected_slots=("SKU-01",))
        ctx = {**self.ctx, "production_line": "SKU", "sku_id": "SYNTH-SKU-A"}
        asset = {**self.asset, "slot_id": "SKU-01", "sku_id": "SYNTH-SKU-B"}
        self.assertEqual(self.rule(self.run_one(profile, asset, ctx), "identity")["status"], "FAIL")

    def test_11_required_rule_failure(self):
        profile = replace(self.profile, modes={"product_structure": "optional", "blur": "required"},
                          detectors={"blur": SyntheticDetector("FAIL")})
        report = self.run_one(profile)
        self.assertEqual(self.rule(report, "blur")["status"], "FAIL")
        self.assertEqual(report["fail_count"], 1)

    def test_12_warning_rule(self):
        profile = replace(self.profile, modes={"product_structure": "optional", "blur": "warning"},
                          detectors={"blur": SyntheticDetector("FAIL")})
        report = self.run_one(profile)
        self.assertEqual(report["overall_status"], "WARNING")
        self.assertEqual(report["warning_count"], 1)
        self.assertEqual(report["fail_count"], 0)

    def test_13_no_detector_never_passes(self):
        report = self.run_one(replace(self.profile, modes={}))
        self.assertEqual(report["overall_status"], "BLOCKED")
        self.assertEqual(self.rule(report, "product_structure")["code"], "NOT_IMPLEMENTED")
        self.assertEqual(self.rule(report, "ocr")["status"], "NOT_CHECKED")
        self.assertEqual(self.rule(report, "ocr")["code"], "NOT_IMPLEMENTED")

    def test_14_profiles_isolated(self):
        self.assertEqual({x.production_line for x in (MAIN_QA_PROFILE, CAROUSEL_QA_PROFILE, SKU_QA_PROFILE, DETAIL_QA_PROFILE)},
                         {"MAIN", "CAROUSEL", "SKU", "DETAIL"})
        car = replace(self.profile, name="CAROUSEL_QA_PROFILE", production_line="CAROUSEL", expected_slots=("CAR-01",), expected_size=(120, 120))
        report = self.run_one(car, {**self.asset, "slot_id": "CAR-01"}, {**self.ctx, "production_line": "CAROUSEL"})
        self.assertEqual(self.rule(report, "dimensions")["status"], "FAIL")
        self.assertEqual(self.run_one()["overall_status"], "PASS")
        self.assertIsNone(MAIN_QA_PROFILE.expected_size)
        self.assertIsNone(DETAIL_QA_PROFILE.expected_size)

    def test_15_report_counts_and_unique_publication(self):
        a, b = self.run_one(), self.run_one()
        self.assertNotEqual(a["report_path"], b["report_path"])
        self.assertTrue(Path(a["report_path"]).exists())
        results = a["rule_results"] + a["assets"][0]["rule_results"]
        for state, key in (("PASS", "pass_count"), ("WARNING", "warning_count"), ("FAIL", "fail_count"), ("BLOCKED", "blocked_count"), ("NOT_CHECKED", "not_checked_count")):
            self.assertEqual(a[key], sum(r["status"] == state for r in results))
        for key in ("task_id", "product_id", "production_line", "slot_id", "asset_id", "image_path", "input_sha256", "qa_profile", "rule_results", "overall_status", "report_path"):
            self.assertIn(key, a)
            self.assertIn(key, a["assets"][0])

    def test_16_old_qa_invalid_after_image_change(self):
        report = self.run_one()
        Image.new("RGB", (100, 100), "red").save(self.asset["image_path"])
        self.assertFalse(is_report_current(report, self.ctx, [self.asset], self.profile))
        self.assertEqual(self.rule(self.run_one(), "sha256")["status"], "FAIL")

    def test_17_old_qa_invalid_after_context_profile_or_plan_change(self):
        report = self.run_one()
        self.assertFalse(is_report_current(report, {**self.ctx, "product_id": "OTHER"}, [self.asset], self.profile))
        self.assertFalse(is_report_current(report, self.ctx, [self.asset], replace(self.profile, min_pixels=9999)))
        self.assertFalse(is_report_current(report, self.ctx, [{**self.asset, "expected_sha256": "0" * 64}], self.profile))
        report["overall_status"] = "FAIL"
        self.assertFalse(is_report_current(report, self.ctx, [self.asset], self.profile))

    def test_18_quantity_order_and_asset_ids(self):
        assets = [self.make_asset(name=f"CAR-{i:02}.png", slot=f"CAR-{i:02}", asset_id=f"A{i}") for i in range(1, 5)]
        profile = replace(self.profile, name="CAROUSEL_QA_PROFILE", production_line="CAROUSEL", expected_slots=tuple(a["slot_id"] for a in assets), filename_pattern=r"CAR-0[1-4]\.png")
        context = {**self.ctx, "production_line": "CAROUSEL"}
        self.assertEqual(run_qa(context, assets, profile)["overall_status"], "PASS")
        self.assertEqual(self.group(run_qa(context, list(reversed(assets)), profile), "sequence")["status"], "FAIL")
        self.assertEqual(self.group(run_qa(context, assets[:-1], profile), "quantity")["status"], "FAIL")
        assets[1]["asset_id"] = assets[0]["asset_id"]
        self.assertEqual(self.group(run_qa(context, assets, profile), "asset_uniqueness")["status"], "FAIL")

    def test_19_product_mismatch_and_slot_binding(self):
        self.assertEqual(self.rule(self.run_one(asset={**self.asset, "product_id": "OTHER"}), "identity")["status"], "FAIL")
        self.assertEqual(self.rule(self.run_one(context={**self.ctx, "slot_id": "MAIN-02"}), "identity")["status"], "FAIL")

    def test_20_detail_width_and_height_range(self):
        asset = self.make_asset(size=(100, 350), slot="DETAIL-01")
        profile = replace(DETAIL_QA_PROFILE, expected_slots=("DETAIL-01",), expected_width=100, min_height=200, max_height=500,
            min_pixels=20000, filename_pattern=self.profile.filename_pattern, delivery_root=self.profile.delivery_root,
            report_dir=self.profile.report_dir, modes={"product_structure": "optional"})
        ctx = {**self.ctx, "production_line": "DETAIL"}
        self.assertEqual(self.run_one(profile, asset, ctx)["overall_status"], "PASS")
        self.assertEqual(self.rule(self.run_one(replace(profile, max_height=300), asset, ctx), "dimensions")["status"], "FAIL")
        self.assertEqual(self.rule(self.run_one(profile, asset, ctx), "aspect")["status"], "NOT_CHECKED")

    def test_21_directory_and_extension(self):
        report = self.run_one(replace(self.profile, delivery_root=str(self.root / "other")))
        self.assertEqual(self.rule(report, "directory")["status"], "FAIL")
        asset = self.make_asset(name="wrong.jpg", format="PNG")
        self.assertEqual(self.rule(self.run_one(asset=asset), "format")["status"], "FAIL")

    def test_22_blocking_rule(self):
        profile = replace(self.profile, modes={"product_structure": "optional", "blur": "blocking"}, detectors={"blur": SyntheticDetector("FAIL")})
        self.assertEqual(self.rule(self.run_one(profile), "blur")["status"], "BLOCKED")

    def test_23_detector_receipt_cross_binding_rejected(self):
        for key in ("input_sha256", "asset_id", "slot_id", "context_sha256", "profile_sha256"):
            with self.subTest(key=key):
                detector = SyntheticDetector(change=lambda r, s, c, k=key: r.update({k: "wrong"}))
                profile = replace(self.profile, modes={"product_structure": "optional", "ocr": "required"}, detectors={"ocr": detector})
                rule = self.rule(self.run_one(profile), "ocr")
                self.assertEqual(rule["status"], "BLOCKED")
                self.assertEqual(rule["code"], "DETECTOR_ERROR")

    def test_24_product_detector_requires_formal_facts(self):
        detector = SyntheticDetector()
        profile = replace(self.profile, modes={}, detectors={"product_structure": detector})
        self.assertEqual(self.rule(self.run_one(profile), "product_structure")["code"], "FORMAL_FACTS_REQUIRED")
        self.assertEqual(detector.calls, 0)
        record = {"product_id": self.ctx["product_id"], "material": "SYNTHETIC FACT ONLY"}
        ctx = {**self.ctx, "facts": {"record": record, "source_ref": "synthetic://formal-record",
            "record_sha256": digest(canonical(record)), "approval_ref": "synthetic://owner-confirmation"}}
        report = self.run_one(profile, context=ctx)
        self.assertEqual(self.rule(report, "product_structure")["status"], "PASS")
        self.assertEqual(detector.calls, 1)
        self.assertFalse(report["usage_authorized"])
        ctx["facts"]["record"]["material"] = "tampered"
        self.assertEqual(self.rule(self.run_one(profile, context=ctx), "product_structure")["status"], "BLOCKED")

    def test_25_detector_exception_and_non_json_evidence(self):
        def bad(result, snapshot, context):
            raise RuntimeError("synthetic failure")
        for change in (bad, lambda r, s, c: r.update(evidence={"bad": object()})):
            profile = replace(self.profile, modes={"product_structure": "optional", "ocr": "required"}, detectors={"ocr": SyntheticDetector(change=change)})
            self.assertEqual(self.rule(self.run_one(profile), "ocr")["code"], "DETECTOR_ERROR")

    def test_26_file_modified_by_detector_is_rejected(self):
        def mutate(result, snapshot, context):
            Image.new("RGB", (100, 100), "yellow").save(snapshot["image_path"])
        profile = replace(self.profile, detectors={"ocr": SyntheticDetector(change=mutate)})
        report = self.run_one(profile)
        self.assertEqual(self.rule(report, "input_unchanged")["status"], "FAIL")
        self.assertFalse(is_report_current(report, self.ctx, [self.asset], profile))

    def test_27_atomic_write_failure_blocks_and_leaves_no_report(self):
        with patch("ecommerce_visual.quality.engine_r01.core.os.replace", side_effect=OSError("synthetic denied")):
            report = self.run_one()
        self.assertEqual(report["overall_status"], "BLOCKED")
        self.assertIsNone(report["report_path"])
        self.assertEqual(self.group(report, "report_persistence")["code"], "REPORT_WRITE_FAILED")
        self.assertEqual(list((self.root / "reports").iterdir()), [])

    def test_28_missing_config_and_critical_downgrade(self):
        self.assertEqual(self.run_one(replace(self.profile, expected_size=None))["overall_status"], "BLOCKED")
        self.assertEqual(self.run_one(replace(self.profile, expected_slots=()))["overall_status"], "BLOCKED")
        self.assertIsNone(self.run_one(replace(self.profile, report_dir=None))["report_path"])
        with self.assertRaises(QAConfigError): self.run_one(replace(self.profile, modes={"identity": "optional"}))
        with self.assertRaises(QAConfigError): self.run_one(replace(self.profile, ratio_tolerance=-1))
        with self.assertRaises(QAConfigError): self.run_one(replace(self.profile, allowed_formats=("GIF",)))

    def test_29_pixel_and_file_limits(self):
        self.assertEqual(self.rule(self.run_one(replace(self.profile, max_decode_pixels=9999)), "integrity")["code"], "PIXEL_LIMIT")
        report = self.run_one(replace(self.profile, max_file_bytes=5))
        self.assertEqual(self.rule(report, "exists")["code"], "FILE_TOO_LARGE")
        self.assertNotEqual(report["overall_status"], "PASS")

    def test_30_dpi_and_declared_regions_are_not_visual_checks(self):
        asset = self.make_asset(dpi=(300, 300))
        profile = replace(self.profile, min_dpi=250, regions={"logo": (1, 1, 20, 20)}, modes={"product_structure": "optional", "dpi": "required", "declared_region_bounds": "required"})
        report = self.run_one(profile, asset)
        self.assertEqual(self.rule(report, "dpi")["status"], "PASS")
        self.assertEqual(self.rule(report, "declared_region_bounds")["status"], "PASS")
        self.assertEqual(self.rule(report, "logo_position")["status"], "NOT_CHECKED")
        self.assertEqual(self.rule(self.run_one(replace(profile, regions={"logo": (0, 0, 101, 20)}), asset), "declared_region_bounds")["status"], "FAIL")

    def test_31_reused_decoder_png_and_jpeg(self):
        for extension, mime in (("png", "image/png"), ("jpg", "image/jpeg")):
            asset = self.make_asset(name="SYNTH_MAIN_01." + extension)
            self.assertEqual(_image_details(Path(asset["image_path"]).read_bytes()), ((100, 100), mime))
            self.assertEqual(self.run_one(asset=asset)["overall_status"], "PASS")

    def test_32_reused_decoder_rejects_truncation_and_appended_bytes(self):
        for extension in ("png", "jpg"):
            asset = self.make_asset(name="SYNTH_MAIN_01." + extension)
            raw = Path(asset["image_path"]).read_bytes()
            for broken in (raw[:-10], raw + b"trailing"):
                with self.subTest(extension=extension, size=len(broken)):
                    with self.assertRaises(ValueError): _image_details(broken)

    def test_33_reused_decoder_rejects_animated_single_frame_apng_and_exif(self):
        stream = BytesIO()
        Image.new("RGB", (10, 10), "red").save(stream, format="PNG", save_all=True,
            append_images=[Image.new("RGB", (10, 10), "blue")], duration=100, loop=0)
        with self.assertRaises(ValueError): _image_details(stream.getvalue())
        stream = BytesIO()
        Image.new("RGB", (10, 10)).save(stream, format="PNG", save_all=True)
        # Reuse the migration test's valid one-frame APNG control-chunk construction.
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        controls = chunk(b"acTL", struct.pack(">II", 1, 0)) + chunk(b"fcTL", struct.pack(">IIIIIHHBB", 0, 10, 10, 0, 0, 1, 10, 0, 0))
        raw = stream.getvalue(); apng = raw[:33] + controls + raw[33:]
        with Image.open(BytesIO(apng)) as image:
            image.load()
            self.assertEqual(image.n_frames, 1)
            self.assertEqual(image.get_format_mimetype(), "image/apng")
        with self.assertRaises(ValueError): _image_details(apng)
        stream = BytesIO()
        exif = Image.Exif(); exif[274] = 6
        Image.new("RGB", (10, 10)).save(stream, format="JPEG", exif=exif)
        with self.assertRaises(ValueError): _image_details(stream.getvalue())

    def test_34_decoder_global_setting_not_modified(self):
        with patch.object(ImageFile, "LOAD_TRUNCATED_IMAGES", True):
            report = self.run_one()
            self.assertEqual(self.rule(report, "integrity")["code"], "DECODER_ENVIRONMENT")
            self.assertTrue(ImageFile.LOAD_TRUNCATED_IMAGES)
        self.assertFalse(ImageFile.LOAD_TRUNCATED_IMAGES)

    def test_35_unsupported_format_and_missing_expected_sha(self):
        asset = self.make_asset(name="SYNTH_MAIN_01.gif", format="GIF")
        self.assertEqual(self.rule(self.run_one(asset=asset), "format")["status"], "FAIL")
        self.assertEqual(self.rule(self.run_one(asset={**self.asset, "expected_sha256": None}), "sha256")["status"], "BLOCKED")

    def test_36_mutable_profile_change_during_detector_is_rejected(self):
        detector = SyntheticDetector(change=lambda r, s, c: detector.descriptor.update(version="changed"))
        detector.descriptor = dict(SyntheticDetector.descriptor)
        profile = replace(self.profile, detectors={"ocr": detector})
        with self.assertRaises(QAConfigError): self.run_one(profile)
        self.assertFalse((self.root / "reports").exists())

    def test_37_empty_assets_and_invalid_paths_cannot_pass(self):
        self.assertNotEqual(run_qa(self.ctx, [], self.profile)["overall_status"], "PASS")
        report = self.run_one(asset={**self.asset, "image_path": None})
        self.assertNotEqual(report["overall_status"], "PASS")
        self.assertFalse(is_report_current(report, self.ctx, [{**self.asset, "image_path": None}], self.profile))

    def test_38_detector_not_called_on_identity_mismatch(self):
        detector = SyntheticDetector()
        profile = replace(self.profile, detectors={"ocr": detector}, modes={"product_structure": "optional", "ocr": "required"})
        for overrides in ({"product_id": "OTHER"}, {"asset_id": None}, {"slot_id": "UNEXPECTED"}):
            report = self.run_one(profile, {**self.asset, **overrides})
            self.assertEqual(self.rule(report, "ocr")["code"], "IDENTITY_PREREQUISITE")
            self.assertEqual(detector.calls, 0)

    def test_39_saved_json_can_be_verified_and_missing_image_invalidates(self):
        report = self.run_one()
        saved = json.loads(Path(report["report_path"]).read_bytes())
        self.assertEqual(saved["slot_id"], "MAIN-01")
        self.assertTrue(is_report_current(saved, self.ctx, [self.asset], self.profile))
        Path(self.asset["image_path"]).unlink()
        self.assertFalse(is_report_current(saved, self.ctx, [self.asset], self.profile))


if __name__ == "__main__":
    unittest.main(verbosity=2)
