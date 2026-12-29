"""PC03 candidate: live PC02 handoff verification, with submission disabled."""
from dataclasses import dataclass
from ecommerce_visual.product_constraints.legacy_review_compat import LegacyReviewBinding

from ecommerce_visual.entrypoints.product_pc02_r02 import ProductConstraintConnection
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "product-pc03/1-handoff-candidate"


def _binding_reasons(receipt, context, task_type, source_digest, proposal_digest, actual_proposal_digest):
    pc01, pc02 = receipt["pc01"], receipt["pc02"]
    reasons = []
    if (pc01["task_context"] != context or pc02["product_id"] != context["product_id"]
            or pc02["sku_id"] != context["sku_id"] or pc02["line"] != context["production_line"]
            or pc02["task_type"] != task_type
            or pc02["task_scope"] != {key: context[key] for key in ("task_id", "run_id")}):
        reasons.append("PC03_WORK_ORDER_MISMATCH")
    if not source_digest or pc01["source_digest"] != source_digest or pc02["source_digest"] != source_digest:
        reasons.append("PC03_SOURCE_BINDING_MISMATCH")
    if pc01["pc01_repository_snapshot"] != pc02["repository_snapshot_id"]:
        reasons.append("PC03_SNAPSHOT_MISMATCH")
    if not proposal_digest or proposal_digest != actual_proposal_digest:
        reasons.append("PC03_PROPOSAL_BINDING_MISMATCH")
    if pc02["overall_decision"] != "CONSTRAINT_REQUIREMENTS_MET":
        reasons.append("PC03_PC02_BLOCKED")
    if (not pc02["required_lock_ids"] or pc02["locks_without_result"] or pc02["block_reasons"]
            or [row["lock_id"] for row in pc02["lock_results"]] != pc02["required_lock_ids"]
            or any(row["decision"] != "LOCK_REQUIREMENTS_MET" for row in pc02["lock_results"])):
        reasons.append("PC03_CONSTRAINTS_INCOMPLETE")
    return reasons


@dataclass(frozen=True)
class ProductConstraintHandoff:
    """Review-host-owned pins. Re-evaluate through PC02 for each work order."""
    review_pins: frozenset[SourceRef] = frozenset()
    legacy_review_sources: frozenset[LegacyReviewBinding] = frozenset()

    def __post_init__(self):
        ProductConstraintConnection(self.review_pins, self.legacy_review_sources)

    def evaluate(self, *, config_path, config_sha256, product_id, sku_id=None, task_context,
                 task_type, review_ref, proposal, expected_source_digest, expected_proposal_digest,
                 variations=None, expected_content_binding=None):
        # Detach input once so the evaluated proposal and its digest cover identical data.
        proposal = strict_json(canonical(proposal))
        variations = strict_json(canonical(variations)) if variations is not None else None
        context = strict_json(canonical(task_context))
        claim_digest = digest(dict(proposal=proposal, variations=variations))
        result = ProductConstraintConnection(self.review_pins, self.legacy_review_sources).evaluate(
            config_path=config_path, config_sha256=config_sha256, product_id=product_id, sku_id=sku_id,
            task_context=context, task_type=task_type, review_ref=review_ref,
            proposal=proposal, variations=variations, expected_content_binding=expected_content_binding)
        # The legacy source digest is still needed for current-reader consistency.
        # With a portable order binding, compare business identity in PC01/PC02 instead.
        local_digest = result["pc01"]["source_digest"] if expected_content_binding is not None else expected_source_digest
        reasons = _binding_reasons(result, context, task_type, local_digest,
                                   expected_proposal_digest, claim_digest)
        return dict(version=VERSION, mode="SYNTHETIC_TEST_ONLY", work_order=context,
                    task_type=task_type, source_digest=result["pc01"]["source_digest"], content_binding=result["pc01"]["content_binding"],
                    binding_mode="CONTENT" if expected_content_binding is not None else "LEGACY_SOURCE",
                    proposal_digest=claim_digest, pc02_handoff_ready=not reasons,
                    handoff_block_reasons=reasons, upstream=result,
                    submission_block_reasons=["PC03_FINAL_COMPILED_REQUEST_NOT_VERIFIED",
                                              "PC03_PRODUCTION_AUTHORITY_NOT_VERIFIED",
                                              "PC03_CONTROL_CAPABILITY_NOT_VERIFIED"],
                    submission_authorized=False, generation_authorized=False, production_ready=False)



