"""Read-only PC03 validation on the existing MAIN daily ingress."""
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.main_imagegen_daily import check_daily_main_pc01
from ecommerce_visual.entrypoints.product_pc03_r06 import ProductGenerationCheck
from ecommerce_visual.product_constraints.legacy_review_compat import LegacyReviewBinding
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json


VERSION = "main-imagegen-pc03-host/1-candidate"
CONTENT_VERSION = "main-imagegen-pc03-host/2-content-candidate"
COMPAT_VERSION = "main-imagegen-pc03-host/3-legacy-compat-candidate"
DISPATCHER_VERSION = "main-imagegen-pc03-host/4-dispatcher-candidate"
_FIELDS = {"version", "catalogs", "work_order", "expected_specification", "task_type", "review_ref", "review_pins",
           "proposal", "expected_source_digest", "expected_proposal_digest", "visual_plan",
           "reviewed_request", "prepared_request", "expected_reviewed_request_digest"}


def _require(condition, code, detail):
    if not condition:
        raise TaskError(code, detail)


def _host(path, expected):
    path = Path(path).resolve()
    raw = path.read_bytes()
    _require(sha256(raw).hexdigest() == expected, "MAIN_PC03_HOST_CHANGED", "Pinned PC03 host configuration changed")
    data = strict_json(raw)
    fields = set(data) - {"visual_rule_plan"}
    _require((fields == _FIELDS and data["version"] == VERSION)
             or (fields == _FIELDS | {"expected_content_binding"} and data["version"] == CONTENT_VERSION
                 and type(data["expected_content_binding"]) is dict)
             or (fields == _FIELDS | {"expected_content_binding", "legacy_review_sources"}
                 and data["version"] == COMPAT_VERSION and type(data["expected_content_binding"]) is dict
                 and type(data["legacy_review_sources"]) is list)
             or (fields - {"legacy_review_sources"} == _FIELDS | {"expected_content_binding", "expected_dispatcher_selection_sha256"}
                 and data["version"] == DISPATCHER_VERSION and type(data["expected_content_binding"]) is dict
                 and type(data["expected_dispatcher_selection_sha256"]) is str
                 and type(data.get("legacy_review_sources", [])) is list),
             "MAIN_PC03_HOST_INVALID", "Exact candidate host configuration required")
    catalogs = {}
    for key, ref in data["catalogs"].items():
        _require(type(ref) is dict and set(ref) == {"path", "sha256"}, "MAIN_PC03_CATALOG_INVALID", key)
        catalogs[key] = ((path.parent / ref["path"]).resolve(), ref["sha256"])
    return data, catalogs


def _binding_reasons(request, order, daily, decision, legacy_master):
    compiled = request["compiled"]
    native = compiled["native"]
    reasons = []
    if (compiled["final_prompt"] != native["compiled_prompt"] or
            compiled["prompt_fingerprint"] != native["compiled_prompt_sha256"]):
        reasons.append("MAIN_PC03_NATIVE_PROMPT_MISMATCH")
    if decision["checked_work_order"] != order:
        reasons.append("MAIN_PC03_WORK_ORDER_UNVERIFIED")
    upstream = decision["upstream"]
    if upstream is None:
        return reasons
    identity = upstream["prior"]["product_identity"]
    pc01 = identity["upstream"]["pc01"]
    fields = {fact["attribute"]: fact for fact in pc01["facts"]}
    actual = {key: fact["authoritative_value"] for key,fact in fields.items()}
    if any(actual.get(key) != daily["facts"].get(key) for key in ("product_id", "sku_id", "size", "pieces")):
        reasons.append("MAIN_PC03_PC01_FACT_MISMATCH")
    if fields.get("product_id", {}).get("source_ref") != legacy_master:
        reasons.append("MAIN_PC03_MASTER_REF_MISMATCH")
    visual = upstream["prior"]["visual"]
    if visual is None:
        return reasons
    # Retain the registered MAIN product, character, action, style and scene reference scopes.
    role_map = {"PHOTO": "product", "CHARACTER": "model", "ACTION": "action", "STYLE": "light", "SCENE": "scene"}
    expected = {}
    for role, compiled_role in role_map.items():
        row = visual["roles"].get(role)
        if row is not None:
            refs = row["evidence"] if role == "PHOTO" else [row["reference"]]
            expected[compiled_role] = {(ref["asset_id"],ref["sha256"]) for ref in refs}
    if any(ref["role"] not in role_map.values() for ref in compiled["reference_rules"]):
        reasons.append("MAIN_PC03_REFERENCE_ROLE_UNMAPPED")
    actual_refs = {}
    for ref in compiled["reference_rules"]:
        if ref["role"] in role_map.values():
            actual_refs.setdefault(ref["role"],set()).add((ref["asset_id"],ref["sha256"]))
    if (set(actual_refs) != set(expected) or any(not actual_refs[role] or not actual_refs[role] <= refs
                                                for role,refs in expected.items() if role in actual_refs)):
        reasons.append("MAIN_PC03_REFERENCE_BINDING_MISMATCH")
    return reasons


def _bind_dispatcher_manifest(decision, compiled, order, expected_selection_sha256, binding_reasons, manifest_dir):
    """Retain dispatcher checks in a new content-addressed manifest, never overwrite the original."""
    from copy import deepcopy
    from ecommerce_visual.product_constraints.dispatcher_style_evidence import check_compiled_dispatcher_style
    from ecommerce_visual.product_constraints.pc03_manifest_adapter import _save
    from ecommerce_visual.product_constraints.work_order_manifest import generate_work_order_constraint_manifest

    upstream = decision.get("upstream")
    visual = upstream["prior"]["visual"] if upstream is not None else None
    reasons = check_compiled_dispatcher_style(compiled, order, decision.get("content_binding"), visual,
                                              expected_selection_sha256)
    entry_reasons = list(dict.fromkeys(binding_reasons + reasons))
    ready = decision["constraint_handoff_ready"] is True and not entry_reasons
    check = dict(status="BLOCKED" if reasons else "PASS", reasons=reasons)
    result = dict(decision, dispatcher_style_check=check, constraint_handoff_ready=ready,
        constraint_decision="READY_FOR_HOST_HANDOFF" if ready else "BLOCKED",
        constraint_block_reasons=list(dict.fromkeys(decision["constraint_block_reasons"] + entry_reasons)))
    record = decision["constraint_manifest"]
    if record["status"] == "CREATED":
        body = deepcopy(record["manifest"])
        admission = body["evidence"]["admission"]
        admission.update(dispatcher_style_check=check, constraint_handoff_ready=ready,
            constraint_decision=result["constraint_decision"], constraint_block_reasons=result["constraint_block_reasons"])
        if not reasons:
            admission["dispatcher_style"] = compiled["dispatcher_style"]
        manifest = generate_work_order_constraint_manifest(work_order=body["work_order"],
            content_binding=body["content_binding"], **body["requirements"], evidence=body["evidence"])
        result["constraint_manifest"] = dict(status="CREATED", reference=manifest.reference(),
            manifest=manifest.read(), path=_save(manifest,manifest_dir) if manifest_dir is not None else None)
    return result, entry_reasons


def _evaluate_host_constraints(host,catalogs,order,manifest_dir,compiled_result):
    legacy_sources = frozenset(LegacyReviewBinding(SourceRef(**row["review_ref"]), SourceRef(**row["source_ref"]))
                               for row in host.get("legacy_review_sources", []))
    return ProductGenerationCheck(frozenset(SourceRef(**ref) for ref in host["review_pins"]), legacy_sources).evaluate(
        catalogs=catalogs, work_order=host["work_order"], task_context=order, manifest_dir=manifest_dir,
        expected_specification=host["expected_specification"], task_type=host["task_type"],
        review_ref=SourceRef(**host["review_ref"]) if host["review_ref"] else None,
        proposal=host["proposal"], expected_source_digest=host["expected_source_digest"],
        expected_proposal_digest=host["expected_proposal_digest"], expected_content_binding=host.get("expected_content_binding"),
        work_order_visual_plan=host["visual_plan"],
        visual_rule_plan=host.get("visual_rule_plan"),
        prepared_visual_plan=host["visual_plan"], reviewed_request=host["reviewed_request"],
        prepared_request=host["prepared_request"], compiled_result=compiled_result,
        expected_reviewed_request_digest=host["expected_reviewed_request_digest"])

def check_daily_main_before_prompt(*, identity, pc03_host_path, pc03_host_sha256, manifest_dir):
    """Run the same current MAIN constraint checks while the native Prompt is pending."""
    from ecommerce_visual.entrypoints.codex_daily_assets import load_daily_dispatcher
    host,catalogs = _host(pc03_host_path,pc03_host_sha256)
    dispatcher,selection = load_daily_dispatcher(pc03_host_path=pc03_host_path,pc03_host_sha256=pc03_host_sha256)
    order = host["work_order"]
    _require(type(identity) is TaskIdentity and identity.module == "MAIN" and
             (order["product_id"],order["task_id"],order["run_id"],order["production_line"],order["image_slot_id"]) ==
             (identity.product_id,identity.task_id,identity.run_id,identity.module,identity.slot),
             "MAIN_PC03_WORK_ORDER_MISMATCH","Expected the current MAIN draft")
    dispatcher.verify(work_order=order,content_binding=host["expected_content_binding"])
    decision = _evaluate_host_constraints(host,catalogs,order,manifest_dir,None)
    from ecommerce_visual.product_constraints.dispatcher_selection_evidence import bind_checked_selection
    visual = decision["upstream"]["prior"]["visual"] if decision["upstream"] is not None else None
    selection_errors = []
    try:
        bind_checked_selection(dispatcher,selection,order,host["expected_content_binding"],
                               visual,host["visual_plan"],selection.sha256)
    except (ValueError,KeyError,TypeError) as error:
        selection_errors.append(getattr(error,"code","DISPATCHER_DAILY_SELECTION_INVALID"))
    decision,reasons = _bind_dispatcher_manifest(decision,{},order,selection.sha256,
        ["MAIN_PC03_NATIVE_PROMPT_REQUIRED",*selection_errors],manifest_dir)
    return dict(status="BLOCKED",identity=order,pc03=decision,content_binding=decision.get("content_binding"),
                entry_binding_reasons=reasons,block_reasons=decision["constraint_block_reasons"],
                dispatcher_selection_check=dict(status="BLOCKED" if selection_errors else "PASS",reasons=selection_errors),
                constraint_handoff_ready=False,generation_authorized=False,production_authorized=False)


def check_daily_main_pc03(*, request, host_path, host_sha256, pc03_host_path, pc03_host_sha256,
                          photo_catalog_path=None, photo_catalog_sha256=None, manifest_dir=None):
    """Validate the normal MAIN ingress and PC03 together, without reserving a Run."""
    host, catalogs = _host(pc03_host_path, pc03_host_sha256)
    identity = TaskIdentity(**request["identity"])
    task = request["compiled"]["task"]
    order = dict(product_id=identity.product_id, sku_id=task.get("sku_id"), production_line=identity.module,
                 image_slot_id=identity.slot, task_id=identity.task_id, run_id=identity.run_id)
    _require(host["work_order"] == order, "MAIN_PC03_WORK_ORDER_MISMATCH", "PC03 host and requested MAIN work order differ")
    daily = check_daily_main_pc01(request=request, host_path=host_path, host_sha256=host_sha256,
        photo_catalog_path=photo_catalog_path, photo_catalog_sha256=photo_catalog_sha256)
    # Recheck the already pinned daily host bytes to compare the exact original master reference.
    raw = Path(host_path).read_bytes()
    _require(sha256(raw).hexdigest() == host_sha256, "MAIN_PC01_HOST_CHANGED", "Daily host changed")
    legacy_master = strict_json(raw)["order"]["master_ref"]
    decision = _evaluate_host_constraints(host,catalogs,order,manifest_dir,request["compiled"]["native"])
    binding_reasons = _binding_reasons(request, order, daily, decision, legacy_master)
    if host["version"] == DISPATCHER_VERSION or "dispatcher_style" in request["compiled"]:
        decision, binding_reasons = _bind_dispatcher_manifest(decision, request["compiled"], order,
            host.get("expected_dispatcher_selection_sha256"), binding_reasons, manifest_dir)
    ready = decision["constraint_handoff_ready"] is True and not binding_reasons
    return dict(version=VERSION, status="READY_FOR_HOST_HANDOFF" if ready else "BLOCKED", identity=order,
                pc01=daily, pc03=decision, content_binding=decision.get("content_binding"), entry_binding_reasons=binding_reasons,
                block_reasons=list(dict.fromkeys(decision["constraint_block_reasons"] + binding_reasons + decision["submission_block_reasons"])),
                constraint_handoff_ready=ready, preparation_reserved=False, imagegen_calls=0,
                submission_authorized=False, generation_authorized=False, production_authorized=False)






