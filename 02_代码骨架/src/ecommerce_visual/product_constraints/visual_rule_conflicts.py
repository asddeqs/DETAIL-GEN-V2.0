"""Candidate conflict check for explicit visual rule assertions and existing PC03 evidence.

Natural-language rule documents are evidence, not executable predicates or production grants.
"""
from dataclasses import asdict, dataclass
from math import isfinite
from types import MappingProxyType

from ecommerce_visual.entrypoints.product_pc03_r02 import _validated_context
from ecommerce_visual.product_constraints.scene_gate import check_scene_inventory, SceneInventoryError
from ecommerce_visual.product_constraints.rule_coverage import build_rule_coverage
from ecommerce_visual.product_constraints.carousel_rule_checks import check_carousel_rules
from ecommerce_visual.product_constraints.visual_parameter_review import check_visual_parameters, VisualParameterError
from ecommerce_visual.product_constraints.visual_style_review import check_visual_style, VisualStyleError
from ecommerce_visual.repositories.product.reader import strict_json


# Fixed initial comparison fields. Product facts and detailed measurement bases remain
# owned by the existing PC02 and visual-specification candidate contracts.
FIELDS = MappingProxyType({
    "scene.object_count": ("count", "integer"),
    "scene.identity_marker_count": ("count", "integer"),
    "lighting.color_temperature": ("K", "number"),
    "lighting.key_light_direction": (None, "text"),
    "composition.aspect_ratio": (None, "text"),
    "composition.subject_position": (None, "text"),
    "character.pose": (None, "text"),
    "copy.base_text": (None, "bool"),
})


class RuleConflictError(ValueError):
    pass


@dataclass(frozen=True)
class RuleAssertion:
    rule_id: str
    source_sha256: str
    field: str
    operator: str
    values: tuple
    unit: str | None = None


def _typed(value, kind):
    if kind == "integer":
        return type(value) is int and value >= 0
    if kind == "number":
        return type(value) in (int, float) and isfinite(value) and value > 0
    if kind == "bool":
        return type(value) is bool
    return type(value) is str and bool(value.strip()) and value == value.strip()


def _validate(claim):
    if type(claim) is not RuleAssertion or claim.field not in FIELDS:
        raise RuleConflictError("Unsupported rule comparison field")
    unit, kind = FIELDS[claim.field]
    numeric = kind in ("integer", "number")
    operators = ("eq", "min", "max") if numeric else ("eq", "one_of", "not_one_of")
    if (claim.unit != unit or claim.operator not in operators or type(claim.values) is not tuple
            or not claim.values or (claim.operator in ("eq","min","max") and len(claim.values)!=1)
            or not all(_typed(v, kind) for v in claim.values)):
        raise RuleConflictError("Invalid rule value, operator or unit")


def _incompatible(field, claims):
    kind = FIELDS[field][1]
    if kind in ("integer", "number"):
        lower = [c.values[0] for c in claims if c.operator in ("eq","min")]
        upper = [c.values[0] for c in claims if c.operator in ("eq","max")]
        return bool(lower and upper and max(lower) > min(upper))
    allowed = [{False,True}] if kind=="bool" else []
    allowed.extend(set(c.values) for c in claims if c.operator in ("eq","one_of"))
    excluded = set().union(*(set(c.values) for c in claims if c.operator=="not_one_of"))
    return bool(allowed and not set.intersection(*allowed)-excluded)


def compare_visual_rule_fields(*, repository, catalog_ref, work_order, assertions=(),
                               assertion_work_order=None, proposed=None, scene_mode=None, scene_binding=None,
                               visual_evidence=None, parameter_plan=None, style_plan=None,
                               carousel_scope=None, template_copy_slots=None, main_scene_scope=None):
    """Compare visual rules before PC03; no dependency on the admission result."""
    order = _validated_context(work_order)
    rows = repository.read(catalog_ref,line=order["production_line"],product_id=order["product_id"])
    sources = {row.reference.rule_id: row for row in rows}
    claims, issues, blockers = [], [], []
    if proposed is not None and type(proposed) is not dict:
        raise RuleConflictError("Expected explicit proposal fields")
    proposed = None if proposed is None else dict(proposed)
    assertions = tuple(assertions)
    if assertions and assertion_work_order != order:
        raise RuleConflictError("Assertions belong to another order")
    if not rows:
        blockers.append("VISUAL_RULES_MISSING")
    for claim in assertions:
        _validate(claim)
        row = sources.get(claim.rule_id)
        if row is None or row.sha256 != claim.source_sha256:
            raise RuleConflictError("Assertion references another, missing or changed rule")
        claims.append(claim)

    # This migrated V1 rule already contains exact numeric definitions. Read those
    # values directly instead of recoding the numbers or inferring text meanings.
    scene = sources.get("V1-SCENE")
    scene_report = None
    coverage_blockers = []
    if scene is not None:
        rules = strict_json(scene.raw)["rules"]
        try:
            scene_report = check_scene_inventory(work_order=order, scene_mode=scene_mode,
                scene_binding=scene_binding, rule=rules, rule_sha256=scene.sha256)
            counts = scene_report["proposed_counts"]
            mismatches = {field: {"declared": proposed[field], "inventory": count}
                          for field, count in counts.items() if proposed is not None and field in proposed
                          and (type(proposed[field]) is not int or proposed[field] != count)}
            if mismatches:
                reason = "SCENE_DECLARED_COUNT_MISMATCH"
                scene_report.update(status="BLOCKED", reason=reason, count_mismatches=mismatches)
                blockers.append(reason)
                coverage_blockers.append(reason)
                issues.extend(dict(field=field, reason=reason, **values) for field, values in mismatches.items())
            if counts:
                proposed = dict(proposed or {}, **counts)
        except SceneInventoryError as error:
            scene_report = dict(work_order=order, rule_id="V1-SCENE", source_sha256=scene.sha256,
                                status="BLOCKED", reason=error.code)
            coverage_blockers.append(error.code)
            # The older numeric-only API can still report its numeric comparison.
            # A supplied but invalid inventory is an explicit preflight failure.
            if scene_binding is not None:
                blockers.append(error.code)
        exempt = rules["applicability"]["not_applicable"]
        if scene_mode == "SCENE":
            claims.extend((
                RuleAssertion("V1-SCENE",scene.sha256,"scene.object_count","max",(rules["max_scene_objects"],),"count"),
                RuleAssertion("V1-SCENE",scene.sha256,"scene.identity_marker_count","min",(rules["min_identity_markers"],),"count"),
            ))
            if proposed is None or not {"scene.object_count","scene.identity_marker_count"} <= proposed.keys():
                blockers.append("SCENE_COUNTS_REQUIRED")
        elif scene_mode not in exempt:
            blockers.append("SCENE_APPLICABILITY_UNKNOWN")
        elif (proposed and any(field.startswith("scene.") for field in proposed)
              or any(claim.field.startswith("scene.") for claim in claims)):
            issues.append(dict(field="scene",reason="SCENE_APPLICABILITY_CONFLICT",rule_ids=["V1-SCENE"]))
    elif scene_binding is not None or scene_mode is not None:
        coverage_blockers.append("SCENE_RULE_SOURCE_MISSING")
    if proposed is not None:
        for field,value in proposed.items():
            if field not in FIELDS:
                raise RuleConflictError("Unsupported proposal field")
            claim = RuleAssertion("WORK_ORDER_PROPOSAL",catalog_ref.sha256,field,"eq",(value,),FIELDS[field][0])
            _validate(claim)
            claims.append(claim)
        if scene_mode == "SCENE" and {"scene.object_count","scene.identity_marker_count"} <= proposed.keys():
            if proposed["scene.identity_marker_count"] > proposed["scene.object_count"]:
                issues.append(dict(field="scene.identity_marker_count", reason="MARKERS_EXCEED_SCENE_OBJECTS",
                                   rule_ids=["V1-SCENE","WORK_ORDER_PROPOSAL"]))

    groups = {}
    for claim in claims:
        _validate(claim)
        groups.setdefault(claim.field,[]).append(claim)
    for field, group in sorted(groups.items()):
        if _incompatible(field,group):
            issues.append(dict(field=field,reason="INCOMPATIBLE_ASSERTIONS",
                               assertions=[asdict(c) for c in group]))

    mapped = {c.rule_id for c in claims}
    documents = {row.reference.rule_id for row in rows if row.reference.kind == "RULE_DOCUMENT_REFERENCE"}
    # These documents are candidate drafts, and an assertion does not establish complete
    # coverage of its document. Preserve the pending state for all document sources.
    pending = sorted(documents)
    if pending:
        blockers.append("VISUAL_DOCUMENT_REVIEW_REQUIRED")
    parameter_report, style_report = None, None
    if visual_evidence is not None:
        for rule_id, plan in (("V1-VISUAL", parameter_plan), ("V1-STYLE", style_plan)):
            source = sources.get(rule_id)
            if source is None:
                coverage_blockers.append("VISUAL_RULE_SOURCE_MISSING:" + rule_id)
                continue
            try:
                if rule_id == "V1-VISUAL":
                    checked = check_visual_parameters(work_order=order, visual=visual_evidence,
                        parameter_plan=plan, proposed=proposed or {}, rule_sha256=source.sha256)
                else:
                    checked = check_visual_style(work_order=order, visual=visual_evidence,
                        style_plan=plan, parameter_report=parameter_report, rule_sha256=source.sha256)
            except (VisualParameterError, VisualStyleError, OSError) as error:
                reason = str(error) if not isinstance(error, OSError) else "VISUAL_RULE_DEPENDENCY_UNAVAILABLE"
                checked = dict(work_order=order, rule_id=rule_id, source_sha256=source.sha256,
                               status="BLOCKED", blockers=[reason], generation_authorized=False)
            coverage_blockers.extend(checked["blockers"])
            if rule_id == "V1-VISUAL":
                parameter_report = checked
            else:
                style_report = checked
            if checked["status"] in ("CANDIDATE_PARAMETER_CHECKED", "CANDIDATE_STYLE_MATCHED"):
                mapped.add(rule_id)
    carousel_checks = None
    main_scene = order["production_line"] == "MAIN" and main_scene_scope is not None
    if (order["production_line"] == "CAROUSEL" or main_scene) and visual_evidence is not None:
        carousel_checks = check_carousel_rules(scope=main_scene_scope if main_scene else carousel_scope, sources=sources,
            scene=scene_report, roles=visual_evidence["roles"], proposed=proposed or {},
            template_slots=template_copy_slots)
        if main_scene:
            for verdict in carousel_checks.values():
                verdict["pending"] = [code.replace("CAROUSEL_", "MAIN_", 1) for code in verdict["pending"]]
        mapped.update(rule for rule, result in carousel_checks.items() if result["status"] == "PARTIAL")
        coverage_blockers.extend(reason for result in carousel_checks.values() if result["status"] == "BLOCKED"
                                 for reason in result["pending"])
    coverage = build_rule_coverage(work_order=order, catalog_sha256=catalog_ref.sha256,
                                   sources=sources, scene_check=scene_report,
                                   parameter_check=parameter_report, style_check=style_report,
                                   carousel_checks=carousel_checks)
    if coverage["execution_status"] != "COMPLETE":
        coverage_blockers.append("VISUAL_RULE_EXECUTION_INCOMPLETE")
    return dict(work_order=order,catalog_sha256=catalog_ref.sha256,
                comparison_status="CONFLICT" if issues else "NO_CONFLICT_IN_COMPARED_FIELDS",
                issues=issues,compared_fields=sorted(groups),
                unmapped_rule_ids=sorted(documents-mapped),pending_document_review=pending,
                scene_inventory=scene_report, rule_coverage=coverage,
                parameter_review=parameter_report, style_review=style_report,
                coverage_blockers=list(dict.fromkeys(coverage_blockers)),
                blockers=list(dict.fromkeys(blockers)),generation_authorized=False)


def check_visual_rule_conflicts(*, repository, catalog_ref, work_order, assertions=(),
                                assertion_work_order=None, proposed=None, scene_mode=None, pc03_result=None):
    """Retain the existing post-PC03 diagnostic contract for legacy callers."""
    result = compare_visual_rule_fields(repository=repository, catalog_ref=catalog_ref,
        work_order=work_order, assertions=assertions, assertion_work_order=assertion_work_order,
        proposed=proposed, scene_mode=scene_mode)
    blockers = result["blockers"]
    # Preserve the historical ordering: field errors, PC03 evidence, document review.
    document_pending = "VISUAL_DOCUMENT_REVIEW_REQUIRED" in blockers
    blockers = [reason for reason in blockers if reason != "VISUAL_DOCUMENT_REVIEW_REQUIRED"]
    if pc03_result is None:
        blockers.append("PC03_EVIDENCE_REQUIRED")
    else:
        if pc03_result.get("checked_work_order") != result["work_order"]:
            raise RuleConflictError("PC03 evidence belongs to another order")
        if pc03_result.get("constraint_handoff_ready") is not True:
            blockers.extend(pc03_result.get("constraint_block_reasons") or ["PC03_BLOCKED"])
        if pc03_result.get("generation_authorized") is not True:
            blockers.extend(pc03_result.get("submission_block_reasons") or ["PC03_GENERATION_NOT_AUTHORIZED"])
    if document_pending:
        blockers.append("VISUAL_DOCUMENT_REVIEW_REQUIRED")
    return dict(result, blockers=list(dict.fromkeys(blockers)))
