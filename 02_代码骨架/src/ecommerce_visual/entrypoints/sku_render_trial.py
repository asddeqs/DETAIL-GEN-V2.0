"""Isolated SKU render handoff for synthetic tests."""

from hashlib import sha256
from io import BytesIO

from PIL import Image

from ecommerce_visual.production.candidates.mcs_identity import (
    TaskError,
    TaskIdentity,
    freeze_candidate,
    verify_return_identity,
)
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings
from ecommerce_visual.product_facts import core, core_r09_5
from ecommerce_visual.product_facts.task_facts import TaskFactRequirements as LegacyTaskFactRequirements
from ecommerce_visual.product_facts.task_facts_r03 import TaskFactRequirements


_RENDER_FACTS = ("size_or_spec", "color", "pieces_per_sales_unit")
_STYLE_PERMISSIONS = {"APPROVED", "APPROVED_REFERENCE_USE", "USER_DESIGNATED_REFERENCE", "ALLOW_SCOPE"}


def read_sku_style_reference(identity, templates, assignment, *, checked_style=None):
    """Verify the exact shared style pin and its declared SKU reference scope."""
    reference = assignment.reference()
    result = templates.inspect_style_reference(**reference)
    if result["status"] != "OK" or len(result["items"]) != 1:
        raise TaskError("SKU_STYLE_REFERENCE_BLOCKED", "Style reference failed library inspection")
    item = result["items"][0]
    record = item["record"]
    if (record["product_id"] not in (None, identity.product_id)
            or record["sku_id"] not in (None, identity.sku_id)):
        raise TaskError("SKU_STYLE_IDENTITY_MISMATCH", "Style reference belongs to another product or SKU")
    registered_use = (record["usage_permission"] in _STYLE_PERMISSIONS
                      and "STYLE_REFERENCE" in record["usage_scope"])
    scoped_use = False
    if checked_style is not None:
        context = dict(product_id=identity.product_id, sku_id=identity.sku_id, production_line="SKU",
                       image_slot_id=identity.slot, task_id=identity.task_id, run_id=identity.run_id)
        scoped_use = (checked_style.get("role") == "STYLE" and checked_style.get("reference") == reference
                      and checked_style.get("requested_context") == context
                      and checked_style.get("use_status") in ("OFFLINE_SCOPE_MATCH", "MATERIAL_SCOPE_MATCH")
                      and bool(checked_style.get("evidence", {}).get("approval_ref")))
    if record["usage_permission"] == "DENY" or not (registered_use or scoped_use):
        raise TaskError("SKU_STYLE_SCOPE_REQUIRED", "Library asset must allow style reference use")
    if item["integrity"]["status"] != "MATCH":
        raise TaskError("SKU_STYLE_REFERENCE_BLOCKED", "Style reference bytes were not verified")
    if any(record[key] != value for key, value in reference.items()):
        raise TaskError("SKU_STYLE_REFERENCE_MISMATCH", "Library result differs from the Run assignment")
    return reference


def select_sku_template(templates, *, slot, canvas_ratio, template_id=None, template_version=None):
    """Select one native SKU master for inspection from the configured library."""
    result = templates.query_templates(
        production_line="SKU", module_scope=slot, version=template_version,
    )
    candidates = [
        descriptor for descriptor in result["descriptors"]
        if descriptor["compatibility"]["native_sku"]
        and descriptor["artifact_role"] == "MASTER"
        and descriptor["status"] in {"APPROVED", "CANDIDATE", "TEST_ONLY"}
        and descriptor["canvas_ratio"] == canvas_ratio
        and (template_id is None or descriptor["template_id"] == template_id)
    ]
    if not candidates:
        raise TaskError("SKU_TEMPLATE_NOT_FOUND", f"No matching native SKU master for {slot}")
    if len(candidates) != 1:
        raise TaskError("SKU_TEMPLATE_AMBIGUOUS", f"Specify a template ID and version for {slot}")
    selected = candidates[0]
    if "DENY" in selected["permissions"].values():
        raise TaskError("SKU_TEMPLATE_USE_DENIED", f"Template permission denies use for {slot}")
    return selected


def check_sku_trial_facts(*, identity, fact_view, task_profile, review_pins, review_ref):
    """Evaluate the factory-issued view with its exact versioned SKU rule engine."""
    if type(identity) is not TaskIdentity or identity.module != "SKU":
        raise TaskError("SKU_IDENTITY_REQUIRED", "Expected a SKU task identity")
    if task_profile not in ("SKU_SINGLE", "SKU_PAIR"):
        raise TaskError("SKU_PROFILE_REQUIRED", "Expected the single or pair SKU profile")
    if type(fact_view) is core_r09_5.ProductFactView:
        context = fact_view.source.to_dict()["context"]
        scope = {"task_id": identity.task_id, "run_id": identity.run_id}
        if (context["product_id"] != identity.product_id or context["sku_id"] != identity.sku_id
                or context["task_scope"] != scope):
            raise TaskError("SKU_FACT_IDENTITY_MISMATCH", "Current facts belong to a different product, SKU or Run")
        gate = TaskFactRequirements(review_pins)
    elif type(fact_view) is core.ProductFactView:
        # Retain compatibility with a genuine legacy reader; its original
        # dependency pins still apply. Never retry using another engine.
        context = fact_view.source.to_dict()["context"]
        if context["task_scope"] is not None and context["task_scope"] != {
            "task_id": identity.task_id, "run_id": identity.run_id
        }:
            raise TaskError("SKU_FACT_IDENTITY_MISMATCH", "Legacy facts belong to a different Run")
        gate = LegacyTaskFactRequirements(review_pins)
    else:
        raise TaskError("FACT_OBJECT_UNTRUSTED", "A factory-issued PC01 fact view is required")
    decision = gate.evaluate(
        fact_view, task_profile, sku_id=identity.sku_id, review_ref=review_ref,
    )
    blockers = dict(decision["blockers"])
    for name in _RENDER_FACTS:
        status = decision["facts"][name]["fact_status"]
        if status != "VERIFIED":
            blockers.setdefault(name, status)
    if blockers or decision["decision"] != "FACT_REQUIREMENTS_MET":
        raise TaskError("SKU_FACTS_BLOCKED", repr(blockers))
    facts = {
        name: record["normalized_value"]
        for name, record in decision["facts"].items()
        if record["fact_status"] == "VERIFIED"
    }
    if facts["product_id"] != identity.product_id or facts["sku_id"] != identity.sku_id:
        raise TaskError("SKU_FACT_IDENTITY_MISMATCH", "Facts refer to a different product or SKU")
    return decision, facts


def render_sku_trial(
    *, bindings: SkuRunBindings, identity, fact_view, task_profile, review_pins, review_ref,
    templates, canvas_ratio, render_fixture, template_id=None, template_version=None,
):
    """Submit checked synthetic inputs and issue a receipt for the correlated PNG."""
    identity = bindings.resolve(identity)
    decision, facts = check_sku_trial_facts(identity=identity, fact_view=fact_view,
        task_profile=task_profile, review_pins=review_pins, review_ref=review_ref)
    style = read_sku_style_reference(identity, templates, bindings.style_for(identity))
    selected = select_sku_template(
        templates, slot=identity.slot, canvas_ratio=canvas_ratio,
        template_id=template_id, template_version=template_version,
    )
    template = templates.inspect_template(
        selected["template_id"], selected["version"], production=False,
        context={
            "production_line": "SKU", "module_scope": identity.slot,
            "canvas_ratio": canvas_ratio, "product_id": identity.product_id,
            "sku_id": identity.sku_id,
        },
    )
    frozen = freeze_candidate(identity, {
        "mode": "SYNTHETIC_TEST_ONLY",
        "task_profile": task_profile,
        "facts": facts,
        "fact_source_sha256": decision["source_digest"],
        "fact_review_ref": decision["review_ref"],
        "style_reference": style,
        "template_id": selected["template_id"],
        "template_version": selected["version"],
        "template_sha256": template["actual_sha256"],
        "canvas": template["canvas"],
    })
    returned = render_fixture(frozen, template["template_bytes"])
    correlation = verify_return_identity(frozen, returned)
    png = returned.get("png")
    if type(png) is not bytes or not png:
        raise TaskError("SKU_PNG_REQUIRED", "The fixture must return PNG bytes")
    try:
        with Image.open(BytesIO(png), formats=("PNG",)) as image:
            if image.size != (template["canvas"]["width"], template["canvas"]["height"]):
                raise TaskError("SKU_PNG_SIZE_MISMATCH", "PNG dimensions differ from the template")
            image.verify()
    except (OSError, SyntaxError, ValueError) as exc:
        if isinstance(exc, TaskError):
            raise
        raise TaskError("SKU_PNG_INVALID", "The fixture returned an invalid PNG") from exc
    return {
        **correlation,
        "receipt_version": "sku-render-trial/1",
        "mode": "SYNTHETIC_TEST_ONLY",
        "render_status": "SUCCEEDED",
        "identity": identity.to_dict(),
        "frozen_sha256": frozen.sha256,
        "frozen_payload": frozen.payload,
        "template_id": selected["template_id"],
        "template_version": selected["version"],
        "template_sha256": template["actual_sha256"],
        "png_sha256": sha256(png).hexdigest(),
        "style_reference": style,
        "png": png,
    }
