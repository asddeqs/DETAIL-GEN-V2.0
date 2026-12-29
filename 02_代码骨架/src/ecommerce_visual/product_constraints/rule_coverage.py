"""Rule inventory and evidence closure adapted from rule_consumption.consume.

Only results produced by current checkers are used to construct coverage. A
closed inventory does not mean that every registered rule has been executed.
"""
from ecommerce_visual.repositories.product.sku_source import digest


class RuleCoverageError(ValueError):
    pass


def _require(condition, code):
    if not condition:
        raise RuleCoverageError(code)


def build_rule_coverage(*, work_order, catalog_sha256, sources, scene_check, parameter_check=None,
                        style_check=None, carousel_checks=None):
    """Account for all applicable documents from the independently read catalog."""
    rule_rows = []
    for rule_id, source in sorted(sources.items()):
        if source.reference.kind != "RULE_DOCUMENT_REFERENCE":
            continue
        row = dict(rule_id=rule_id, source_sha256=source.sha256,
                   status="NOT_IMPLEMENTED", checks=[], pending=["EXECUTABLE_RULE_CHECK_REQUIRED"])
        if carousel_checks and rule_id in carousel_checks:
            row.update(carousel_checks[rule_id])
        elif rule_id == "V1-SCENE":
            _require(scene_check is not None and scene_check.get("work_order") == work_order
                     and scene_check.get("rule_id") == rule_id and scene_check.get("source_sha256") == source.sha256,
                     "RULE_COVERAGE_SCENE_BINDING_MISMATCH")
            status = scene_check["status"]
            if status in ("INVENTORY_PASS", "NOT_APPLICABLE_WITH_REASON"):
                _require(type(scene_check.get("scene_binding")) is dict
                         and digest(scene_check["scene_binding"]) == scene_check.get("scene_binding_sha256"),
                         "RULE_COVERAGE_SCENE_EVIDENCE_CHANGED")
            if status == "INVENTORY_PASS":
                row.update(status="PARTIAL", checks=["SCENE_APPLICATION", "OBJECT_INVENTORY", "OBJECT_LIMIT",
                           "MARKER_MEMBERSHIP", "MARKER_MINIMUM"],
                           pending=["SCENE_SEMANTIC_CONSISTENCY"],
                           post_image_checks=["SCENE_FINAL_IMAGE_QA"])
            elif status == "NOT_APPLICABLE_WITH_REASON":
                row.update(status="NOT_APPLICABLE_WITH_REASON", checks=["SCENE_APPLICATION", "EMPTY_INVENTORY"],
                           pending=["SCENE_APPLICABILITY_EVIDENCE_REVIEW"])
            else:
                row.update(status="BLOCKED", pending=[scene_check.get("reason", "SCENE_INVENTORY_REQUIRED")])
            row["check_sha256"] = digest(scene_check)
        elif rule_id in ("V1-VISUAL", "V1-STYLE"):
            checked = parameter_check if rule_id == "V1-VISUAL" else style_check
            if checked is not None:
                _require(checked.get("work_order") == work_order and checked.get("rule_id") == rule_id
                         and checked.get("source_sha256") == source.sha256,
                         "RULE_COVERAGE_VISUAL_BINDING_MISMATCH")
                if checked["status"] == "CANDIDATE_PARAMETER_CHECKED":
                    _require(digest(checked["parameter_plan"]) == checked["parameter_plan_sha256"],
                             "RULE_COVERAGE_PARAMETER_EVIDENCE_CHANGED")
                    row.update(status="PARTIAL", checks=["PARAMETER_SCHEMA", "PROFILE_REQUIRED_FIELDS", "PARAMETER_SCOPE"],
                               pending=["VISUAL_PROFILE_REVIEW_REQUIRED", "VISUAL_PARAMETER_SEMANTIC_COVERAGE"],
                               post_image_checks=["VISUAL_FINAL_IMAGE_QA"])
                elif checked["status"] == "CANDIDATE_STYLE_MATCHED":
                    _require(digest(checked["style_plan"]) == checked["style_plan_sha256"],
                             "RULE_COVERAGE_STYLE_EVIDENCE_CHANGED")
                    row.update(status="PARTIAL", checks=["STYLE_REFERENCE", "STYLE_USE", "STYLE_SCOPE"],
                               pending=list(checked["pending"]))
                else:
                    row.update(status="BLOCKED", pending=list(checked["blockers"]))
                row["check_sha256"] = digest(checked)
        rule_rows.append(row)
    incomplete = [row["rule_id"] for row in rule_rows if row["pending"]]
    execution_status = "BLOCKED" if not rule_rows else ("INCOMPLETE" if incomplete else "COMPLETE")
    report = dict(work_order=work_order, catalog_sha256=catalog_sha256,
                  inventory_status="CLOSED" if rule_rows else "EMPTY",
                  execution_status=execution_status, rules=rule_rows,
                  unimplemented_rule_ids=[row["rule_id"] for row in rule_rows if row["status"] == "NOT_IMPLEMENTED"],
                  incomplete_rule_ids=incomplete,
                  generation_authorized=False)
    return dict(report, coverage_sha256=digest(report))


def verify_rule_coverage(report, *, work_order, catalog_sha256, sources, scene_check, parameter_check=None,
                         style_check=None, carousel_checks=None):
    """Rebuild from the live source inventory and independently executed check."""
    _require(type(report) is dict and report.get("work_order") == work_order
             and report.get("catalog_sha256") == catalog_sha256, "RULE_COVERAGE_ORDER_MISMATCH")
    expected = build_rule_coverage(work_order=work_order, catalog_sha256=catalog_sha256,
                                   sources=sources, scene_check=scene_check,
                                   parameter_check=parameter_check, style_check=style_check,
                                   carousel_checks=carousel_checks)
    rows = report.get("rules")
    _require(type(rows) is list and all(type(row) is dict and type(row.get("rule_id")) is str for row in rows),
             "RULE_COVERAGE_INVENTORY_INVALID")
    ids = [row["rule_id"] for row in rows]
    _require(len(ids) == len(set(ids)), "RULE_COVERAGE_DUPLICATE_ID")
    expected_rows = {row["rule_id"]: row for row in expected["rules"]}
    _require(set(ids) == set(expected_rows), "RULE_COVERAGE_INVENTORY_MISMATCH")
    _require(all(row.get("source_sha256") == expected_rows[row["rule_id"]]["source_sha256"] for row in rows),
             "RULE_COVERAGE_SOURCE_MISMATCH")
    _require(report == expected, "RULE_COVERAGE_RESULT_MISMATCH")
    return expected
