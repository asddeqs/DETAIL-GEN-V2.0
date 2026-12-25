import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from ecommerce_visual.delivery import engine_r01 as delivery
from ecommerce_visual.entrypoints.sku_qa_delivery_trial import prepare_sku_delivery_trial
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity, freeze_candidate
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings, SkuStyleAssignment


class SkuQADeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.identity = TaskIdentity("P", "TASK-SKU", "RUN-1", "SKU", "SKU-01", "S")
        other = TaskIdentity("P", "TASK-OTHER", "RUN-2", "SKU", "SKU-02", "L")
        self.other = other
        self.template = {"template_id": "SKU-TEMPLATE", "template_version": "R1",
                         "template_sha256": hashlib.sha256(b"synthetic svg").hexdigest()}
        self.style = {"asset_id": "STYLE-A", "version": "R1", "sha256": "a" * 64}
        assignment = SkuStyleAssignment(**self.style, production_lines=("SKU",))
        self.bindings = SkuRunBindings([self.identity, other], styles={self.identity.run_id: assignment})

    def receipt(self, size=(32, 24), style=None):
        style = self.style if style is None else style
        frozen = freeze_candidate(self.identity, {
            **self.template, "style_reference": style, "mode": "SYNTHETIC_TEST_ONLY",
            "canvas": {"width": 32.0, "height": 24.0},
        })
        stream = BytesIO()
        Image.new("RGB", size, color="navy").save(stream, format="PNG")
        png = stream.getvalue()
        return {
            **self.template, "mode": "SYNTHETIC_TEST_ONLY", "receipt_version": "sku-render-trial/1",
            "render_status": "SUCCEEDED", "identity": self.identity.to_dict(),
            "frozen_payload": frozen.payload, "frozen_sha256": frozen.sha256,
            "style_reference": style,
            "png": png, "png_sha256": hashlib.sha256(png).hexdigest(),
        }

    def prepare(self, receipt, identity=None):
        return prepare_sku_delivery_trial(
            bindings=self.bindings, identity=identity or self.identity, receipt=receipt,
            work_root=self.root, delivery_root=self.root / "delivery", delivery_version="R1",
        )

    def test_technical_qa_and_explicit_local_commit_keep_run_binding(self):
        receipt = self.receipt()
        result = self.prepare(receipt)
        report = result["qa_report"]
        self.assertEqual(report["overall_status"], "PASS")
        checks = {row["rule_id"]: row["status"] for row in report["assets"][0]["rule_results"]}
        self.assertEqual(checks["product_structure"], "NOT_CHECKED")
        self.assertEqual(checks["product_color"], "NOT_CHECKED")
        plan = result["delivery_plan"]
        self.assertEqual(plan["delivery_status"], "PREPARED", plan["errors"])
        target = Path(plan["target_directory"])
        self.assertFalse(target.exists())
        self.assertIn("SKU_TRIAL", target.parts)
        self.assertEqual(delivery.commit_delivery(plan)["delivery_status"], "BLOCKED")
        plan["authorization"] = {
            key: plan[key] for key in ("delivery_id", "task_id", "product_id", "production_line",
                                       "delivery_version", "plan_sha256")
        } | {"action": "COMMIT_DELIVERY", "authority_kind": "EXPLICIT_TASK_APPROVAL",
             "approved_by": "synthetic-test", "approval_ref": "synthetic://sku-qa-delivery"}
        committed = delivery.commit_delivery(plan)
        self.assertEqual(committed["delivery_status"], "COMMITTED", committed["errors"])
        self.assertEqual(delivery.inspect_delivery(plan)["delivery_status"], "COMMITTED")
        self.assertEqual((target / plan["file_list"][0]["path"]).read_bytes(), receipt["png"])
        packaged_qa = json.loads((target / "QA" / f'{report["report_sha256"]}.json').read_bytes())
        pinned = plan["inputs"]["context"]["qa_bindings"][report["report_sha256"]]["context"]
        self.assertEqual(pinned["run_id"], self.identity.run_id)
        self.assertEqual(pinned["style_reference"], self.style)
        self.assertEqual(packaged_qa["input_binding"]["images"][0]["asset"]["run_id"], self.identity.run_id)

    def test_different_run_or_tampered_png_rejected_before_qa(self):
        receipt = self.receipt()
        with self.assertRaisesRegex(TaskError, "SKU_DELIVERY_RUN_MISMATCH"):
            self.prepare(receipt, self.other)
        with self.assertRaisesRegex(TaskError, "SKU_DELIVERY_PNG_MISMATCH"):
            self.prepare(receipt | {"png": receipt["png"] + b"changed"})
        with self.assertRaisesRegex(TaskError, "SKU_DELIVERY_STYLE_MISMATCH"):
            self.prepare(receipt | {"style_reference": {**self.style, "version": "R2"}})
        with self.assertRaisesRegex(TaskError, "SKU_DELIVERY_STYLE_MISMATCH"):
            self.prepare(self.receipt(style={**self.style, "version": "R2"}))
        self.assertFalse(list(self.root.iterdir()))

    def test_native_qa_rejects_wrong_canvas_and_stops_delivery(self):
        result = self.prepare(self.receipt(size=(12, 12)))
        self.assertEqual(result["qa_report"]["overall_status"], "FAIL")
        self.assertIsNone(result["delivery_plan"])
        self.assertFalse((self.root / "delivery").exists())
