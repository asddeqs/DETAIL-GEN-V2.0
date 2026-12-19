"""Live PC03 preflight shared by the CAROUSEL and SKU daily entrypoints."""
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.product_pc03_r06 import ProductGenerationCheck
from ecommerce_visual.product_constraints.legacy_review_compat import LegacyReviewBinding
from ecommerce_visual.product_constraints.work_order_manifest import WorkOrderConstraintManifest
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json

VERSION = "daily-pc03-host/1-candidate"
DISPATCHER_VERSION = "daily-pc03-host/2-dispatcher-candidate"
_FIELDS = {"version", "catalogs", "work_order", "expected_specification", "task_type",
           "review_ref", "review_pins", "proposal", "expected_source_digest",
           "expected_content_binding", "expected_proposal_digest", "visual_plan",
           "reviewed_request", "prepared_request", "expected_reviewed_request_digest"}


def _require(condition, code, detail):
    if not condition:
        raise TaskError(code, detail)


def check_daily_pc03(*, identity, pc03_host_path, pc03_host_sha256, manifest_dir, compiled_result,
                     dispatcher=None, selection=None):
    """Read the host's independently pinned order, execute PC03 and verify its saved manifest."""
    if identity is None:
        from ecommerce_visual.services.asset_dispatcher import AssetDispatcher
        _require(type(dispatcher) is AssetDispatcher and dispatcher.work_order["production_line"] == "DETAIL",
                 "DAILY_PC03_IDENTITY_INVALID", "Expected a native DETAIL child work order")
        order = dispatcher.work_order
    else:
        _require(type(identity) is TaskIdentity and identity.module in ("CAROUSEL", "SKU"),
                 "DAILY_PC03_IDENTITY_INVALID", "Expected an exact CAROUSEL or SKU identity")
        order = dict(product_id=identity.product_id, sku_id=identity.sku_id, production_line=identity.module,
                     image_slot_id=identity.slot, task_id=identity.task_id, run_id=identity.run_id)
    _require(pc03_host_path is not None and pc03_host_sha256 is not None,
             "DAILY_PC03_HOST_REQUIRED", "Daily execution requires a pinned PC03 host")
    _require(manifest_dir is not None and Path(manifest_dir).is_absolute(),
             "DAILY_PC03_MANIFEST_DIRECTORY_REQUIRED", "Use an absolute manifest directory")
    path = Path(pc03_host_path).resolve()
    raw = path.read_bytes()
    _require(sha256(raw).hexdigest() == pc03_host_sha256,
             "DAILY_PC03_HOST_CHANGED", "PC03 host bytes differ")
    host = strict_json(raw)
    _require(type(host) is dict and _FIELDS <= set(host)
             and set(host) <= _FIELDS | {"legacy_review_sources", "variations", "expected_dispatcher_selection_sha256", "visual_rule_plan"}
             and host["version"] in (VERSION, DISPATCHER_VERSION) and type(host["expected_content_binding"]) is dict
             and ((host["version"] == DISPATCHER_VERSION) == ("expected_dispatcher_selection_sha256" in host)),
             "DAILY_PC03_HOST_INVALID", "Expected the daily PC03 host contract")
    _require(host["work_order"] == order, "DAILY_PC03_ORDER_MISMATCH", "PC03 host belongs to another work order")
    dispatcher_required = host["version"] == DISPATCHER_VERSION
    if dispatcher_required and dispatcher is None and selection is None:
        from ecommerce_visual.entrypoints.codex_daily_assets import load_daily_dispatcher
        dispatcher, selection = load_daily_dispatcher(pc03_host_path=path, pc03_host_sha256=pc03_host_sha256)
    _require((dispatcher is not None and selection is not None) if dispatcher_required else
             (dispatcher is None and selection is None), "DAILY_PC03_DISPATCHER_REQUIRED", "Use the matching dispatcher host contract")
    if dispatcher_required:
        from ecommerce_visual.services.asset_dispatcher import AssetDispatcher, AssetSelection
        _require(type(dispatcher) is AssetDispatcher and type(selection) is AssetSelection,
                 "DAILY_PC03_DISPATCHER_REQUIRED", "Bound selection required")
        dispatcher.verify(work_order=order, content_binding=host["expected_content_binding"])
        _require(selection.sha256 == host["expected_dispatcher_selection_sha256"],
                 "DISPATCHER_DAILY_SELECTION_MISMATCH", "Original selection digest differs")
        selected = selection.read()
        dispatcher.verify(work_order=selected["work_order"], content_binding=selected["content_binding"])
    catalogs = {}
    for name, ref in host["catalogs"].items():
        _require(type(ref) is dict and set(ref) == {"path", "sha256"},
                 "DAILY_PC03_CATALOG_INVALID", name)
        catalogs[name] = ((path.parent / ref["path"]).resolve(), ref["sha256"])
    legacy = frozenset(LegacyReviewBinding(SourceRef(**row["review_ref"]), SourceRef(**row["source_ref"]))
                       for row in host.get("legacy_review_sources", []))
    decision = ProductGenerationCheck(
        frozenset(SourceRef(**ref) for ref in host["review_pins"]), legacy).evaluate(
        catalogs=catalogs, work_order=order, task_context=order, manifest_dir=manifest_dir,
        expected_specification=host["expected_specification"], task_type=host["task_type"],
        review_ref=SourceRef(**host["review_ref"]) if host["review_ref"] else None,
        proposal=host["proposal"], variations=host.get("variations"),
        expected_source_digest=host["expected_source_digest"],
        expected_content_binding=host["expected_content_binding"],
        expected_proposal_digest=host["expected_proposal_digest"],
        work_order_visual_plan=host["visual_plan"], prepared_visual_plan=host["visual_plan"],
        visual_rule_plan=host.get("visual_rule_plan"),
        reviewed_request=host["reviewed_request"], prepared_request=host["prepared_request"],
        compiled_result=compiled_result, expected_reviewed_request_digest=host["expected_reviewed_request_digest"])
    if dispatcher_required:
        decision = _bind_dispatcher_selection(decision, dispatcher, selection, host, order, manifest_dir)
    record = decision["constraint_manifest"]
    if record["status"] == "CREATED":
        reference = record["reference"]
        manifest = WorkOrderConstraintManifest(Path(record["path"]).read_bytes(), reference["sha256"])
        body = manifest.read()
        _require(manifest.reference() == reference and body == record["manifest"]
                 and body["work_order"] == order and body["content_binding"] == host["expected_content_binding"]
                 and body["evidence"]["admission"]["constraint_handoff_ready"] == decision["constraint_handoff_ready"],
                 "DAILY_PC03_MANIFEST_MISMATCH", "Saved manifest differs from the work order or decision")
    else:
        _require(not decision["constraint_handoff_ready"],
                 "DAILY_PC03_MANIFEST_REQUIRED", "A ready order requires its saved manifest")
    return dict(status=decision["constraint_decision"], identity=order, pc03=decision,
                constraint_handoff_ready=decision["constraint_handoff_ready"],
                block_reasons=list(decision["constraint_block_reasons"]),
                generation_authorized=False, production_ready=False)


def _bind_dispatcher_selection(decision, dispatcher, selection, host, order, manifest_dir):
    from copy import deepcopy
    from ecommerce_visual.product_constraints.dispatcher_selection_evidence import bind_checked_selection
    from ecommerce_visual.product_constraints.pc03_manifest_adapter import _save
    from ecommerce_visual.product_constraints.work_order_manifest import generate_work_order_constraint_manifest

    upstream = decision.get("upstream")
    visual = upstream["prior"]["visual"] if upstream is not None else None
    reasons = []
    evidence = None
    try:
        evidence = bind_checked_selection(dispatcher, selection, order, host["expected_content_binding"],
                                          visual, host["visual_plan"], host["expected_dispatcher_selection_sha256"])
    except (ValueError, KeyError, TypeError) as error:
        reasons.append(getattr(error, "code", "DISPATCHER_DAILY_SELECTION_INVALID"))
    check = dict(status="BLOCKED" if reasons else "PASS", reasons=reasons)
    blocked = list(dict.fromkeys(decision["constraint_block_reasons"] + reasons))
    if order["production_line"] == "DETAIL":
        blocked.append("DETAIL_DAILY_EXECUTION_CONTRACT_REQUIRED")
    ready = decision["constraint_handoff_ready"] and not blocked
    result = dict(decision, dispatcher_selection_check=check, constraint_handoff_ready=ready,
                  constraint_decision="READY_FOR_HOST_HANDOFF" if ready else "BLOCKED", constraint_block_reasons=blocked)
    if evidence is not None:
        result["dispatcher_selection"] = evidence
    record = decision["constraint_manifest"]
    if record["status"] == "CREATED":
        body = deepcopy(record["manifest"])
        admission = body["evidence"]["admission"]
        admission.update(dispatcher_selection_check=check, constraint_handoff_ready=ready,
                         constraint_decision=result["constraint_decision"], constraint_block_reasons=blocked)
        if evidence is not None:
            admission["dispatcher_selection"] = evidence
        manifest = generate_work_order_constraint_manifest(work_order=body["work_order"],content_binding=body["content_binding"],
                    **body["requirements"],evidence=body["evidence"])
        result["constraint_manifest"] = dict(status="CREATED",reference=manifest.reference(),manifest=manifest.read(),
                                             path=_save(manifest,manifest_dir))
    return result


def check_daily_detail_pc03(*, dispatcher=None, selection=None, pc03_host_path, pc03_host_sha256, manifest_dir, compiled_result=None):
    """Read-only native DETAIL child preflight; no MAIN/CAROUSEL/SKU dispatch identity is fabricated."""
    if dispatcher is None and selection is None:
        from ecommerce_visual.entrypoints.codex_daily_assets import load_daily_dispatcher
        dispatcher, selection = load_daily_dispatcher(pc03_host_path=pc03_host_path, pc03_host_sha256=pc03_host_sha256)
    return check_daily_pc03(identity=None, dispatcher=dispatcher, selection=selection,
        pc03_host_path=pc03_host_path, pc03_host_sha256=pc03_host_sha256, manifest_dir=manifest_dir,
        compiled_result=compiled_result)


def selected_roles(checked):
    upstream = checked["pc03"].get("upstream")
    visual = upstream["prior"]["visual"] if upstream is not None else None
    return visual["roles"] if visual is not None else {}


def block_entry(checked, reasons):
    """Keep native input mismatches distinct from the original PC03 evidence."""
    if reasons:
        return dict(checked, status="BLOCKED", constraint_handoff_ready=False,
                    entry_binding_reasons=reasons,
                    block_reasons=list(dict.fromkeys(checked["block_reasons"] + reasons)))
    return dict(checked, entry_binding_reasons=[])
