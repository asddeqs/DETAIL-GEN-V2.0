from hashlib import sha256
import json
import unittest

from ecommerce_visual.entrypoints.carousel_color_style import lock_carousel_color_style
from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS, prepare_carousel_batch
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


class CarouselColorStyleTests(unittest.TestCase):
    def setUp(self):
        self.ref = {"asset_id": "STYLE", "version": "R04", "sha256": "a" * 64}
        self.m07 = json.dumps({
            "parameters": {
                "color_system": "中性", "primary_colors": ["浅灰"], "secondary_colors": ["白色"],
                "light_direction": "左侧", "camera_angle": "平视", "exposure": {"camera.iso": 100},
            },
            "style": {"confirmation_status": "CONFIRMED", "style_source": "STYLE", "style_version": "R04"},
        }, ensure_ascii=False).encode()
        self.review = {
            "identity": TaskIdentity("P", "MAIN-TASK", "MAIN-RUN", "MAIN", "MAIN-01").to_dict(),
            "m07_file_sha256": sha256(self.m07).hexdigest(),
            "inputs": {"style_ref": {"resource_id": "STYLE", "version": "R04", "sha256": "a" * 64}},
        }
        self.identities = [TaskIdentity("P", f"T-{n}", f"R-{n}", "CAROUSEL", slot)
                           for n, slot in enumerate(CAROUSEL_SLOTS, 1)]
        self.lock = lock_carousel_color_style(product_id="P", main_review=self.review, m07_bytes=self.m07)

    def test_palette_is_shared_but_shooting_settings_are_independent(self):
        inputs = {slot: {"shooting": {"iso": n * 200, "camera_angle": f"angle-{n}",
                                      "light_direction": f"light-{n}"}}
                  for n, slot in enumerate(CAROUSEL_SLOTS, 1)}
        batch = prepare_carousel_batch(product_id="P", identities=self.identities, inputs_by_slot=inputs,
                                      style_reference=self.ref, color_style=self.lock)
        self.assertEqual(set(self.lock["palette"]), {"color_system", "primary_colors", "secondary_colors"})
        for slot, frozen in zip(CAROUSEL_SLOTS, batch.tasks, strict=True):
            data = frozen.read()["inputs"]
            self.assertEqual(data["color_style"]["palette"], self.lock["palette"])
            self.assertEqual(data["shooting"], inputs[slot]["shooting"])
            self.assertEqual(data["color_style"]["main_run_id"], "MAIN-RUN")

    def test_cross_product_modified_source_and_slot_palette_override_block(self):
        with self.assertRaisesRegex(TaskError, "CAROUSEL_MAIN_STYLE_SCOPE"):
            lock_carousel_color_style(product_id="OTHER", main_review=self.review, m07_bytes=self.m07)
        with self.assertRaisesRegex(TaskError, "CAROUSEL_MAIN_STYLE_CHANGED"):
            lock_carousel_color_style(product_id="P", main_review=self.review, m07_bytes=self.m07 + b" ")
        inputs = {slot: {} for slot in CAROUSEL_SLOTS}
        inputs["CAR-02"]["color_system"] = "冷调"
        with self.assertRaisesRegex(TaskError, "CAROUSEL_COLOR_OVERRIDE"):
            prepare_carousel_batch(product_id="P", identities=self.identities, inputs_by_slot=inputs,
                                   style_reference=self.ref, color_style=self.lock)
