"""Convert a known old order into a new, unadmitted daily-order draft."""
from uuid import uuid4, uuid5, NAMESPACE_URL

from ecommerce_visual.entrypoints.daily_manifest_order import read_daily_frozen_request
from ecommerce_visual.entrypoints.work_order_router import route_work_order, REGENERATE
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.product_verification.constraints import read_original_order_plan
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.quality.engine_r01.core import canonical, sha

VERSION = "legacy-work-order-prepare/1-candidate"


def prepare_replacement_work_order(*, expected_identity, request_pin, carousel_order_pin=None,
                                   conversion_id=None, manifest_dir=None):
    """Create a draft for current specification resolution and PC03 checks.

    A fresh intent creates fresh Task and Run identities. A host retry supplying
    the same conversion ID and original evidence returns the same candidate.
    Historical references are provenance for a new selection, never a grant.
    """
    route = route_work_order(expected_identity=expected_identity,request_pin=request_pin,
                             purpose=REGENERATE,manifest_dir=manifest_dir)
    _require(route["order_version"] == "LEGACY", "REPLACEMENT_LEGACY_ORDER_REQUIRED",
             "This adapter converts historical work orders")
    frozen = read_daily_frozen_request(_pinned_bytes(request_pin,8*1024*1024,"original conversion request"),
                                       expected_identity)
    inputs = frozen.read()["inputs"]
    task_type, selected_sku, historical = read_original_order_plan(expected_identity,inputs,carousel_order_pin)
    if expected_identity.module != "CAROUSEL":
        _require(carousel_order_pin is None,"REPLACEMENT_ORDER_SOURCE_INVALID","Carousel source belongs to another line")
    if selected_sku is not None:
        _require(type(selected_sku) is str and bool(selected_sku.strip()) and selected_sku == selected_sku.strip(),
                 "REPLACEMENT_SPECIFICATION_INVALID","Historical SKU must identify one specification")
    if expected_identity.module == "SKU":
        facts = historical["facts"]
        _require(all(type(facts[key]) is str and facts[key].strip() for key in ("size_or_spec","color")) and
                 type(facts["pieces_per_sales_unit"]) is int and facts["pieces_per_sales_unit"] > 0,
                 "REPLACEMENT_SPECIFICATION_INVALID","Historical size, color and quantity must be explicit")
    if conversion_id is None:
        conversion_id = uuid4().hex
    _require(type(conversion_id) is str and bool(conversion_id.strip()) and conversion_id == conversion_id.strip(),
             "REPLACEMENT_CONVERSION_ID_INVALID","Explicit conversion intent required")
    source = dict(identity=expected_identity.to_dict(),request_sha256=request_pin.sha256,
                  frozen_sha256=frozen.sha256,
                  carousel_order_sha256=carousel_order_pin.sha256 if carousel_order_pin else None)
    key = uuid5(NAMESPACE_URL,VERSION + ":" + sha(canonical(dict(source=source,conversion_id=conversion_id)))).hex
    identity = TaskIdentity(expected_identity.product_id,"TASK-"+key,"RUN-"+key,expected_identity.module,
                            expected_identity.slot,expected_identity.sku_id)
    _require(identity.task_id != expected_identity.task_id and identity.run_id != expected_identity.run_id,
             "REPLACEMENT_IDENTITY_REUSED","Replacement requires independent Task and Run")
    order = dict(product_id=identity.product_id,task_id=identity.task_id,run_id=identity.run_id,
                 production_line=identity.module,image_slot_id=identity.slot,sku_id=selected_sku)
    # These parameters are directly consumable by prepare_specification_work_order;
    # the caller supplies current product configuration and an isolated work root.
    specification = dict(order)
    if identity.module == "SKU":
        specification.update({key:facts[key] for key in ("size_or_spec","color","pieces_per_sales_unit")})
    resource_hints = {key:inputs[key] for key in ("style_reference","template_id","template_version",
        "template_sha256","photo_sha256","product_reference_sha256","palette","source_crop") if key in inputs}
    draft = dict(version=VERSION,status="WAITING_CURRENT_PREFLIGHT",conversion_id=conversion_id,
                 source=source,identity=identity.to_dict(),work_order=order,
                 specification_request=specification,task_type=task_type,
                 historical_intent=historical,historical_resource_hints=resource_hints,
                 constraint_manifest=None,generation_authorized=False,production_authorized=False,
                 delivery_authorized=False,requires_current_preflight=True)
    draft["draft_sha256"] = sha(canonical(draft))
    return draft
