"""Translate checked visual parameter entries into the existing Prompt slot types."""
from copy import deepcopy
import json

from ecommerce_visual.product_constraints.visual_parameter_review import check_visual_parameters
from ecommerce_visual.production.main.prompt_r01.mapping import COPY, PERSON, VISUAL
from ecommerce_visual.repositories.product.sku_source import digest


def _text(entry):
    value = entry["value"]
    value = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    scope = ["target=" + entry["target"]]
    if entry["light_id"] is not None:
        scope.append("light=" + entry["light_id"])
    if entry["basis_ref"] is not None:
        scope.append("basis=" + json.dumps(entry["basis_ref"], ensure_ascii=False, sort_keys=True))
    formatted = entry["path"] + " (" + ", ".join(scope) + "): " + value + (" " + entry["unit"] if entry["unit"] else "")
    # The frozen carousel compiler treats quoted values as a single clause.
    # JSON quoting also escapes embedded quotes without losing scope or units.
    return json.dumps(formatted, ensure_ascii=False)


def build_visual_prompt_handoff(visual):
    """Produce candidate fields, never approval; reconstruct the live parameter check."""
    result = dict(status="NOT_VERIFIED", work_order=None, fields={}, entries={}, missing_fields=[],
                  block_reasons=["PROMPT_VISUAL_PARAMETER_EVIDENCE_REQUIRED"], generation_authorized=False)
    if visual is None or visual.get("visual_rule_report") is None:
        return result
    rules = visual["visual_rule_report"]
    order = visual["task_context"]
    result["work_order"] = deepcopy(order)
    report = rules.get("parameter_review")
    if not report or report.get("status") != "CANDIDATE_PARAMETER_CHECKED" or rules.get("parameter_checks_ready") is not True:
        return dict(result, status="BLOCKED", block_reasons=(report or {}).get("blockers") or result["block_reasons"])
    if rules.get("style_reference_ready") is not True:
        return dict(result, status="BLOCKED", block_reasons=["PROMPT_VISUAL_STYLE_CHECK_REQUIRED"])
    if rules.get("work_order") != order or report.get("work_order") != order:
        raise ValueError("PROMPT_VISUAL_PARAMETER_ORDER_MISMATCH")
    reconstructed = check_visual_parameters(work_order=order, visual=visual, parameter_plan=report["parameter_plan"],
                                            proposed={}, rule_sha256=report["source_sha256"])
    if reconstructed != report:
        raise ValueError("PROMPT_VISUAL_PARAMETER_EVIDENCE_CHANGED")
    from ecommerce_visual.entrypoints.checked_prompt_handoff import _verify_compiler
    from ecommerce_visual.entrypoints.sku_prompt_contract import prompt_contract
    _verify_compiler()
    profile, registry = prompt_contract(order, visual)
    spec = next(row for row in registry["slots"] if row["slot_id"] == VISUAL)
    types = profile["field_types"][VISUAL]
    carriers = deepcopy(report["candidate_prompt_carriers"])
    fields = {}
    for name, entries in carriers.items():
        rule = types.get(name)
        if rule == {"type": "string"}:
            fields[name] = "；".join(_text(entry) for entry in entries)
        elif rule == {"type": "array", "items": {"type": "string"}}:
            # The compiler expects color names as an array; retain non-frame
            # scopes explicitly and preserve full entries in the evidence.
            fields[name] = [entry["value"] if entry["target"] == "frame" else _text(entry) for entry in entries]
        else:
            raise ValueError("PROMPT_VISUAL_CARRIER_UNSUPPORTED:" + name)
    if "main_product_only_scope" in rules:
        result["main_product_only_scope"] = deepcopy(rules["main_product_only_scope"])
    return dict(result, status="CANDIDATE_FIELDS_MAPPED", fields=fields, entries=carriers,
                missing_fields=sorted(set(spec["required_fields"]) - fields.keys()),
                parameter_plan_sha256=report["parameter_plan_sha256"],
                parameter_review_sha256=digest(report), block_reasons=[])


def checked_visual_request_reasons(request, handoff):
    """Compare candidate-carried fields to the actual compiled request payload."""
    if request is None or handoff["status"] != "CANDIDATE_FIELDS_MAPPED":
        return []
    order = handoff["work_order"]
    context = request.get("task_context", {})
    if any(context.get(key) != order[key] for key in ("product_id", "sku_id", "production_line", "image_slot_id", "task_id")):
        return ["PROMPT_VISUAL_PARAMETER_ORDER_MISMATCH"]
    payload = (request.get("slot_inputs", {}).get(VISUAL, {}).get("exchange") or {}).get("slot_payload", {})
    reasons = ["PROMPT_VISUAL_PARAMETER_FIELD_" + ("MISSING:" if name not in payload else "CHANGED:") + name
               for name, value in handoff["fields"].items() if name not in payload or payload[name] != value]
    reasons.extend("PROMPT_VISUAL_PARAMETER_FIELD_MISSING:" + name
                   for name in handoff.get("missing_fields", []) if name not in payload)
    scope = handoff.get("main_product_only_scope")
    if scope is not None:
        slots = request["slot_inputs"]
        person = (slots.get(PERSON, {}).get("exchange") or {}).get("slot_payload")
        if type(person) is not dict or not person or any(value != "不出现人物" for value in person.values()):
            reasons.append("MAIN_PRODUCT_ONLY_PROMPT_PERSON_MISMATCH")
        copy = (slots.get(COPY, {}).get("exchange") or {}).get("slot_payload") or {}
        if any(copy.get(field) != value for field, value in scope["copy"].items()):
            reasons.append("MAIN_PRODUCT_ONLY_PROMPT_COPY_MISMATCH")
    return reasons
