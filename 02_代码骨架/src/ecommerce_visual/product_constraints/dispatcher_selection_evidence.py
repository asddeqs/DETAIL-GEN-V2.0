"""Portable selection evidence for per-work-order CAROUSEL, SKU and DETAIL checks."""
import re

from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.repositories.product.sku_source import digest
from ecommerce_visual.services.asset_dispatcher import AssetDispatcher, AssetSelection


def _require(ok, code, detail):
    if not ok:
        raise TaskError(code, detail)


def _roles(visual):
    """Retain resource identity and role-specific use state; paths remain device-local."""
    result = {}
    for role, row in visual["roles"].items():
        if role == "PHOTO":
            refs = [{key:item[key] for key in ("asset_id","version","sha256","use_status")}
                    for item in row["evidence"]]
            for ref, item in zip(refs, row["evidence"], strict=True):
                if "carousel_review_sha256" in item:
                    ref["carousel_review_sha256"] = item["carousel_review_sha256"]
            refs = sorted(refs,key=lambda item:(item["asset_id"],item["version"],item["sha256"]))
        else:
            refs = [row["reference"]]
        result[role] = dict(references=refs, use_status=row["use_status"],
                            requested_context=row["requested_context"])
        if role == "PHOTO" and "specification_binding" in row:
            result[role]["specification_binding"] = row["specification_binding"]
    return result


def verify_selection_record(record, order, content, visual, visual_plan):
    """Verify the compact selection evidence against live or immutable PC03 evidence."""
    _require(type(record) is dict and set(record)=={"work_order","binding_sha256","selection_sha256",
                 "requirements_digest","image_set_id","roles","role_blockers","pending_use"}
             and record["work_order"] == order
             and record["binding_sha256"] == digest(dict(work_order=order,content_binding=content))
             and type(record["selection_sha256"]) is str and re.fullmatch("[0-9a-f]{64}",record["selection_sha256"]),
             "DISPATCHER_DAILY_ORDER_MISMATCH", "Selection evidence belongs to another work order")
    _require(visual is not None and record["requirements_digest"] == digest(visual_plan["requirements"])
             and record["requirements_digest"] == visual["requirements_digest"]
             and record["image_set_id"] == visual_plan["image_set_id"]
             and record["roles"] == _roles(visual)
             and record["role_blockers"] == visual["role_blockers"] and record["pending_use"] == visual["pending_use"],
             "DISPATCHER_DAILY_REFERENCE_MISMATCH", "Live visual selection differs from the bound selection")
    return record


def bind_checked_selection(dispatcher, selection, order, content, visual, visual_plan, expected_sha256):
    _require(type(dispatcher) is AssetDispatcher and type(selection) is AssetSelection,
             "DISPATCHER_DAILY_SELECTION_REQUIRED", "Independent dispatcher and selection required")
    dispatcher.verify(work_order=order,content_binding=content)
    _require(selection.sha256 == expected_sha256, "DISPATCHER_DAILY_SELECTION_MISMATCH", "Original selection digest differs")
    selected = selection.read()
    dispatcher.verify(work_order=selected["work_order"],content_binding=selected["content_binding"])
    _require(selected["binding_sha256"] == dispatcher.binding_sha256 and selected["visual"] is not None,
             "DISPATCHER_DAILY_SELECTION_MISMATCH", "Missing visual selection or invalid binding")
    source=selected["visual"]
    if source["roles"]:
        distributed=dispatcher.distribute(selection,consumer=order["production_line"]+"-PC03",roles=list(source["roles"]))
        _require(distributed["roles"] == source["roles"],"DISPATCHER_DAILY_REFERENCE_MISMATCH","Distribution changed")
    record=dict(work_order=order,binding_sha256=dispatcher.binding_sha256,selection_sha256=selection.sha256,
                requirements_digest=digest(selected["requirements"]),image_set_id=selected["image_set_id"],
                roles=_roles(source),role_blockers=source["role_blockers"],pending_use=source["pending_use"])
    return verify_selection_record(record,order,content,visual,visual_plan)


def verify_native_selection(identity, inputs, selection):
    """Confirm native execution references match the original selected roles."""
    roles = selection["roles"]
    style = roles.get("STYLE")
    _require(style is not None and inputs.get("style_reference") in style["references"],
             "DISPATCHER_NATIVE_STYLE_MISMATCH", "Native style differs from the selected resource")
    photos = roles.get("PHOTO", {}).get("references", [])
    if identity.module == "CAROUSEL":
        expected = {(item["asset_id"],item["sha256"]) for item in photos}
        for role in ("STYLE","ACTION"):
            expected.update((item["asset_id"],item["sha256"]) for item in roles.get(role,{}).get("references",[]))
        actual = {(item["file_id"],item["sha256"]) for item in inputs.get("references",[])}
        _require(actual == expected, "DISPATCHER_NATIVE_REFERENCE_MISMATCH", "Native carousel references differ")
        character = roles.get("CHARACTER")
        _require((character is None and "character" not in inputs) or
                 (character is not None and inputs.get("character",{}).get("reference") in character["references"]
                  and inputs.get("image_set_id") == selection["image_set_id"]),
                 "DISPATCHER_NATIVE_CHARACTER_MISMATCH", "Native carousel character differs")
    elif identity.module == "SKU":
        template = dict(asset_id=inputs.get("template_id"),version=inputs.get("template_version"),sha256=inputs.get("template_sha256"))
        _require(template in roles.get("TEMPLATE",{}).get("references",[]),
                 "DISPATCHER_NATIVE_TEMPLATE_MISMATCH", "Native SKU template differs")
        _require(inputs.get("photo_sha256") in {item["sha256"] for item in photos},
                 "DISPATCHER_NATIVE_PHOTO_MISMATCH", "Native SKU photo differs")
    else:
        raise TaskError("DISPATCHER_NATIVE_LINE_INVALID", "Expected CAROUSEL or SKU native input")
