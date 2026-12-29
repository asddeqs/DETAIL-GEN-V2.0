"""Validate a reviewed carousel repair before the new Run calls ImageGen."""

from pathlib import Path

from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.quality.engine_r01.badcase_repair import verify_badcase_repair_plan
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.repositories.product.reader import strict_json


def verify_carousel_repair_review(*, review_pin, identity, compiled_references):
    review = strict_json(_pinned_bytes(review_pin, 1024 * 1024, "carousel repair review"))
    _require(review.get("schema") == "carousel-repair-review/1" and review.get("status") == "APPROVED_FOR_TEST"
             and review.get("new_identity") == identity.to_dict()
             and all(type(review.get(key)) is str and review[key].strip()
                     for key in ("reviewer", "authorization", "correction")),
             "CAROUSEL_REPAIR_REVIEW_REQUIRED", "An approved review is required for this test Run")
    plan_pin = EvidencePin(Path(review["plan_path"]), review["plan_file_sha256"])
    checked = verify_badcase_repair_plan(plan_pin=plan_pin, archive_root=plan_pin.path.parent.parent)
    draft = next((item for item in checked["drafts"] if item["repair_id"] == review["repair_id"]), None)
    _require(draft is not None and draft["new_run_required"],
             "CAROUSEL_REPAIR_NOT_ELIGIBLE", "Select an archived draft that needs a new image")
    original = draft["original_identity"]
    _require(identity.module == "CAROUSEL" and identity.run_id != original["run_id"]
             and all(original[key] == value for key, value in identity.to_dict().items() if key != "run_id"),
             "CAROUSEL_REPAIR_RUN_MISMATCH", "The new Run must belong to the original product and slot")
    case = next(item["archive_case"] for item in checked["plan"]["slots"] if item["repair_id"] == draft["repair_id"])
    archived_manifest = strict_json((plan_pin.path.parent / case / "constraint-manifest.json").read_bytes())
    roles = archived_manifest["evidence"]["visual"]["roles"]
    old_assets = (roles["PHOTO"]["evidence"][0], roles["STYLE"]["reference"], roles["TEMPLATE"]["reference"])
    for role, asset in zip(("photo", "style", "template"), old_assets, strict=True):
        _require(compiled_references.get(role) == dict(resource_id=asset["asset_id"], version=asset["version"], sha256=asset["sha256"]),
                 "CAROUSEL_REPAIR_REFERENCE_CHANGED", "The original photo, style and template must be retained")
    return dict(review_sha256=review_pin.sha256, plan_sha256=checked["plan"]["plan_sha256"],
                repair_id=draft["repair_id"], previous_run_id=original["run_id"], new_run_id=identity.run_id,
                correction=review["correction"])
