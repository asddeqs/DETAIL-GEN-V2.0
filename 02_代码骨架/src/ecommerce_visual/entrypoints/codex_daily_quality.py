"""Codex daily post-render QA entry with a device-configured quality library.

It invokes the existing per-line QA entrypoints and persists their original
reports and repair records. No rendering, retry or delivery is performed.
"""
from hashlib import sha256
from pathlib import Path
import re

from ecommerce_visual.entrypoints.daily_manifest_order import read_daily_frozen_request
from ecommerce_visual.entrypoints.main_imagegen_handoff import submit_daily_main_imagegen_qa
from ecommerce_visual.entrypoints.carousel_work_order_qa import submit_daily_carousel_work_order_to_qa
from ecommerce_visual.entrypoints.sku_work_order import submit_daily_sku_work_order_to_qa
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.quality.engine_r01.task_profiles import build_task_qa_profile
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical

VERSION = "codex-daily-quality/1-candidate"
ROUTER_VERSION = "codex-daily-quality/2-legacy-router-candidate"
ORDER_QA_VERSION = "codex-order-quality-entry/1-candidate"
LIMIT = 8 * 1024 * 1024


def _pin(record):
    if record is None:
        return None
    _require(type(record) is dict and set(record) == {"path", "sha256"},
             "DAILY_QUALITY_PIN_INVALID", "Explicit independent evidence path and SHA required")
    path = Path(record["path"])
    _require(path.is_absolute(), "DAILY_QUALITY_PIN_INVALID", "Use an absolute evidence path")
    return EvidencePin(path, record["sha256"])


def _carousel_replay_inputs(replay, identity, quality_root):
    from ecommerce_visual.execution.image_generation.execution_lock import load_locked_image_execution

    required = {"work_root", "call_sha256", "renderer", "font_pins", "template_review_pin", "product_catalog"}
    optional = {"text_region_pin", "anatomy_review_pin", "structure_observation_pin"}
    queue_field = "codex_visual_queue"
    _require(type(replay) is dict and required <= set(replay) <= required | optional | {queue_field},
             "DAILY_CAROUSEL_REPLAY_INVALID", "Expected locked image, reviewed fonts, template and product catalog")
    _require(all(type(replay[field]) is dict for field in ("template_review_pin", "product_catalog")),
             "DAILY_CAROUSEL_REPLAY_INVALID", "Template review and product catalog must have evidence pins")
    execution_root, renderer = Path(replay["work_root"]), Path(replay["renderer"])
    _require(execution_root.is_absolute() and renderer.is_absolute() and renderer.is_dir(),
             "DAILY_CAROUSEL_REPLAY_INVALID", "Use configured local execution and renderer paths")
    font_records = replay["font_pins"]
    _require(type(font_records) is list and 1 <= len(font_records) <= 2 and all(type(row) is dict for row in font_records),
             "DAILY_CAROUSEL_REPLAY_INVALID", "Expected one or two reviewed font pins")
    font, *additional_fonts = [_pin(row) for row in font_records]
    locked = load_locked_image_execution(work_root=execution_root, identity=identity, call_sha256=replay["call_sha256"])
    scope_pin = None
    if re.fullmatch(r"[A-Za-z0-9_-]+", identity.product_id):
        scope_path = quality_root / "商品质量" / f"{identity.product_id}_轮播结构检查范围_R01.json"
        if scope_path.is_file():
            _require(scope_path.resolve().is_relative_to(quality_root.resolve()),
                     "DAILY_CAROUSEL_SCOPE_PATH_INVALID", "Structure rules must reside in the configured quality library")
            with scope_path.open("rb") as stream:
                raw = stream.read(1024 * 1024 + 1)
            _require(len(raw) <= 1024 * 1024, "DAILY_CAROUSEL_SCOPE_INVALID", "Structure rules are too large")
            scope = strict_json(raw)
            _require(type(scope) is dict and scope.get("schema") == "carousel-structure-scope/1"
                     and scope.get("product_id") == identity.product_id and type(scope.get("slots")) is dict,
                     "DAILY_CAROUSEL_SCOPE_INVALID", "Structure rules must match the work-order product")
            if identity.slot in scope["slots"]:
                scope_pin = EvidencePin(scope_path, sha256(raw).hexdigest())
    result = dict(carousel_composite=dict(locked=locked, font_pin=font, additional_font_pins=tuple(additional_fonts),
                template_review_pin=_pin(replay["template_review_pin"]), renderer=renderer),
                product_catalog=_pin(replay["product_catalog"]), structure_scope_pin=scope_pin,
                **{field: _pin(replay.get(field)) for field in optional})
    if queue_field in replay:
        from functools import partial
        from ecommerce_visual.entrypoints.codex_visual_review import observe_codex_structure

        queue = Path(replay[queue_field])
        _require(queue.is_absolute() and result["structure_observation_pin"] is None,
                 "DAILY_CAROUSEL_REPLAY_INVALID", "Select the Codex queue or saved observation")
        result["structure_observer"] = partial(observe_codex_structure, queue_root=queue)
    return result


def _receipt_qa_inputs(row, task, quality_root, planned_size, planned_standard, *, existing_only=False):
    """Use the original frozen request and receipt, not the tool's local path."""
    qa_order = task["qa_work_order"]
    identity = TaskIdentity(**qa_order["identity"])
    source = qa_order["source"]
    handoff, completed = row["handoff"], row["execution"]
    _require(Path(task["qa_order_path"]).read_bytes() == canonical(qa_order)
             and row["identity"] == identity.to_dict()
             and source["handoff_sha256"] == handoff["record_sha256"]
             and source["execution_record_sha256"] == completed["record_sha256"]
             and source["output_sha256"] == completed["output_sha256"],
             "QA_WORK_ORDER_CONFLICT", "QA work order or original execution changed before submission")
    request_pin = EvidencePin(Path(row["request_path"]), source["request_sha256"])
    receipt_pin = EvidencePin(Path(row["receipt_path"]), source["execution_receipt_sha256"])
    frozen = read_daily_frozen_request(_pinned_bytes(request_pin, LIMIT, "original daily order"), identity)
    _require(frozen.sha256 == source["frozen_sha256"], "QA_WORK_ORDER_SOURCE_MISMATCH", "Frozen request differs from the QA work order")
    inputs = frozen.read()["inputs"]
    if identity.module == "MAIN":
        from ecommerce_visual.entrypoints.main_imagegen_handoff import ENGINE, SCOPE, _digest

        _require(inputs.get("scope") == "SYNTHETIC_TEST_ONLY" or (
            inputs.get("scope") == SCOPE and inputs.get("engine") == ENGINE
            and Path(row["main_run_directory"]).name == "main-imagegen-" + _digest(identity.run_id.encode("utf8"))),
            "MAIN_IMAGEGEN_RUN_INVALID", "MAIN dispatch must retain its native Run and scope")
    from ecommerce_visual.entrypoints.codex_qa_standards import resolve_codex_qa_standard

    image = Path(row["image_path"])
    manifest_dir = Path(row["manifest_dir"])
    profile, standard, standard_path = resolve_codex_qa_standard(qa_order=qa_order, qa_order_path=task["qa_order_path"],
        frozen=frozen, manifest_dir=manifest_dir, image_path=image, quality_root=quality_root,
        planned_size=planned_size, planned_standard=planned_standard, existing_only=existing_only)
    if standard is None:
        return None, None, standard_path
    args = dict(expected_identity=identity, request_pin=request_pin, receipt_pin=receipt_pin,
                manifest_dir=manifest_dir, image_path=image, qa_profile=profile, quality_root=quality_root)
    return args, standard, standard_path


def _prepare_order_quality_standards(*, order_path, order_sha256, style_path, style_sha256,
                                     quality_root, run_ids=None, planned_sizes_by_run=None, planned_standards_by_run=None,
                                     existing_only=False):
    from ecommerce_visual.entrypoints.codex_qa_work_orders import _prepare_codex_qa_work_orders

    root = Path(quality_root)
    _require(root.is_absolute() and root.is_dir() and (root / "BadCase记录").is_dir(),
             "DAILY_QUALITY_LIBRARY_REQUIRED", "Configure the existing quality library")
    batch, rows = _prepare_codex_qa_work_orders(order_path=order_path, order_sha256=order_sha256,
        style_path=style_path, style_sha256=style_sha256, run_ids=run_ids, existing_only=existing_only)
    selected = set(rows)
    sizes = {} if planned_sizes_by_run is None else planned_sizes_by_run
    _require(type(sizes) is dict and set(sizes) <= selected, "DAILY_QUALITY_UNKNOWN_RUN", "Geometry must belong to a selected Run")
    plans = {} if planned_standards_by_run is None else planned_standards_by_run
    _require(type(plans) is dict and set(plans) <= selected, "DAILY_QUALITY_UNKNOWN_RUN", "Standards must belong to a selected Run")
    results = []
    qa_inputs = {}
    for task in batch["tasks"]:
        identity = TaskIdentity(**task["identity"])
        row = rows[identity.run_id]
        result = dict(task)
        if task["status"] == "WAITING_QA":
            try:
                args, standard, path = _receipt_qa_inputs(row, task, root, sizes.get(identity.run_id), plans.get(identity.run_id),
                                                          existing_only=existing_only)
                if standard is None:
                    result["status"] = "WAITING_QA_EXECUTION"
                else:
                    qa_inputs[identity.run_id] = args
                    result.update(status="QA_STANDARD_READY", qa_standard=standard, qa_standard_path=str(path))
            except (ValueError, OSError, KeyError, TypeError) as error:
                result.update(status="QA_ENTRY_BLOCKED", error=dict(code=getattr(error, "code", "DAILY_QUALITY_ENTRY_FAILED"),
                                                                       message=str(error)))
        results.append(result)
    return batch, results, qa_inputs


def _order_quality_result(batch, results, ready_status):
    counts = {}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    return dict(version=ORDER_QA_VERSION, order_id=batch["order_id"], order_sha256=batch["order_sha256"],
                style_sha256=batch["style_sha256"], counts=counts, tasks=results,
                source_receipt_summary_sha256=batch["source_receipt_summary_sha256"], source_child_orders=batch["source_child_orders"],
                status=ready_status if results and all(row["status"] == ready_status for row in results) else "REQUIRES_ATTENTION",
                production_authorized=False, delivery_authorized=False)


def read_codex_order_quality_standards(*, order_path, order_sha256, style_path, style_sha256, quality_root,
                                       run_ids=None, planned_sizes_by_run=None, planned_standards_by_run=None):
    """Resolve and persist each QA work order's technical and manifest standards before QA."""
    batch, results, _ = _prepare_order_quality_standards(order_path=order_path, order_sha256=order_sha256,
        style_path=style_path, style_sha256=style_sha256, quality_root=quality_root, run_ids=run_ids,
        planned_sizes_by_run=planned_sizes_by_run, planned_standards_by_run=planned_standards_by_run)
    return _order_quality_result(batch, results, "QA_STANDARD_READY")


def _attach_collected_result(result, args, qa, execution, reused):
    from ecommerce_visual.entrypoints.codex_qa_results import collect_qa_run_result

    source = result["qa_work_order"]["source"]
    result.update(status="RECEIVED_BY_QA", execution_record_sha256=source["execution_record_sha256"],
                  output_sha256=source["output_sha256"], qa_receipt=qa, qa_passed=qa["qa_passed"],
                  qa_execution=execution, qa_execution_reused=reused)
    try:
        record, path = collect_qa_run_result(result, args, qa, execution)
        result.update(qa_result=record, qa_result_path=str(path))
    except Exception as error:
        result.update(status="QA_RESULT_BLOCKED", error=dict(code=getattr(error, "code", "QA_RESULT_COLLECTION_FAILED"),
                                                                message=str(error)))


def collect_codex_order_quality_results(*, order_path, order_sha256, style_path, style_sha256, quality_root,
                                        run_ids=None, planned_sizes_by_run=None, planned_standards_by_run=None):
    """Recover validated QA receipts and BAD CASE references without executing QA."""
    from ecommerce_visual.entrypoints.codex_qa_execution import recover_codex_qa_task

    batch, results, qa_inputs = _prepare_order_quality_standards(order_path=order_path, order_sha256=order_sha256,
        style_path=style_path, style_sha256=style_sha256, quality_root=quality_root, run_ids=run_ids,
        planned_sizes_by_run=planned_sizes_by_run, planned_standards_by_run=planned_standards_by_run, existing_only=True)
    for result in results:
        if result["status"] == "QA_STANDARD_READY":
            try:
                args = qa_inputs[result["identity"]["run_id"]]
                recovered = recover_codex_qa_task(result, args)
                if recovered is None:
                    result["status"] = "WAITING_QA_EXECUTION"
                    continue
                _attach_collected_result(result, args, *recovered)
                if result["status"] == "RECEIVED_BY_QA":
                    result["status"] = "QA_RESULT_COLLECTED"
            except Exception as error:
                code = getattr(error, "code", "QA_RESULT_COLLECTION_FAILED")
                result.update(status="WAITING_QA_EXECUTION" if code == "QA_EXECUTION_BUSY" else "QA_RESULT_BLOCKED", error=dict(code=code,
                                                                        message=str(error)))
    return _order_quality_result(batch, results, "QA_RESULT_COLLECTED")


def submit_codex_order_quality(*, order_path, order_sha256, style_path, style_sha256,
                               quality_root, run_ids=None, planned_sizes_by_run=None, planned_standards_by_run=None):
    """Submit verified final execution receipts with their bound standards to existing shared QA."""
    from ecommerce_visual.entrypoints.pc04_qa_connection import submit_daily_manifest_to_qa
    from ecommerce_visual.entrypoints.codex_qa_execution import execute_codex_qa_task

    batch, results, qa_inputs = _prepare_order_quality_standards(order_path=order_path, order_sha256=order_sha256,
        style_path=style_path, style_sha256=style_sha256, quality_root=quality_root, run_ids=run_ids,
        planned_sizes_by_run=planned_sizes_by_run, planned_standards_by_run=planned_standards_by_run)
    for result in results:
        if result["status"] == "QA_STANDARD_READY":
            try:
                identity = TaskIdentity(**result["identity"])
                args = qa_inputs[identity.run_id]
                # All three lines use the original manifest-based PC04 QA.
                # MAIN's saved copy may have a different local filename from
                # the host return. The original receipt and SHA stay intact.
                submit = {"MAIN": submit_daily_manifest_to_qa,
                          "CAROUSEL": submit_daily_carousel_work_order_to_qa,
                          "SKU": submit_daily_sku_work_order_to_qa}[identity.module]
                qa, execution, reused = execute_codex_qa_task(result, args, submit)
                _attach_collected_result(result, args, qa, execution, reused)
            except Exception as error:
                code = getattr(error, "code", "DAILY_QUALITY_ENTRY_FAILED")
                result.update(status="WAITING_QA_EXECUTION" if code == "QA_EXECUTION_BUSY" else "QA_ENTRY_BLOCKED", error=dict(code=code,
                                                                       message=str(error)))
    return _order_quality_result(batch, results, "RECEIVED_BY_QA")


def submit_codex_daily_quality(*, host_path, host_sha256):
    """Read a pinned device host and submit the same completed order to QA."""
    host = strict_json(_pinned_bytes(_pin(dict(path=str(host_path),sha256=host_sha256)), LIMIT, "daily QA host"))
    required = {"version","work_order","request_pin","execution_receipt_pin","image_path","quality_root"}
    optional = {"observation_pin","review_pin","formal_authority_pin","planned_output","carousel_replay"}
    routed = host.get("version") == ROUTER_VERSION
    if routed:
        required.add("purpose")
        optional.update(("manifest_dir","legacy_evidence"))
        _require(host.get("purpose") == "QA_EXISTING_OUTPUT","DAILY_QUALITY_PURPOSE_INVALID",
                 "This entrance checks an existing output")
    else:
        required.add("manifest_dir")
    _require(type(host) is dict and required <= set(host) <= required | optional and
             host["version"] in (VERSION,ROUTER_VERSION),
             "DAILY_QUALITY_HOST_INVALID", "Exact work order, output, quality library and evidence required")
    identity = TaskIdentity(**host["work_order"])
    request_pin, receipt_pin = _pin(host["request_pin"]), _pin(host["execution_receipt_pin"])
    frozen = read_daily_frozen_request(_pinned_bytes(request_pin,LIMIT,"daily order"),identity)
    snapshot = frozen.read()
    receipt = strict_json(_pinned_bytes(receipt_pin,LIMIT,"daily execution receipt"))
    path = Path(host["image_path"])
    root = Path(host["quality_root"])
    manifest_dir = Path(host["manifest_dir"]) if host.get("manifest_dir") is not None else None
    _require(path.is_absolute() and root.is_absolute() and (manifest_dir is None or manifest_dir.is_absolute()),
             "DAILY_QUALITY_PATH_INVALID", "Use absolute device paths")
    legacy = False
    if routed:
        from ecommerce_visual.entrypoints.work_order_router import route_work_order, QA_EXISTING_OUTPUT
        route = route_work_order(expected_identity=identity,request_pin=request_pin,
                                 purpose=QA_EXISTING_OUTPUT,manifest_dir=manifest_dir)
        legacy = route["route"] == "LEGACY_QA"
        _require(legacy == ("legacy_evidence" in host),"DAILY_QUALITY_LEGACY_EVIDENCE_MISMATCH",
                 "Only a recognized old order accepts historical evidence")
    else:
        _require(manifest_dir is not None,"DAILY_QA_MANIFEST_DIRECTORY_INVALID","Original manifest directory required")
    _require("carousel_replay" not in host or (identity.module == "CAROUSEL" and not legacy),
             "DAILY_CAROUSEL_REPLAY_INVALID", "Composition replay requires an original daily carousel Run")
    common = dict(receipt_pin=receipt_pin, manifest_dir=manifest_dir,
                  observation_pin=_pin(host.get("observation_pin")), review_pin=_pin(host.get("review_pin")),
                  formal_authority_pin=_pin(host.get("formal_authority_pin")), quality_root=root)
    plan = host.get("planned_output")
    if identity.module == "MAIN":
        _require(request_pin.path.name == "dispatch.json" and path == Path(receipt["output_path"]),
                 "DAILY_QUALITY_OUTPUT_MISMATCH", "MAIN requires its exact dispatch and output path")
        _require(plan is None, "DAILY_QUALITY_PLAN_INVALID", "MAIN geometry is already in the frozen dispatch")
        if not legacy:
            return submit_daily_main_imagegen_qa(run_directory=request_pin.path.parent,
                                                 request_sha256=request_pin.sha256, **common)
        plan = dict(expected_size=snapshot["inputs"]["binding"]["expected_size"],
                    input_root=str(path.parent),filename_pattern=re.escape(path.name))
    _require(type(plan) is dict and set(plan) == {"expected_size","input_root","filename_pattern"},
             "DAILY_QUALITY_PLAN_INVALID", "Use the previously planned output geometry, source root and filename rule")
    # SKU carries the chosen template canvas when available. Older orders use
    # the independently pinned host's original planned output dimensions.
    canvas = snapshot["inputs"].get("canvas")
    if identity.module == "SKU" and isinstance(canvas,dict) and {"width","height"} <= set(canvas):
        _require(list(plan["expected_size"]) == [canvas["width"],canvas["height"]],
                 "DAILY_QUALITY_PLAN_MISMATCH", "SKU geometry differs from the frozen template")
    profile = build_task_qa_profile(production_line=identity.module,expected_slots=(identity.slot,),
        expected_size=plan["expected_size"],delivery_root=plan["input_root"],filename_pattern=plan["filename_pattern"],
        report_dir=str(root/"质检报告"))
    if legacy:
        from ecommerce_visual.entrypoints.legacy_work_order_qa import submit_legacy_work_order_to_qa
        evidence = host["legacy_evidence"]
        _require(type(evidence) is dict and
                 {"expected_output_sha256","checklist_pin","reference_pin","reference_image_pins"} <= set(evidence) <=
                 {"expected_output_sha256","checklist_pin","reference_pin","reference_image_pins","expected_content_binding","size_review_pin"} and
                 type(evidence["reference_image_pins"]) is list and bool(evidence["reference_image_pins"]) and
                 common["observation_pin"] is not None and common["review_pin"] is None and common["formal_authority_pin"] is None,
                 "DAILY_QUALITY_LEGACY_EVIDENCE_INVALID","Historical checklist, observation and original references required")
        return submit_legacy_work_order_to_qa(expected_identity=identity,request_pin=request_pin,receipt_pin=receipt_pin,
            image_path=path,expected_output_sha256=evidence["expected_output_sha256"],checklist_pin=_pin(evidence["checklist_pin"]),
            observation_pin=common["observation_pin"],reference_pin=_pin(evidence["reference_pin"]),
            reference_image_pins=[_pin(item) for item in evidence["reference_image_pins"]],
            expected_content_binding=evidence.get("expected_content_binding"),size_review_pin=_pin(evidence.get("size_review_pin")),
            qa_profile=profile,quality_root=root)
    submit = submit_daily_carousel_work_order_to_qa if identity.module == "CAROUSEL" else submit_daily_sku_work_order_to_qa
    if "carousel_replay" in host:
        common.update(_carousel_replay_inputs(host["carousel_replay"], identity, root))
    return submit(expected_identity=identity,request_pin=request_pin,image_path=path,qa_profile=profile,**common)


