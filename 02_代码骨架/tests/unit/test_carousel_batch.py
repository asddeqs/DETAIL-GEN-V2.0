from dataclasses import replace
import unittest

from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS, prepare_carousel_batch
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


class CarouselBatchTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            TaskIdentity("P", f"TASK-{n}", f"RUN-{n}", "CAROUSEL", slot)
            for n, slot in enumerate(CAROUSEL_SLOTS, start=1)
        ]
        self.inputs = {slot: {"layout": slot} for slot in CAROUSEL_SLOTS}
        self.style = {"asset_id": "STYLE-A", "version": "R1", "sha256": "a" * 64}

    def prepare(self, identities):
        return prepare_carousel_batch(
            product_id="P", identities=identities, inputs_by_slot=self.inputs, style_reference=self.style,
        )

    def test_four_independent_snapshots_in_slot_order(self):
        batch = self.prepare(reversed(self.items))
        self.style["version"] = "R2"
        for slot, identity, frozen in zip(CAROUSEL_SLOTS, self.items, batch.tasks):
            snapshot = frozen.read()
            self.assertEqual(snapshot["identity"], identity.to_dict())
            self.assertEqual(snapshot["inputs"]["layout"], slot)
            self.assertEqual(snapshot["inputs"]["style_reference"]["version"], "R1")
        self.assertEqual(len({task.sha256 for task in batch.tasks}), 4)

    def test_rejects_missing_slot_wrong_product_and_main(self):
        cases = (
            (self.items[:-1], "CAROUSEL_SLOT_COVERAGE"),
            ([replace(self.items[0], product_id="OTHER"), *self.items[1:]], "CAROUSEL_BATCH_SCOPE"),
            ([replace(self.items[0], run_id=self.items[1].run_id), *self.items[1:]], "IDENTITY_DUPLICATE"),
            ([TaskIdentity("P", "T-MAIN", "R-MAIN", "MAIN", "MAIN-01"), *self.items[1:]],
             "CAROUSEL_BATCH_SCOPE"),
        )
        for identities, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(TaskError, reason):
                self.prepare(identities)

    def test_slot_cannot_override_shared_style(self):
        self.inputs["CAR-02"]["style_reference"] = {"asset_id": "OTHER"}
        with self.assertRaisesRegex(TaskError, "CAROUSEL_SLOT_INPUT_INVALID"):
            self.prepare(self.items)

    def test_crossed_receipt_does_not_affect_other_slots(self):
        batch = self.prepare(self.items)
        receipts = [
            {"identity": task.read()["identity"], "frozen_sha256": task.sha256}
            for task in batch.tasks
        ]
        with self.assertRaisesRegex(TaskError, "RETURN_IDENTITY_MISMATCH"):
            batch.verify_slot_return("CAR-02", receipts[0])
        for index in (3, 2, 0, 1):
            self.assertTrue(batch.verify_slot_return(CAROUSEL_SLOTS[index], receipts[index])["identity_match"])
