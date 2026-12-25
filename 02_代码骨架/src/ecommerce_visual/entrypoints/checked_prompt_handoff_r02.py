"""Checked Prompt entry using the current visual-rule comparison before compilation."""
from ecommerce_visual.entrypoints.checked_prompt_handoff import _request_reasons
from ecommerce_visual.entrypoints.sku_prompt_contract import compile_profile_request, sku_prompt_binding_reasons
from ecommerce_visual.entrypoints.product_pc03 import ProductConstraintHandoff
from ecommerce_visual.entrypoints.visual_constraint_review_r02 import review_visual_constraints
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical
from ecommerce_visual.product_constraints.visual_prompt_bridge import build_visual_prompt_handoff, checked_visual_request_reasons
from ecommerce_visual.product_constraints.carousel_wearing_facts import wearing_photo_reasons, wearing_prompt_reasons


VERSION = "checked-prompt-handoff/2-candidate"


def compile_checked_prompt(*, catalogs, task_context, visual_requirements, image_set_id=None,
                           product_review_pins=frozenset(), task_type, review_ref, proposal,
                           expected_source_digest, expected_proposal_digest, variations=None,
                           compiler_request=None, expected_request_digest=None, expected_content_binding=None,
                           legacy_review_sources=frozenset(), visual_rule_plan=None):
    """Re-read the existing product gate, visual rule results and exact compiler input."""
    context = strict_json(canonical(task_context))
    product_context = {key: context[key] for key in ("product_id", "sku_id", "production_line", "task_id", "run_id")}
    path, pin = catalogs["product"]
    product = ProductConstraintHandoff(product_review_pins, legacy_review_sources).evaluate(
        config_path=path, config_sha256=pin, product_id=context["product_id"], sku_id=context["sku_id"],
        task_context=product_context, task_type=task_type, review_ref=review_ref, proposal=proposal,
        expected_source_digest=expected_source_digest, expected_proposal_digest=expected_proposal_digest,
        variations=variations, expected_content_binding=expected_content_binding)
    visual = review_visual_constraints(catalogs=catalogs, task_context=context, requirements=visual_requirements,
                                      image_set_id=image_set_id, visual_rule_plan=visual_rule_plan)
    reasons = list(product["handoff_block_reasons"])
    reasons.extend(wearing_photo_reasons(task_type, visual, visual_rule_plan))
    if not visual["all_requested_references_matched"]:
        reasons.append("PROMPT_VISUAL_REFERENCE_MISSING")
    if visual["pending_use"]:
        reasons.append("PROMPT_VISUAL_USE_PENDING")
    if not visual["visual_constraints_ready"]:
        reasons.append("PROMPT_VISUAL_RULES_NOT_READY")
        reasons.extend(visual["visual_rule_report"]["blockers"])
    if product["upstream"]["pc01"]["public_query_snapshot"] != visual["product_evidence"]["repository_snapshot_id"]:
        reasons.append("PROMPT_PRODUCT_SNAPSHOT_MISMATCH")
    if expected_content_binding is not None and visual.get("content_binding") != product.get("content_binding"):
        reasons.append("PROMPT_PRODUCT_CONTENT_MISMATCH")
    request = strict_json(canonical(compiler_request)) if compiler_request is not None else None
    reasons.extend(wearing_prompt_reasons(task_type, request, visual_rule_plan))
    reasons.extend(_request_reasons(request, context, visual, expected_request_digest))
    reasons.extend(sku_prompt_binding_reasons(request, context, visual, product["upstream"]))
    visual_handoff = build_visual_prompt_handoff(visual)
    reasons.extend(checked_visual_request_reasons(request, visual_handoff))
    result = None if reasons else compile_profile_request(request)
    if result is not None and result["compile_status"] != "PASS":
        reasons.extend(error["code"] for error in result.get("validation_errors", []))
        if not reasons:
            reasons.append("PROMPT_COMPILER_NOT_PASSED")
    return dict(version=VERSION, task_context=context, product_constraints=product, visual_constraints=visual,
                content_binding=product["content_binding"], block_reasons=list(dict.fromkeys(reasons)),
                compiler_called=result is not None, compiler_result=result,
                visual_prompt_handoff=visual_handoff,
                generation_authorized=False, production_ready=False)
