import hashlib
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from ecommerce_visual.entrypoints.sku_render_trial import read_sku_style_reference, render_sku_trial
from ecommerce_visual.product_facts import core
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings, SkuStyleAssignment
import test_sku_gate_r02_1 as fixtures


class SkuRenderFactTests(fixtures.ProductFixture):
    reader = fixtures.SalesLabelCases.reader
    read = fixtures.SalesLabelCases.read
    review = fixtures.SalesLabelCases.review

    def setUp(self):
        super().setUp()
        key = "repositories/product/repository.py"
        candidate = "833acf3477b1b91e7f989308dfa58a45a8b670af00a5254674b212d1839c81e4"
        repository = Path(core.__file__).resolve().parents[1] / key
        self.assertEqual(hashlib.sha256(repository.read_bytes()).hexdigest(), candidate)
        override = patch.dict(core.PINS, {key: candidate})
        override.start()
        self.addCleanup(override.stop)
        self.build([{"id": "P", "payload": {"id": "P", "version": "R1", "color": "black"}}])
        self.view = self.read()
        self.ref_master = asdict(self.master_refs["master_0.json"])
        self.out = self.root
        self.counter = 0
        self.sku = {
            "mode": "SYNTHETIC_TEST_ONLY", "version": fixtures.existing.tf.PARTIAL,
            "product_id": "P", "sku_id": "S", "master_ref": self.ref_master,
            "task_scope": None, "color": "black", "size_or_spec": "M",
        }
        self.identity = TaskIdentity("P", "TASK1", "RUN1", "SKU", "SKU-01", "S")
        self.canvas = {"width": 2, "height": 2, "view_box": [0, 0, 2, 2]}
        self.templates = Mock()
        self.style_reference = {"asset_id": "STYLE-A", "version": "R1", "sha256": "a" * 64}
        self.style_lookup = self.templates.inspect_style_reference
        self.style_lookup.return_value = {"status": "OK", "items": [{
            "record": {**self.style_reference, "product_id": "P", "sku_id": None,
                       "usage_scope": ["STYLE_REFERENCE"], "usage_permission": "APPROVED"},
            "integrity": {"status": "MATCH"},
        }]}
        assignment = SkuStyleAssignment(**self.style_reference, production_lines=("MAIN", "CAROUSEL", "SKU"))
        self.bindings = SkuRunBindings([self.identity], styles={self.identity.run_id: assignment})
        self.templates.query_templates.return_value = {"descriptors": [{
            "template_id": "sku-template", "version": "R1", "artifact_role": "MASTER",
            "status": "TEST_ONLY", "canvas_ratio": self.canvas,
            "compatibility": {"native_sku": True}, "permissions": {"template_use": "APPROVED"},
        }]}
        svg = b"synthetic template fixture"
        self.templates.inspect_template.return_value = {
            "canvas": self.canvas, "template_bytes": svg,
            "actual_sha256": hashlib.sha256(svg).hexdigest(),
        }
        self.renderer = Mock(side_effect=self.render_fixture)

    def render_fixture(self, frozen, template_bytes):
        request = frozen.read()
        self.rendered_facts = request["inputs"]["facts"]
        self.rendered_style = request["inputs"]["style_reference"]
        png = BytesIO()
        Image.new("RGB", (2, 2)).save(png, format="PNG")
        return {"identity": request["identity"], "frozen_sha256": frozen.sha256,
                "png": png.getvalue()}

    def run_trial(self, task, count, **claims):
        label = "PAIR" if count == 2 else "SINGLE"
        self.sku["packaging"] = {"unit": "piece", "pieces_per_sales_unit": count,
                                 "sales_unit_label": label}
        review = self.review(task, {
            "sku_id": "S", "pieces_per_sales_unit": count,
            "sales_spec": label, "size_or_spec": "M", "color": "black", **claims,
        })
        return render_sku_trial(
            bindings=self.bindings, identity=self.identity, fact_view=self.view,
            task_profile=task, review_pins=frozenset({review}), review_ref=review,
            templates=self.templates,
            canvas_ratio=self.canvas, render_fixture=self.renderer,
        )

    def test_single_passes_verified_values_to_render(self):
        self.assert_rendered("SKU_SINGLE", 1)

    def test_pair_passes_verified_values_to_render(self):
        self.assert_rendered("SKU_PAIR", 2)

    def assert_rendered(self, task, count):
        receipt = self.run_trial(task, count)
        self.assertEqual(receipt["identity"], self.identity.to_dict())
        self.assertEqual(receipt["render_status"], "SUCCEEDED")
        self.assertEqual(receipt["png_sha256"], hashlib.sha256(receipt["png"]).hexdigest())
        self.assertEqual(receipt["template_id"], "sku-template")
        self.assertEqual(receipt["template_version"], "R1")
        self.assertEqual(receipt["style_reference"], self.style_reference)
        self.assertEqual(self.rendered_style, self.style_reference)
        self.assertEqual([call[0] for call in self.templates.mock_calls],
                         ["inspect_style_reference", "query_templates", "inspect_template"])
        self.assertEqual(self.rendered_facts["size_or_spec"], "M")
        self.assertEqual(self.rendered_facts["color"], "black")
        self.assertEqual(self.rendered_facts["pieces_per_sales_unit"], count)
        self.templates.query_templates.assert_called_once_with(
            production_line="SKU", module_scope="SKU-01", version=None,
        )
        self.assertEqual(self.templates.inspect_template.call_args.args, ("sku-template", "R1"))

    def test_missing_specification_blocks_before_template(self):
        del self.sku["size_or_spec"]
        self.assert_blocked("size_or_spec", "NOT_PROVIDED")

    def test_conflicting_color_blocks_before_template(self):
        self.sku["color"] = "blue"
        self.assert_blocked("color", "CONFLICT", color="blue")

    def test_count_must_match_sku_profile(self):
        self.assert_blocked("pieces_per_sales_unit", "TASK_QUANTITY_MISMATCH", count=2)

    def test_render_response_for_another_run_is_rejected(self):
        def wrong_run(frozen, template_bytes):
            response = self.render_fixture(frozen, template_bytes)
            response["identity"]["run_id"] = "OTHER-RUN"
            return response

        self.renderer.side_effect = wrong_run
        with self.assertRaisesRegex(TaskError, "RETURN_IDENTITY_MISMATCH"):
            self.run_trial("SKU_SINGLE", 1)

    def test_main_carousel_scope_alone_cannot_be_assigned_to_sku(self):
        with self.assertRaisesRegex(TaskError, "SKU_STYLE_SCOPE_REQUIRED"):
            SkuStyleAssignment(**self.style_reference, production_lines=("MAIN", "CAROUSEL"))
        self.templates.query_templates.assert_not_called()
        self.renderer.assert_not_called()

    def test_run_rejects_replacement_style_even_if_library_returns_it(self):
        self.style_lookup.return_value["items"][0]["record"]["asset_id"] = "STYLE-B"
        with self.assertRaisesRegex(TaskError, "SKU_STYLE_REFERENCE_MISMATCH"):
            self.run_trial("SKU_SINGLE", 1)
        self.style_lookup.assert_called_once_with(**self.style_reference)
        self.templates.query_templates.assert_not_called()
        self.renderer.assert_not_called()

    def test_style_use_review_must_match_the_exact_sku_run(self):
        record = self.style_lookup.return_value["items"][0]["record"]
        record.update(usage_permission="REVIEW_REQUIRED", usage_scope=[])
        assignment = self.bindings.style_for(self.identity)
        context = dict(product_id="P", sku_id="S", production_line="SKU",
                       image_slot_id="SKU-01", task_id="TASK1", run_id="RUN1")
        checked = dict(role="STYLE", reference=self.style_reference, requested_context=context,
                       use_status="OFFLINE_SCOPE_MATCH", evidence={"approval_ref": {"sha256": "b" * 64}})
        self.assertEqual(read_sku_style_reference(self.identity, self.templates, assignment, checked_style=checked),
                         self.style_reference)
        wrong_run = dict(checked, requested_context=dict(context, run_id="OTHER"))
        with self.assertRaisesRegex(TaskError, "SKU_STYLE_SCOPE_REQUIRED"):
            read_sku_style_reference(self.identity, self.templates, assignment, checked_style=wrong_run)
        record["usage_permission"] = "DENY"
        with self.assertRaisesRegex(TaskError, "SKU_STYLE_SCOPE_REQUIRED"):
            read_sku_style_reference(self.identity, self.templates, assignment, checked_style=checked)

    def assert_blocked(self, field, reason, *, count=1, **claims):
        with self.assertRaises(TaskError) as caught:
            self.run_trial("SKU_SINGLE", count, **claims)
        self.assertEqual(caught.exception.code, "SKU_FACTS_BLOCKED")
        self.assertIn(f"'{field}': '{reason}'", str(caught.exception))
        self.style_lookup.assert_not_called()
        self.templates.inspect_template.assert_not_called()
        self.renderer.assert_not_called()
