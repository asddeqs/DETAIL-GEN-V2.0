"""Preflight style plan against the existing same-order style query result."""
from copy import deepcopy

from ecommerce_visual.entrypoints.style_query import USES
from ecommerce_visual.repositories.product.sku_source import digest


class VisualStyleError(ValueError):
    pass


def _require(ok, code):
    if not ok:
        raise VisualStyleError(code)


def check_visual_style(*, work_order, visual, style_plan, parameter_report, rule_sha256):
    """Validate one selected style; never approve a name or blend unbound styles."""
    _require(style_plan is not None, "VISUAL_STYLE_PLAN_REQUIRED")
    _require(visual["task_context"] == work_order and type(style_plan) is dict
             and set(style_plan) == {"work_order", "candidates", "primary_index"}
             and style_plan["work_order"] == work_order, "VISUAL_STYLE_PLAN_MISMATCH")
    plan = deepcopy(style_plan)
    candidates = plan["candidates"]
    _require(type(candidates) is list and candidates, "VISUAL_STYLE_CANDIDATES_REQUIRED")
    for candidate in candidates:
        _require(type(candidate) is dict and set(candidate) == {"name", "origin", "reference", "uses"},
                 "VISUAL_STYLE_CANDIDATE_INVALID")
        _require(candidate["origin"] in ("USER_INPUT", "AI_SUGGESTION_FROM_REFERENCE", "USER_CONFIRMED")
                 and (candidate["name"] is None or type(candidate["name"]) is str and candidate["name"].strip())
                 and (candidate["reference"] is None or type(candidate["reference"]) is dict
                      and set(candidate["reference"]) == {"asset_id", "version", "sha256"})
                 and (candidate["name"] is not None or candidate["reference"] is not None),
                 "VISUAL_STYLE_CANDIDATE_INVALID")
        uses = candidate["uses"]
        _require(type(uses) is list and uses and all(type(use) is str and use in USES for use in uses)
                 and len(set(uses)) == len(uses), "VISUAL_STYLE_USES_INVALID")
    index = plan["primary_index"]
    _require(type(index) is int and 0 <= index < len(candidates), "VISUAL_STYLE_PRIMARY_REQUIRED")
    if len(candidates) > 1:
        used = set()
        for candidate in candidates:
            _require(not used.intersection(candidate["uses"]), "VISUAL_STYLE_SCOPE_CONFLICT")
            used.update(candidate["uses"])
        # The shared asset interface currently binds exactly one STYLE role; a
        # secondary style cannot be treated as selected merely by declaring it.
        raise VisualStyleError("VISUAL_STYLE_SECONDARY_REFERENCE_UNBOUND")
    primary = candidates[index]
    selected = visual["roles"].get("STYLE")
    _require(selected is not None and selected["requested_context"] == work_order,
             "VISUAL_STYLE_REFERENCE_UNAVAILABLE")
    _require(primary["reference"] is not None, "VISUAL_STYLE_REFERENCE_REQUIRED")
    _require(primary["reference"] == selected["reference"] == selected["evidence"]["reference"],
             "VISUAL_STYLE_REFERENCE_MISMATCH")
    _require(set(primary["uses"]) <= set(selected["evidence"]["uses"]), "VISUAL_STYLE_USE_MISMATCH")
    # Existing source approval covers reference use, not a free-form name or a
    # self-confirmed merge. Keep the human confirmation state independent.
    _require(primary["origin"] != "USER_CONFIRMED", "VISUAL_STYLE_NAME_CONFIRMATION_UNVERIFIED")
    palette = selected["evidence"].get("palette")
    if "tone" in primary["uses"] and isinstance(palette, dict) and parameter_report is not None:
        carriers = parameter_report.get("candidate_prompt_carriers", {})
        for field in ("primary_colors", "secondary_colors"):
            colors = palette.get(field)
            if colors:
                _require(all(entry["value"] in colors for entry in carriers.get(field, [])),
                         "VISUAL_STYLE_PALETTE_CONFLICT:" + field)
    return dict(work_order=work_order, rule_id="V1-STYLE", source_sha256=rule_sha256,
                status="CANDIDATE_STYLE_MATCHED", style_plan=plan, style_plan_sha256=digest(plan),
                reference=deepcopy(selected["reference"]), uses=list(primary["uses"]),
                use_status=selected["use_status"], palette=deepcopy(palette),
                pending=["STYLE_NAME_CONFIRMATION_REQUIRED"] + ([] if selected["use_status"] in
                    ("OFFLINE_SCOPE_MATCH", "MATERIAL_SCOPE_MATCH", "TECHNICAL_PREVIEW_MATCH") else ["STYLE_CURRENT_USE_PENDING"]),
                blockers=[], generation_authorized=False)
