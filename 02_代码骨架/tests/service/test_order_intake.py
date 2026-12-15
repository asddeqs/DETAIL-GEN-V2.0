"""Synthetic conversation and library-boundary cases for stage one."""

import copy
from pathlib import Path
import tempfile
import unittest

from ecommerce_visual.services.order_intake import (
    ALL_LINES,
    LibraryBundle,
    OrderConversation,
    OrderLibrary,
    ProductPreferences,
    ResourceRef,
    TemplateChoice,
)


STYLE_A = ResourceRef("style-clean", "1", "a" * 64)
STYLE_B = ResourceRef("style-warm", "1", "b" * 64)
MAIN = TemplateChoice(ResourceRef("main-layout", "2", "c" * 64), "MAIN", "M01")
DETAIL = TemplateChoice(ResourceRef("detail-layout", "3", "d" * 64), "DETAIL", "DP01")


class ProductReader:
    def __init__(self):
        self.records = {
            pid: {"product_id": pid, "master_ref": {"version": "1", "sha256": "e" * 64},
                  "source_integrity": "SHA_MATCH"}
            for pid in ("HX57", "HX58", "HX59")
        }

    def get(self, product_id, *, expected_snapshot_id):
        if expected_snapshot_id != "test-snapshot":
            raise ValueError("Wrong product snapshot")
        product = self.records.get(product_id)
        return {"status": "OK" if product else "NOT_FOUND", "product": product}


class AssetReader:
    def __init__(self):
        self.records = {
            ref.resource_id: {
                "asset_id": ref.resource_id, "version": ref.version, "sha256": ref.sha256,
                "asset_name": name, "asset_type": "STYLE_PROFILE", "product_id": None, "sku_id": None,
                "status": "APPROVED_FOR_STYLE_REFERENCE", "usage_permission": "APPROVED_REFERENCE_USE",
                "usage_scope": ["STYLE_REFERENCE"],
            }
            for ref, name in ((STYLE_A, "清爽"), (STYLE_B, "暖色"))
        }

    def get(self, asset_id):
        record = self.records.get(asset_id)
        return {"status": "OK" if record else "NOT_FOUND", "records": [record] if record else []}


class TemplateReader:
    def __init__(self):
        self.records = [
            {
                "template_id": choice.ref.resource_id, "version": choice.ref.version,
                "sha256": choice.ref.sha256, "production_line": choice.line,
                "module_scope": [choice.module_scope], "status": "APPROVED", "artifact_role": "MASTER",
                "permissions": dict(template_use="APPROVED", commercial_use="APPROVED", embedded_content="APPROVED"),
                "font_dependencies": [], "dependency_refs": [],
            }
            for choice in (MAIN, DETAIL)
        ]

    def query_templates(self, *, production_line, module_scope, version):
        matches = [
            t for t in self.records if t["production_line"] == production_line
            and module_scope in t["module_scope"] and t["version"] == version
        ]
        return {"status": "OK" if matches else "NO_MATCH", "descriptors": matches}


class OrderIntakeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "preferences.sqlite3"
        self.products = ProductReader()
        self.assets = AssetReader()
        self.templates = TemplateReader()
        self.library = OrderLibrary(
            products=self.products, snapshot_id="test-snapshot", assets=self.assets, templates=self.templates,
            bundles=(
                LibraryBundle("HX57", STYLE_A, (MAIN, DETAIL)),
                LibraryBundle("HX57", STYLE_B, (MAIN, DETAIL)),
                LibraryBundle("HX58", STYLE_B, (MAIN, DETAIL)),
            ),
        )
        self.chat = self.session()

    def session(self, workspace="shop-a"):
        return OrderConversation(
            library=self.library, preferences=ProductPreferences(self.database), workspace=workspace,
        )

    def test_first_request_recommends_one_combined_plan(self):
        reply = self.chat.respond("今天做HX57")
        self.assertEqual(reply.status, "NEEDS_CONFIRMATION")
        self.assertEqual(reply.plan.style, STYLE_A)
        self.assertEqual(reply.plan.templates, (MAIN, DETAIL))
        self.assertIn("清爽", reply.message)
        self.assertEqual(self.session().respond("今天做 HX57").status, "NEEDS_CONFIRMATION")

    def test_confirmation_survives_reopen_and_does_not_mutate_catalogs(self):
        readers = (self.products, self.assets, self.templates)
        before = [copy.deepcopy(reader.records) for reader in readers]
        proposal = self.chat.respond("做HX57").plan
        self.assertEqual(self.chat.respond("用").plan, proposal)
        reply = self.session().respond("HX57")
        self.assertEqual(reply.status, "PLAN_READY")
        self.assertEqual(reply.plan, proposal)
        self.assertEqual([reader.records for reader in readers], before)

    def test_unknown_product_stops_and_discards_old_pending_choice(self):
        self.chat.respond("做HX57")
        reply = self.chat.respond("今天做 HX00")
        self.assertEqual(reply.status, "NEEDS_INTAKE")
        self.assertIn("商品图", reply.message)
        self.assertIsNone(reply.plan)
        self.assertEqual(self.chat.respond("用").status, "NO_PENDING_PLAN")
        self.assertNotIn("HX00", self.products.records)

    def test_image_description_without_identity_requests_product_id(self):
        self.assertEqual(self.chat.respond("我上传了产品图").status, "NEEDS_PRODUCT_ID")

    def test_defaults_are_isolated_by_product_and_workspace(self):
        self.chat.respond("做HX57")
        self.chat.respond("确认")
        other_product = self.session().respond("做HX58")
        self.assertEqual(other_product.status, "NEEDS_CONFIRMATION")
        self.assertEqual(other_product.plan.style, STYLE_B)
        self.assertEqual(self.session("shop-b").respond("做HX57").status, "NEEDS_CONFIRMATION")

    def test_confirmed_full_plan_can_make_main_only_without_overwriting_default(self):
        self.chat.respond("做HX57")
        self.chat.respond("用")
        reply = self.session().respond("今天做HX57，只做主图")
        self.assertEqual(reply.status, "PLAN_READY")
        self.assertEqual(reply.plan.templates, (MAIN,))
        detail = self.session().respond("今天做HX57 只做详情页")
        self.assertEqual(detail.status, "PLAN_READY")
        self.assertEqual(detail.plan.templates, (DETAIL,))
        self.assertEqual(self.session().respond("做HX57").plan.lines, ALL_LINES)

    def test_main_only_confirmation_does_not_confirm_detail(self):
        self.chat.respond("做HX57")
        self.assertEqual(self.chat.respond("只做主图").plan.templates, (MAIN,))
        self.assertEqual(self.chat.respond("用").plan.lines, ("MAIN",))
        self.assertEqual(self.session().respond("做HX57，只做主图").status, "PLAN_READY")
        self.assertEqual(self.session().respond("做HX57").status, "NEEDS_CONFIRMATION")

    def test_change_style_requires_confirmation_of_the_alternative(self):
        self.chat.respond("做HX57")
        self.chat.respond("用")
        alternate = self.chat.respond("换个风格")
        self.assertEqual(alternate.status, "NEEDS_CONFIRMATION")
        self.assertEqual(alternate.plan.style, STYLE_B)
        self.assertEqual(self.session().respond("做HX57").plan.style, STYLE_A)
        self.chat.respond("确认")
        self.assertEqual(self.session().respond("做HX57").plan.style, STYLE_B)

    def test_no_alternative_preserves_current_pending_proposal(self):
        self.chat.respond("做HX58")
        self.assertEqual(self.chat.respond("换个风格").status, "NO_ALTERNATIVE")
        self.assertEqual(self.chat.respond("用").plan.style, STYLE_B)

    def test_revoked_style_cannot_be_confirmed_or_silently_replaced(self):
        self.chat.respond("做HX57")
        self.assets.records[STYLE_A.resource_id]["usage_permission"] = "DENY"
        changed = self.chat.respond("用")
        self.assertEqual(changed.status, "NEEDS_CONFIRMATION")
        self.assertEqual(changed.plan.style, STYLE_B)
        self.assertEqual(self.session().respond("做HX57").status, "NEEDS_CONFIRMATION")
        self.assertEqual(self.chat.respond("用").plan.style, STYLE_B)

    def test_changes_to_master_require_new_confirmation(self):
        self.chat.respond("做HX57")
        self.chat.respond("用")
        self.products.records["HX57"]["master_ref"]["sha256"] = "f" * 64
        reply = self.session().respond("做HX57")
        self.assertEqual(reply.status, "NEEDS_CONFIRMATION")
        self.assertEqual(reply.plan.master_sha256, "f" * 64)

    def test_registered_with_no_eligible_template_is_not_an_intake_request(self):
        self.templates.records[1]["sha256"] = "f" * 64
        self.assertEqual(self.chat.respond("做HX57").status, "NO_COMPATIBLE_PLAN")
        self.assertEqual(self.chat.respond("做HX59").status, "NO_COMPATIBLE_PLAN")
        self.assertEqual(self.chat.respond("做HX57，只做主图").plan.templates, (MAIN,))

    def test_product_scoped_style_cannot_leak_to_another_product(self):
        self.assets.records[STYLE_A.resource_id]["product_id"] = "HX58"
        self.assertEqual(self.chat.respond("做HX57").plan.style, STYLE_B)

    def test_unapproved_template_permission_stops_reuse(self):
        self.chat.respond("做HX57")
        self.chat.respond("用")
        self.templates.records[0]["permissions"]["commercial_use"] = "DENY"
        self.assertEqual(self.session().respond("做HX57").status, "NO_COMPATIBLE_PLAN")

    def test_product_integrity_error_does_not_look_like_nonregistration(self):
        self.products.records["HX57"]["source_integrity"] = "SHA_MISMATCH"
        with self.assertRaisesRegex(ValueError, "could not be verified"):
            self.chat.respond("做HX57")


if __name__ == "__main__":
    unittest.main()
