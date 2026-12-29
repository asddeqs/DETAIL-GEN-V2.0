from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from ecommerce_visual.entrypoints.carousel_imagegen_handoff import (
    build_carousel_imagegen_handoff,
    freeze_carousel_imagegen_plan,
    prepare_daily_carousel_imagegen,
)
from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity, freeze_candidate


class CarouselImagegenHandoffTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.files = {key: root / f"{key}.png" for key in ("detail", "scene", "style")}
        for index, path in enumerate(self.files.values()):
            Image.new("RGB", (3, 3), (index, 100, 50)).save(path)
        self.style = {"asset_id": "STYLE-A", "version": "R1",
                      "sha256": sha256(self.files["style"].read_bytes()).hexdigest()}
        self.identities = [
            TaskIdentity("P", f"TASK-{index}", f"RUN-{index}", "CAROUSEL", slot)
            for index, slot in enumerate(CAROUSEL_SLOTS, start=1)
        ]
        self.plan = {
            slot: {"focus": focus, "prompt": f"Render {focus}", "reference_ids": [reference]}
            for slot, focus, reference in zip(
                CAROUSEL_SLOTS, ("knit texture", "home scene", "top seam", "size and count"),
                ("detail", "scene", "detail", "detail"),
            )
        }

    def freeze(self):
        return freeze_carousel_imagegen_plan(
            product_id="P", identities=self.identities, plan=self.plan, files=self.files,
            style_reference=self.style, style_file_id="style",
        )

    def test_separate_prompts_files_and_receipts(self):
        batch = self.freeze()
        first = build_carousel_imagegen_handoff(batch, slot="CAR-01", files=self.files)
        second = build_carousel_imagegen_handoff(batch, slot="CAR-02", files=self.files)
        self.assertEqual(first["imagegen_args"]["prompt"], "Render knit texture")
        self.assertEqual(second["imagegen_args"]["prompt"], "Render home scene")
        self.assertEqual(first["imagegen_args"]["referenced_image_paths"],
                         [str(self.files["detail"].resolve()), str(self.files["style"].resolve())])
        self.assertEqual(second["imagegen_args"]["referenced_image_paths"],
                         [str(self.files["scene"].resolve()), str(self.files["style"].resolve())])
        self.assertTrue(batch.verify_slot_return("CAR-02", second["receipt_identity"])["identity_match"])
        with self.assertRaisesRegex(TaskError, "RETURN_IDENTITY_MISMATCH"):
            batch.verify_slot_return("CAR-02", first["receipt_identity"])

    def test_changed_reference_stops_only_affected_slot(self):
        batch = self.freeze()
        self.files["detail"].write_bytes(b"replaced")
        with self.assertRaisesRegex(TaskError, "CAROUSEL_REFERENCE_CHANGED"):
            build_carousel_imagegen_handoff(batch, slot="CAR-01", files=self.files)
        self.assertEqual(build_carousel_imagegen_handoff(batch, slot="CAR-02", files=self.files)["focus"], "home scene")

    def test_reference_cannot_escape_supplied_file_list(self):
        self.plan["CAR-01"]["reference_ids"] = ["unprovided-image"]
        with self.assertRaisesRegex(TaskError, "CAROUSEL_REFERENCE_UNKNOWN"):
            self.freeze()

    def test_daily_handoff_keeps_exact_reviewed_prompt_with_a_color_lock(self):
        color_style = dict(product_id="P", style_reference=self.style,
                           palette=dict(color_system="中性", primary_colors=["灰"], secondary_colors=["白"]))
        files = dict(self.files, **{self.style["asset_id"]: self.files["style"]})
        batch = freeze_carousel_imagegen_plan(
            product_id="P", identities=self.identities, plan=self.plan, files=files,
            style_reference=self.style, style_file_id=self.style["asset_id"], color_style=color_style,
        )
        legacy = build_carousel_imagegen_handoff(batch, slot="CAR-01", files=files)
        self.assertTrue(legacy["imagegen_args"]["prompt"].startswith("沿用主图配色"))
        detail = dict(asset_id="detail", sha256=sha256(self.files["detail"].read_bytes()).hexdigest())
        approved = dict(
            constraint_handoff_ready=True, block_reasons=[],
            pc03=dict(
                dispatcher_selection_check={"status": "PASS"},
                upstream=dict(prior=dict(visual=dict(roles={
                    "PHOTO": {"evidence": [detail]},
                    "STYLE": {"reference": self.style},
                }))),
                constraint_manifest=dict(manifest=dict(requirements={
                    "compiled_prompt": {"text": self.plan["CAR-01"]["prompt"]},
                })),
            ),
        )
        def bind(*, identity, inputs, checked):
            frozen = freeze_candidate(identity, dict(inputs, constraint_manifest={"fixture": True}))
            return frozen, dict(identity=identity.to_dict(), frozen_sha256=frozen.sha256)

        with patch("ecommerce_visual.entrypoints.daily_pc03.check_daily_pc03", return_value=approved), \
             patch("ecommerce_visual.entrypoints.daily_manifest_order.bind_daily_frozen_order", side_effect=bind) as binder:
            ready = prepare_daily_carousel_imagegen(batch, slot="CAR-01", files=files)
            self.assertEqual(ready["status"], "READY_FOR_HOST_HANDOFF")
            self.assertEqual(ready["imagegen_args"]["prompt"], self.plan["CAR-01"]["prompt"])
            approved["pc03"]["constraint_manifest"]["manifest"]["requirements"]["compiled_prompt"]["text"] = "Changed"
            blocked = prepare_daily_carousel_imagegen(batch, slot="CAR-01", files=files)
            self.assertEqual(blocked["block_reasons"], ["CAROUSEL_DAILY_PROMPT_MISMATCH"])
            binder.assert_called_once()
