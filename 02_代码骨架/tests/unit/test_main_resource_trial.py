from unittest import TestCase
from unittest.mock import patch

from ecommerce_visual.entrypoints import main_resource_trial
from test_asset_repository import asset, fixture
import test_main_style_reference_trial
import test_product_repository
import test_template_refs


class MainResourceTrialTests(TestCase):
    def use_fixture(self, fixture_class):
        test = fixture_class()
        self.addCleanup(test.doCleanups)
        test.setUp()
        return test

    def setUp(self):
        visual = self.use_fixture(test_main_style_reference_trial.MainStyleReferenceTrialTests)
        product = self.use_fixture(test_product_repository.ProductFixture)
        templates = self.use_fixture(test_template_refs.TemplateTests)
        self.files = visual.fixture.files
        self.grant = visual.grant
        self.write_approval = visual.fixture.approval
        self.template = templates.description()
        self.template["image_slots"][0]["role"] = "PRODUCT"
        for name in ("template.svg", "font.ttf", "license.txt"):
            self.files.write_bytes(name, (templates.devices["DEVICE_A"]["root"] / name).read_bytes())
        self.photo = asset("PRODUCT-P", product_id="P", asset_type="REAL_PRODUCT_PHOTO",
                           category="PRODUCT_ASSET", relative_path="product.png",
                           sha256=self.files.write_bytes("product.png", b"synthetic product file"),
                           usage_permission="APPROVED", usage_scope=["PRODUCT_REFERENCE"],
                           approval_source="fixture-approval.json")
        repo = product.repo()
        self.options = dict(
            task=visual.task, run_id="SYN-RESOURCE-RUN", products=repo,
            product_snapshot_id=repo.snapshot_id, template=self.template,
            canvas_ratio=self.template["canvas_ratio"],
            product_photo={key: self.photo[key] for key in ("asset_id", "version", "sha256")} |
                          {"slot_id": "photo", "library_id": "PRODUCT_ASSET"},
            style={"asset": visual.asset, "uses": ["lighting", "tone"]},
            now=visual.now, **self.write_approval(self.grant),
        )
        self.pin_registry()

    def pin_registry(self):
        pin = self.files.write_json("registry.json", fixture(*self.files.assets, self.photo))
        self.options["search_options"] = self.files.args | {"expected_registry_sha256": pin}

    def run_trial(self, **overrides):
        return main_resource_trial.check_main_resources(**(self.options | overrides))

    def reject_before_main(self, stage, code, **overrides):
        with patch.object(main_resource_trial, "probe_main_style_handoff") as handoff:
            result = self.run_trial(**overrides)
            handoff.assert_not_called()
        self.check_blocked(result, stage, code)

    def check_blocked(self, result, stage, code):
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["diagnostic"]["stage"], stage)
        self.assertEqual(result["diagnostic"]["code"], code)
        self.assertEqual(result["main_reference_calls"], 0)
        self.assertFalse(result["production_authorized"])

    def test_all_four_libraries_bind_to_one_main_task(self):
        result = self.run_trial()
        self.assertEqual(result["status"], "MAIN_RESOURCES_VERIFIED_TEST_ONLY", result)
        self.assertEqual(result["task"], self.options["task"])
        self.assertEqual(result["run_id"], self.options["run_id"])
        self.assertEqual(result["product"]["snapshot_id"], self.options["product_snapshot_id"])
        self.assertEqual(result["product_photo"], self.options["product_photo"])
        self.assertEqual(result["template"]["sha256"], self.template["sha256"])
        self.assertEqual(result["style"]["asset"], self.options["style"]["asset"])
        self.assertEqual(result["style"]["reference"]["inherit"], ["lighting", "tone"])
        self.assertEqual(result["main_reference_calls"], 1)
        self.assertFalse(result["production_authorized"])
        self.assertEqual(self.run_trial(), result)

    def test_stops_wrong_product_snapshot(self):
        self.reject_before_main("product", "SNAPSHOT_MISMATCH", product_snapshot_id="OTHER")

    def test_stops_cross_product_photo(self):
        self.photo["product_id"] = "OTHER"
        self.pin_registry()
        self.reject_before_main("photo", "PRODUCT_ID_MISMATCH")

    def test_stops_tampered_photo(self):
        self.files.write_bytes("product.png", b"changed")
        self.reject_before_main("template_and_photo", "ASSET_BINDING_BLOCKED")

    def test_stops_missing_photo_permission(self):
        self.photo.update(usage_permission="DENY", usage_scope=[])
        del self.photo["approval_source"]
        self.pin_registry()
        self.reject_before_main("photo", "PERMISSION_DENIED")

    def test_stops_wrong_template_slot(self):
        photo = self.options["product_photo"] | {"slot_id": "other"}
        self.reject_before_main("template_and_photo", "INCOMPATIBLE", product_photo=photo)

    def test_stops_unapproved_template(self):
        self.template["status"] = "CANDIDATE"
        self.reject_before_main("template_and_photo", "TEMPLATE_USE_BLOCKED")

    def test_stops_tampered_template(self):
        self.files.write_bytes("template.svg", b"changed")
        self.reject_before_main("template_and_photo", "TEMPLATE_SHA_MISMATCH")

    def test_stops_style_without_current_approval(self):
        result = self.run_trial(approval_file=None)
        self.check_blocked(result, "style", "TRIAL_APPROVAL_REQUIRED")

    def test_stops_style_with_old_task_approval(self):
        task = self.options["task"] | {"task_id": "SYN-NEW-TASK"}
        self.check_blocked(self.run_trial(task=task), "style", "SELECTION_NOT_READY")

    def test_stops_style_search_for_another_product(self):
        search = self.options["search_options"] | {"product_id": "OTHER"}
        self.reject_before_main("task", "STYLE_SEARCH_PRODUCT_MISMATCH", search_options=search)

    def test_stops_unpinned_registry(self):
        search = self.options["search_options"] | {"expected_registry_sha256": None}
        self.reject_before_main("registry", "REGISTRY_PIN_REQUIRED", search_options=search)

    def test_stops_incomplete_photo_binding(self):
        self.reject_before_main("photo", "PRODUCT_PHOTO_REQUIRED",
                                product_photo={"library_id": "PRODUCT_ASSET"})

    def test_stops_non_synthetic_task(self):
        self.reject_before_main("task", "SYNTHETIC_MAIN_TASK_REQUIRED", run_id="LIVE")
