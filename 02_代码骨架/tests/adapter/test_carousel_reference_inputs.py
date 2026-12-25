import unittest

from ecommerce_visual.entrypoints.carousel_content_plan import plan_carousel_content
from ecommerce_visual.entrypoints.carousel_work_orders import create_carousel_work_orders
from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS
from ecommerce_visual.production.candidates.mcs_identity import TaskError
import test_library_refs as fixtures


class CarouselReferenceInputTests(unittest.TestCase):
    def setUp(self):
        device = fixtures.LibraryRefTests()
        self.addCleanup(device.doCleanups)
        device.setUp()
        approved = {"product_id": "P", "usage_permission": "APPROVED", "approval_source": "fixture.json"}
        style = fixtures.asset("MAIN-STYLE", usage_scope=["STYLE_REFERENCE"], **approved)
        photo = fixtures.asset("PHOTO-ANGLE", category="PHOTOGRAPHY",
                               usage_scope=["COMPOSITION_REFERENCE"], **approved)
        self.repo = device.repo(style, photo)
        pin = {key: photo[key] for key in ("asset_id", "version", "sha256")}
        self.color_style = {"product_id": "P", "palette": {"color_system": "中性"},
                            "style_reference": {key: style[key] for key in ("asset_id", "version", "sha256")}}
        self.shooting = {
            slot: {"reference": pin, "camera_angle": f"角度{i}", "lighting": f"光线{i}",
                   "iso": None if i == 4 else i * 100}
            for i, slot in enumerate(CAROUSEL_SLOTS, 1)
        }

    def create(self):
        return create_carousel_work_orders(
            batch_id="BATCH-1", content_plan=plan_carousel_content(product_id="P"),
            color_style=self.color_style, reference_repository=self.repo, shooting_by_slot=self.shooting,
        )

    def test_shared_style_and_independent_shooting_settings_are_frozen_in_each_run(self):
        batch = self.create()
        for slot, frozen in zip(CAROUSEL_SLOTS, batch.tasks, strict=True):
            task = frozen.read()
            inputs = task["inputs"]
            self.assertEqual(task["identity"]["slot"], slot)
            self.assertEqual(inputs["shared_style_asset"]["asset_id"], "MAIN-STYLE")
            self.assertEqual(inputs["photography_reference"]["library_id"], "PHOTOGRAPHY")
            self.assertEqual(inputs["shooting"]["camera_angle"], self.shooting[slot]["camera_angle"])
            self.assertEqual(inputs["shooting"]["lighting"], self.shooting[slot]["lighting"])
            self.assertEqual(inputs["shooting"]["iso"], self.shooting[slot]["iso"])

    def test_wrong_library_or_invalid_iso_stops_before_assigning_runs(self):
        original = self.shooting["CAR-02"]["reference"]
        self.shooting["CAR-02"]["reference"] = self.color_style["style_reference"]
        with self.assertRaisesRegex(TaskError, "CAROUSEL_REFERENCE_BLOCKED"):
            self.create()
        self.shooting["CAR-02"]["reference"] = original
        self.shooting["CAR-02"]["iso"] = "约 ISO 200"
        with self.assertRaisesRegex(TaskError, "CAROUSEL_ISO_INVALID"):
            self.create()
