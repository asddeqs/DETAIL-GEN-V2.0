"""Connect live visual references with the pre-PC03 rule comparison.

The original R01 intake remains a pinned reference-only dependency of catalog R02.
"""
from pathlib import Path
from copy import deepcopy
from ecommerce_visual.entrypoints.template_query import query_template, TemplateQueryError
from functools import lru_cache
from threading import Lock

from ecommerce_visual.entrypoints.visual_reference_compat import review_visual_references as read_references
from ecommerce_visual.product_constraints.visual_rule_conflicts import compare_visual_rule_fields, RuleConflictError
from ecommerce_visual.product_constraints.rule_coverage import RuleCoverageError
from ecommerce_visual.product_constraints.carousel_rule_checks import RULE_FIELDS as CAROUSEL_RULE_FIELDS
from ecommerce_visual.product_constraints.main_rule_review import (
    apply_carousel_rule_review, apply_main_rule_review, apply_product_only_scope,
    apply_sku_product_only_scope, apply_sku_rule_review, review_binding,
)
from ecommerce_visual.repositories.product.reader import SourceRef, SourceReadError, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest
from ecommerce_visual.repositories.visual_rule_repository import VisualRuleRepository, RuleCatalogError, VERSION as CATALOG_VERSION


VERSION = "visual-constraint-review/2-candidate"
# Existing registered company catalog, independently pinned. A host may select a
# different pinned catalog through its existing catalog configuration.
CATALOG_NAME = "rule_catalog_R02.json"
CATALOG_SHA256 = "4863e1bfa1e75c201552af484368e500394125d02e636597cf5216dc09780620"


_repository_lock = Lock()


@lru_cache(maxsize=4)
def _cached_repository(project_root, rule_root):
    return VisualRuleRepository(roots={"PROJECT_ROOT": project_root, "RULE_ROOT": rule_root})


def _repository(project_root, rule_root):
    # Coordinate initial construction; the repository owns its per-file locks.
    with _repository_lock:
        return _cached_repository(str(project_root), str(rule_root))


def main_template_layout(catalogs, visual):
    """Read the same selected MAIN template; never substitute a default template."""
    if visual is None:
        return None
    order = visual["task_context"]
    role = visual["roles"].get("TEMPLATE")
    if order["production_line"] != "MAIN" or role is None or "template" not in catalogs:
        return None
    selected = role["evidence"]
    if selected.get("inspection_status") != "DESCRIPTOR_INSPECTED":
        return None
    if role["requested_context"] != order:
        raise RuleConflictError("VISUAL_PARAMETER_ORDER_MISMATCH")
    ref = role["reference"]
    path,pin = catalogs["template"]
    try:
        result = query_template(catalog_path=path,catalog_sha256=pin,task_context=order,
            canvas_ratio=selected["canvas_ratio"],template_id=ref["asset_id"],template_version=ref["version"],
            expected_sha256=ref["sha256"],require_complete=True,include_main_layout=True)
    except (ValueError,OSError) as error:
        raise RuleConflictError("VISUAL_PARAMETER_TEMPLATE_LAYOUT_INVALID:"+str(error)) from error
    if result["selected"] != selected or result["selected"]["use_status"] != role["use_status"]:
        raise RuleConflictError("VISUAL_PARAMETER_TEMPLATE_CHANGED")
    return result["layout"]


def template_parameter_values(layout):
    """The crop is the final canvas. The photo rectangle and subject guide stay distinct."""
    return {"composition.aspect_ratio":layout["aspect_ratio"],
            "composition.crop_boundary":deepcopy(layout["crop_boundary"]),
            "composition.text_safe_area":deepcopy(layout["text_safe_area"])}


def bind_main_template_parameters(order, layout, parameter_plan, proposed):
    """Fill only template-owned declarations; reject conflicting caller geometry."""
    if layout["work_order"] != order or order["production_line"] != "MAIN":
        raise RuleConflictError("VISUAL_PARAMETER_ORDER_MISMATCH")
    values = template_parameter_values(layout)
    result = deepcopy(parameter_plan) if parameter_plan is not None else dict(
        work_order=deepcopy(order),canvas=deepcopy(layout["canvas"]),target_kinds={"frame":"FRAME"},
        light_roles={},measurement_bases={},entries=[])
    keys={"work_order","canvas","target_kinds","light_roles","measurement_bases","entries"}
    if (type(result) is not dict or set(result)!=keys or result["work_order"]!=order
            or result["canvas"]!=layout["canvas"] or type(result["entries"]) is not list
            or type(result["target_kinds"]) is not dict):
        raise RuleConflictError("VISUAL_PARAMETER_TEMPLATE_CANVAS_MISMATCH")
    targets=result["target_kinds"]
    frames=[target for target,kind in targets.items() if kind=="FRAME"]
    if len(frames)>1 or ("frame" in targets and targets["frame"]!="FRAME"):
        raise RuleConflictError("VISUAL_PARAMETER_TARGET_PLAN_INVALID")
    frame=frames[0] if frames else "frame"
    targets[frame]="FRAME"
    entry_keys={"path","target","light_id","basis_ref","value","unit","evidence_status","applicable","source_ref"}
    if any(type(entry) is not dict or set(entry)!=entry_keys for entry in result["entries"]):
        raise RuleConflictError("VISUAL_PARAMETER_ENTRY_INVALID")
    for path,value in values.items():
        existing=[e for e in result["entries"] if e["path"]==path]
        if len(existing)>1 or any(e["target"]!=frame or e["light_id"] is not None
                or e["basis_ref"] is not None or e["unit"] is not None or e["applicable"] is not True
                or e["evidence_status"] not in ("DECLARED","OBSERVED","INFERRED","UNSPECIFIED")
                or e["source_ref"] not in (None,layout["template_ref"])
                or (e["evidence_status"]!="UNSPECIFIED" and e["value"]!=value) for e in existing):
            raise RuleConflictError("VISUAL_PARAMETER_TEMPLATE_LAYOUT_MISMATCH:"+path)
        entry=dict(path=path,target=frame,light_id=None,basis_ref=None,value=deepcopy(value),unit=None,
                   evidence_status="DECLARED",applicable=True,source_ref=deepcopy(layout["template_ref"]))
        if existing:
            # Existing declarations cannot be promoted from a mismatched assertion.
            result["entries"][result["entries"].index(existing[0])]=entry
        else:
            result["entries"].append(entry)
    proposed=deepcopy(proposed or {})
    aspect="composition.aspect_ratio"
    if aspect in proposed and proposed[aspect]!=values[aspect]:
        raise RuleConflictError("VISUAL_PARAMETER_TEMPLATE_LAYOUT_MISMATCH:"+aspect)
    proposed[aspect]=values[aspect]
    return result,proposed


def review_visual_constraints(*, catalogs, task_context, requirements, image_set_id=None,
                              visual_rule_plan=None):
    """Read rules and compare planned values before PC03 can aggregate admission."""
    visual = read_references(catalogs=catalogs, task_context=task_context,
                             requirements=requirements, image_set_id=image_set_id)
    order = visual["task_context"]
    plan = strict_json(canonical(visual_rule_plan)) if visual_rule_plan is not None else None
    project = Path(__file__).resolve().parents[4]
    catalog_path, pin = catalogs.get("rules", (
        project / "01_项目骨架" / "07_视觉生产知识与规则中心" / CATALOG_NAME, CATALOG_SHA256))
    catalog_path = Path(catalog_path).resolve()
    blockers = []
    if plan is None:
        blockers.append("VISUAL_RULE_PLAN_REQUIRED")
    elif (type(plan) is not dict or not {"work_order", "scene_mode", "proposed"} <= set(plan) <=
          {"work_order", "scene_mode", "proposed", "scene_binding", "parameter_plan", "style_plan",
           "main_scope", "main_scene_scope", "carousel_scope", "detail_reference"}
          or ("detail_reference" in plan and order["production_line"] != "CAROUSEL")
          or ("main_scope" in plan and order["production_line"] != "MAIN")
          or ("main_scene_scope" in plan and (order["production_line"] != "MAIN" or "main_scope" in plan
              or type(plan["main_scene_scope"]) is not dict
              or set(plan["main_scene_scope"]) != set(CAROUSEL_RULE_FIELDS.values())))
          or ("carousel_scope" in plan and (order["production_line"] != "CAROUSEL"
              or type(plan["carousel_scope"]) is not dict
              or set(plan["carousel_scope"]) != set(CAROUSEL_RULE_FIELDS.values())))
          or plan["work_order"] != order or type(plan["proposed"]) is not dict):
        raise RuleConflictError("VISUAL_RULE_PLAN_MISMATCH: Expected this order's explicit scene mode and proposed values")
    layout = None
    effective_proposed = plan["proposed"] if plan else None
    effective_parameters = plan.get("parameter_plan") if plan else None
    try:
        layout = main_template_layout(catalogs,visual)
        if layout is not None:
            effective_parameters,effective_proposed = bind_main_template_parameters(
                order,layout,effective_parameters,effective_proposed)
        carousel_scope = plan.get("carousel_scope") if plan else None
        main_scene_scope = plan.get("main_scene_scope") if plan else None
        copy_slots = None
        template = visual["roles"].get("TEMPLATE")
        if (carousel_scope is not None or main_scene_scope is not None) and template is not None:
            path, template_pin = catalogs["template"]
            reference = template["reference"]
            result = query_template(catalog_path=path, catalog_sha256=template_pin, task_context=order,
                canvas_ratio=template["evidence"]["canvas_ratio"], template_id=reference["asset_id"],
                template_version=reference["version"], expected_sha256=reference["sha256"],
                require_complete=True, include_text_slots=True,
                carousel_review_pin=catalogs.get("carousel_template_review"))
            if result["selected"] != template["evidence"]:
                raise RuleConflictError("CAROUSEL_COPY_TEMPLATE_CHANGED")
            copy_slots = result["copy_slot_ids"]
        repo = _repository(project, catalog_path.parent)
        ref = SourceRef("RULE_ROOT", catalog_path.name, pin, CATALOG_VERSION)
        rules = compare_visual_rule_fields(repository=repo, catalog_ref=ref, work_order=order,
            scene_mode=plan["scene_mode"] if plan else None, proposed=effective_proposed,
            scene_binding=plan.get("scene_binding") if plan else None, visual_evidence=visual,
            parameter_plan=effective_parameters,
            style_plan=plan.get("style_plan") if plan else None,
            carousel_scope=carousel_scope, main_scene_scope=main_scene_scope, template_copy_slots=copy_slots)
        if order["production_line"] == "MAIN" and plan is not None and rules["rule_coverage"]["rules"]:
            if "main_scope" in plan:
                rules = apply_product_only_scope(plan["main_scope"], visual, rules)
            baseline = rules
            if "main_rule_review" in catalogs:
                rules = apply_main_rule_review(pin=catalogs["main_rule_review"], order=order, plan=plan,
                                               visual=visual, rules=baseline)
            rules["main_rule_review_binding"] = review_binding(order, plan, visual, baseline)
        if carousel_scope is not None and rules["rule_coverage"]["rules"]:
            baseline = rules
            if "carousel_rule_review" in catalogs:
                rules = apply_carousel_rule_review(pin=catalogs["carousel_rule_review"], order=order, plan=plan,
                                                   visual=visual, rules=baseline)
            rules["carousel_rule_review_binding"] = review_binding(order, plan, visual, baseline)
        sku_template = (template or {}).get("evidence", {})
        if (order["production_line"] == "SKU" and plan is not None and rules["rule_coverage"]["rules"]
                and sku_template.get("local_sku_render_authorized") is True):
            baseline = apply_sku_product_only_scope(order, visual, rules)
            rules = baseline
            if "sku_rule_review" in catalogs:
                rules = apply_sku_rule_review(pin=catalogs["sku_rule_review"], order=order, plan=plan,
                                             visual=visual, rules=baseline)
            rules["sku_rule_review_binding"] = review_binding(order, plan, visual, baseline)
    except (RuleCatalogError, SourceReadError, OSError, RuleConflictError, RuleCoverageError, TemplateQueryError) as error:
        rules = dict(work_order=order, catalog_sha256=pin, comparison_status="BLOCKED",
                     issues=[], compared_fields=[], unmapped_rule_ids=[], pending_document_review=[],
                     blockers=["VISUAL_RULE_SOURCE_OR_PLAN_INVALID"], scene_inventory=None, rule_coverage=None,
                     parameter_review=None, style_review=None,
                     coverage_blockers=["VISUAL_RULE_COVERAGE_NOT_VERIFIED"], detail=str(error), generation_authorized=False)
    blockers.extend(rules["blockers"])
    if rules["comparison_status"] == "CONFLICT":
        blockers.append("VISUAL_RULE_CONFLICT")
    comparison_ready = (rules["comparison_status"] == "NO_CONFLICT_IN_COMPARED_FIELDS"
                        and all(reason == "VISUAL_DOCUMENT_REVIEW_REQUIRED" for reason in blockers))
    blockers.extend(rules["coverage_blockers"])
    scene_inventory = rules["scene_inventory"]
    inventory_ready = scene_inventory is not None and scene_inventory["status"] in (
        "INVENTORY_PASS", "NOT_APPLICABLE_WITH_REASON")
    parameter = rules["parameter_review"]
    style = rules["style_review"]
    parameter_ready = parameter is not None and parameter["status"] == "CANDIDATE_PARAMETER_CHECKED"
    style_ready = style is not None and style["status"] == "CANDIDATE_STYLE_MATCHED"
    rules = dict(rules, comparison_ready=comparison_ready, scene_inventory_ready=inventory_ready,
                 parameter_checks_ready=parameter_ready, style_reference_ready=style_ready,
                 plan_sha256=digest(plan) if plan is not None else None,
                 blockers=list(dict.fromkeys(blockers)))
    if layout is not None:
        rules["template_layout"] = layout
        rules["template_parameter_plan_sha256"] = digest(effective_parameters) if effective_parameters is not None else None
    ready = (visual["all_requested_references_matched"] and not visual["pending_use"]
             and rules["comparison_status"] == "NO_CONFLICT_IN_COMPARED_FIELDS"
             and not rules["blockers"])
    if ready:
        status = "CHECKED"
    elif comparison_ready and inventory_ready and parameter_ready and style_ready:
        status = "PARAMETER_AND_STYLE_CHECKED_RULES_PENDING"
    elif comparison_ready and inventory_ready:
        status = "INVENTORY_PASSED_RULES_PENDING"
    elif comparison_ready:
        status = "COMPARISON_PASSED_INVENTORY_PENDING"
    else:
        status = "BLOCKED"
    return dict(visual, version=VERSION, visual_rule_report=rules, visual_rule_status=status,
                visual_constraints_ready=ready)
