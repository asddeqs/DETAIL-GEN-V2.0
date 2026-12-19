"""Synthetic files + actual unchanged QA candidate; no production or network."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from PIL import Image
from ecommerce_visual.delivery.engine_r01 import prepare_delivery, commit_delivery, inspect_delivery, DeliveryProfile
from ecommerce_visual.delivery.engine_r01 import core
from ecommerce_visual.delivery.engine_r01.archive_tools import verify_zip, build_zip
from ecommerce_visual.delivery.engine_r01.legacy_files import BaselineError


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class AutoDeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Explicit local test dependency, not a hardcoded device path or copied QA implementation.
        package = Path(os.environ["V2_QA_ENGINE_PACKAGE"])
        spec = importlib.util.spec_from_file_location("qa_candidate_for_delivery_tests", package / "__init__.py",
                                                    submodule_search_locations=[str(package)])
        cls.qa = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.qa
        spec.loader.exec_module(cls.qa)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="delivery-r01-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.output = self.root / "deliveries"
        self.counter = 0
        self.ctx = {"task_id": "SYNTH-TASK", "product_id": "SYNTH-PRODUCT", "production_line": "MAIN",
                    "delivery_version": "v001", "sku_ids": [], "expected_assets": [], "qa_bindings": {}}
        self.assets = []
        self.profile = DeliveryProfile(str(self.output), (str(self.inputs),),
            required_qa_rules={line: ("identity", "exists", "sha256", "format", "integrity", "dimensions",
                                    "resolution", "filename", "directory", "input_unchanged")
                               for line in ("MAIN", "CAROUSEL", "SKU", "DETAIL")})
        self.add_image("MAIN-01", 1)
        self.rebuild_qa()

    def add_image(self, slot, sequence, sku=None):
        self.counter += 1
        path = self.inputs / f"synthetic-{self.counter}.png"
        Image.new("RGB", (16, 16), (self.counter * 31 % 255, 40, 120)).save(path)
        item = {"asset_id": f"SYNTH-A{self.counter}", "slot_id": slot, "sku_id": sku, "sequence": sequence,
                "role": "IMAGE", "product_id": self.ctx["product_id"], "task_id": self.ctx["task_id"],
                "production_line": self.ctx["production_line"], "source_path": str(path)}
        self.assets.append(item)
        self.ctx["expected_assets"].append({k: item[k] for k in ("asset_id", "slot_id", "sku_id", "sequence", "role")} |
                                          {"extension": ".png", "expected_sha256": sha(path)})
        return item

    def rebuild_qa(self, *, warning=False, blocked=False, failure=False):
        self.reports = []
        self.ctx["qa_bindings"] = {}
        groups = self.ctx["sku_ids"] if self.ctx["production_line"] == "SKU" else [None]
        for sku in groups:
            items = [a for a in self.assets if a["role"] == "IMAGE" and a["sku_id"] == sku]
            if not items:
                continue
            qctx = {k: self.ctx[k] for k in ("task_id", "product_id", "production_line")}
            if sku is not None:
                qctx["sku_id"] = sku
            modes = {} if blocked else {"product_structure": "optional"}
            if warning:
                modes["dimensions"] = "warning"
            template = getattr(self.qa, self.ctx["production_line"] + "_QA_PROFILE")
            qp = replace(template, expected_slots=tuple(a["slot_id"] for a in items),
                         expected_size=(17, 17) if warning or failure else (16, 16), min_pixels=256,
                         filename_pattern=r"synthetic-\d+\.png", delivery_root=str(self.inputs),
                         report_dir=str(self.root / "qa-reports"), modes=modes)
            qassets = []
            for a in items:
                record = {k: a[k] for k in ("asset_id", "slot_id", "product_id")}
                if sku is not None:
                    record["sku_id"] = sku
                record.update(image_path=a["source_path"], expected_sha256=sha(a["source_path"]))
                qassets.append(record)
            report = self.qa.run_qa(qctx, qassets, qp)
            self.reports.append(report)
            self.ctx["qa_bindings"][report["report_sha256"]] = {"context": qctx, "profile_sha256": report["qa_profile"]["sha256"]}

    def plan(self, profile=None):
        return prepare_delivery(self.ctx, self.assets, self.reports, profile or self.profile)

    def authorized(self, plan=None):
        plan = deepcopy(self.plan() if plan is None else plan)
        self.assertEqual(plan["delivery_status"], "PREPARED", plan["errors"])
        plan["authorization"] = {k: plan[k] for k in ("delivery_id", "task_id", "product_id", "production_line", "delivery_version", "plan_sha256")}
        plan["authorization"].update(action="COMMIT_DELIVERY", authority_kind="EXPLICIT_TASK_APPROVAL",
                                     approved_by="synthetic-test-operator", approval_ref="synthetic://task-approval")
        return plan

    def rejected(self, plan):
        self.assertEqual(plan["delivery_status"], "BLOCKED")
        self.assertTrue(plan["errors"])
        self.assertFalse(self.output.exists())

    def test_01_normal_single_product(self):
        before = sha(self.assets[0]["source_path"])
        plan = self.authorized()
        result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "COMMITTED", result["errors"])
        self.assertEqual(sha(self.assets[0]["source_path"]), before)
        self.assertEqual(result["asset_count"], 1)
        self.assertEqual(sha(result["zip_path"]), result["zip_sha256"])
        self.assertFalse(result["publication_authorized"])
        self.assertEqual(inspect_delivery(plan), result)

    def test_02_multiple_skus(self):
        self.ctx.update(production_line="SKU", sku_ids=["SKU-A", "SKU-B"], expected_assets=[])
        self.assets = []
        self.add_image("SKU-01", 1, "SKU-A")
        self.add_image("SKU-01", 1, "SKU-B")
        self.rebuild_qa()
        plan = self.authorized()
        self.assertIn("SKU/SKU-A/001/", plan["file_list"][0]["path"])
        self.assertIn("SKU/SKU-B/001/", plan["file_list"][1]["path"])
        result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "COMMITTED", result["errors"])
        self.assertEqual(result["sku_id"], ["SKU-A", "SKU-B"])

    def test_03_carousel_order(self):
        self.ctx.update(production_line="CAROUSEL", expected_assets=[])
        self.assets = []
        for i in range(1, 5):
            self.add_image(f"CAR-{i:02}", i)
        self.rebuild_qa()
        plan = self.authorized()
        result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "COMMITTED", result["errors"])
        with zipfile.ZipFile(result["zip_path"]) as z:
            names = z.namelist()[:4]
            self.assertEqual(names, [r["path"] for r in plan["file_list"]])
            manifest = json.loads(z.read("MANIFEST/manifest.json"))
            self.assertEqual(manifest["asset_order"], [a["asset_id"] for a in self.assets])
        self.assets.reverse()
        self.assertEqual(self.plan()["delivery_status"], "BLOCKED")
        self.assertEqual(sha(result["zip_path"]), result["zip_sha256"])

    def test_04_product_mix_blocked(self):
        self.assets[0]["product_id"] = "OTHER-PRODUCT"
        self.rejected(self.plan())

    def test_05_sku_mix_blocked(self):
        self.ctx.update(production_line="SKU", sku_ids=["SKU-A"])
        self.assets[0].update(production_line="SKU", sku_id="SKU-B")
        self.ctx["expected_assets"][0]["sku_id"] = "SKU-B"
        self.rejected(self.plan())

    def test_06_missing_file(self):
        Path(self.assets[0]["source_path"]).unlink()
        self.rejected(self.plan())

    def test_07_duplicate_content_and_source(self):
        self.add_image("MAIN-02", 2)
        a, b = self.assets
        Path(b["source_path"]).write_bytes(Path(a["source_path"]).read_bytes())
        self.ctx["expected_assets"][1]["expected_sha256"] = sha(b["source_path"])
        self.rebuild_qa()
        self.rejected(self.plan())
        b["source_path"] = a["source_path"]
        self.rejected(self.plan())

    def test_08_source_sha_mismatch(self):
        self.ctx["expected_assets"][0]["expected_sha256"] = "0" * 64
        self.rejected(self.plan())

    def test_09_real_qa_fail_and_blocked(self):
        self.rebuild_qa(failure=True)
        self.assertEqual(self.reports[0]["overall_status"], "FAIL")
        self.rejected(self.plan())
        self.rebuild_qa(blocked=True)
        self.assertEqual(self.reports[0]["overall_status"], "BLOCKED")
        self.rejected(self.plan())

    def test_10_warning_policy(self):
        self.rebuild_qa(warning=True)
        self.assertEqual(self.reports[0]["overall_status"], "WARNING")
        self.rejected(self.plan())
        plan = self.authorized(self.plan(replace(self.profile, allow_warnings=True)))
        result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "COMMITTED", result["errors"])
        self.assertTrue(result["warnings"])
        with zipfile.ZipFile(result["zip_path"]) as z:
            self.assertTrue(json.loads(z.read("REPORT/package.json"))["warnings"])

    def test_11_path_escape_and_device_names(self):
        for field, value in (("product_id", ".."), ("task_id", "CON"), ("delivery_version", "../escape")):
            ctx = deepcopy(self.ctx)
            ctx[field] = value
            self.rejected(prepare_delivery(ctx, self.assets, self.reports, self.profile))
        profile = replace(self.profile, input_roots=(str(self.root / "not-approved"),))
        self.rejected(self.plan(profile))
        templates = dict(self.profile.naming_templates)
        templates["MAIN"] = "../" + templates["MAIN"]
        self.rejected(self.plan(replace(self.profile, naming_templates=templates)))

    def test_12_history_overwrite_blocked(self):
        first_plan = self.authorized()
        first = commit_delivery(first_plan)
        self.assertEqual(first["delivery_status"], "COMMITTED", first["errors"])
        original = Path(first["zip_path"]).read_bytes()
        second = self.plan()
        self.assertEqual(second["delivery_status"], "BLOCKED")
        self.assertEqual(Path(first["zip_path"]).read_bytes(), original)

    def test_13_zip_crc_detects_corruption(self):
        result = commit_delivery(self.authorized())
        self.assertTrue(result["verification"]["crc_verified"])
        original_build = core.build_zip
        def corrupt(path, root, records):
            original_build(path, root, records)
            data = bytearray(Path(path).read_bytes())
            with zipfile.ZipFile(path) as z:
                info = z.infolist()[0]
                start = info.header_offset
                name_len, extra_len = struct.unpack_from("<HH", data, start + 26)
                offset = start + 30 + name_len + extra_len
                data[offset] ^= 0xFF
            Path(path).write_bytes(data)
        self.ctx["delivery_version"] = "v002"
        with patch.object(core, "build_zip", corrupt):
            failure = commit_delivery(self.authorized())
        self.assertNotEqual(failure["delivery_status"], "COMMITTED")
        self.assertFalse((self.output / "SYNTH-PRODUCT/SYNTH-TASK/v002").exists())

    def test_14_zip_member_sha_verified(self):
        result = commit_delivery(self.authorized())
        self.assertTrue(result["verification"]["member_sha_verified"])
        wrong = deepcopy(result["file_list"])
        wrong[0]["sha256"] = "0" * 64
        with self.assertRaises(BaselineError):
            verify_zip(result["zip_path"], wrong)

    def test_15_manifest_complete(self):
        result = commit_delivery(self.authorized())
        self.assertEqual(result["file_count"], len(result["file_list"]))
        with zipfile.ZipFile(result["zip_path"]) as z:
            self.assertEqual(z.namelist(), [r["path"] for r in result["file_list"]])
            for record in result["file_list"]:
                self.assertEqual(hashlib.sha256(z.read(record["path"])).hexdigest(), record["sha256"])
            manifest = json.loads(z.read("MANIFEST/sha256.json"))
            self.assertNotIn(manifest["self_excluded"], [r["path"] for r in manifest["files"]])
            for record in manifest["files"]:
                self.assertEqual(hashlib.sha256(z.read(record["path"])).hexdigest(), record["sha256"])
            identity_manifest = json.loads(z.read("MANIFEST/manifest.json"))
            self.assertEqual(identity_manifest["assets"], result["asset_list"])
            self.assertEqual(identity_manifest["production_line"], self.ctx["production_line"])

    def test_16_midway_failure_diagnostics_retained(self):
        plan = self.authorized()
        with patch.object(core, "build_zip", side_effect=OSError("synthetic disk failure")):
            result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "FAILED")
        self.assertTrue(Path(result["diagnostic_path"]).is_file())
        self.assertFalse(Path(plan["target_directory"]).exists())
        staged = self.output / ".attempts" / plan["delivery_id"] / "candidate"
        self.assertTrue(staged.is_dir())
        self.assertTrue(list(staged.rglob("*.png")))

    def test_17_repeat_idempotence_and_new_version_retry(self):
        plan = self.authorized()
        with patch.object(core, "build_zip", side_effect=OSError("synthetic failure")):
            failed = commit_delivery(plan)
        self.assertEqual(commit_delivery(plan)["delivery_status"], "BLOCKED")
        self.assertEqual(self.plan()["delivery_status"], "BLOCKED")
        self.ctx.update(delivery_version="v002", retry_of=plan["delivery_id"])
        new_plan = self.authorized()
        result = commit_delivery(new_plan)
        self.assertEqual(result["delivery_status"], "COMMITTED", result["errors"])
        self.assertEqual(result["retry_of"], plan["delivery_id"])
        before = sha(result["zip_path"])
        self.assertEqual(commit_delivery(new_plan), result)
        self.assertEqual(sha(result["zip_path"]), before)
        self.assertTrue(Path(failed["diagnostic_path"]).exists())

    def test_18_prepare_commit_authorization_isolation(self):
        plan = self.plan()
        self.assertEqual(plan["delivery_status"], "PREPARED", plan["errors"])
        self.assertFalse(self.output.exists())
        self.assertIsNone(plan["authorization"])
        result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertEqual(result["errors"][0]["code"], "AUTHORIZATION_REQUIRED")
        self.assertFalse(self.output.exists())

    def test_19_unapproved_extra_asset_blocked_and_unlisted_file_not_collected(self):
        self.add_image("MAIN-02", 2)
        self.ctx["expected_assets"].pop()
        self.rejected(self.plan())
        self.assets.pop()
        extra = self.inputs / "not-for-delivery.txt"
        extra.write_text("unrelated original material", encoding="utf-8")
        result = commit_delivery(self.authorized())
        self.assertEqual(result["delivery_status"], "COMMITTED", result["errors"])
        with zipfile.ZipFile(result["zip_path"]) as z:
            self.assertFalse(any("not-for-delivery" in n for n in z.namelist()))
        self.assertTrue(extra.exists())

    def test_20_qa_report_context_profile_and_missing_pins(self):
        good = deepcopy(self.ctx["qa_bindings"])
        report = self.reports[0]
        report["scope"] = "tampered"
        self.rejected(self.plan())
        self.rebuild_qa()
        key = self.reports[0]["report_sha256"]
        self.ctx["qa_bindings"][key]["context"]["product_id"] = "OTHER"
        self.rejected(self.plan())
        self.ctx["qa_bindings"] = good
        self.rebuild_qa()
        key = self.reports[0]["report_sha256"]
        self.ctx["qa_bindings"][key]["profile_sha256"] = "0" * 64
        self.rejected(self.plan())
        self.ctx["qa_bindings"] = {}
        self.rejected(self.plan())

    def test_21_source_changes_after_prepare(self):
        plan = self.authorized()
        Image.new("RGB", (16, 16), "orange").save(self.assets[0]["source_path"])
        result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertTrue(Path(result["diagnostic_path"]).is_file())
        self.assertFalse(Path(plan["target_directory"]).exists())

    def test_22_source_changes_during_zip(self):
        original = core.build_zip
        def change(path, root, records):
            original(path, root, records)
            Image.new("RGB", (16, 16), "orange").save(self.assets[0]["source_path"])
        plan = self.authorized()
        with patch.object(core, "build_zip", change):
            result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertEqual(result["errors"][0]["code"], "SOURCE_CHANGED")
        self.assertFalse(Path(plan["target_directory"]).exists())

    def test_23_staged_file_tamper_blocks_promotion(self):
        original = core.build_zip
        def change(path, root, records):
            original(path, root, records)
            (Path(root) / records[0]["path"]).write_bytes(b"changed after archiving")
        plan = self.authorized()
        with patch.object(core, "build_zip", change):
            result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertEqual(result["errors"][0]["code"], "TREE_SHA_MISMATCH")
        self.assertFalse(Path(plan["target_directory"]).exists())

    def test_24_unregistered_zip_member_is_rejected(self):
        original = core.build_zip
        def extra(path, root, records):
            original(path, root, records)
            with zipfile.ZipFile(path, "a") as z:
                z.writestr("unapproved.txt", b"unexpected")
        plan = self.authorized()
        with patch.object(core, "build_zip", extra):
            result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertFalse(Path(plan["target_directory"]).exists())

    def test_25_old_qa_cannot_bind_new_bytes(self):
        path = Path(self.assets[0]["source_path"])
        Image.new("RGB", (16, 16), "orange").save(path)
        self.ctx["expected_assets"][0]["expected_sha256"] = sha(path)
        result = self.plan()
        self.rejected(result)
        self.assertEqual(result["errors"][0]["code"], "QA_IMAGE_SHA")

    def test_26_plan_and_authorization_tamper(self):
        plan = self.authorized()
        plan["file_list"][0]["path"] = "MAIN/tampered.png"
        result = commit_delivery(plan)
        self.assertEqual(result["errors"][0]["code"], "PLAN_CHANGED")
        self.assertFalse(self.output.exists())
        plan = self.authorized()
        plan["authorization"]["delivery_id"] = "ANOTHER"
        result = commit_delivery(plan)
        self.assertEqual(result["errors"][0]["code"], "AUTHORIZATION_BINDING")
        self.assertFalse(self.output.exists())

    def test_27_concurrent_same_version_only_one_commit(self):
        plans = [self.authorized(), self.authorized()]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(commit_delivery, plans))
        self.assertEqual(sum(r["delivery_status"] == "COMMITTED" for r in results), 1, results)
        winner = next(r for r in results if r["delivery_status"] == "COMMITTED")
        self.assertEqual(sha(winner["zip_path"]), winner["zip_sha256"])
        self.assertEqual(len(list((self.output / "SYNTH-PRODUCT").rglob("package.zip"))), 1)

    def test_28_read_only_reconciliation_uses_immutable_delivered_copy(self):
        plan = self.authorized()
        result = commit_delivery(plan)
        before = {str(p): sha(p) for p in self.output.rglob("*") if p.is_file()}
        Image.new("RGB", (16, 16), "orange").save(self.assets[0]["source_path"])
        self.assertEqual(inspect_delivery(plan), result)
        after = {str(p): sha(p) for p in self.output.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_29_corrupt_final_zip_blocks_reconciliation(self):
        plan = self.authorized()
        result = commit_delivery(plan)
        path = Path(result["zip_path"])
        path.write_bytes(path.read_bytes() + b"corruption")
        before = path.read_bytes()
        self.assertEqual(inspect_delivery(plan)["delivery_status"], "BLOCKED")
        self.assertEqual(commit_delivery(plan)["delivery_status"], "BLOCKED")
        self.assertEqual(path.read_bytes(), before)

    def test_30_extra_final_file_blocks_reconciliation(self):
        plan = self.authorized()
        commit_delivery(plan)
        extra = Path(plan["target_directory"]) / "unregistered.txt"
        extra.write_text("unexpected", encoding="utf-8")
        result = inspect_delivery(plan)
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertEqual(result["errors"][0]["code"], "TREE_INVENTORY")
        self.assertTrue(extra.exists())

    def test_31_unsafe_and_duplicate_zip_names_rejected(self):
        for names in (["../escape"], ["/absolute"], ["X.txt", "x.txt"]):
            path = self.root / ("bad-" + str(len(names)) + "-" + str(len(names[0])) + ".zip")
            with zipfile.ZipFile(path, "w") as z:
                for name in names:
                    z.writestr(name, b"x")
            records = [{"path": n, "sha256": hashlib.sha256(b"x").hexdigest(), "bytes": 1} for n in names]
            with self.assertRaises(BaselineError):
                verify_zip(path, records)

    def test_32_windows_reparse_path_rejected_before_resolution(self):
        from types import SimpleNamespace
        original = Path.lstat
        def reparse(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if path == self.inputs:
                return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=1024)
            return info
        with patch.object(Path, "lstat", reparse):
            result = self.plan()
        self.rejected(result)
        self.assertEqual(result["errors"][0]["code"], "LINK_OR_REPARSE_REJECTED")

    def test_33_related_document_requires_approval(self):
        path = self.inputs / "approved-notes.txt"
        path.write_text("synthetic handoff notes", encoding="utf-8")
        doc = {**self.assets[0], "asset_id": "DOC-A", "slot_id": "DOC-01", "sequence": 2,
               "role": "DOCUMENT", "source_path": str(path)}
        self.assets.append(doc)
        self.ctx["expected_assets"].append({k: doc[k] for k in ("asset_id", "slot_id", "sku_id", "sequence", "role")} |
                                          {"extension": ".txt", "expected_sha256": sha(path)})
        self.rejected(self.plan())
        self.ctx["document_approvals"] = {"DOC-A": {"sha256": sha(path), "source_ref": "synthetic://notes",
                                                 "approval_ref": "synthetic://approved-document"}}
        result = commit_delivery(self.authorized())
        self.assertEqual(result["delivery_status"], "COMMITTED", result["errors"])
        self.assertEqual(result["asset_count"], 2)
        self.assertTrue(path.exists())

    def test_34_line_configuration_and_default_required_product_check(self):
        default = DeliveryProfile(str(self.output), (str(self.inputs),))
        result = self.plan(default)
        self.rejected(result)
        self.assertEqual(result["errors"][0]["code"], "QA_COVERAGE_MISSING")
        self.ctx["production_line"] = "DETAIL"
        self.assets[0].update(production_line="DETAIL", slot_id="DETAIL-01")
        self.ctx["expected_assets"][0]["slot_id"] = "DETAIL-01"
        self.rebuild_qa()
        folders = dict(self.profile.line_directories)
        folders["DETAIL"] = "LONGPAGE"
        profile = replace(self.profile, line_directories=folders, sequence_directories=False)
        plan = self.authorized(self.plan(profile))
        self.assertTrue(plan["file_list"][0]["path"].startswith("LONGPAGE/"))
        self.assertEqual(commit_delivery(plan)["delivery_status"], "COMMITTED")
        self.assertEqual(self.profile.line_directories["DETAIL"], "DETAIL")

    def test_35_limits_and_naming_contract(self):
        for change in ({"max_file_bytes": 5}, {"max_total_bytes": 1}, {"max_metadata_bytes": 1}, {"max_files": 0}):
            self.rejected(self.plan(replace(self.profile, **change)))
        templates = dict(self.profile.naming_templates)
        templates["MAIN"] = "{product_id}.png"
        self.rejected(self.plan(replace(self.profile, naming_templates=templates)))

    def test_36_history_appearing_at_promotion_is_not_overwritten(self):
        original = core._publish
        def competing(candidate, target):
            target.mkdir()
            (target / "previous.txt").write_bytes(b"existing delivery")
            original(candidate, target)
        plan = self.authorized()
        with patch.object(core, "_publish", competing):
            result = commit_delivery(plan)
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertEqual((Path(plan["target_directory"]) / "previous.txt").read_bytes(), b"existing delivery")

    def crash_child(self, plan, after_rename):
        path = self.root / "authorized-plan.json"
        path.write_bytes(core.canonical(plan))
        script = """
import json,sys
from ecommerce_visual.delivery.engine_r01 import core
plan=json.loads(open(sys.argv[1],encoding='utf-8').read())
original=core._publish
def crash(candidate,target):
    if sys.argv[2]=='after': original(candidate,target)
    raise SystemExit(17)
core._publish=crash
core.commit_delivery(plan)
"""
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        result = subprocess.run([sys.executable, "-B", *(["-O"] if sys.flags.optimize else []),
                                 "-c", script, str(path), "after" if after_rename else "before"],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(result.returncode, 17, result.stdout)

    def test_37_process_interruption_before_promotion_blocks_replay(self):
        plan = self.authorized()
        self.crash_child(plan, False)
        before = {str(p): sha(p) for p in self.output.rglob("*") if p.is_file()}
        result = inspect_delivery(plan)
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertEqual(before, {str(p): sha(p) for p in self.output.rglob("*") if p.is_file()})
        self.assertEqual(commit_delivery(plan)["delivery_status"], "BLOCKED")
        self.assertEqual(self.plan()["delivery_status"], "BLOCKED")

    def test_38_process_interruption_after_promotion_reconciles_committed(self):
        plan = self.authorized()
        self.crash_child(plan, True)
        result = inspect_delivery(plan)
        self.assertEqual(result["delivery_status"], "COMMITTED", result["errors"])
        before = sha(result["zip_path"])
        self.assertEqual(commit_delivery(plan), result)
        self.assertEqual(sha(result["zip_path"]), before)

    def test_39_malformed_inputs_fail_closed(self):
        self.assertEqual(commit_delivery(None)["delivery_status"], "BLOCKED")
        self.assertEqual(inspect_delivery(None)["delivery_status"], "BLOCKED")
        self.assertEqual(prepare_delivery(None, None, None, self.profile)["delivery_status"], "BLOCKED")
        self.assertFalse(self.output.exists())

    def test_40_recomputed_receipt_checksum_cannot_change_product_or_inventory(self):
        plan = self.authorized()
        result = commit_delivery(plan)
        path = Path(plan["target_directory"]) / "REPORT/delivery.json"
        for key, value in (("product_id", "OTHER-PRODUCT"), ("file_list", [])):
            receipt = deepcopy(result)
            receipt[key] = value
            receipt.pop("report_sha256")
            receipt["report_sha256"] = core.hash_value(receipt)
            path.write_bytes(core.canonical(receipt))
            observed = inspect_delivery(plan)
            self.assertEqual(observed["delivery_status"], "BLOCKED")
            self.assertEqual(observed["errors"][0]["code"], "RECEIPT_PLAN_BINDING")

    def test_41_reserved_namespace_case_sku_and_duplicate_slot(self):
        self.ctx["product_id"] = ".attempts"
        self.rejected(self.plan())
        self.ctx["product_id"] = "SYNTH-PRODUCT"
        self.ctx.update(production_line="SKU", sku_ids=["SKU-A", "sku-a"])
        self.rejected(self.plan())
        self.ctx.update(production_line="MAIN", sku_ids=[])
        self.add_image("MAIN-01", 2)
        result = self.plan()
        self.rejected(result)
        self.assertEqual(result["errors"][0]["code"], "DUPLICATE_SLOT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
