"""PC03 step 3: exact reviewed-slot and rendered-prompt verification, offline only."""
from dataclasses import dataclass
from ecommerce_visual.product_constraints.legacy_review_compat import LegacyReviewBinding
from hashlib import sha256

from ecommerce_visual.entrypoints.checked_prompt_handoff import _request_reasons
from ecommerce_visual.entrypoints.sku_prompt_contract import compile_profile_request, sku_prompt_binding_reasons, uses_sku_profile
from ecommerce_visual.entrypoints.product_pc03_r03 import ProductVisualCheck
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "product-pc03/4-prompt-candidate"
_CONSTRAINT_SLOTS = frozenset({"SLOT-STYLE_CONFIRMATION", "SLOT-VISUAL_PARAMETER", "SLOT-PRODUCT_CONSTRAINT",
    "SLOT-CHARACTER_ACTION_CONSTRAINT", "SLOT-COPY_LAYOUT_CONSTRAINT", "SLOT-IMAGE_GENERATION"})


def _payload(item):
    exchange = item.get("exchange") if type(item) is dict else None
    return exchange.get("slot_payload", {}) if type(exchange) is dict else {}


def verify_compiled_prompt(*, reviewed_request, prepared_request, compiled_result, expected_reviewed_request_digest):
    """Compare against independent reviewed slots and re-render with the frozen compiler.

    This verifies exact structured declarations and rendered bytes. It does not
    establish the correctness of the reviewed declarations or image semantics.
    """
    reviewed = strict_json(canonical(reviewed_request))
    prepared = strict_json(canonical(prepared_request))
    compiled = strict_json(canonical(compiled_result))
    reasons = []
    differences = []
    if digest(reviewed) != expected_reviewed_request_digest:
        reasons.append("PC03_REVIEWED_REQUEST_CHANGED")
        return dict(prompt_constraints_ready=False, block_reasons=reasons, field_differences=differences,
                    verified_fields=[], generation_authorized=False)
    expected_slots = reviewed.get("slot_inputs", {})
    actual_slots = prepared.get("slot_inputs", {})
    constraint_slots = _CONSTRAINT_SLOTS
    if uses_sku_profile(reviewed):
        constraint_slots = constraint_slots - {"SLOT-CHARACTER_ACTION_CONSTRAINT"}
        if any(slots.get("SLOT-CHARACTER_ACTION_CONSTRAINT", {}).get("exchange") is not None
               for slots in (expected_slots, actual_slots)):
            reasons.append("SKU_PROMPT_PERSON_SCOPE_MISMATCH")
    if reviewed.get("task_context") != prepared.get("task_context"):
        reasons.append("PC03_PROMPT_CONTEXT_MISMATCH")
    for slot in sorted(constraint_slots):
        expected, actual = _payload(expected_slots.get(slot)), _payload(actual_slots.get(slot))
        if not expected:
            reasons.append("PC03_REVIEWED_SLOT_MISSING:" + slot)
        for field in sorted(set(expected) | set(actual)):
            state = ("UNEXPECTED" if field not in expected else "MISSING" if field not in actual else
                     "CHANGED" if canonical(expected[field]) != canonical(actual[field]) else None)
            if state:
                differences.append(dict(slot=slot, field=field, status=state,
                                        expected=expected.get(field), actual=actual.get(field)))
        if expected_slots.get(slot) != actual_slots.get(slot):
            reasons.append("PC03_PROMPT_SLOT_MISMATCH:" + slot)
    if digest(prepared) != digest(reviewed):
        reasons.append("PC03_PROMPT_REQUEST_MISMATCH")
    if compiled.get("compile_status") != "PASS" or compiled.get("validation_errors") or compiled.get("missing_slots"):
        reasons.append("PC03_COMPILER_NOT_PASSED")
    if compiled.get("slot_inputs") != actual_slots:
        reasons.append("PC03_COMPILED_INPUT_MISMATCH")
    text = compiled.get("compiled_prompt")
    if type(text) is not str or not text or sha256(text.encode("utf-8")).hexdigest() != compiled.get("compiled_prompt_sha256"):
        reasons.append("PC03_PROMPT_BYTES_MISMATCH")
    # Independent rendering from the reviewed source, not the submitted output trace.
    expected_result = compile_profile_request(reviewed)
    if expected_result["compile_status"] != "PASS":
        reasons.append("PC03_REVIEWED_REQUEST_COMPILE_FAILED")
        reasons.extend(error["code"] for error in expected_result.get("validation_errors", []))
    reasons.extend(error["code"] for error in compiled.get("validation_errors", [])
                   if error.get("path") == "compiler_process")
    for field in ("task_id", "product_id", "sku_id", "production_line", "image_slot_id", "module_id", "screen_id"):
        if compiled.get(field) != expected_result.get(field):
            reasons.append("PC03_COMPILED_IDENTITY_MISMATCH:" + field)
    for field in ("input_sha256", "template_sha256", "native_sha256", "effective_compile_slots",
                  "slot_reports", "variable_bindings", "source_refs", "source_sha256"):
        if compiled.get(field) != expected_result.get(field):
            reasons.append("PC03_COMPILED_TRACE_MISMATCH:" + field)
    if text != expected_result["compiled_prompt"]:
        reasons.append("PC03_RENDERED_PROMPT_MISMATCH")
    bindings = compiled.get("variable_bindings", [])
    verified_fields = []
    for slot in sorted(constraint_slots):
        for field, value in _payload(expected_slots.get(slot)).items():
            matches = [b for b in bindings if b.get("slot_id") == slot and b.get("field") == field
                       and b.get("source") != "task_context"]
            if len(matches) != 1 or not matches[0].get("used_in_prompt") or matches[0].get("value_sha256") != digest(value):
                reasons.append("PC03_CONSTRAINT_NOT_RENDERED:" + slot + "." + field)
            else:
                verified_fields.append(slot + "." + field)
    base_image_prompt = None
    if not reasons and reviewed["task_context"]["production_line"] == "CAROUSEL":
        from ecommerce_visual.production.main.prompt_r01.mapping import COPY, PERSON, PRODUCT, STYLE, VISUAL
        active = {slot["slot_id"]: slot for slot in expected_result["slot_reports"] if slot["compiled_text"]}
        if {COPY, PERSON, PRODUCT, STYLE, VISUAL} <= active.keys():
            photo_text = "\n\n".join(active[key]["slot_name"] + "\n" + active[key]["compiled_text"]
                                       for key in (STYLE, VISUAL, PRODUCT, PERSON))
            photo_text += ("\n\n只生成一张真实摄影底图。留白用连续的实景地面，不加文字、字母、水印、"
                           "图形、遮罩或淡出渐变。")
            base_image_prompt = dict(text=photo_text, sha256=sha256(photo_text.encode("utf-8")).hexdigest())
    return dict(prompt_constraints_ready=not reasons, block_reasons=list(dict.fromkeys(reasons)),
                field_differences=differences, verified_fields=verified_fields,
                reviewed_request_digest=expected_reviewed_request_digest,
                expected_prompt_sha256=expected_result["compiled_prompt_sha256"],
                compiler_process=compiled.get("process"), reviewed_compiler_process=expected_result.get("process"),
                **({"base_image_prompt": base_image_prompt} if base_image_prompt else {}),
                generation_authorized=False)


@dataclass(frozen=True)
class ProductPromptCheck:
    """Step three candidate: retain live prior checks and compare the independently reviewed request."""
    review_pins: frozenset[SourceRef] = frozenset()
    legacy_review_sources: frozenset[LegacyReviewBinding] = frozenset()

    def __post_init__(self):
        ProductVisualCheck(self.review_pins, self.legacy_review_sources)

    def evaluate(self, *, reviewed_request, prepared_request, compiled_result,
                 expected_reviewed_request_digest, **upstream_arguments):
        prior = ProductVisualCheck(self.review_pins, self.legacy_review_sources).evaluate(**upstream_arguments)
        reasons = []
        prompt = None
        if not prior["prior_steps_ready"]:
            reasons.append("PC03_PRIOR_STEPS_BLOCKED")
        if reviewed_request is None or prepared_request is None or compiled_result is None:
            reasons.append("PC03_COMPILED_REQUEST_MISSING")
        elif prior["visual"] is not None:
            context = prior["checked_work_order"]
            reasons.extend(_request_reasons(reviewed_request, context, prior["visual"], expected_reviewed_request_digest))
            reasons.extend(sku_prompt_binding_reasons(reviewed_request, context, prior["visual"], prior["product_identity"]["upstream"]))
            prompt = verify_compiled_prompt(reviewed_request=reviewed_request, prepared_request=prepared_request,
                compiled_result=compiled_result, expected_reviewed_request_digest=expected_reviewed_request_digest)
            reasons.extend(prompt["block_reasons"])
        else:
            reasons.append("PC03_VISUAL_REFERENCE_UNAVAILABLE")
        ready = not reasons and prompt is not None and prompt["prompt_constraints_ready"]
        return dict(version=VERSION, mode="SYNTHETIC_TEST_ONLY", prior=prior, prompt=prompt,
                    prompt_constraints_ready=ready, block_reasons=list(dict.fromkeys(reasons)),
                    submission_authorized=False, generation_authorized=False, production_ready=False)


