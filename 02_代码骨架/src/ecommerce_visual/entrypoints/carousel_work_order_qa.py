"""Map one frozen CAROUSEL work order and render receipt to shared QA."""

from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image

from ecommerce_visual.production.candidates.mcs_identity import TaskError, verify_return_identity
from ecommerce_visual.services.qa_delivery_r01 import QADeliverySession


def check_carousel_work_order(*, work_order, render_request, receipt, image_path, qa_profile,
                              delivery_profile, delivery_version, structure_review=None, dpi_image_path=None):
    """Check one image and carry its work-order brief into the shared QA report."""
    order = work_order.read()
    render = render_request.read()
    if "constraint_manifest" in render["inputs"]:
        raise TaskError("CAROUSEL_DAILY_QA_REQUIRED", "Use the daily manifest QA entry for this bound Run")
    identity = order["identity"]
    if (identity["module"] != "CAROUSEL" or render["identity"] != identity
            or render["inputs"].get("work_order_sha256") != work_order.sha256):
        raise TaskError("CAROUSEL_QA_ORDER_MISMATCH", "Render request differs from the carousel work order")
    verify_return_identity(render_request, receipt)
    image = Path(image_path)
    if not image.is_absolute() or receipt.get("image") != image.name or receipt.get("render_status") != "SUCCEEDED":
        raise TaskError("CAROUSEL_QA_RENDER_REQUIRED", "Expected a completed render and its exact output filename")
    if qa_profile.production_line != "CAROUSEL" or qa_profile.expected_slots != (identity["slot"],):
        raise TaskError("CAROUSEL_QA_PROFILE_MISMATCH", "Provide a CAROUSEL profile for this exact slot")
    size, ratio = qa_profile.expected_size, qa_profile.aspect_ratio or qa_profile.expected_size
    if size is None or ratio is None:
        raise TaskError("CAROUSEL_QA_GEOMETRY_REQUIRED", "Use dimensions and ratio from the selected layout")
    brief = {name: order["inputs"].get(name) for name in ("type", "focus")}
    if not all(type(value) is str and value.strip() for value in brief.values()):
        raise TaskError("CAROUSEL_QA_BRIEF_REQUIRED", "The work order must declare the content type and focus")
    shared = {
        "task_id": identity["task_id"], "product_id": identity["product_id"], "production_line": "CAROUSEL",
        "run_id": identity["run_id"], "sku_id": identity["sku_id"],
        "work_order_sha256": work_order.sha256, "render_request_sha256": render_request.sha256,
        "visual_review_brief": brief,
    }
    image_sha = receipt["png_sha256"]
    if structure_review is not None:
        shared.update(scope="LOCAL_CAROUSEL_STRUCTURE_QA", original_png_sha256=image_sha)
        qa_profile = replace(qa_profile, detectors={"product_structure": structure_review})
    if dpi_image_path is not None:
        if structure_review is None:
            raise TaskError("CAROUSEL_QA_DERIVATIVE_SCOPE", "Use a separate image only with a local structure review")
        original, derivative = image.read_bytes(), Path(dpi_image_path).read_bytes()
        if sha256(original).hexdigest() != image_sha:
            raise TaskError("CAROUSEL_QA_RENDER_CHANGED", "Original PNG differs from the render receipt")
        with Image.open(BytesIO(original)) as first, Image.open(BytesIO(derivative)) as second:
            if (first.format != "PNG" or second.format != "PNG" or first.size != second.size
                    or first.convert("RGBA").tobytes() != second.convert("RGBA").tobytes()):
                raise TaskError("CAROUSEL_QA_PIXELS_CHANGED", "The DPI copy must preserve rendered pixels")
        image, image_sha = Path(dpi_image_path), sha256(derivative).hexdigest()
    slot = identity["slot"]
    artifact = {
        **shared, "asset_id": slot, "slot_id": slot, "sequence": 1, "role": "IMAGE", "qa_group": slot,
        "output_path": str(image), "output_filename": image.name, "output_sha256": image_sha,
        "expected_dimensions": list(size), "expected_ratio": list(ratio),
    }
    session = QADeliverySession(
        {**shared, "expected_outputs": [artifact], "delivery_version": delivery_version,
         "qa_scope_ref": work_order.sha256},
        {slot: qa_profile}, delivery_profile,
    )
    return session.check([artifact])


def submit_daily_carousel_work_order_to_qa(*, expected_identity, request_pin, receipt_pin,
                                           manifest_dir, image_path, qa_profile, observation_pin=None, review_pin=None, formal_authority_pin=None,
                                           badcase_root=None, badcase_batch_id=None, quality_root=None, qa_execution_id=None,
                                           carousel_composite=None, anatomy_review_pin=None, text_region_pin=None,
                                           product_catalog=None, structure_observer=None, structure_observation_pin=None,
                                           structure_scope_pin=None):
    """Daily CAROUSEL QA, with the same frozen slot and original PC03 evidence."""
    from ecommerce_visual.entrypoints.pc04_qa_connection import submit_daily_manifest_to_qa

    if expected_identity.module != "CAROUSEL":
        raise TaskError("CAROUSEL_DAILY_QA_ORDER_MISMATCH", "Expected a CAROUSEL order")
    return submit_daily_manifest_to_qa(expected_identity=expected_identity,request_pin=request_pin,
        receipt_pin=receipt_pin,manifest_dir=manifest_dir,image_path=image_path,qa_profile=qa_profile,
        observation_pin=observation_pin, review_pin=review_pin,formal_authority_pin=formal_authority_pin,badcase_root=badcase_root,badcase_batch_id=badcase_batch_id,quality_root=quality_root,qa_execution_id=qa_execution_id,
        carousel_composite=carousel_composite, anatomy_review_pin=anatomy_review_pin, text_region_pin=text_region_pin,
        carousel_product_catalog=product_catalog, carousel_structure_observer=structure_observer,
        carousel_structure_observation_pin=structure_observation_pin, carousel_structure_scope_pin=structure_scope_pin)


