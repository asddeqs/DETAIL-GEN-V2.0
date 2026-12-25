import unittest

from ecommerce_visual.entrypoints.carousel_content_plan import plan_carousel_content
from ecommerce_visual.entrypoints.carousel_work_orders import create_carousel_work_orders
from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS
from ecommerce_visual.production.candidates.mcs_identity import TaskError


class CarouselWorkOrderTests(unittest.TestCase):
    def setUp(self):
        self.plan = plan_carousel_content(product_id="P", priority="material")
        self.style = {
            "product_id": "P", "main_run_id": "MAIN-RUN", "main_m07_sha256": "b" * 64,
            "style_reference": {"asset_id": "STYLE", "version": "R1", "sha256": "a" * 64},
            "palette": {"color_system": "中性", "primary_colors": ["浅灰"], "secondary_colors": ["白色"]},
        }

    def create(self, batch_id):
        return create_carousel_work_orders(batch_id=batch_id, content_plan=self.plan, color_style=self.style)

    def test_four_orders_are_stable_with_independent_task_and_run_ids(self):
        batch = self.create("BATCH-1")
        self.assertEqual(batch, self.create("BATCH-1"))
        for slot, order in zip(CAROUSEL_SLOTS, batch.tasks, strict=True):
            snapshot = order.read()
            self.assertEqual(snapshot["identity"]["task_id"], f"BATCH-1-{slot}")
            self.assertEqual(snapshot["identity"]["run_id"], f"BATCH-1-{slot}-RUN-01")
            self.assertEqual(snapshot["inputs"]["focus"], self.plan["inputs_by_slot"][slot]["focus"])
            self.assertEqual(snapshot["inputs"]["color_style"], self.style)
        other = self.create("BATCH-2")
        first = {item.read()["identity"]["run_id"] for item in batch.tasks}
        self.assertTrue(first.isdisjoint(item.read()["identity"]["run_id"] for item in other.tasks))

    def test_return_for_one_slot_cannot_complete_another(self):
        batch = self.create("BATCH-1")
        receipt = {"identity": batch.tasks[2].read()["identity"], "frozen_sha256": batch.tasks[2].sha256}
        with self.assertRaisesRegex(TaskError, "RETURN_IDENTITY_MISMATCH"):
            batch.verify_slot_return("CAR-01", receipt)
        self.assertTrue(batch.verify_slot_return("CAR-03", receipt)["identity_match"])

    def test_invalid_batch_id_rejected_before_orders_are_created(self):
        with self.assertRaisesRegex(TaskError, "CAROUSEL_BATCH_ID_INVALID"):
            self.create("../BATCH")
