"""Only synthetic local artifacts; all positive paths use the actual two engines."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
from PIL import Image
from ecommerce_visual.services.qa_delivery_r01 import QADeliverySession, IntegrationError
from ecommerce_visual.quality import engine_r01 as qa
from ecommerce_visual.delivery import engine_r01 as delivery
from ecommerce_visual.delivery.engine_r01 import core as delivery_core


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="qa-delivery-integration-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.task = {"task_id": "T", "product_id": "P", "production_line": "MAIN", "sku_id": "VAR-BLACK",
                     "delivery_version": "v001", "qa_scope_ref": "synthetic://technical-only-review",
                     "expected_outputs": []}
        self.artifacts = []
        self.profiles = {}
        self.counter = 0
        self.dp = delivery.DeliveryProfile(str(self.root / "delivery"), (str(self.inputs),),
            required_qa_rules={line: ("identity", "exists", "sha256", "format", "integrity", "dimensions",
                                    "aspect", "resolution", "dpi", "filename", "directory", "input_unchanged")
                               for line in ("MAIN", "CAROUSEL", "SKU", "DETAIL")})
        self.add("MAIN-01", 1)

    def add(self, slot, seq, sku=None, group="images", size=(16, 16), fmt="PNG"):
        self.counter += 1
        ext = ".png" if fmt == "PNG" else ".jpg"
        path = self.inputs / (f"image-{self.counter}" + ext)
        Image.new("RGB", size, (self.counter * 30 % 255, 60, 80)).save(path, format=fmt, dpi=(300, 300))
        item = {k: self.task[k] for k in ("task_id", "product_id", "production_line")}
        item.update(asset_id=f"A{self.counter}", slot_id=slot, sequence=seq, sku_id=sku if self.task["production_line"] == "SKU" else self.task["sku_id"],
                    output_path=str(path), output_filename=path.name, output_sha256=digest(path), qa_group=group,
                    role="IMAGE", expected_dimensions=list(size), expected_ratio=[size[0], size[1]])
        if self.task["production_line"] == "SKU":
            item.update(color=self.task["sku_specs"][sku]["color"], pack_count=self.task["sku_specs"][sku]["pack_count"])
        self.artifacts.append(item)
        self.task["expected_outputs"].append(deepcopy(item))
        selected = [a for a in self.artifacts if a["qa_group"] == group]
        template = getattr(qa, self.task["production_line"] + "_QA_PROFILE")
        self.profiles[group] = replace(template, expected_slots=tuple(a["slot_id"] for a in selected),
            expected_size=size, aspect_ratio=size, min_pixels=256, min_dpi=200,
            filename_pattern=r"image-\d+\.(png|jpg)", delivery_root=str(self.inputs),
            report_dir=str(self.root / "qa"), modes={"product_structure": "optional", "dpi": "required", "aspect": "required"})
        return item

    def session(self):
        return QADeliverySession(self.task, self.profiles, self.dp)

    def prepared(self, s=None):
        s = s or self.session()
        checked = s.check(self.artifacts)
        self.assertEqual(checked["delivery_status"], "QA_PASS", checked["errors"])
        result = s.prepare(checked["ticket_id"])
        self.assertEqual(result["delivery_status"], "PREPARED", result["errors"])
        return s, result

    def grant(self, prepared):
        p = prepared["delivery_plan"]
        return {**{k: p[k] for k in ("delivery_id", "task_id", "product_id", "production_line", "delivery_version", "plan_sha256")},
                "action": "COMMIT_DELIVERY", "authority_kind": "EXPLICIT_TASK_APPROVAL",
                "approved_by": "synthetic-test-runner", "approval_ref": "synthetic://integration-approval"}

    def complete(self):
        s, result = self.prepared()
        committed = s.commit(result["ticket_id"], self.grant(result))
        self.assertEqual(committed["delivery_status"], "COMMITTED", committed["errors"])
        self.assertEqual(committed["inspection"]["delivery_status"], "COMMITTED")
        return s, result, committed

    def test_01_actual_image_qa_pass(self):
        result = self.session().check(self.artifacts)
        self.assertEqual(result["delivery_status"], "QA_PASS", result["errors"])
        row = result["unified_contexts"][0]
        self.assertEqual((row["image_width"], row["image_height"], row["image_format"]), (16, 16, "PNG"))
        self.assertTrue(Path(row["qa_report_ref"]).is_file())
        self.assertEqual(row["qa_report_sha256"], digest(row["qa_report_ref"]))
        self.assertEqual(row["qa_report_identity_sha256"], result["qa_reports"][0]["report_sha256"])
        self.assertTrue(row["not_checked_rules"])

    def test_02_qa_fail_prevents_delivery(self):
        p = Path(self.artifacts[0]["output_path"])
        Image.new("RGB", (15, 16), "red").save(p, dpi=(300, 300))
        self.artifacts[0]["output_sha256"] = digest(p)
        self.task["expected_outputs"] = deepcopy(self.artifacts)
        s = self.session()
        result = s.check(self.artifacts)
        self.assertEqual(result["qa_reports"][0]["overall_status"], "FAIL")
        self.assertEqual(s.prepare(result["ticket_id"])["delivery_status"], "BLOCKED")
        self.assertFalse((self.root / "delivery").exists())

    def test_03_qa_blocked_visual_gate(self):
        self.profiles["images"] = replace(self.profiles["images"], modes={"dpi": "required"})
        result = self.session().check(self.artifacts)
        self.assertEqual(result["qa_reports"][0]["overall_status"], "BLOCKED")
        self.assertEqual(result["delivery_status"], "BLOCKED")

    def test_04_not_checked_dpi_never_satisfies_gate(self):
        self.profiles["images"] = replace(self.profiles["images"], min_dpi=None, modes={"product_structure": "optional"})
        result = self.session().check(self.artifacts)
        rules = result["qa_reports"][0]["assets"][0]["rule_results"]
        self.assertEqual(next(r for r in rules if r["rule_id"] == "dpi")["status"], "NOT_CHECKED")
        self.assertEqual(result["delivery_status"], "BLOCKED")

    def test_05_expected_sha_mismatch(self):
        self.artifacts[0]["output_sha256"] = "0" * 64
        self.task["expected_outputs"] = deepcopy(self.artifacts)
        result = self.session().check(self.artifacts)
        self.assertEqual(result["delivery_status"], "BLOCKED")

        self.assertEqual(result["qa_reports"][0]["overall_status"], "FAIL")

    def test_06_qa_freshness_rechecked_before_prepare(self):
        s = self.session()
        result = s.check(self.artifacts)
        with Path(self.artifacts[0]["output_path"]).open("ab") as stream:
            stream.write(b"changed")
        result = s.prepare(result["ticket_id"])
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertEqual(result["errors"][-1]["code"], "QA_STALE_OR_CHANGED")

    def test_07_product_mismatch(self):
        a = deepcopy(self.artifacts)
        a[0]["product_id"] = "OTHER"
        self.assertEqual(self.session().check(a)["delivery_status"], "BLOCKED")

    def test_08_sku_mismatch(self):
        a = deepcopy(self.artifacts)
        a[0]["sku_id"] = "OTHER-SKU"
        self.assertEqual(self.session().check(a)["delivery_status"], "BLOCKED")

    def test_09_task_id_mismatch(self):
        a = deepcopy(self.artifacts)
        a[0]["task_id"] = "OTHER-TASK"
        self.assertEqual(self.session().check(a)["delivery_status"], "BLOCKED")

    def test_10_line_mismatch(self):
        a = deepcopy(self.artifacts)
        a[0]["production_line"] = "SKU"
        self.assertEqual(self.session().check(a)["delivery_status"], "BLOCKED")

    def test_11_slot_mismatch(self):
        a = deepcopy(self.artifacts)
        a[0]["slot_id"] = "MAIN-02"
        self.assertEqual(self.session().check(a)["delivery_status"], "BLOCKED")

    def test_12_format_mismatch(self):
        p = Path(self.artifacts[0]["output_path"])
        Image.new("RGB", (16, 16)).save(p, format="GIF")
        self.artifacts[0]["output_sha256"] = digest(p)
        self.task["expected_outputs"] = deepcopy(self.artifacts)
        result = self.session().check(self.artifacts)
        rule = next(r for r in result["qa_reports"][0]["assets"][0]["rule_results"] if r["rule_id"] == "format")
        self.assertEqual(rule["status"], "FAIL")
        self.assertEqual(result["delivery_status"], "BLOCKED")

    def test_13_wrong_dimensions(self):
        p = Path(self.artifacts[0]["output_path"])
        Image.new("RGB", (32, 32), "red").save(p, dpi=(300, 300))
        self.artifacts[0]["output_sha256"] = digest(p)
        self.task["expected_outputs"] = deepcopy(self.artifacts)
        result = self.session().check(self.artifacts)
        rules = {r["rule_id"]: r for r in result["qa_reports"][0]["assets"][0]["rule_results"]}
        self.assertEqual(rules["dimensions"]["status"], "FAIL")
        self.assertEqual(rules["aspect"]["status"], "PASS")
        self.assertEqual(result["delivery_status"], "BLOCKED")

    def test_14_wrong_count(self):
        self.assertEqual(self.session().check([])["delivery_status"], "BLOCKED")

    def test_15_wrong_order(self):
        self.add("MAIN-02", 2)
        self.assertEqual(self.session().check(list(reversed(self.artifacts)))["delivery_status"], "BLOCKED")

    def test_16_path_escape(self):
        p = self.root / "outside.png"
        Image.new("RGB", (16, 16)).save(p, dpi=(300, 300))
        self.artifacts[0].update(output_path=str(p), output_filename=p.name, output_sha256=digest(p))
        self.task["expected_outputs"] = deepcopy(self.artifacts)
        result = self.session().check(self.artifacts)
        self.assertEqual(result["errors"][0]["code"], "INPUT_PATH_ESCAPE")

    def test_17_outside_whitelist_file(self):
        extra = deepcopy(self.artifacts[0])
        extra["asset_id"] = "EXTRA"
        self.assertEqual(self.session().check(self.artifacts + [extra])["delivery_status"], "BLOCKED")

    def test_18_prepare_success_and_separation(self):
        _, result = self.prepared()
        self.assertIsNone(result["delivery_plan"]["authorization"])
        self.assertFalse((self.root / "delivery").exists())
        self.assertEqual(result["unified_contexts"][0]["delivery_plan_sha256"], result["delivery_plan"]["plan_sha256"])

    def test_19_commit_success_requires_explicit_authorization(self):
        s, result = self.prepared()
        denied = s.commit(result["ticket_id"], None)
        self.assertEqual(denied["delivery_status"], "BLOCKED")
        self.assertFalse((self.root / "delivery").exists())
        accepted = s.commit(result["ticket_id"], self.grant(result))
        self.assertEqual(accepted["delivery_status"], "COMMITTED", accepted["errors"])

    def test_20_inspect_success_read_only(self):
        s, p, c = self.complete()
        before = digest(c["inspection"]["zip_path"])
        self.assertEqual(s.inspect(p["ticket_id"])["delivery_status"], "COMMITTED")
        self.assertEqual(digest(c["inspection"]["zip_path"]), before)
        restored_plan = json.loads(json.dumps(c["reconciliation_plan"]))
        self.assertEqual(delivery.inspect_delivery(restored_plan)["delivery_status"], "COMMITTED")

    def test_21_zip_and_manifest_agree(self):
        _, _, c = self.complete()
        receipt = c["inspection"]
        with zipfile.ZipFile(receipt["zip_path"]) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), [r["path"] for r in receipt["file_list"]])
            m = json.loads(z.read("MANIFEST/manifest.json"))
            self.assertEqual(m["assets"], receipt["asset_list"])
            q = json.loads(z.read(next(n for n in z.namelist() if n.startswith("QA/"))))
            # Non-SKU native protocol stays null; business SKU remains hash-bound, never discarded.
            self.assertEqual(q["input_binding"]["images"][0]["asset"]["integration_artifact"]["sku_id"], "VAR-BLACK")

    def test_22_delivery_sha_matches_every_member(self):
        _, _, c = self.complete()
        r = c["inspection"]
        self.assertEqual(digest(r["zip_path"]), r["zip_sha256"])
        with zipfile.ZipFile(r["zip_path"]) as z:
            for member in r["file_list"]:
                self.assertEqual(hashlib.sha256(z.read(member["path"])).hexdigest(), member["sha256"])

    def test_23_changed_after_prepare_blocks_commit(self):
        s, p = self.prepared()
        with Path(self.artifacts[0]["output_path"]).open("ab") as stream:
            stream.write(b"changed-after-prepare")
        result = s.commit(p["ticket_id"], self.grant(p))
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertFalse((self.root / "delivery").exists())

    def test_24_commit_failure_retains_native_diagnostics(self):
        s, p = self.prepared()
        with patch.object(delivery_core, "build_zip", side_effect=OSError("synthetic failure")):
            result = s.commit(p["ticket_id"], self.grant(p))
        self.assertEqual(result["delivery_status"], "FAILED")
        attempt = result["delivery_attempts"][-1]
        self.assertTrue(Path(attempt["diagnostic_path"]).is_file())
        inspected = s.inspect(p["ticket_id"])
        self.assertEqual(inspected["delivery_status"], "BLOCKED")
        self.assertTrue(inspected["delivery_attempts"][-1]["errors"])
        self.assertEqual(inspected["reconciliation_plan"]["authorization"], self.grant(p))

    def test_25_repeat_delivery_protection(self):
        s, p, c = self.complete()
        original = digest(c["inspection"]["zip_path"])
        again = s.commit(p["ticket_id"], self.grant(p))
        self.assertEqual(again["inspection"]["delivery_id"], c["inspection"]["delivery_id"])
        self.assertEqual(digest(c["inspection"]["zip_path"]), original)
        other = self.session()
        result = other.prepare(other.check(self.artifacts)["ticket_id"])
        self.assertEqual(result["delivery_status"], "BLOCKED")

    def test_26_empty_task(self):
        task = deepcopy(self.task)
        task["expected_outputs"] = []
        with self.assertRaises(IntegrationError):
            QADeliverySession(task, self.profiles, self.dp)

    def test_27_multiple_products_isolated(self):
        first_session, _, first = self.complete()
        self.task["product_id"] = "OTHER-P"
        for a in self.artifacts:
            a["product_id"] = "OTHER-P"
        self.task["expected_outputs"] = deepcopy(self.artifacts)
        _, _, second = self.complete()
        self.assertNotEqual(first["inspection"]["zip_path"], second["inspection"]["zip_path"])
        with self.assertRaises(IntegrationError):
            first_session.prepare(second["ticket_id"])

    def test_28_main_full_chain_jpeg(self):
        self.artifacts = []
        self.task["expected_outputs"] = []
        self.profiles = {}
        self.add("MAIN-01", 1, fmt="JPEG")
        _, _, c = self.complete()
        self.assertEqual(c["unified_contexts"][0]["image_format"], "JPEG")
        self.assertFalse(c["publication_authorized"])

    def test_29_carousel_multiple_images(self):
        self.task.update(production_line="CAROUSEL", expected_outputs=[])
        self.artifacts, self.profiles = [], {}
        for i in range(1, 5):
            self.add(f"CAR-{i:02}", i)
        _, _, c = self.complete()
        self.assertEqual(c["inspection"]["asset_count"], 4)
        self.assertEqual([a["slot_id"] for a in c["unified_contexts"]], ["CAR-01", "CAR-02", "CAR-03", "CAR-04"])

    def test_30_sku_specification_flow(self):
        self.task.update(production_line="SKU", sku_id=None, expected_outputs=[], sku_specs={
            "SKU-A": {"color": "BLACK", "pack_count": 1, "source_ref": "synthetic://A", "approval_ref": "synthetic://approve-A"},
            "SKU-B": {"color": "BLUE", "pack_count": 2, "source_ref": "synthetic://B", "approval_ref": "synthetic://approve-B"}})
        self.artifacts, self.profiles = [], {}
        self.add("SKU-01", 1, "SKU-A", "A")
        self.add("SKU-01", 1, "SKU-B", "B")
        _, _, c = self.complete()
        self.assertEqual(c["inspection"]["sku_id"], ["SKU-A", "SKU-B"])
        self.task["sku_specs"]["SKU-B"]["pack_count"] = 3
        result = self.session().check(self.artifacts)
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.task["sku_specs"]["SKU-B"]["pack_count"] = 2
        self.task["sku_specs"]["SKU-B"]["color"] = None
        self.artifacts[1]["color"] = None
        self.task["expected_outputs"] = deepcopy(self.artifacts)
        self.assertEqual(self.session().check(self.artifacts)["delivery_status"], "BLOCKED")

    def test_31_detail_screens_long_image_and_module_file(self):
        self.task.update(production_line="DETAIL", expected_outputs=[])
        self.artifacts, self.profiles = [], {}
        self.add("DETAIL-01", 1)
        self.add("DETAIL-02", 2)
        self.add("DETAIL-LONG", 3, group="long", size=(16, 64))
        p = self.inputs / "module.svg"
        p.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
        a = {**self.artifacts[0], "asset_id": "DOC", "slot_id": "MODULE-01", "sequence": 4, "role": "DOCUMENT",
             "output_path": str(p), "output_filename": p.name, "output_sha256": digest(p),
             "qa_group": None, "expected_dimensions": None, "expected_ratio": None}
        self.artifacts.append(a)
        self.task["expected_outputs"].append(deepcopy(a))
        self.task["document_approvals"] = {"DOC": {"sha256": digest(p), "source_ref": "synthetic://module", "approval_ref": "synthetic://module-approval"}}
        _, _, c = self.complete()
        self.assertEqual(c["inspection"]["asset_count"], 4)
        self.assertEqual(c["unified_contexts"][2]["image_height"], 64)

    def test_32_report_file_tamper_blocks_prepare(self):
        s = self.session()
        result = s.check(self.artifacts)
        p = Path(result["unified_contexts"][0]["qa_report_ref"])
        data = json.loads(p.read_bytes())
        data["scope"] = "tampered"
        p.write_text(json.dumps(data), encoding="utf-8")
        result = s.prepare(result["ticket_id"])
        self.assertEqual(result["errors"][-1]["code"], "QA_REPORT_FILE_CHANGED")

    def test_33_public_freshness_function_must_run(self):
        s = self.session()
        c = s.check(self.artifacts)
        with patch.object(qa, "is_report_current", return_value=False) as check:
            result = s.prepare(c["ticket_id"])
        self.assertTrue(check.called)
        self.assertEqual(result["delivery_status"], "BLOCKED")

    def test_34_unissued_boolean_not_accepted(self):
        s = self.session()
        with self.assertRaises(IntegrationError):
            s.prepare("qa_passed=True")

    def test_35_returned_plan_tamper_cannot_change_internal_plan(self):
        s, p = self.prepared()
        grant = self.grant(p)
        p["delivery_plan"]["file_list"] = []
        result = s.commit(p["ticket_id"], grant)
        self.assertEqual(result["inspection"]["asset_count"], 1)
        bad_grant = self.grant(p)
        bad_grant["plan_sha256"] = "0" * 64
        self.task["delivery_version"] = "v002"
        other, q = self.prepared()
        denied = other.commit(q["ticket_id"], bad_grant)
        self.assertEqual(denied["delivery_status"], "BLOCKED")

    def test_36_wrong_filename_and_dpi(self):
        self.artifacts[0]["output_filename"] = "other.png"
        self.task["expected_outputs"] = deepcopy(self.artifacts)
        self.assertEqual(self.session().check(self.artifacts)["delivery_status"], "BLOCKED")
        self.artifacts[0]["output_filename"] = Path(self.artifacts[0]["output_path"]).name
        p = Path(self.artifacts[0]["output_path"])
        Image.new("RGB", (16, 16)).save(p, dpi=(72, 72))
        self.artifacts[0]["output_sha256"] = digest(p)
        self.task["expected_outputs"] = deepcopy(self.artifacts)
        result = self.session().check(self.artifacts)
        self.assertEqual(result["delivery_status"], "BLOCKED")

    def test_37_native_plan_sha_check_is_preserved(self):
        original = delivery.prepare_delivery
        def corrupt(*args, **kwargs):
            plan = original(*args, **kwargs)
            plan["plan_sha256"] = "0" * 64
            return plan
        with patch.object(delivery, "prepare_delivery", corrupt):
            s, p = self.prepared()
        result = s.commit(p["ticket_id"], self.grant(p))
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertEqual(result["delivery_attempts"][-1]["errors"][0]["code"], "PLAN_CHANGED")
        self.assertFalse((self.root / "delivery").exists())

    def test_38_report_whitespace_change_is_detected_as_byte_change(self):
        s = self.session()
        checked = s.check(self.artifacts)
        path = Path(checked["unified_contexts"][0]["qa_report_ref"])
        with path.open("ab") as stream:
            stream.write(b"\n")
        result = s.prepare(checked["ticket_id"])
        self.assertEqual(result["delivery_status"], "BLOCKED")
        self.assertEqual(result["errors"][-1]["code"], "QA_REPORT_FILE_CHANGED")

    def test_39_ticket_expiry_blocks_current_unchanged_qa(self):
        self.task["qa_max_age_seconds"] = 60
        s = self.session()
        with patch("ecommerce_visual.services.qa_delivery_r01.workflow.monotonic", return_value=0):
            checked = s.check(self.artifacts)
        self.assertEqual(checked["delivery_status"], "QA_PASS")
        with patch("ecommerce_visual.services.qa_delivery_r01.workflow.monotonic", return_value=61):
            expired = s.prepare(checked["ticket_id"])
        self.assertEqual(expired["delivery_status"], "BLOCKED")
        self.assertEqual(expired["errors"][-1]["code"], "QA_TICKET_EXPIRED")
        self.assertFalse((self.root / "delivery").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
