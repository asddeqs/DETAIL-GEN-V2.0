"""Build carousel structure checks from the product and photos pinned by the original Run."""

from pathlib import Path

from ecommerce_visual.entrypoints.product_pc01 import open_product_pc01
from ecommerce_visual.product_constraints.carousel_wearing_facts import DETAIL_TASK
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.quality.engine_r01.core import canonical, sha
from ecommerce_visual.quality.engine_r01.main_structure_observation import check_structure_observation
from ecommerce_visual.repositories.product.reader import strict_json


def carousel_structure_request(*, manifest, inspection, product_catalog, image_path, structure_scope_pin=None):
    body = manifest.read()
    order = body["work_order"]
    visual = body["evidence"]["visual"]
    context = {key: value for key, value in order.items() if key != "image_slot_id"}
    view, receipt = open_product_pc01(config_path=product_catalog.path, config_sha256=product_catalog.sha256,
        product_id=order["product_id"], sku_id=order["sku_id"], task_context=context,
        expected_content_binding=body["content_binding"])
    master = strict_json(view.source.original_bytes())
    shape = master.get("structure", {})
    components = shape.get("components")
    photo_data = master.get("photo_observations", {})
    sources = photo_data.get("source_images", {})
    selected = visual["roles"].get("PHOTO", {})
    photos = [{key: row[key] for key in ("asset_id", "sha256", "file_path")} for row in selected.get("evidence", [])]
    _require(isinstance(components, dict) and bool(components) and photos
             and selected.get("use_status") == "MATERIAL_SCOPE_MATCH",
             "CAROUSEL_STRUCTURE_FACTS_REQUIRED", "Current product structure and selected material photos required")
    _require(all(sha(Path(row["file_path"]).read_bytes()) == row["sha256"] for row in photos),
             "CAROUSEL_STRUCTURE_PHOTO_CHANGED", "Selected product photo changed after dispatch")
    checked_photo = any(sources.get(row["asset_id"], {}).get("sha256") == row["sha256"] for row in photos)
    photo_hashes = {row["asset_id"]: row["sha256"] for row in photos}
    task_type = body["requirements"]["product_plan"]["task_type"]
    closure_required = checked_photo
    if structure_scope_pin is not None:
        scope = strict_json(_pinned_bytes(structure_scope_pin, 1024 * 1024, "carousel structure scope"))
        slots = scope.get("slots") if type(scope) is dict else None
        slot = slots.get(order["image_slot_id"]) if type(slots) is dict else None
        _require(type(slot) is dict and scope.get("schema") == "carousel-structure-scope/1"
                 and scope.get("product_id") == order["product_id"]
                 and slot.get("task_type") == task_type and slot.get("photo_sha256") == photo_hashes
                 and type(slot.get("closure_required")) is bool,
                 "CAROUSEL_STRUCTURE_SCOPE_MISMATCH", "Structure scope must match the original product, slot, task and photos")
        closure_required = slot["closure_required"]
    checks = {"product_identity": {"product_type": shape["product_type"]}}
    if isinstance(master.get("color"), str) and master["color"].strip():
        checks["product_color"] = {"expected": master["color"], "allow_natural_lighting_variation": True}
    if task_type != DETAIL_TASK:
        checks["product_proportions"] = {"compare_visible_length_and_shape": True}
        checks["human_anatomy"] = {"check_visible_limbs_joints_and_wearing_position": True}
    else:
        checks["detail_fidelity"] = {"check_visible_seams_edges_and_perforations": True,
                                     "allow_planned_detail_crop": True}
    closure_counts_known = all(type(photo_data.get(key)) is int and photo_data[key] > 0
                               for key in ("closure_columns", "closure_levels"))
    if structure_scope_pin is not None and closure_required:
        _require(checked_photo and closure_counts_known, "CAROUSEL_STRUCTURE_CLOSURE_FACTS_REQUIRED",
                 "A closure shot needs a verified reference and both closure counts")
    if closure_required and closure_counts_known:
        checks["closure"] = {"columns": photo_data["closure_columns"], "levels": photo_data["closure_levels"]}
    view.verify_current()
    bound = dict(identity=inspection["identity"], output_sha256=inspection["output_sha256"],
        frozen_sha256=inspection["frozen_sha256"], constraint_manifest=manifest.reference(),
        master_ref=view.source.to_dict()["context"]["master_ref"], source_digest=receipt["source_digest"],
        product_reference_sha256=photo_hashes, checks=checks,
        severity_criteria={"MAJOR": "Clearly incorrect length, anatomy, or serious deviation from the reference",
            "MINOR": "Small local difference", "UNKNOWN": "Insufficient visibility to determine severity"})
    if structure_scope_pin is not None:
        bound["structure_scope_sha256"] = structure_scope_pin.sha256
    return dict(binding=bound, request_sha256=sha(canonical(bound)), image_path=str(image_path), references=photos)


def add_carousel_structure_check(inspection, request, observation, *, observer_error=None):
    result = check_structure_observation(request, observation) if observation is not None else {
        "status": "BLOCKED", "code": observer_error or "STRUCTURE_OBSERVATION_REQUIRED",
    }
    states = {"PASS": "OBSERVED_MATCH", "FAIL": "MISMATCH", "BLOCKED": "NOT_VERIFIED"}
    inspection["carousel_structure"] = dict(result, request=request)
    inspection["checks"].append(dict(check_id="CAROUSEL-STRUCTURE", kind="structure",
        expected=request["binding"]["checks"], status=states[result["status"]],
        observed=result.get("evidence", {}).get("findings")))
