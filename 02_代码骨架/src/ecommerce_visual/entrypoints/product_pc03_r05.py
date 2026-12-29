"""PC03 step 4: aggregate live constraint checks and report generation admission."""
from dataclasses import dataclass
from ecommerce_visual.product_constraints.legacy_review_compat import LegacyReviewBinding
from ecommerce_visual.product_constraints.pc03_manifest_adapter import record_pc03_manifest

from ecommerce_visual.entrypoints.product_pc03_r04 import ProductPromptCheck
from ecommerce_visual.entrypoints.product_pc03_r02 import PC03IdentityError
from ecommerce_visual.entrypoints.product_query import ProductQueryError
from ecommerce_visual.product_facts.core_r09_5 import ProductFactError
from ecommerce_visual.repositories.product.reader import SourceReadError, SourceRef
from ecommerce_visual.repositories.product.sku_source import ProductReadError


VERSION = "product-pc03/5-admission-candidate"
_ADMISSION_GATES = ("PRODUCT_IDENTITY", "PRODUCT_CONSTRAINTS", "VISUAL_REFERENCES", "VISUAL_CONSTRAINTS", "PROMPT_CONSTRAINTS")
_UPSTREAM_ERRORS = (PC03IdentityError, ProductQueryError, ProductFactError, SourceReadError, ProductReadError)


def _row(gate, passed, reasons, fallback):
    # A positive status with outstanding rejection reasons cannot be admitted.
    reasons = list(dict.fromkeys(reasons))
    ready = passed is True and not reasons
    return dict(gate=gate, status="PASS" if ready else "BLOCKED", reasons=[] if ready else reasons or [fallback])


def _summarize(result):
    prior = result["prior"]
    identity = prior["product_identity"]
    visual = prior["visual"]
    prompt = result["prompt"]
    visual_reasons = prior["visual_block_reasons"]
    reference_reasons = [reason for reason in visual_reasons if reason not in
                         {"PC03_VISUAL_USE_PENDING", "PC03_VISUAL_RULES_NOT_READY"}]
    visual_details = []
    if visual is not None:
        visual_details.extend(role+":"+code for role,code in visual["role_blockers"].items())
        visual_details.extend(role+":"+code for role,codes in visual["pending_use"].items() for code in codes)
    prompt_reasons = list(result["block_reasons"])
    if prompt is not None:
        prompt_reasons.extend(prompt["block_reasons"])
    checks = [
        _row("PRODUCT_IDENTITY", identity["identity_ready"], identity["identity_block_reasons"], "PC03_PRODUCT_IDENTITY_BLOCKED"),
        _row("PRODUCT_CONSTRAINTS", identity["pc02_handoff_ready"],
             identity["handoff_block_reasons"] + identity["upstream"]["pc02"]["block_reasons"], "PC03_PRODUCT_CONSTRAINTS_BLOCKED"),
        _row("VISUAL_REFERENCES", prior["visual_reference_ready"] is True and visual is not None
             and visual["all_requested_references_matched"] is True, reference_reasons +
             ([role+":"+code for role,code in visual["role_blockers"].items()] if visual is not None else []),
             "PC03_VISUAL_REFERENCE_UNAVAILABLE"),
        _row("VISUAL_CONSTRAINTS", prior["visual_constraints_ready"] is True and visual is not None
             and visual["visual_constraints_ready"] is True, visual_reasons + visual_details, "PC03_VISUAL_RULES_NOT_READY"),
        _row("PROMPT_CONSTRAINTS", result["prompt_constraints_ready"] is True and prompt is not None
             and prompt["prompt_constraints_ready"] is True, prompt_reasons, "PC03_COMPILED_REQUEST_NOT_VERIFIED"),
    ]
    blocks = list(dict.fromkeys(reason for row in checks for reason in row["reasons"]))
    # These are the existing PC03 production dependencies, not additional task approvals.
    # Successful content verification clears only the compiled-request dependency.
    handoff_ready = all(row["status"] == "PASS" for row in checks)
    if prior["prior_steps_ready"] is not True and handoff_ready:
        handoff_ready = False
        blocks.append("PC03_PRIOR_STEPS_BLOCKED")
    submission_blocks = list(dict.fromkeys(identity["submission_block_reasons"] + [
        "PC03_PRODUCTION_AUTHORITY_NOT_VERIFIED", "PC03_CONTROL_CAPABILITY_NOT_VERIFIED"]))
    if handoff_ready:
        submission_blocks = [reason for reason in submission_blocks if reason != "PC03_FINAL_COMPILED_REQUEST_NOT_VERIFIED"]
    return dict(version=VERSION, mode="SYNTHETIC_TEST_ONLY", checked_work_order=prior["checked_work_order"],
                checks=checks, content_binding=identity.get("content_binding"), constraint_handoff_ready=handoff_ready,
                constraint_decision="READY_FOR_HOST_HANDOFF" if handoff_ready else "BLOCKED",
                constraint_block_reasons=blocks, submission_block_reasons=submission_blocks,
                generation_decision="BLOCKED", submission_authorized=False, generation_authorized=False,
                production_ready=False)


@dataclass(frozen=True)
class ProductGenerationCheck:
    """Final candidate entry: run the previous checks live, then aggregate their evidence."""
    review_pins: frozenset[SourceRef] = frozenset()
    legacy_review_sources: frozenset[LegacyReviewBinding] = frozenset()

    def __post_init__(self):
        ProductPromptCheck(self.review_pins, self.legacy_review_sources)

    def evaluate(self, *, manifest_dir=None, **step_three_arguments):
        try:
            result = ProductPromptCheck(self.review_pins, self.legacy_review_sources).evaluate(**step_three_arguments)
        except _UPSTREAM_ERRORS as error:
            return dict(version=VERSION, mode="SYNTHETIC_TEST_ONLY", checked_work_order=None,
                        checks=[dict(gate=gate, status="NOT_VERIFIED", reasons=[]) for gate in _ADMISSION_GATES],
                        constraint_handoff_ready=False, constraint_decision="BLOCKED", constraint_block_reasons=[error.code],
                        submission_block_reasons=["PC03_FINAL_COMPILED_REQUEST_NOT_VERIFIED", "PC03_PRODUCTION_AUTHORITY_NOT_VERIFIED",
                                                  "PC03_CONTROL_CAPABILITY_NOT_VERIFIED"],
                        generation_decision="BLOCKED", submission_authorized=False, generation_authorized=False,
                        production_ready=False, upstream_error=dict(type=type(error).__name__, message=str(error)), upstream=None,
                        constraint_manifest=dict(status="NOT_CREATED", reason="PC03_WORK_ORDER_EVIDENCE_UNAVAILABLE"))
        admission = _summarize(result)
        try:
            manifest = record_pc03_manifest(admission, result, step_three_arguments, manifest_dir=manifest_dir)
        except (ValueError, OSError, TypeError, KeyError) as error:
            manifest = dict(status="NOT_CREATED", reason=getattr(error, "code", "PC03_MANIFEST_RECORD_FAILED"),
                            detail=str(error))
            admission["constraint_handoff_ready"] = False
            admission["constraint_decision"] = "BLOCKED"
            admission["constraint_block_reasons"] = list(dict.fromkeys(
                admission["constraint_block_reasons"] + ["PC03_MANIFEST_RECORD_FAILED"]))
        if manifest["status"] == "NOT_CREATED" and admission["constraint_handoff_ready"]:
            admission["constraint_handoff_ready"] = False
            admission["constraint_decision"] = "BLOCKED"
            admission["constraint_block_reasons"].append("PC03_MANIFEST_RECORD_FAILED")
        return dict(admission, upstream=result, constraint_manifest=manifest)





