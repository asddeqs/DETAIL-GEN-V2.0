from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from ecommerce_visual.delivery.engine_r01 import DeliveryProfile
from ecommerce_visual.entrypoints.carousel_work_order_qa import check_carousel_work_order
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity, freeze_candidate
from ecommerce_visual.quality.engine_r01 import CAROUSEL_QA_PROFILE
from ecommerce_visual.quality.engine_r01.carousel_structure_review import CarouselStructureReview


class CarouselWorkOrderQATests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.identity = TaskIdentity("OTHER-PRODUCT", "TASK-03", "RUN-03", "CAROUSEL", "CAR-03")
        work = freeze_candidate(self.identity, {"type": "scene", "focus": "检查通勤场景"})
        request = freeze_candidate(self.identity, {"work_order_sha256": work.sha256})
        image = root / "CAR-03.png"
        Image.new("RGB", (24, 24), "white").save(image)
        receipt = {"identity": self.identity.to_dict(), "frozen_sha256": request.sha256,
                   "image": image.name, "png_sha256": sha256(image.read_bytes()).hexdigest(),
                   "render_status": "SUCCEEDED"}
        profile = replace(CAROUSEL_QA_PROFILE, expected_slots=("CAR-03",), expected_size=(24, 24),
                          min_pixels=576, filename_pattern=r"CAR-03\.png", delivery_root=str(root),
                          report_dir=str(root / "reports"))
        self.config = dict(work_order=work, render_request=request, receipt=receipt, image_path=image,
                           qa_profile=profile, delivery_profile=DeliveryProfile(str(root / "output"), (str(root),)),
                           delivery_version="R1")

    def test_other_product_and_brief_go_to_common_qa(self):
        outcome = check_carousel_work_order(**self.config)
        report, = outcome["qa_reports"]
        integration = report["input_binding"]["images"][0]["asset"]["integration_artifact"]
        self.assertEqual(integration["product_id"], "OTHER-PRODUCT")
        self.assertEqual(integration["run_id"], "RUN-03")
        self.assertEqual(integration["visual_review_brief"], {"type": "scene", "focus": "检查通勤场景"})
        self.assertEqual(outcome["delivery_status"], "BLOCKED")

    def test_another_render_or_modified_work_order_is_rejected(self):
        false_receipt = {**self.config["receipt"], "identity": {**self.identity.to_dict(), "run_id": "OTHER"}}
        with self.assertRaisesRegex(TaskError, "RETURN_IDENTITY_MISMATCH"):
            check_carousel_work_order(**(self.config | {"receipt": false_receipt}))
        changed = freeze_candidate(self.identity, {"type": "scene", "focus": "另一个场景"})
        with self.assertRaisesRegex(TaskError, "CAROUSEL_QA_ORDER_MISMATCH"):
            check_carousel_work_order(**(self.config | {"work_order": changed}))

    def test_pinned_structure_review_and_pixel_identical_dpi_copy(self):
        original = self.config["image_path"]
        folder = original.parent / "copy"
        folder.mkdir()
        derivative = folder / original.name
        with Image.open(original) as image:
            image.save(derivative, dpi=(96, 96))
        reviewer = original.parent / "review.json"
        reviewer.write_text(json.dumps({
            "scope": "LOCAL_VISIBLE_STRUCTURE_REVIEW", "reviewer": "fixture reviewer",
            "source_ref": "fixture-reference", "review_scope_ref": "local fixture only",
            "binding": {
                "production_line": "CAROUSEL", "product_id": self.identity.product_id,
                "task_id": self.identity.task_id, "run_id": self.identity.run_id,
                "slot_id": self.identity.slot, "work_order_sha256": self.config["work_order"].sha256,
                "original_png_sha256": self.config["receipt"]["png_sha256"],
                "png_sha256": sha256(derivative.read_bytes()).hexdigest(),
            },
            "facts": {"product_id": self.identity.product_id, "requirements": {"edge": "visible edge"}},
            "findings": {"edge": {"status": "MATCH", "observation": "fixture edge matches"}},
        }), encoding="utf-8")
        detector = CarouselStructureReview(
            evidence_path=reviewer, expected_sha256=sha256(reviewer.read_bytes()).hexdigest(),
        )
        profile = replace(self.config["qa_profile"], delivery_root=str(folder), min_dpi=95,
                          modes={"dpi": "required"})
        config = self.config | {
            "structure_review": detector, "dpi_image_path": derivative, "qa_profile": profile,
            "delivery_profile": DeliveryProfile(str(folder / "out"), (str(folder),)),
        }
        checked = check_carousel_work_order(**config)
        self.assertEqual(checked["delivery_status"], "QA_PASS", checked["errors"])
        self.assertFalse(checked["publication_authorized"])
        with reviewer.open("ab") as stream:
            stream.write(b" ")
        blocked = check_carousel_work_order(**config)
        self.assertEqual(blocked["delivery_status"], "BLOCKED")
        Image.new("RGB", (24, 24), "black").save(derivative, dpi=(96, 96))
        with self.assertRaisesRegex(TaskError, "CAROUSEL_QA_PIXELS_CHANGED"):
            check_carousel_work_order(**config)
