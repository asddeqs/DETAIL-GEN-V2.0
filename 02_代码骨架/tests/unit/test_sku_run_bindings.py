from dataclasses import replace
import unittest
from unittest.mock import Mock

from ecommerce_visual.entrypoints.sku_render_trial import render_sku_trial
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings, SkuStyleAssignment


class SkuRunBindingTests(unittest.TestCase):
    def setUp(self):
        self.single = TaskIdentity("P", "task-1", "run-1", "SKU", "SKU-01", "S")
        self.pair = TaskIdentity("P", "task-2", "run-2", "SKU", "SKU-02", "L")

    def test_resolves_two_exact_assignments_from_host_snapshot(self):
        assignments = [self.single, self.pair]
        style = SkuStyleAssignment("STYLE-A", "R1", "a" * 64, ("SKU",))
        styles = {self.single.run_id: style}
        bindings = SkuRunBindings(assignments, styles=styles)
        assignments.clear()
        styles[self.single.run_id] = replace(style, asset_id="STYLE-B")
        self.assertIs(bindings.resolve(replace(self.single)), self.single)
        self.assertIs(bindings.resolve(replace(self.pair)), self.pair)
        self.assertIs(bindings.style_for(self.single), style)

    def test_conflicting_assignments_are_rejected(self):
        for change in (
            {"run_id": self.single.run_id},
            {"task_id": self.single.task_id},
            {"sku_id": self.single.sku_id, "slot": self.single.slot},
        ):
            with self.subTest(change=change), self.assertRaises(TaskError) as caught:
                SkuRunBindings([self.single, replace(self.pair, **change)])
            self.assertEqual(caught.exception.code, "IDENTITY_DUPLICATE")

    def test_entry_rejects_mismatches_before_downstream_calls(self):
        bindings = SkuRunBindings([self.single, self.pair])
        templates = Mock()
        render = Mock()
        for identity, code in (
            (replace(self.single, product_id="OTHER"), "SKU_RUN_BINDING_MISMATCH"),
            (replace(self.single, sku_id="L"), "SKU_RUN_BINDING_MISMATCH"),
            (replace(self.single, slot="SKU-02"), "SKU_RUN_BINDING_MISMATCH"),
            (replace(self.single, task_id="task-2"), "SKU_RUN_BINDING_MISMATCH"),
            (replace(self.single, run_id="run-2"), "SKU_RUN_BINDING_MISMATCH"),
            (replace(self.single, run_id="unknown"), "SKU_RUN_UNASSIGNED"),
            (TaskIdentity("P", "task-1", "run-1", "MAIN", "MAIN-01"), "SKU_IDENTITY_REQUIRED"),
        ):
            with self.subTest(identity=identity), self.assertRaises(TaskError) as caught:
                render_sku_trial(
                    bindings=bindings, identity=identity, fact_view=None,
                    task_profile="SKU_SINGLE", review_pins=frozenset(), review_ref=None,
                    templates=templates, template_id="sku", template_version="r1",
                    canvas_ratio={}, render_fixture=render,
                )
            self.assertEqual(caught.exception.code, code)
        templates.inspect_template.assert_not_called()
        render.assert_not_called()
