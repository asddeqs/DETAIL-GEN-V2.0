"""Offline handoff from the live constraint checks to the existing eight-slot compiler."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from ecommerce_visual.entrypoints.product_pc03 import ProductConstraintHandoff
from ecommerce_visual.entrypoints.visual_constraint_review import review_visual_constraints
from ecommerce_visual.production.main.prompt_r01.mapping import DELIVERY, FROZEN
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "checked-prompt-handoff/1-candidate"
_MANIFEST = DELIVERY / "V2_PROMPT_COMPILER_R04_2_2_FREEZE_R01/source_files.sha256"
_MANIFEST_PIN = "cc453d57dfa8dc8f61e1d390b6e8ff3e2a4390d064cd185fbffd3836b4ae14f3"
_CALL = """
import json, sys
sys.path.insert(0, sys.argv[1])
import compiler, contracts
request = json.load(sys.stdin)
ctx = request['task_context']
profile = contracts.load_profile(ctx['production_line'], ctx['language'])
print(json.dumps(compiler.compile_prompt(ctx, request['slot_inputs'], profile), ensure_ascii=True))
"""


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _verify_compiler():
    raw = _MANIFEST.read_bytes()
    _require(sha256(raw).hexdigest() == _MANIFEST_PIN, "COMPILER_MANIFEST_CHANGED")
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        pin, relative = line.split(None, 1)
        path = FROZEN.parent / relative
        _require(path.is_file() and sha256(path.read_bytes()).hexdigest() == pin,
                 "FROZEN_COMPILER_DRIFT:" + relative)


def _compile_native(request):
    """Call the original compiler in its isolated import environment; no image host."""
    _verify_compiler()
    flags = ["-O"] if sys.flags.optimize else []
    reply = subprocess.run([sys.executable, "-I", "-B", "-S", "-X", "utf8", *flags,
                            "-c", _CALL, str(FROZEN)], input=canonical(request),
                           stdout=subprocess.PIPE, check=True)
    return json.loads(reply.stdout)


def _asset_groups(visual):
    # The existing IMAGE slot lists image references, not historical scene documents
    # or template descriptors. Preserve those separately in the visual receipt.
    groups = []
    for role, row in visual["roles"].items():
        if role == "PHOTO":
            groups.append({item["asset_id"] for item in row["evidence"]})
        elif role in {"CHARACTER", "ACTION", "STYLE"}:
            groups.append({row["reference"]["asset_id"]})
    return groups


def _request_reasons(request, context, visual, expected_request_digest):
    if request is None:
        return ["PROMPT_EIGHT_SLOT_REQUEST_MISSING"]
    reasons = []
    ctx = request.get("task_context", {})
    if any(ctx.get(key) != context[key] for key in ("product_id", "sku_id", "production_line", "image_slot_id", "task_id")):
        reasons.append("PROMPT_WORK_ORDER_MISMATCH")
    if not expected_request_digest or digest(request) != expected_request_digest:
        reasons.append("PROMPT_REQUEST_BINDING_MISMATCH")
    slots = request.get("slot_inputs", {})
    image = (slots.get("SLOT-IMAGE_GENERATION", {}).get("exchange") or {}).get("slot_payload", {})
    groups = _asset_groups(visual)
    selected_ids = set(image.get("source_asset_ids", []))
    if not selected_ids <= set().union(*groups) or any(not selected_ids & group for group in groups):
        reasons.append("PROMPT_ASSET_BINDING_MISMATCH")
    return reasons


def compile_checked_prompt(*, catalogs, task_context, visual_requirements, image_set_id=None,
                           product_review_pins=frozenset(), task_type, review_ref, proposal,
                           expected_source_digest, expected_proposal_digest, variations=None,
                           compiler_request=None, expected_request_digest=None, expected_content_binding=None, legacy_review_sources=frozenset()):
    """Re-read actual upstream checks before any compilation; no exported pass flag accepted."""
    ctx = strict_json(canonical(task_context))
    product_ctx = {key: ctx[key] for key in ("product_id", "sku_id", "production_line", "task_id", "run_id")}
    path, pin = catalogs["product"]
    product = ProductConstraintHandoff(product_review_pins, legacy_review_sources).evaluate(config_path=path, config_sha256=pin,
        product_id=ctx["product_id"], sku_id=ctx["sku_id"], task_context=product_ctx, task_type=task_type,
        review_ref=review_ref, proposal=proposal, expected_source_digest=expected_source_digest,
        expected_proposal_digest=expected_proposal_digest, variations=variations, expected_content_binding=expected_content_binding)
    visual = review_visual_constraints(catalogs=catalogs, task_context=ctx,
                                      requirements=visual_requirements, image_set_id=image_set_id)
    reasons = list(product["handoff_block_reasons"])
    if not visual["all_requested_references_matched"]:
        reasons.append("PROMPT_VISUAL_REFERENCE_MISSING")
    if visual["pending_use"]:
        reasons.append("PROMPT_VISUAL_USE_PENDING")
    if not visual["visual_constraints_ready"]:
        reasons.append("PROMPT_VISUAL_RULES_NOT_READY")
    if product["upstream"]["pc01"]["public_query_snapshot"] != visual["product_evidence"]["repository_snapshot_id"]:
        reasons.append("PROMPT_PRODUCT_SNAPSHOT_MISMATCH")
    if expected_content_binding is not None and visual.get("content_binding") != product.get("content_binding"):
        reasons.append("PROMPT_PRODUCT_CONTENT_MISMATCH")
    request = strict_json(canonical(compiler_request)) if compiler_request is not None else None
    reasons.extend(_request_reasons(request, ctx, visual, expected_request_digest))
    result = None if reasons else _compile_native(request)
    return dict(version=VERSION, task_context=ctx, product_constraints=product, visual_constraints=visual, content_binding=product["content_binding"],
                block_reasons=reasons, compiler_called=result is not None, compiler_result=result,
                generation_authorized=False, production_ready=False)



