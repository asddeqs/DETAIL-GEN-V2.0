from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from ecommerce_visual.entrypoints.carousel_imagegen_handoff import (
    build_carousel_imagegen_handoff,
    freeze_carousel_imagegen_plan,
)
from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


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
