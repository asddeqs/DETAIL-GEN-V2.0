"""Synthetic component tests; never production evidence."""
import unittest
from dataclasses import replace

from ecommerce_visual.production.candidates.mcs_identity import (
    TaskIdentity, TaskError, freeze_candidate, validate_batch, verify_return_identity,
)


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.main = TaskIdentity("product-a", "task-a", "run-a", "MAIN", "MAIN-01")

    def code(self, expected, call):
        with self.assertRaises(TaskError) as caught:
            call()
        self.assertEqual(caught.exception.code, expected)

    def test_module_and_slot_boundaries(self):
        for module, slot in (("MAIN", "CAR-01"), ("CAROUSEL", "MAIN-01"),
                             ("SKU", "SKU-00")):
            self.code("SLOT_INVALID", lambda: replace(self.main, module=module, slot=slot))
        self.code("MODULE_INVALID", lambda: replace(self.main, module="DETAIL"))
        self.code("IDENTITY_MISSING", lambda: replace(self.main, product_id=""))
        self.code("IDENTITY_MISSING", lambda: replace(self.main, module="SKU", slot="SKU-01"))
        self.code("SKU_BINDING_INVALID", lambda: replace(self.main, sku_id="sku-a"))

    def test_sku_identity_is_explicit(self):
        sku = replace(self.main, module="SKU", slot="SKU-01", sku_id="sku-a")
        self.assertEqual(sku.sku_id, "sku-a")

    def test_four_independent_carousel_slots(self):
        items = [replace(self.main, module="CAROUSEL", slot=f"CAR-0{i}",
                         task_id=f"task-{i}", run_id=f"run-{i}") for i in range(1, 5)]
        validate_batch(items)
        for change in ({"task_id": items[0].task_id}, {"run_id": items[0].run_id},
                       {"slot": items[0].slot}):
            self.code("IDENTITY_DUPLICATE", lambda: validate_batch(
                [items[0], replace(items[1], **change)]))
        snapshots = [freeze_candidate(item, {"original_ref": "synthetic"}) for item in items]
        self.code("RETURN_IDENTITY_MISMATCH", lambda: verify_return_identity(
            snapshots[0], {"identity": items[1].to_dict()}))
        self.assertEqual(snapshots[1].read()["identity"], items[1].to_dict())

    def test_snapshot_owns_inputs_and_checks_corruption(self):
        inputs = {"source_ref": {"sha256": "a" * 64, "version": "test-only"}}
        frozen = freeze_candidate(self.main, inputs)
        inputs["source_ref"]["version"] = "changed"
        self.assertEqual(frozen.read()["inputs"]["source_ref"]["version"], "test-only")
        self.code("FREEZE_CHANGED", lambda: replace(frozen, payload=b"changed").read())
        self.code("PAYLOAD_INVALID", lambda: freeze_candidate(self.main, {"v": float("nan")}))

    def test_return_correlates_all_identity_fields_without_claiming_authentication(self):
        frozen = freeze_candidate(self.main, {})
        returned = {"identity": self.main.to_dict(), "frozen_sha256": frozen.sha256}
        result = verify_return_identity(frozen, returned)
        self.assertFalse(result["host_authenticated"])
        self.assertEqual(result["production_status"], "BLOCKED")
        for field in self.main.to_dict():
            altered = dict(returned, identity=dict(returned["identity"], **{field: "wrong"}))
            self.code("RETURN_IDENTITY_MISMATCH", lambda: verify_return_identity(frozen, altered))
        self.code("RETURN_FREEZE_MISMATCH", lambda: verify_return_identity(
            frozen, dict(returned, frozen_sha256="0" * 64)))


if __name__ == "__main__":
    unittest.main()
