"""PC04 step 3 candidate: compare independently recorded visible observations.

Observation records are review inputs, not automatic image recognition or approval.
The caller supplies independently trusted pins for archived checklist and review.
"""
from ecommerce_visual.product_verification.identity import verify_output_identity, _pinned_bytes, _require
from ecommerce_visual.product_facts.content_binding import verify_content_binding
from ecommerce_visual.product_constraints.engine_r03 import TASKS, _LOCKS
from ecommerce_visual.repositories.product.reader import strict_json

VERSION = "product-image-inspection/1-candidate"


def inspect_product_image(*, checklist_pin, observation_pin, reference_pin, reference_image_pins, expected_content_binding=None, **identity_args):
    image = verify_output_identity(**identity_args)
    raw_checklist = _pinned_bytes(checklist_pin, 32*1024*1024, "checklist").removeprefix(b"\xef\xbb\xbf")
    checklist = strict_json(b'{"rows":' + raw_checklist + b"}")["rows"]
    _require(type(checklist) is list, "PC04_CHECKLIST_INVALID", "Expected archived checklist array")
    records = [row for row in checklist if row["image_identity"]["identity"] == image["identity"]]
    _require(len(records) == 1, "PC04_CHECKLIST_IDENTITY_MISMATCH", "Expected one matching checklist")
    record = records[0]
    if expected_content_binding is not None:
        verify_content_binding(expected_content_binding, record.get("content_binding"))
        verify_content_binding(expected_content_binding, record["current_pc02"].get("content_binding"))
        ctx = expected_content_binding["task_context"]
        original = image["identity"]
        _require(ctx == record["task_context"] and ctx["product_id"] == original["product_id"]
                 and ctx["production_line"] == original["module"] and ctx["task_id"] == original["task_id"]
                 and ctx["run_id"] == original["run_id"]
                 and (original["module"] == "MAIN" or ctx["sku_id"] == original["sku_id"]),
                 "PC04_CONTENT_WORK_ORDER_MISMATCH", "Content binding belongs to another output")
    for field in ("output_sha256", "frozen_sha256", "request_sha256", "receipt_sha256"):
        _require(record["image_identity"][field] == image[field], "PC04_CHECKLIST_IMAGE_MISMATCH", field)
    required = ["LOCK-01", *(_LOCKS[key] for key in TASKS[record["task_type"]])]
    _require([row["lock_id"] for row in record["checklist"]] == required
             and record["current_pc02"]["required_lock_ids"] == required,
             "PC04_REQUIRED_LOCKS_MISMATCH", "Checklist scope changed")

    reference = strict_json(_pinned_bytes(reference_pin, 1024*1024, "reference review"))
    _require(reference["product_id"] == image["identity"]["product_id"],
             "PC04_REFERENCE_PRODUCT_MISMATCH", "Reference belongs to another product")
    _require(sorted(reference["reference_sha256"]) == sorted(pin.sha256 for pin in reference_image_pins),
             "PC04_REFERENCE_IMAGE_MISMATCH", "Reference image set differs")
    for pin in reference_image_pins:
        _pinned_bytes(pin, 32*1024*1024, "reference original photo")

    observation = strict_json(_pinned_bytes(observation_pin, 1024*1024, "visual observation"))
    _require(observation["identity"] == image["identity"] and observation["output_sha256"] == image["output_sha256"]
             and observation["checklist_sha256"] == checklist_pin.sha256
             and observation["reference_sha256"] == reference_pin.sha256,
             "PC04_OBSERVATION_BINDING_MISMATCH", "Observation belongs to different evidence")
    _require(observation["scope"] == "LOCAL_VISUAL_OBSERVATION",
             "PC04_OBSERVATION_SCOPE_INVALID", "Local visual observation required")
    view = observation["view"]
    _require(view in reference["views"] and reference["slot_views"].get(image["identity"]["slot"]) == view, "PC04_OBSERVATION_VIEW_INVALID", view)
    expected = reference["views"][view]
    seen = observation["observed"]
    _require(set(seen) == {"structure", "color", "texture", "size_label", "visible_count"},
             "PC04_OBSERVATION_FIELDS_INVALID", "All observation fields required")
    for key in ("structure", "color", "texture", "size_label"):
        _require(seen[key] is None or type(seen[key]) is str,
                 "PC04_OBSERVATION_VALUE_INVALID", key)
    _require(seen["visible_count"] is None or
             (type(seen["visible_count"]) is int and seen["visible_count"] >= 0),
             "PC04_OBSERVATION_VALUE_INVALID", "visible_count")

    checks = {}
    for key in ("structure", "color", "texture"):
        value = seen[key]
        checks[key] = "NOT_VISIBLE" if value is None else ("OBSERVED_MATCH" if value == expected[key] else "MISMATCH")
    facts = record["historical_task"].get("facts")
    if "LOCK-05" in required:
        _require(facts is not None, "PC04_SKU_FACTS_REQUIRED", "Archived SKU facts required")
        for key, target in (("size_label", facts["size_or_spec"]), ("visible_count", facts["pieces_per_sales_unit"])):
            value = seen[key]
            checks[key] = "NOT_VISIBLE" if value is None else ("DECLARATION_MATCH" if value == target else "MISMATCH")
    else:
        checks.update(size_label="NOT_REQUIRED", visible_count="NOT_REQUIRED")
    checks.update(material_composition="NOT_VERIFIED", actual_measurement="NOT_VERIFIED")
    mismatches = [key for key, value in checks.items() if value == "MISMATCH"]
    return dict(version=VERSION, identity=image["identity"], output_sha256=image["output_sha256"],
                checklist_sha256=checklist_pin.sha256, reference_sha256=reference_pin.sha256,
                content_binding=record.get("content_binding"),
                observation_sha256=observation_pin.sha256, required_locks=required,
                pc02_lock_status={row["lock_id"]:row["fact_status"] for row in record["checklist"]},
                observed=seen, checks=checks, mismatches=mismatches,
                status="REJECTED_VISUAL_MISMATCH" if mismatches else "OBSERVATION_RECORDED_PENDING_FACTS",
                current_constraint_evidence_ready=record["current_constraint_evidence_ready"],
                product_facts_verified=False, qa_passed=False, delivery_authorized=False, production_ready=False)




