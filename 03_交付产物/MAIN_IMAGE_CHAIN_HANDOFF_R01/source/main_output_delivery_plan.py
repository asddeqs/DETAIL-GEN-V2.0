"""Prepare a MAIN delivery plan from a file-bound QA result."""

from ecommerce_visual.delivery.engine_r01 import prepare_delivery
from main_output_qa import MainHandoffError


def prepare_main_output_delivery(assessment, *, delivery_version, delivery_profile):
    """Run existing Delivery checks without writing or authorizing a package."""
    context = assessment["qa_context"]
    assets = assessment["qa_assets"]
    if context["production_line"] != "MAIN" or len(assets) != 1 or assets[0]["slot_id"] != "MAIN-01":
        raise MainHandoffError("MAIN_01_REQUIRED")
    if assessment["report_current"] is not True:
        raise MainHandoffError("QA_REPORT_STALE")
    qa_asset = assets[0]
    report = assessment["qa_report"]
    scope = {key: context[key] for key in ("task_id", "product_id", "production_line")}
    expected = {
        "asset_id": qa_asset["asset_id"], "slot_id": qa_asset["slot_id"], "sku_id": None,
        "sequence": 1, "role": "IMAGE", "extension": ".png",
        "expected_sha256": qa_asset["expected_sha256"],
    }
    task = {
        **scope, "delivery_version": delivery_version, "expected_assets": [expected],
        "qa_bindings": {report["report_sha256"]: {
            "context": context, "profile_sha256": report["qa_profile"]["sha256"],
        }},
    }
    image = {**scope, **expected, "source_path": qa_asset["image_path"]}
    return prepare_delivery(task, [image], [report], delivery_profile)
