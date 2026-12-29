"""MAIN dispatcher evidence correlation across PC03 and frozen PC04 inputs."""
import re

from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import digest
from ecommerce_visual.production.candidates.mcs_identity import TaskError


def _light_refs(rows):
    return [row for row in rows if row["role"] == "light"]


def verify_style_evidence(evidence, order, content_binding, visual):
    """Verify dispatcher style against the current work order and independently selected role."""
    if (type(evidence) is not dict or evidence.get("work_order") != order
            or evidence.get("binding_sha256") != digest(dict(work_order=order, content_binding=content_binding))
            or type(evidence.get("selection_sha256")) is not str
            or re.fullmatch("[0-9a-f]{64}",evidence["selection_sha256"]) is None):
        raise TaskError("DISPATCHER_STYLE_ORDER_MISMATCH", "Selection belongs to different work order")
    row = (visual or {}).get("roles", {}).get("STYLE")
    if (row is None or evidence.get("reference") != row["reference"]
            or evidence.get("uses") != row["evidence"]["uses"] or evidence.get("use_status") != row["use_status"]):
        raise TaskError("DISPATCHER_STYLE_REFERENCE_MISMATCH", "Selection differs from the checked STYLE role")
    ref = row["reference"]
    return dict(asset_id=ref["asset_id"], role="light", inherit=evidence["uses"], sha256=ref["sha256"])


def check_compiled_dispatcher_style(compiled, order, content_binding, visual, expected_selection_sha256):
    """Check outer references, M03/M07 outputs and the actual native slot declarations."""
    evidence = compiled.get("dispatcher_style")
    if evidence is None or expected_selection_sha256 is None:
        return ["PC03_DISPATCHER_SELECTION_REQUIRED"]
    if type(evidence) is not dict or evidence.get("selection_sha256") != expected_selection_sha256:
        return ["PC03_DISPATCHER_SELECTION_MISMATCH"]
    try:
        light = verify_style_evidence(evidence, order, content_binding, visual)
        ref = evidence["reference"]
        outputs = compiled["module_outputs"]
        slots = compiled["native"]["slot_inputs"]
        native_style = slots["SLOT-STYLE_CONFIRMATION"]["exchange"]["slot_payload"]
        native_image = slots["SLOT-IMAGE_GENERATION"]["exchange"]["slot_payload"]
        snapshot_text = native_image["input_snapshot_ref"]
        prefix = re.match(r"^snapshot-sha256=[0-9a-f]{64}; ", snapshot_text)
        if prefix:
            native_snapshot = strict_json(snapshot_text[prefix.end():].encode("utf8"))
        else:
            native_snapshot = strict_json(snapshot_text.encode("utf8"))
            if "value" in native_snapshot and "prohibited" in native_snapshot:
                native_snapshot = strict_json(native_snapshot["value"].encode("utf8"))
        native_refs = native_snapshot["references"]
        if (_light_refs(compiled["reference_rules"]) != [light] or
                _light_refs(outputs["M03"]["references"]) != [light] or
                _light_refs(native_refs) != [light] or
                ref["asset_id"] not in native_image["source_asset_ids"] or
                any(style["style_source"] != ref["asset_id"] or style["style_version"] != ref["version"]
                    for style in (outputs["M07"]["style"], native_style))):
            return ["PC03_DISPATCHER_STYLE_MISMATCH"]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return [getattr(exc, "code", "PC03_DISPATCHER_STYLE_INVALID")]
    return []
