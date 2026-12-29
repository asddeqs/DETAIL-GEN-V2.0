"""Pure-product SKU candidate rules using the frozen compiler in an isolated workspace."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from ecommerce_visual.production.main.prompt_r01.mapping import (
    FROZEN, STYLE, VISUAL, PRODUCT, PERSON, COPY, IMAGE, load_profile,
)
from ecommerce_visual.production.main.prompt_r01.native import run_compiler_process
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest

SKU_PROFILE_ID = "SKU-PRODUCT-ONLY-R01-zh"
SKU_PROFILE_VERSION = "R02-candidate"
# VISUAL keeps the full required fields and mapping from the frozen SKU profile.
_REQUIRED = {
    STYLE: ("style_name", "style_keywords", "style_source", "style_version", "confirmation_status"),
    PRODUCT: ("appearance", "structure", "color", "proportion", "key_structures",
              "product_evidence_asset_ids", "immutable_attributes", "sku_specific_constraints"),
    COPY: ("copy_content", "headline", "font", "font_size", "color", "position", "alignment", "layer_requirements"),
}
_ACTIVE = (STYLE, VISUAL, PRODUCT, COPY, IMAGE)


def _check(ok, reason):
    if not ok:
        raise ValueError(reason)


def is_product_only_sku(order, visual):
    """Select the candidate only for a bound SKU specification template without people."""
    if order["production_line"] != "SKU" or not isinstance(visual, dict):
        return False
    roles = visual.get("roles", {})
    if set(roles) != {"PHOTO", "STYLE", "TEMPLATE"}:
        return False
    template = roles["TEMPLATE"].get("evidence", {})
    return (visual.get("task_context") == order and template.get("production_line") == "SKU"
            and template.get("module_scope") == order["image_slot_id"]
            and template.get("inspection_status") == "DESCRIPTOR_INSPECTED"
            and type(template.get("product_slot_count")) is int and template["product_slot_count"] > 0)


def sku_contract():
    """Derive the new version from independently verified, unchanged frozen inputs."""
    from ecommerce_visual.entrypoints.checked_prompt_handoff import _verify_compiler
    _verify_compiler()
    profile = load_profile("SKU", "zh")
    registry = strict_json((FROZEN / "resources/native/registry.json").read_bytes())
    profile["template_id"] = SKU_PROFILE_ID
    profile["template_version"] = SKU_PROFILE_VERSION
    profile["compile_slots"] = list(_ACTIVE)
    profile["required_slots"] = list(_ACTIVE)
    for slot in registry["slots"]:
        sid = slot["slot_id"]
        if sid in _REQUIRED:
            slot["required_fields"] = list(_REQUIRED[sid])
            slot["optional_fields"] = []
            profile["field_types"][sid] = {field: profile["field_types"][sid][field] for field in _REQUIRED[sid]}
        elif sid == PERSON:
            slot["required_fields"] = []
            slot["optional_fields"] = []
            profile["field_types"][sid] = {}
    profile["slot_mapping"][PERSON] = ""
    import re
    for sid, required in _REQUIRED.items():
        allowed = set(required)
        lines = []
        for line in profile["slot_mapping"][sid].splitlines():
            tokens = re.findall(r"\{\{([^{}]+)\}\}", line)
            if all(profile["variables"][name].get("source") == "task_context"
                   or profile["variables"][name]["field"] in allowed for name in tokens):
                lines.append(line)
        profile["slot_mapping"][sid] = "\n".join(lines)
    tokens = {name for text in profile["slot_mapping"].values()
              for name in re.findall(r"\{\{([^{}]+)\}\}", text)}
    profile["variables"] = {key: value for key, value in profile["variables"].items() if key in tokens}
    for key in ("required_variables", "optional_variables"):
        profile[key] = [name for name in profile[key] if name in tokens]
    profile["context_bindings"] = {key: b for key, b in profile["context_bindings"].items()
        if b["slot_id"] in _ACTIVE and b["field"] in profile["field_types"][b["slot_id"]]}
    profile["identity_bindings"].append(dict(slot_id=PRODUCT, field="sku_specific_constraints",
        path=["packaging_quantity"], context_field="sku_packaging_quantity"))
    profile["source_refs"].append(dict(source_id=SKU_PROFILE_ID, version=SKU_PROFILE_VERSION,
        sha256=sha256(Path(__file__).read_bytes()).hexdigest()))
    profile["template_sha256"] = digest({k:v for k,v in profile.items() if k!="template_sha256"})
    return profile, registry


def prompt_contract(order, visual):
    if is_product_only_sku(order, visual):
        return sku_contract()
    return load_profile(order["production_line"], "zh"), strict_json((FROZEN/"resources/native/registry.json").read_bytes())


def bind_sku_quantity(ctx, profile, visual):
    if profile["template_id"] == SKU_PROFILE_ID:
        count = visual["roles"]["TEMPLATE"]["evidence"]["product_slot_count"]
        _check(type(count) is int and count > 0, "SKU_PROMPT_QUANTITY_REQUIRED")
        ctx["sku_packaging_quantity"] = count


def sku_prompt_binding_reasons(request, order, visual, product):
    """Compare a candidate specification to the live product and template evidence."""
    if request is None:
        return []
    slots = request.get("slot_inputs", {})
    image = (slots.get(IMAGE, {}).get("exchange") or {}).get("slot_payload", {})
    selected = image.get("prompt_profile_id") == SKU_PROFILE_ID
    expected = is_product_only_sku(order, visual)
    if not selected and not expected:
        return []
    if selected != expected:
        return ["SKU_PROMPT_PROFILE_SCOPE_MISMATCH"]
    if (product["pc02"]["overall_decision"] != "CONSTRAINT_REQUIREMENTS_MET"
            or product["pc01"]["task_context"] != {k: v for k, v in order.items() if k != "image_slot_id"}):
        return ["SKU_PROMPT_FACTS_UNVERIFIED"]
    facts = {f["attribute"]: f["authoritative_value"] for f in product["pc01"]["facts"]}
    verified = {f["attribute"]: f["normalized_value"]
                for lock in product["pc02"]["lock_results"] if lock["lock_id"] == "LOCK-05"
                for f in lock["facts"] if f.get("fact_status") == "VERIFIED"}
    count = facts.get("pieces")
    expected_claim = dict(product_id=order["product_id"], sku_id=order["sku_id"],
        color=facts.get("sku_color"), specification=verified.get("sales_spec"), packaging_quantity=count)
    payload = (slots.get(PRODUCT, {}).get("exchange") or {}).get("slot_payload", {})
    claim = payload.get("sku_specific_constraints")
    if (type(count) is not int or count <= 0 or any(v is None for v in expected_claim.values())
            or claim != expected_claim or payload.get("color") != expected_claim["color"]
            or request.get("task_context", {}).get("sku_packaging_quantity") != count
            or visual["roles"]["TEMPLATE"]["evidence"]["product_slot_count"] != count):
        return ["SKU_PROMPT_FACT_BINDING_MISMATCH"]
    return []


def uses_sku_profile(request):
    image = (request.get("slot_inputs", {}).get(IMAGE, {}).get("exchange") or {}).get("slot_payload", {})
    return request.get("task_context", {}).get("production_line") == "SKU" and image.get("prompt_profile_id") == SKU_PROFILE_ID


def compile_profile_request(request):
    """Run the original compiler against a candidate SKU contract or the original route."""
    from ecommerce_visual.entrypoints.checked_prompt_handoff import _CALL, _verify_compiler
    ctx = request["task_context"]
    image = (request["slot_inputs"].get(IMAGE, {}).get("exchange") or {}).get("slot_payload", {})
    if image.get("prompt_profile_id") != SKU_PROFILE_ID:
        _verify_compiler()
        return run_compiler_process(call=_CALL, root=FROZEN, payload=canonical(request), context=ctx)
    _check(ctx["production_line"] == "SKU", "SKU_PROMPT_LINE_MISMATCH")
    _check(request["slot_inputs"].get(PERSON, {}).get("exchange") is None,
           "SKU_PROMPT_PERSON_SCOPE_MISMATCH")
    _check(type(ctx.get("sku_packaging_quantity")) is int and ctx["sku_packaging_quantity"] > 0,
           "SKU_PROMPT_QUANTITY_REQUIRED")
    profile, registry = sku_contract()
    with TemporaryDirectory(prefix="sku-prompt-") as temp:
        base = Path(temp)
        for name in ("compiler.py", "contracts.py", "core.py", "resources/native/schema.json"):
            destination = base/name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((FROZEN/name).read_bytes())
        registry_path = base/"resources/native/registry.json"
        registry_path.write_bytes(canonical(registry))
        refs = strict_json((FROZEN/"source_bindings.json").read_bytes())
        refs["registry"]["sha256"] = sha256(registry_path.read_bytes()).hexdigest()
        (base/"source_bindings.json").write_bytes(canonical(refs))
        path = base/"profiles/SKU/zh.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(canonical(profile))
        (base/"profiles/index.json").write_bytes(canonical({"SKU:zh": {
            "path":"profiles/SKU/zh.json", "sha256":sha256(path.read_bytes()).hexdigest()}}))
        call = """
import sys,json
sys.path.insert(0,sys.argv[1])
import compiler,contracts
request=json.load(sys.stdin)
print(json.dumps(compiler.compile_prompt(request['task_context'],request['slot_inputs'],
    contracts.load_profile('SKU','zh')),ensure_ascii=True))
"""
        return run_compiler_process(call=call, root=base, payload=canonical(request), context=ctx)
