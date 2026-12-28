"""Render one real SKU work order through host-pinned sources for local acceptance."""

from hashlib import sha256
from io import BytesIO

from PIL import Image

from ecommerce_visual.entrypoints.sku_render_trial import read_sku_style_reference, select_sku_template
from ecommerce_visual.production.candidates.mcs_identity import TaskError, freeze_candidate, verify_return_identity


def render_sku_work_order(
    *, bindings, identity, owner_facts, templates, canvas_ratio, photo_bytes, photo_sha256, render,
):
    """Use confirmed SKU facts and return a PNG bound to the exact review Run."""
    assigned = bindings.resolve(identity)
    confirmed = owner_facts.read_for_run(bindings, assigned)
    if (confirmed["status"] != "OWNER_FACTS_ACCEPTED_CANDIDATE"
            or confirmed["identity"] != assigned.to_dict()):
        raise TaskError("SKU_FACT_IDENTITY_MISMATCH", "Confirmed SKU facts must match this Run")
    facts = confirmed["facts"]
    if sha256(photo_bytes).hexdigest() != photo_sha256:
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Product photograph differs from the host pin")
    style = read_sku_style_reference(assigned, templates, bindings.style_for(assigned))
    selected = select_sku_template(templates, slot=assigned.slot, canvas_ratio=canvas_ratio)
    inspected = templates.inspect_template(
        selected["template_id"], selected["version"], production=False,
        context={"production_line": "SKU", "module_scope": assigned.slot, "canvas_ratio": canvas_ratio,
                 "product_id": assigned.product_id, "sku_id": assigned.sku_id},
    )
    slots = [item["object_id"] for item in selected["image_slots"] if item["role"] == "PRODUCT"]
    if len(slots) != facts["pieces_per_sales_unit"]:
        raise TaskError("SKU_TEMPLATE_QUANTITY_MISMATCH", "Template product positions must match the confirmed count")
    frozen = freeze_candidate(assigned, {
        "scope": "REAL_PRODUCT_LOCAL_REVIEW", "facts": facts, "fact_sources": confirmed["sources"],
        "style_reference": style, "photo_sha256": photo_sha256, "template_id": selected["template_id"],
        "template_version": selected["version"], "template_sha256": inspected["actual_sha256"],
        "canvas": inspected["canvas"], "product_objects": slots,
    })
    returned = render(frozen, inspected["template_bytes"], photo_bytes)
    verify_return_identity(frozen, returned)
    png = returned["png"]
    with Image.open(BytesIO(png), formats=("PNG",)) as image:
        if image.size != (canvas_ratio["width"], canvas_ratio["height"]):
            raise TaskError("SKU_PNG_SIZE_MISMATCH", "PNG does not match the selected template dimensions")
        image.load()
    return frozen, {
        "identity": assigned.to_dict(), "frozen_sha256": frozen.sha256,
        "png_sha256": sha256(png).hexdigest(), "png": png, "render_status": "SUCCEEDED",
        "scope": "REAL_PRODUCT_LOCAL_REVIEW", "style_reference": style,
    }
