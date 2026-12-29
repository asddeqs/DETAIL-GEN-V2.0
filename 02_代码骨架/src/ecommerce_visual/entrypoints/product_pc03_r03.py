"""PC03 step 2: live visual reference and task-scope review following product identity."""
from dataclasses import dataclass
from ecommerce_visual.product_constraints.legacy_review_compat import LegacyReviewBinding
from ecommerce_visual.product_constraints.carousel_wearing_facts import wearing_photo_reasons

from ecommerce_visual.entrypoints.product_pc03_r02 import ProductIdentityCheck, _require, _validated_context
from ecommerce_visual.entrypoints.visual_constraint_review_r02 import review_visual_constraints
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "product-pc03/3-visual-candidate"


def _visual_binding_reasons(result, checked_identity, plan):
    """Check the same work order, selected role set and live product source."""
    context = checked_identity["checked_work_order"]
    reasons = []
    if result["task_context"] != context or result["requirements_digest"] != digest(plan["requirements"]):
        reasons.append("PC03_VISUAL_PLAN_BINDING_MISMATCH")
    if result["product_evidence"]["repository_snapshot_id"] != checked_identity["upstream"]["pc01"]["public_query_snapshot"]:
        reasons.append("PC03_VISUAL_PRODUCT_SNAPSHOT_MISMATCH")
    if checked_identity.get("binding_mode") == "CONTENT" and result.get("content_binding") != checked_identity.get("content_binding"):
        reasons.append("PC03_VISUAL_PRODUCT_CONTENT_MISMATCH")
    for role, row in result["roles"].items():
        expected = dict(context, image_set_id=plan["image_set_id"]) if role == "CHARACTER" else context
        if row["role"] != role or row["requested_context"] != expected:
            reasons.append("PC03_VISUAL_ROLE_BINDING_MISMATCH:" + role)
    if not result["all_requested_references_matched"] or set(result["roles"]) != set(plan["requirements"]):
        reasons.append("PC03_VISUAL_REFERENCE_MISSING")
    return reasons


@dataclass(frozen=True)
class ProductVisualCheck:
    """Step-two candidate; freshly validate identity and the independent visual plan."""
    review_pins: frozenset[SourceRef] = frozenset()
    legacy_review_sources: frozenset[LegacyReviewBinding] = frozenset()

    def __post_init__(self):
        ProductIdentityCheck(self.review_pins, self.legacy_review_sources)

    def evaluate(self, *, catalogs, work_order, task_context, expected_specification, task_type,
                 review_ref, proposal, expected_source_digest, expected_proposal_digest,
                 work_order_visual_plan, prepared_visual_plan, variations=None, expected_content_binding=None,
                 visual_rule_plan=None):
        order = _validated_context(work_order)
        context = _validated_context(task_context)
        _require(order == context, "PC03_WORK_ORDER_MISMATCH", "Prepared task differs from the independent work order")
        plan = strict_json(canonical(work_order_visual_plan))
        prepared = strict_json(canonical(prepared_visual_plan))
        _require(set(plan) == {"requirements", "image_set_id"} and type(plan["requirements"]) is dict,
                 "PC03_VISUAL_PLAN_INVALID", "Explicit role requirements and image-set identity required")
        _require(plan == prepared, "PC03_VISUAL_PLAN_MISMATCH", "Prepared visual requirements differ from work-order plan")
        path, pin = catalogs["product"]
        identity = ProductIdentityCheck(self.review_pins, self.legacy_review_sources).evaluate(config_path=path, config_sha256=pin,
            work_order=order, task_context=context, expected_specification=expected_specification,
            task_type=task_type, review_ref=review_ref, proposal=proposal, expected_source_digest=expected_source_digest,
            expected_proposal_digest=expected_proposal_digest, variations=variations, expected_content_binding=expected_content_binding)
        visual = None
        binding_reasons = ["PC03_PRODUCT_IDENTITY_BLOCKED"]
        use_reasons = []
        if identity["identity_ready"]:
            visual = review_visual_constraints(catalogs=catalogs, task_context=context,
                requirements=plan["requirements"], image_set_id=plan["image_set_id"],
                visual_rule_plan=visual_rule_plan)
            binding_reasons = _visual_binding_reasons(visual, identity, plan)
            use_reasons.extend(wearing_photo_reasons(task_type, visual, visual_rule_plan))
            if visual["pending_use"]:
                use_reasons.append("PC03_VISUAL_USE_PENDING")
            if not visual["visual_constraints_ready"]:
                use_reasons.append("PC03_VISUAL_RULES_NOT_READY")
        reference_ready = not binding_reasons
        visual_ready = reference_ready and not use_reasons
        return dict(version=VERSION, mode="SYNTHETIC_TEST_ONLY", checked_work_order=order,
                    visual_plan_digest=digest(plan), product_identity=identity, visual=visual,
                    visual_reference_ready=reference_ready, visual_constraints_ready=visual_ready,
                    visual_block_reasons=binding_reasons + use_reasons,
                    prior_steps_ready=identity["pc02_handoff_ready"] and visual_ready,
                    submission_authorized=False, generation_authorized=False, production_ready=False)


