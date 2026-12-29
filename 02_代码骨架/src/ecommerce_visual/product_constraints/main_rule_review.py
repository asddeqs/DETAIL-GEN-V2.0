"""Bind independent MAIN rule review to the exact checked work order and plan."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.product_constraints.rule_coverage import RuleCoverageError
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import digest


VERSION = "main-visual-rule-review/1-candidate"
CAROUSEL_VERSION = "carousel-visual-rule-review/1-candidate"
SKU_VERSION = "sku-visual-rule-review/1-candidate"
_NON_REVIEWABLE = {"STYLE_CURRENT_USE_PENDING", "EXECUTABLE_RULE_CHECK_REQUIRED",
                   "CAROUSEL_COPY_CONFIRMATION_REQUIRED", "MAIN_COPY_CONFIRMATION_REQUIRED"}
COPY_FIELDS = {"copy_content", "headline", "subheadline", "layer_requirements"}


def _seal(coverage):
    coverage["coverage_sha256"] = digest({key: value for key, value in coverage.items()
                                         if key != "coverage_sha256"})


def apply_product_only_scope(scope, visual, rules):
    """Check the explicit product-only scope and identify the human review tasks."""
    coverage = rules["rule_coverage"]
    scene = rules["scene_inventory"]
    copy = scope.get("copy") if type(scope) is dict else None
    if (type(copy) is not dict or set(copy) != COPY_FIELDS
            or any(type(value) is not str or not value.strip() for value in copy.values())
            or copy["layer_requirements"] != "底图不绘制营销文字，使用独立文字层"
            or scope != {"mode": "PRODUCT_ONLY", "copy": copy}
            or scene is None or scene["status"] != "NOT_APPLICABLE_WITH_REASON"
            or {"CHARACTER", "ACTION", "SCENE"} & visual["roles"].keys()
            or "character.pose" in rules["compared_fields"]):
        raise RuleCoverageError("MAIN_PRODUCT_ONLY_SCOPE_INVALID")
    updated = deepcopy(rules)
    report = updated["rule_coverage"]
    for row in report["rules"]:
        rule = row["rule_id"]
        if rule in ("V1-PERSON", "V1-SKIN"):
            row.update(status="NOT_APPLICABLE_WITH_REASON",
                       checks=["PRODUCT_ONLY_SCOPE", "NO_PERSON_OR_ACTION_REFERENCE"],
                       pending=[], reason="Product-only studio frame, no people or visible skin")
        elif rule == "V1-COPY":
            row.update(status="PARTIAL", checks=["COPY_FIELDS", "SEPARATE_TEXT_LAYER"],
                       pending=["COPY_CONTENT_REVIEW_REQUIRED"])
        elif rule == "V1-NEGATIVE":
            row.update(status="PARTIAL", checks=["PRODUCT_ONLY_SCOPE"],
                       pending=["PRODUCT_ONLY_NEGATIVE_REVIEW_REQUIRED"])
    report["unimplemented_rule_ids"] = [row["rule_id"] for row in report["rules"]
                                        if row["status"] == "NOT_IMPLEMENTED"]
    report["incomplete_rule_ids"] = [row["rule_id"] for row in report["rules"] if row["pending"]]
    updated["pending_document_review"] = [rule for rule in updated["pending_document_review"]
                                          if rule in report["incomplete_rule_ids"]]
    updated["main_product_only_scope"] = deepcopy(scope)
    _seal(report)
    return updated


def review_binding(order, plan, visual, rules):
    coverage = rules["rule_coverage"]
    return dict(work_order=order, plan_sha256=digest(plan), coverage_sha256=coverage["coverage_sha256"],
                selection_sha256=digest(dict(content_binding=visual["content_binding"],
                                             roles=visual["roles"], requirements=visual["requirements_digest"])))


def apply_sku_product_only_scope(order, visual, rules):
    """Classify rule checks for a verified local SKU panel with no person or scene."""
    from ecommerce_visual.entrypoints.sku_prompt_contract import is_product_only_sku

    template = visual.get("roles", {}).get("TEMPLATE", {}).get("evidence", {})
    scene = rules.get("scene_inventory")
    if not (is_product_only_sku(order, visual) and template.get("local_sku_render_authorized") is True
            and not visual["pending_use"] and not visual["role_blockers"]
            and scene is not None and scene["status"] == "NOT_APPLICABLE_WITH_REASON"):
        raise RuleCoverageError("SKU_PRODUCT_ONLY_SCOPE_INVALID")
    updated = deepcopy(rules)
    coverage = updated["rule_coverage"]
    for row in coverage["rules"]:
        rule = row["rule_id"]
        if rule in ("V1-PERSON", "V1-SKIN"):
            row.update(status="NOT_APPLICABLE_WITH_REASON", checks=["PRODUCT_ONLY_TEMPLATE", "NO_PERSON_ASSET"],
                       pending=[], reason="Local SKU panel isolates the product and has no person or skin layer")
        elif rule == "V1-COPY":
            row.update(status="PARTIAL", checks=["SKU_TEMPLATE_AND_QUANTITY_BOUND"],
                       pending=["SKU_COPY_FACT_REVIEW_REQUIRED"])
        elif rule == "V1-NEGATIVE":
            row.update(status="PARTIAL", checks=["LOCAL_SKU_PRODUCT_ONLY_SCOPE"],
                       pending=["SKU_NEGATIVE_RULE_REVIEW_REQUIRED"])
    coverage["unimplemented_rule_ids"] = [row["rule_id"] for row in coverage["rules"]
                                         if row["status"] == "NOT_IMPLEMENTED"]
    coverage["incomplete_rule_ids"] = [row["rule_id"] for row in coverage["rules"] if row["pending"]]
    updated["pending_document_review"] = [key for key in updated["pending_document_review"]
                                          if key in coverage["incomplete_rule_ids"]]
    _seal(coverage)
    return updated


def apply_main_rule_review(*, pin, order, plan, visual, rules):
    """Close human-review items only. Missing checkers and asset grants stay blocked."""
    return _apply_rule_review(pin=pin, order=order, plan=plan, visual=visual, rules=rules, line="MAIN", version=VERSION)


def apply_carousel_rule_review(*, pin, order, plan, visual, rules):
    return _apply_rule_review(pin=pin, order=order, plan=plan, visual=visual, rules=rules,
                              line="CAROUSEL", version=CAROUSEL_VERSION)


def apply_sku_rule_review(*, pin, order, plan, visual, rules):
    return _apply_rule_review(pin=pin, order=order, plan=plan, visual=visual, rules=rules,
                              line="SKU", version=SKU_VERSION)


def _apply_rule_review(*, pin, order, plan, visual, rules, line, version):
    error = line + "_RULE_REVIEW_"
    raw = Path(pin[0]).read_bytes()
    if sha256(raw).hexdigest() != pin[1]:
        raise RuleCoverageError(error + "SOURCE_CHANGED")
    review = strict_json(raw)
    coverage = rules["rule_coverage"]
    rows = coverage["rules"]
    if (type(review) is not dict or set(review) != {"version", "decision", "binding", "findings"}
            or order["production_line"] != line or review["version"] != version or review["decision"] != "APPROVED"
            or review["binding"] != review_binding(order, plan, visual, rules)
            or type(review["findings"]) is not dict):
        raise RuleCoverageError(error + "BINDING_INVALID")
    pending = {
        row["rule_id"]: set(row["pending"]) - _NON_REVIEWABLE for row in rows if row["status"] != "BLOCKED"
    }
    for rule_id, findings in review["findings"].items():
        if (rule_id not in pending or type(findings) is not dict or not findings
                or not set(findings) <= pending[rule_id]
                or any(type(value) is not str or not value.strip() for value in findings.values())):
            raise RuleCoverageError(error + "FINDING_INVALID")

    updated = deepcopy(rules)
    report = updated["rule_coverage"]
    for row in report["rules"]:
        findings = review["findings"].get(row["rule_id"], {})
        if findings:
            row["pending"] = [reason for reason in row["pending"] if reason not in findings]
            row["reviewed_checks"] = findings
            if not row["pending"] and row["status"] == "PARTIAL":
                row["status"] = "COMPLETE_WITH_REVIEW"
    report["incomplete_rule_ids"] = [row["rule_id"] for row in report["rules"] if row["pending"]]
    if rows and not report["incomplete_rule_ids"]:
        report["execution_status"] = "COMPLETE"
        updated["coverage_blockers"] = [code for code in updated["coverage_blockers"]
                                         if code != "VISUAL_RULE_EXECUTION_INCOMPLETE"]
    report["review_sha256"] = pin[1]
    report["coverage_sha256"] = digest({key: value for key, value in report.items() if key != "coverage_sha256"})
    still_pending = set(report["incomplete_rule_ids"])
    updated["pending_document_review"] = [rule for rule in updated["pending_document_review"] if rule in still_pending]
    if not updated["pending_document_review"]:
        updated["blockers"] = [code for code in updated["blockers"] if code != "VISUAL_DOCUMENT_REVIEW_REQUIRED"]
    return updated
