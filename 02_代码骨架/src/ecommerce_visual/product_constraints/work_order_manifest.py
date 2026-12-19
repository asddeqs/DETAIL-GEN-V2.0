"""Independent, immutable candidate work-order constraint manifest.

No dispatch, renderer, PC03 execution or QA dependency. The caller supplies
the reviewed plans and observed check evidence; recording them grants no authority.
"""
from dataclasses import dataclass
from hashlib import sha256
import re

from ecommerce_visual.product_facts.content_binding import verify_content_binding
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest, require

VERSION = "work-order-constraint-manifest/1-candidate"
_GATES = ("PRODUCT_IDENTITY", "PRODUCT_CONSTRAINTS", "VISUAL_REFERENCES",
          "VISUAL_CONSTRAINTS", "PROMPT_CONSTRAINTS")
_ORDER_FIELDS = {"product_id", "sku_id", "production_line", "image_slot_id", "task_id", "run_id"}
_EVIDENCE_FIELDS = {"product", "visual", "prompt", "admission"}


def _check(ok, code, detail):
    require(ok, code, "constraint_manifest", detail)


def _text(value):
    return type(value) is str and bool(value.strip()) and value == value.strip()


def _sha(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _order(order, binding):
    _check(type(order) is dict and set(order) == _ORDER_FIELDS
           and all(_text(order[key]) for key in _ORDER_FIELDS - {"sku_id"})
           and (order["sku_id"] is None or _text(order["sku_id"])),
           "MANIFEST_ORDER_INVALID", "Exact work-order fields required")
    line, slot = order["production_line"], order["image_slot_id"]
    _check((line == "MAIN" and slot == "MAIN-01")
           or (line == "CAROUSEL" and slot in ("CAR-01", "CAR-02", "CAR-03", "CAR-04"))
           or (line == "SKU" and order["sku_id"] is not None and re.fullmatch(r"SKU-(?:0[1-9]|[1-9][0-9]+)", slot)),
           "MANIFEST_SLOT_INVALID", "MAIN, CAROUSEL and SKU require their own valid slots")
    verify_content_binding(binding, binding)
    _check(binding["task_context"] == {key: order[key] for key in _ORDER_FIELDS - {"image_slot_id"}},
           "MANIFEST_CONTENT_ORDER_MISMATCH", "Product fingerprint belongs to a different work order")


def _validate(body):
    _check(type(body) is dict and set(body) == {"version", "work_order", "content_binding",
           "requirements", "evidence", "evidence_sha256", "scope"}
           and body["version"] == VERSION and body["scope"] == "EVIDENCE_ONLY",
           "MANIFEST_SCHEMA_INVALID", "Exact candidate manifest required")
    order, binding = body["work_order"], body["content_binding"]
    _order(order, binding)
    requirements, evidence = body["requirements"], body["evidence"]
    _check(type(requirements) is dict and set(requirements) == {"product_plan", "visual_plan",
           "reviewed_prompt_request", "compiled_prompt"} and type(evidence) is dict
           and set(evidence) == _EVIDENCE_FIELDS,
           "MANIFEST_SCHEMA_INVALID", "Explicit plan and evidence sections required")
    product_plan, visual_plan = requirements["product_plan"], requirements["visual_plan"]
    _check(type(product_plan) is dict and set(product_plan) == {"task_type", "proposal", "variations"}
           and _text(product_plan["task_type"]) and type(product_plan["proposal"]) is dict
           and (product_plan["variations"] is None or type(product_plan["variations"]) is dict)
           and type(visual_plan) is dict and set(visual_plan) == {"requirements", "image_set_id"}
           and type(visual_plan["requirements"]) is dict
           and (visual_plan["image_set_id"] is None or _text(visual_plan["image_set_id"])),
           "MANIFEST_PLAN_INVALID", "Explicit product and visual plans required")
    request, compiled = requirements["reviewed_prompt_request"], requirements["compiled_prompt"]
    _check(request is None or type(request) is dict, "MANIFEST_PROMPT_INVALID", "Reviewed request must be an object")
    if request is not None:
        ctx = request.get("task_context")
        _check(type(ctx) is dict and all(ctx.get(key) == order[key] for key in
               ("product_id", "sku_id", "production_line", "image_slot_id", "task_id")), 
               "MANIFEST_PROMPT_ORDER_MISMATCH", "Reviewed Prompt belongs to another work order")
    if compiled is not None:
        _check(type(compiled) is dict and set(compiled) == {"text", "sha256"}
               and type(compiled["text"]) is str and bool(compiled["text"].strip())
               and _sha(compiled["sha256"])
               and sha256(compiled["text"].encode("utf-8")).hexdigest() == compiled["sha256"],
               "MANIFEST_PROMPT_DIGEST_MISMATCH", "Compiled prompt text and SHA256 differ")

    _check(body["evidence_sha256"] == {key: digest(evidence[key]) if evidence[key] is not None else None
                                      for key in sorted(_EVIDENCE_FIELDS)},
           "MANIFEST_EVIDENCE_DIGEST_MISMATCH", "Evidence bytes differ")
    product, visual, prompt, admission = (evidence[key] for key in ("product", "visual", "prompt", "admission"))
    _check(type(admission) is dict and admission.get("checked_work_order") == order
           and admission.get("content_binding") == binding,
           "MANIFEST_ADMISSION_ORDER_MISMATCH", "PC03 result belongs to another work order")
    _check(admission.get("constraint_decision") in ("BLOCKED", "READY_FOR_HOST_HANDOFF")
           and type(admission.get("constraint_handoff_ready")) is bool,
           "MANIFEST_ADMISSION_INVALID", "Explicit PC03 disposition required")
    if product is not None:
        _check(type(product) is dict and product.get("content_binding") == binding and product.get("checked_work_order") == order
               and product.get("task_type") == product_plan["task_type"]
               and product.get("proposal_digest") == digest(dict(proposal=product_plan["proposal"],
                                                               variations=product_plan["variations"])),
               "MANIFEST_PRODUCT_EVIDENCE_MISMATCH", "PC02 evidence differs from plan or work order")
    if visual is not None:
        _check(type(visual) is dict and visual.get("task_context") == order
               and visual.get("content_binding") == binding
               and visual.get("requirements_digest") == digest(visual_plan["requirements"])
               and visual.get("visual_plan_digest") == digest(visual_plan),
               "MANIFEST_VISUAL_EVIDENCE_MISMATCH", "Visual evidence differs from plan or work order")
    if prompt is not None:
        _check(type(prompt) is dict and type(prompt.get("prompt_constraints_ready")) is bool,
               "MANIFEST_PROMPT_EVIDENCE_MISMATCH", "Explicit Prompt check result required")
        if prompt["prompt_constraints_ready"]:
            _check(request is not None and compiled is not None
                   and prompt.get("reviewed_request_digest") == digest(request)
                   and prompt.get("expected_prompt_sha256") == compiled["sha256"],
                   "MANIFEST_PROMPT_EVIDENCE_MISMATCH", "Prompt evidence differs from reviewed request or compiled text")
        else:
            _check(admission["constraint_decision"] == "BLOCKED"
                   and type(prompt.get("block_reasons")) is list and bool(prompt["block_reasons"])
                   and prompt.get("submitted_request_sha256") == (digest(request) if request is not None else None),
                   "MANIFEST_PROMPT_EVIDENCE_MISMATCH", "Rejected Prompt evidence must retain the actual failed request")
    ready = admission["constraint_handoff_ready"]
    if "dispatcher_selection_check" in admission or "dispatcher_selection" in admission:
        selection_check = admission.get("dispatcher_selection_check")
        _check(type(selection_check) is dict and selection_check.get("status") in ("PASS", "BLOCKED")
               and type(selection_check.get("reasons")) is list,
               "MANIFEST_DISPATCHER_SELECTION_CHECK_INVALID", "Explicit dispatcher selection check required")
        if selection_check["status"] == "PASS":
            from ecommerce_visual.product_constraints.dispatcher_selection_evidence import verify_selection_record
            _check(not selection_check["reasons"] and "dispatcher_selection" in admission,
                   "MANIFEST_DISPATCHER_SELECTION_REQUIRED", "Matching selection evidence required")
            verify_selection_record(admission["dispatcher_selection"], order, binding, visual, visual_plan)
        else:
            _check(not ready and "dispatcher_selection" not in admission and bool(selection_check["reasons"]),
                   "MANIFEST_DISPATCHER_SELECTION_CHECK_INVALID", "Rejected selection cannot be accepted")
    if "dispatcher_style_check" in admission or "dispatcher_style" in admission:
        dispatcher_check = admission.get("dispatcher_style_check")
        _check(type(dispatcher_check) is dict and dispatcher_check.get("status") in ("PASS", "BLOCKED")
               and type(dispatcher_check.get("reasons")) is list,
               "MANIFEST_DISPATCHER_CHECK_INVALID", "Explicit dispatcher check required")
        if dispatcher_check["status"] == "PASS":
            from ecommerce_visual.product_constraints.dispatcher_style_evidence import verify_style_evidence
            _check(not dispatcher_check["reasons"] and "dispatcher_style" in admission,
                   "MANIFEST_DISPATCHER_STYLE_REQUIRED", "A matching dispatcher source must be recorded")
            verify_style_evidence(admission["dispatcher_style"], order, binding, visual)
        else:
            _check(not ready and "dispatcher_style" not in admission and bool(dispatcher_check["reasons"]),
                   "MANIFEST_DISPATCHER_CHECK_INVALID", "Rejected dispatcher evidence cannot be accepted")
    _check(ready == (admission["constraint_decision"] == "READY_FOR_HOST_HANDOFF"),
           "MANIFEST_ADMISSION_INVALID", "Conflicting disposition")
    checks = admission.get("checks")
    _check(type(checks) is list and all(type(row) is dict for row in checks)
           and [row.get("gate") for row in checks] == list(_GATES)
           and all(row.get("status") in ("PASS", "BLOCKED", "NOT_VERIFIED") and type(row.get("reasons")) is list
                   for row in checks), "MANIFEST_ADMISSION_INVALID", "Complete ordered gate results required")
    if ready:
        _check(product is not None and product.get("pc02_handoff_ready") is True
               and visual is not None and visual.get("visual_constraints_ready") is True
               and prompt is not None and prompt.get("prompt_constraints_ready") is True
               and all(row["status"] == "PASS" and not row["reasons"] for row in checks)
               and admission.get("constraint_block_reasons") == [],
               "MANIFEST_ADMISSION_INCOMPLETE", "Ready evidence is incomplete or contradictory")
    return body


@dataclass(frozen=True)
class WorkOrderConstraintManifest:
    payload: bytes
    sha256: str

    @property
    def manifest_id(self):
        return "constraint-" + self.sha256

    def read(self):
        _check(type(self.payload) is bytes and _sha(self.sha256)
               and sha256(self.payload).hexdigest() == self.sha256,
               "MANIFEST_DIGEST_MISMATCH", "Frozen manifest bytes changed")
        body = _validate(strict_json(self.payload))
        _check(canonical(body) == self.payload, "MANIFEST_ENCODING_INVALID", "Canonical manifest bytes required")
        return body

    def reference(self):
        self.read()
        return dict(manifest_id=self.manifest_id, sha256=self.sha256, version=VERSION)


def generate_work_order_constraint_manifest(*, work_order, content_binding, product_plan,
                                            visual_plan, reviewed_prompt_request,
                                            compiled_prompt, evidence):
    """Freeze an exact evidence snapshot, including blocked observations."""
    _check(type(evidence) is dict and set(evidence)==_EVIDENCE_FIELDS,
           "MANIFEST_SCHEMA_INVALID", "Explicit evidence sections required")
    body = dict(version=VERSION, work_order=work_order, content_binding=content_binding,
                requirements=dict(product_plan=product_plan, visual_plan=visual_plan,
                                  reviewed_prompt_request=reviewed_prompt_request, compiled_prompt=compiled_prompt),
                evidence=evidence, evidence_sha256={key:digest(value) if value is not None else None
                                                    for key,value in evidence.items()},
                scope="EVIDENCE_ONLY")
    # Detach all caller-owned objects before validation and publication.
    raw = canonical(body)
    result = WorkOrderConstraintManifest(raw, sha256(raw).hexdigest())
    result.read()
    return result


