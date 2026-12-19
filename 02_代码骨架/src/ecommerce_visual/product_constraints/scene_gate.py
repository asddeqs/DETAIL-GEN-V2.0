"""Pure scene inventory checks adapted from V1 scene_gate.expand.

The archived original reads an old project layout and builds a Prompt. This port
reuses its inventory/marker validation against the currently verified rule.
"""
from copy import deepcopy
from ecommerce_visual.repositories.product.sku_source import digest


class SceneInventoryError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(condition, code):
    if not condition:
        raise SceneInventoryError(code)


def _text(value):
    return type(value) is str and bool(value.strip())


def _panel_inventory(panel, included):
    objects, markers = panel["objects"], panel["marker_ids"]
    _require(type(objects) is list and type(markers) is list, "SCENE_OBJECTS_INVALID")
    by_id = {}
    for item in objects:
        required = {"object_id", "name", "quantity", "category", "purpose", "placement"}
        _require(type(item) is dict and required <= set(item) <= required | {"reflection_of"},
                 "SCENE_OBJECT_FIELDS_INVALID")
        _require(all(_text(item[key]) for key in ("object_id", "name", "purpose", "placement")),
                 "SCENE_OBJECT_FIELDS_INVALID")
        key = item["object_id"]
        _require(key not in by_id, "SCENE_DUPLICATE_OBJECT_ID")
        _require(type(item["quantity"]) is int and item["quantity"] > 0, "SCENE_OBJECT_QUANTITY_INVALID")
        _require(item["category"] in included, "SCENE_OBJECT_CATEGORY_INVALID")
        by_id[key] = item
    actual = {key: item for key, item in by_id.items() if "reflection_of" not in item}
    for key, item in by_id.items():
        if "reflection_of" in item:
            original_id = item["reflection_of"]
            _require(_text(original_id) and original_id in actual, "SCENE_REFLECTION_SOURCE_INVALID")
            original = actual[original_id]
            _require(item["name"] == original["name"] and item["category"] == original["category"]
                     and item["quantity"] <= original["quantity"], "SCENE_REFLECTION_SOURCE_INVALID")
    _require(all(_text(marker) for marker in markers), "SCENE_MARKER_INVALID")
    _require(len(set(markers)) == len(markers) and set(markers) <= set(actual), "SCENE_MARKER_NOT_IN_INVENTORY")
    return dict(panel_id=panel["panel_id"], object_count=sum(item["quantity"] for item in actual.values()),
                identity_marker_count=sum(actual[key]["quantity"] for key in markers),
                object_ids=list(actual), marker_ids=list(markers),
                reflection_ids=sorted(set(by_id)-set(actual)))


def check_scene_inventory(*, work_order, scene_mode, scene_binding, rule, rule_sha256):
    """Validate the declared pre-generation inventory; do not infer image contents.

    A single scene accepts the old flat objects/marker_ids form. Multi-panel
    scenes declare those same fields per panel and count all visible instances.
    """
    _require(type(scene_binding) is dict, "SCENE_INVENTORY_REQUIRED")
    _require(type(scene_binding.get("applicable")) is bool, "SCENE_APPLICABILITY_UNKNOWN")
    applicable = scene_binding["applicable"]
    if not applicable:
        permitted = {"applicable", "scene_kind", "non_applicable_reason", "objects", "marker_ids", "panels"}
        _require(set(scene_binding) <= permitted, "SCENE_NA_FIELDS_INVALID")
        _require(scene_mode in rule["applicability"]["not_applicable"]
                 and scene_binding.get("scene_kind") == scene_mode, "SCENE_APPLICABILITY_CONFLICT")
        _require(_text(scene_binding.get("non_applicable_reason")), "SCENE_NA_REASON_REQUIRED")
        _require(all(type(scene_binding.get(key, [])) is list and not scene_binding.get(key, [])
                     for key in ("objects", "marker_ids", "panels")), "SCENE_NA_INVENTORY_CONFLICT")
        return dict(work_order=work_order, rule_id="V1-SCENE", source_sha256=rule_sha256,
                    status="NOT_APPLICABLE_WITH_REASON", scene_binding_sha256=digest(scene_binding),
                    scene_binding=deepcopy(scene_binding), reason=scene_binding["non_applicable_reason"],
                    panels=[], proposed_counts={})

    identities = {"scene_id", "audience_id", "audience_description", "place", "activity", "identity_explanation"}
    common = identities | {"applicable", "scene_kind"}
    _require(scene_mode == "SCENE" and scene_binding.get("scene_kind") == "LIFESTYLE", "SCENE_APPLICABILITY_CONFLICT")
    _require(all(_text(scene_binding.get(key)) for key in identities), "SCENE_CONTEXT_REQUIRED")
    if "panels" in scene_binding:
        _require(set(scene_binding) == common | {"panels"}, "SCENE_PANEL_FIELDS_INVALID")
        panels = scene_binding["panels"]
    else:
        _require(set(scene_binding) == common | {"objects", "marker_ids"}, "SCENE_OBJECT_FIELDS_INVALID")
        panels = [dict(panel_id=scene_binding["scene_id"], objects=scene_binding["objects"],
                       marker_ids=scene_binding["marker_ids"])]
    _require(type(panels) is list and panels and all(type(panel) is dict
             and set(panel) == {"panel_id", "objects", "marker_ids"} and _text(panel["panel_id"])
             for panel in panels), "SCENE_PANEL_FIELDS_INVALID")
    _require(len({panel["panel_id"] for panel in panels}) == len(panels), "SCENE_DUPLICATE_PANEL_ID")
    details = [_panel_inventory(panel, rule["counting"]["included"]) for panel in panels]
    count = sum(panel["object_count"] for panel in details)
    markers = sum(panel["identity_marker_count"] for panel in details)
    _require(count <= rule["max_scene_objects"], "SCENE_OBJECT_LIMIT_EXCEEDED")
    _require(markers >= rule["min_identity_markers"], "SCENE_IDENTITY_MARKER_REQUIRED")
    return dict(work_order=work_order, rule_id="V1-SCENE", source_sha256=rule_sha256,
                status="INVENTORY_PASS", scene_binding_sha256=digest(scene_binding),
                scene_binding=deepcopy(scene_binding), panels=details,
                proposed_counts={"scene.object_count": count, "scene.identity_marker_count": markers})
