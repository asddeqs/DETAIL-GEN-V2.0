from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

from ecommerce_visual.product_constraints.carousel_rule_checks import RULE_FIELDS, check_carousel_rules


class CarouselRuleCheckTests(TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[3] / "01_项目骨架/07_视觉生产知识与规则中心"
        sources = {}
        for rule in RULE_FIELDS:
            raw = next(root.glob(f"*/{rule}_R01.json")).read_bytes()
            sources[rule] = SimpleNamespace(raw=raw, sha256=sha256(raw).hexdigest())
        reference = dict(asset_id="photo", version="R02", sha256="a" * 64)
        self.inputs = dict(
            sources=sources, scene=dict(status="INVENTORY_PASS"),
            roles={"PHOTO": {"evidence": [reference]}},
            template_slots=["headline", "subline"], proposed={"character.pose": "坐姿", "copy.base_text": False},
            scope=dict(person=dict(count=1, pose="坐姿", wear_location="膝部", wear_reference=reference),
                       skin=dict(visible=True, distance="close_up", visible_joint=True, product_contact=True),
                       copy=dict(base_text=False, slots=[
                           dict(slot_id=slot, text="待审文案", status="USER_CANDIDATE")
                           for slot in ("headline", "subline")]),
                       negative=dict(preserve_native_marks=True, no_product_crop=True)))

    def test_checked_plan_preserves_review_and_selects_applicable_negatives(self):
        checked = check_carousel_rules(**self.inputs)
        self.assertEqual({result["status"] for result in checked.values()}, {"PARTIAL"})
        self.assertIn("CAROUSEL_COPY_CONFIRMATION_REQUIRED", checked["V1-COPY"]["pending"])
        self.assertIn("NO_WRONG_WEARING", checked["V1-NEGATIVE"]["checks"])
        self.assertIn("SK-CONTACT", checked["V1-SKIN"]["checks"])

    def test_rejects_bad_reference_skin_layer_or_negative_scope(self):
        cases = (
            ("person", "wear_reference", {}, "V1-PERSON", "CAROUSEL_WEAR_REFERENCE_MISMATCH"),
            ("skin", "visible", False, "V1-SKIN", "CAROUSEL_SKIN_SCOPE_CONFLICT"),
            ("copy", "slots", [], "V1-COPY", "CAROUSEL_COPY_TEMPLATE_SLOTS_MISMATCH"),
            ("copy", "base_text", True, "V1-COPY", "CAROUSEL_COPY_LAYER_CONFLICT"),
            ("negative", "preserve_native_marks", False, "V1-NEGATIVE", "CAROUSEL_NEGATIVE_PLAN_INVALID"),
        )
        for section, field, value, rule, reason in cases:
            with self.subTest(rule=rule, field=field):
                options = deepcopy(self.inputs)
                options["scope"][section][field] = value
                result = check_carousel_rules(**options)
                self.assertEqual(result[rule]["status"], "BLOCKED")
                self.assertEqual(result[rule]["pending"], [reason])
