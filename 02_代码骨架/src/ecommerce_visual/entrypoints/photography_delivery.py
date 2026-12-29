"""Replay signed photography outputs for local handoff without changing commercial permissions."""

from ecommerce_visual.entrypoints.main_scene_composite import compose_and_check_fixed_overlays
from ecommerce_visual.entrypoints.sku_photography_qa import record_sku_photography_signoff, render_sku_photography
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.repositories.product.reader import strict_json


def prepare_main_photography_signoff(*, original_qa_pin, plate_pin, image_pin, template_pin, template_version, rasterize):
    original = strict_json(_pinned_bytes(original_qa_pin, 8 * 1024 * 1024, "original MAIN scene QA"))
    receipt, scene_quality = original["scene_receipt"], original["scene_quality"]
    _require(receipt["identity"]["module"] == "MAIN" and original.get("output_verified") is True
             and scene_quality.get("status") == "PASS" and receipt["output_sha256"] == plate_pin.sha256
             and original["final_qa"]["output_sha256"] == image_pin.sha256,
             "MAIN_SIGNOFF_SOURCE_MISMATCH", "Expected original verified scene QA and the same final image")
    template = _pinned_bytes(template_pin, 32 * 1024 * 1024, "current MAIN SVG")
    plate = _pinned_bytes(plate_pin, 24 * 1024 * 1024, "original MAIN plate")
    image = _pinned_bytes(image_pin, 24 * 1024 * 1024, "current MAIN final image")
    selected = dict(receipt["template_ref"], version=template_version, sha256=template_pin.sha256)
    _, png, qa = compose_and_check_fixed_overlays(svg=template, scene=plate,
        receipt=dict(receipt, template_ref=selected), scene_plan={"expected_size": original["expected_size"]},
        rasterize=rasterize, subject_box=scene_quality["composition"]["evidence"]["observed"]["subject_box"])
    _require(png == image and qa["status"] == "PASS", "MAIN_SIGNOFF_REPLAY_FAILED",
             "Revised SVG must pass and reproduce the exact approved image")
    return dict(schema="main-photography-signoff-request/1", status="AWAITING_REVIEWER", review=qa,
                binding=dict(identity=receipt["identity"], frozen_sha256=receipt["frozen_sha256"],
                             output_sha256=image_pin.sha256, original_qa_sha256=original_qa_pin.sha256,
                             template_sha256=template_pin.sha256, plate_sha256=plate_pin.sha256))


def issue_main_photography_delivery(*, approval_pin, **replay_inputs):
    request = prepare_main_photography_signoff(**replay_inputs)
    approval = strict_json(_pinned_bytes(approval_pin, 1024 * 1024, "independent MAIN approval"))
    _require(approval.get("schema") == "main-photography-signoff/1" and approval.get("status") == "APPROVED"
             and approval.get("binding") == request["binding"]
             and all(type(approval.get(k)) is str and approval[k].strip() for k in ("reviewer", "source_ref")),
             "MAIN_SIGNOFF_APPROVAL_MISMATCH", "Review must approve the exact current MAIN sign-off request")
    return dict(schema="photography-local-delivery/1", status="READY_FOR_LOCAL_HANDOFF",
                binding=request["binding"], reviewer=approval["reviewer"], approval_sha256=approval_pin.sha256,
                commercial_release=False, delivery_authorized=False)


def issue_sku_photography_delivery(*, frozen, image_pin, qa_pin, approval_pin, **render_inputs):
    signed = record_sku_photography_signoff(frozen=frozen, image_pin=image_pin, qa_pin=qa_pin, approval_pin=approval_pin)
    expected, evidence = render_sku_photography(frozen=frozen, **render_inputs)
    image = _pinned_bytes(image_pin, 24 * 1024 * 1024, "signed SKU image")
    _require(expected == image and evidence["template_sha256"] == signed["binding"]["template_sha256"],
             "SKU_SIGNOFF_REPLAY_FAILED", "The current SVG must reproduce the exact signed SKU image")
    return dict(schema="photography-local-delivery/1", status="READY_FOR_LOCAL_HANDOFF", binding=signed["binding"],
                reviewer=signed["reviewer"], approval_sha256=approval_pin.sha256,
                commercial_release=False, delivery_authorized=False)
