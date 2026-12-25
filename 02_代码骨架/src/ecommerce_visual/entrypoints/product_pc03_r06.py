"""Expose the live visual checks at PC03 admission, preserving the R05 gates."""
from ecommerce_visual.entrypoints.product_pc03_r05 import ProductGenerationCheck as PreviousCheck
from ecommerce_visual.product_constraints.pc03_manifest_adapter import record_pc03_manifest
from ecommerce_visual.product_constraints.visual_prompt_bridge import build_visual_prompt_handoff, checked_visual_request_reasons
from ecommerce_visual.product_constraints.carousel_wearing_facts import wearing_prompt_reasons


VERSION = "product-pc03/6-dynamic-visual-candidate"


def _visual_checks(visual):
    rules = visual.get("visual_rule_report") if visual else None
    if rules is None:
        return [dict(check=name, status="NOT_VERIFIED", reasons=["VISUAL_EVIDENCE_UNAVAILABLE"])
                for name in ("SCENE_INVENTORY", "VISUAL_PARAMETERS", "STYLE_REFERENCE", "RULE_COVERAGE", "RULE_REVIEW", "ASSET_USE")]

    def row(name, ready, evidence, reasons):
        return dict(check=name, status="PASS" if ready else "BLOCKED", reasons=[] if ready else reasons,
                    evidence=evidence)

    scene = rules.get("scene_inventory")
    parameters = rules.get("parameter_review")
    style = rules.get("style_review")
    coverage = rules.get("rule_coverage")
    pending = rules.get("pending_document_review", [])
    asset_pending = visual.get("pending_use", {})
    return [
        row("SCENE_INVENTORY", rules.get("scene_inventory_ready") is True, scene,
            [scene.get("reason", "SCENE_INVENTORY_BLOCKED")] if scene else ["SCENE_INVENTORY_REQUIRED"]),
        row("VISUAL_PARAMETERS", rules.get("parameter_checks_ready") is True, parameters,
            (parameters or {}).get("blockers") or ["VISUAL_PARAMETER_CHECK_REQUIRED"]),
        row("STYLE_REFERENCE", rules.get("style_reference_ready") is True, style,
            (style or {}).get("blockers") or ["STYLE_REFERENCE_CHECK_REQUIRED"]),
        row("RULE_COVERAGE", coverage is not None and coverage.get("execution_status") == "COMPLETE", coverage,
            ["VISUAL_RULE_EXECUTION_INCOMPLETE"] if coverage else ["VISUAL_RULE_COVERAGE_NOT_VERIFIED"]),
        row("RULE_REVIEW", not pending and "VISUAL_DOCUMENT_REVIEW_REQUIRED" not in rules["blockers"]
            and coverage is not None, pending, ["VISUAL_DOCUMENT_REVIEW_REQUIRED"]),
        row("ASSET_USE", not asset_pending and visual.get("all_requested_references_matched") is True,
            asset_pending, ["PC03_VISUAL_USE_PENDING"] if asset_pending else ["PC03_VISUAL_REFERENCE_UNAVAILABLE"]),
    ]


class ProductGenerationCheck(PreviousCheck):
    """Run the unchanged upstream checks, then publish their detailed observations."""

    def evaluate(self, *, manifest_dir=None, **step_three_arguments):
        result = super().evaluate(manifest_dir=None, **step_three_arguments)
        upstream = result["upstream"]
        visual = upstream["prior"]["visual"] if upstream is not None else None
        result["version"] = VERSION
        result["visual_checks"] = _visual_checks(visual)
        handoff = build_visual_prompt_handoff(visual)
        result["visual_prompt_handoff"] = handoff
        prompt_reasons = []
        for key in ("reviewed_request", "prepared_request"):
            request = step_three_arguments.get(key)
            prompt_reasons.extend(checked_visual_request_reasons(request, handoff))
            prompt_reasons.extend(wearing_prompt_reasons(step_three_arguments["task_type"], request,
                                                        step_three_arguments.get("visual_rule_plan")))
        if prompt_reasons:
            gate = next(row for row in result["checks"] if row["gate"] == "PROMPT_CONSTRAINTS")
            gate.update(status="BLOCKED", reasons=list(dict.fromkeys(gate["reasons"] + prompt_reasons)))
            result["constraint_handoff_ready"] = False
            result["constraint_decision"] = "BLOCKED"
            result["constraint_block_reasons"] = list(dict.fromkeys(result["constraint_block_reasons"] + prompt_reasons))
        if visual is not None and visual.get("visual_rule_report") is not None:
            detail = visual["visual_rule_report"]["blockers"]
            gate = next(row for row in result["checks"] if row["gate"] == "VISUAL_CONSTRAINTS")
            gate["reasons"] = list(dict.fromkeys(gate["reasons"] + detail))
            result["constraint_block_reasons"] = list(dict.fromkeys(result["constraint_block_reasons"] + detail))

        if result["constraint_manifest"]["status"] == "CREATED":
            admission = {key: value for key, value in result.items() if key not in ("upstream", "constraint_manifest")}
            try:
                result["constraint_manifest"] = record_pc03_manifest(
                    admission, upstream, step_three_arguments, manifest_dir=manifest_dir)
            except (ValueError, OSError, TypeError, KeyError) as error:
                result["constraint_manifest"] = dict(status="NOT_CREATED", reason=getattr(error, "code", "PC03_MANIFEST_RECORD_FAILED"),
                                                     detail=str(error))
                result["constraint_handoff_ready"] = False
                result["constraint_decision"] = "BLOCKED"
                result["constraint_block_reasons"] = list(dict.fromkeys(
                    result["constraint_block_reasons"] + ["PC03_MANIFEST_RECORD_FAILED"]))
        return result
