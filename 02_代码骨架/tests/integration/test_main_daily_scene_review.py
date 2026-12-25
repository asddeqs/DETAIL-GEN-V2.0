"""Exercise scene receipt and review through the daily MAIN entry."""
from hashlib import sha256
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from unittest import TestCase

from PIL import Image

from test_codex_order_receipts import synthetic
from ecommerce_visual.entrypoints.cli.main_imagegen import main
from ecommerce_visual.entrypoints.main_imagegen_handoff import ENGINE, SCOPE, submit_daily_main_imagegen_qa
from ecommerce_visual.product_constraints.work_order_manifest import generate_work_order_constraint_manifest
from ecommerce_visual.production.candidates.constraint_manifest_binding import freeze_manifest_bound_task
from ecommerce_visual.production.candidates.constraint_receipt import execution_receipt_identity
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.production.main.prompt_r01.mapping import COPY
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin, ImagegenStructureReview
from ecommerce_visual.repositories.product.sku_source import canonical, digest


class DailySceneReviewTests(TestCase):
    def pin(self, name, record):
        path = self.root / name
        raw = canonical(record)
        path.write_bytes(raw)
        return EvidencePin(path, sha256(raw).hexdigest())

    def setUp(self):
        temp_root = gettempdir()
        if os.name == "nt" and not temp_root.startswith("\\\\"):
            temp_root = "\\\\?\\" + temp_root
        temporary = TemporaryDirectory(dir=temp_root)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        args = synthetic("MAIN", "MAIN-01", product="SYNTHETIC-P")
        order = args["work_order"]
        identity = TaskIdentity(order["product_id"], order["task_id"], order["run_id"], "MAIN", "MAIN-01")
        ref = dict(asset_id="SYNTHETIC-TEMPLATE", version="TEST", sha256="a" * 64)
        request = args["reviewed_prompt_request"]
        request["slot_inputs"][COPY] = dict(exchange=dict(slot_payload=dict(
            copy_content="Synthetic category", headline="Synthetic headline", subheadline="Synthetic subtitle")))
        args["evidence"]["prompt"]["reviewed_request_digest"] = digest(request)
        args["evidence"]["visual"]["roles"] = {
            "TEMPLATE": dict(reference=ref, requested_context=order, use_status="MATERIAL_SCOPE_MATCH")
        }
        manifest = generate_work_order_constraint_manifest(**args)
        plan = dict(kind="FULL_SCENE_PHOTOGRAPHY", identity=identity.to_dict(), template_ref=ref,
                    expected_size=[80, 80], subject_box=[0.2, 0.1, 0.6, 0.5], text_box=[0, 0.7, 1, 0.3])
        inputs = dict(scope=SCOPE, engine=ENGINE, constraint_content_binding=args["content_binding"],
                      binding=dict(identity=identity.to_dict(), sales_sku_id=None, references=[],
                                   prompt_sha256=args["compiled_prompt"]["sha256"], scene_plan=plan))
        pins = dict(manifest=manifest, expected_reference=manifest.reference(),
                    expected_content_binding=args["content_binding"])
        frozen = freeze_manifest_bound_task(identity=identity, inputs=inputs, **pins)
        manifest_dir = self.root / "manifests"
        manifest_dir.mkdir()
        (manifest_dir / (manifest.manifest_id + ".json")).write_bytes(manifest.payload)
        run_dir = self.root / ("main-imagegen-" + sha256(identity.run_id.encode()).hexdigest())
        run_dir.mkdir()
        dispatch = canonical(dict(payload=frozen.payload.decode(), sha256=frozen.sha256))
        (run_dir / "dispatch.json").write_bytes(dispatch)
        image = self.root / "scene.png"
        Image.new("RGB", (80, 80), "gray").save(image)
        receipt = dict(execution_receipt_identity(frozen=frozen, expected_frozen_sha256=frozen.sha256, **pins),
                       engine=ENGINE, output_path=str(image), output_sha256=sha256(image.read_bytes()).hexdigest())
        self.request = dict(run_directory=run_dir, request_sha256=sha256(dispatch).hexdigest(),
                            manifest_dir=manifest_dir, receipt_pin=self.pin("tool-result.json", receipt))
        self.facts = self.pin("facts.json", dict(schema="main-structure-facts/1", status="APPROVED",
            source_ref="SYNTHETIC", approval_ref="SYNTHETIC",
            record=dict(product_id=identity.product_id, structure_requirements={"shape": "sample shape"})))
        detector = ImagegenStructureReview(self.facts)
        finding = dict(status="MATCH", observation="Synthetic review fixture")
        self.review = dict(schema="main-imagegen-structure-review/1", status="SIGNED_OFF",
            reviewer="Synthetic reviewer", review_authority_ref="SYNTHETIC",
            binding=detector.review_binding(receipt, detector.task_facts(identity.product_id)),
            findings={"shape": finding},
            scene_quality=dict(subject_box=[20, 12, 60, 44], photo_box=[0, 0, 80, 80],
                checks=dict.fromkeys(("visual_hierarchy", "subject_visibility", "crop_quality"), finding),
                deformation=finding))

    def test_ingest_then_review_and_repeat(self):
        pending = submit_daily_main_imagegen_qa(**self.request, structure_facts=self.facts)
        self.assertEqual(pending["status"], "SCENE_QUALITY_BLOCKED")
        self.assertIsNone(pending["c03_input"])
        review = self.pin("review.json", self.review)
        opts = dict(self.request, structure_facts=self.facts, structure_review=review)
        result = submit_daily_main_imagegen_qa(**opts)
        self.assertEqual(result["status"], "SCENE_READY_FOR_C03_REVIEW")
        self.assertEqual(result["scene_quality_status"], "PASS")
        self.assertEqual(result["c03_input"]["image_sha256"], result["scene_receipt"]["output_sha256"])
        self.assertEqual(result["c03_input"]["copy_by_object_id"], {
            "mg-main-01-category": "Synthetic category",
            "mg-main-01-headline": "Synthetic headline",
            "mg-main-01-subline": "Synthetic subtitle",
        })
        self.assertEqual(result["c03_input"]["constraint_manifest"], result["scene_receipt"]["constraint_manifest"])
        self.assertFalse(result["qa_passed"])
        self.assertEqual(result, submit_daily_main_imagegen_qa(**opts))
        self.assertTrue(Path(result["scene_quality_report"]).is_file())
        stdout = StringIO()
        with redirect_stdout(stdout):
            result_code = main(["daily-submit", "--run-directory", str(self.request["run_directory"]),
                "--request-sha256", self.request["request_sha256"], "--tool-result",
                str(self.request["receipt_pin"].path), "--tool-result-sha256", self.request["receipt_pin"].sha256,
                "--manifest-dir", str(self.request["manifest_dir"]), "--structure-facts", str(self.facts.path),
                "--structure-facts-sha256", self.facts.sha256, "--structure-review", str(review.path),
                "--structure-review-sha256", review.sha256])
        self.assertEqual(result_code, 0)
        self.assertEqual(json.loads(stdout.getvalue()), result)

    def test_other_order_review_is_held(self):
        self.review["binding"]["identity"]["run_id"] = "ANOTHER-RUN"
        result = submit_daily_main_imagegen_qa(**self.request, structure_facts=self.facts,
            structure_review=self.pin("wrong-review.json", self.review))
        self.assertEqual(result["scene_quality_status"], "BLOCKED")
        self.assertIsNone(result["c03_input"])
        self.assertIn("STRUCTURE_REVIEW_MISMATCH", result["scene_quality"]["block_reasons"])
