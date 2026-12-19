import unittest

from ecommerce_visual.entrypoints.carousel_content_plan import plan_carousel_content
from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS, prepare_carousel_batch
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


class CarouselContentPlanTests(unittest.TestCase):
    def setUp(self):
        self.order = [
            {"type": "detail", "focus": "上口包边"},
            {"type": "custom", "focus": "检查装袋后的商品外观"},
            {"type": "detail", "focus": "正面织纹"},
            {"type": "spec", "focus": "黑粉 M 码单只装"},
        ]
        self.saved = {"product_id": "P", "order": self.order}

    def test_priority_changes_content_without_changing_conversion_sequence(self):
        scene = plan_carousel_content(product_id="P", priority="scene")
        material = plan_carousel_content(product_id="P", priority="material")
        for plan in (scene, material, plan_carousel_content(product_id="P")):
            self.assertEqual(tuple(plan["inputs_by_slot"]), CAROUSEL_SLOTS)
            self.assertEqual([item["type"] for item in plan["inputs_by_slot"].values()],
                             ["core_selling_point", "core_selling_point", "secondary_wearing", "detail"])
        self.assertIn("场景", scene["inputs_by_slot"]["CAR-01"]["focus"])
        self.assertIn("纹理", material["inputs_by_slot"]["CAR-01"]["focus"])

    def test_precedence_preserves_user_order_and_allows_custom_types(self):
        explicit = plan_carousel_content(product_id="P", order=self.order, priority="scene", product_plan=self.saved)
        self.assertEqual(explicit["source"], "request_order")
        self.assertEqual(list(explicit["inputs_by_slot"].values()), self.order)
        self.assertEqual(plan_carousel_content(product_id="P", priority="scene", product_plan=self.saved)["source"],
                         "request_priority")
        self.assertEqual(plan_carousel_content(product_id="P", product_plan=self.saved)["source"], "product_plan")
        self.assertEqual(plan_carousel_content(product_id="P")["source"], "default")

    def test_rejects_invalid_or_cross_product_plans(self):
        for args, code in (
            ({"order": self.order[:3]}, "CAROUSEL_CONTENT_COVERAGE"),
            ({"priority": "unknown"}, "CAROUSEL_PRIORITY_UNKNOWN"),
            ({"product_plan": {"product_id": "OTHER", "order": self.order}}, "CAROUSEL_PRODUCT_PLAN_MISMATCH"),
            ({"order": [{**self.order[0], "focus": " "}, *self.order[1:]]}, "CAROUSEL_CONTENT_INVALID"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(TaskError, code):
                plan_carousel_content(product_id="P", **args)

    def test_plan_passes_directly_to_existing_four_slot_freeze(self):
        plan = plan_carousel_content(product_id="P", order=self.order)
        identities = [TaskIdentity("P", f"TASK-{i}", f"RUN-{i}", "CAROUSEL", slot)
                      for i, slot in enumerate(CAROUSEL_SLOTS, 1)]
        batch = prepare_carousel_batch(
            product_id=plan["product_id"], identities=reversed(identities),
            inputs_by_slot=plan["inputs_by_slot"],
            style_reference={"asset_id": "STYLE-A", "version": "R1", "sha256": "a" * 64},
        )
        self.order[0]["focus"] = "mutated after freeze"
        for frozen, identity in zip(batch.tasks, identities, strict=True):
            snapshot = frozen.read()
            self.assertEqual(snapshot["identity"], identity.to_dict())
            self.assertEqual(snapshot["inputs"]["focus"], plan["inputs_by_slot"][identity.slot]["focus"])
