"""Candidate dispatch of a pinned Codex order to existing production entrances."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import re

from ecommerce_visual.entrypoints.codex_order_style import VERSION as STYLE_VERSION
from ecommerce_visual.entrypoints.codex_work_orders import VERSION as ORDER_VERSION
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity, validate_batch, verify_return_identity
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import digest


VERSION = "codex-task-dispatch/1-candidate"
_INPUT_FIELDS = {
    "MAIN": {"request", "host_path", "host_sha256", "approval_path", "approval_sha256",
             "photo_catalog_path", "photo_catalog_sha256"},
    "CAROUSEL": {"batch", "files", "compiled_result", "resolve_character"},
    "SKU": {"owner_facts", "templates", "canvas_ratio", "photo_bytes", "photo_sha256", "render", "compiled_result", "reconcile", "shared_subject_evidence"},
}
_HOST_FIELDS = {"pc03_host_path", "pc03_host_sha256"}
_REQUIRED_FIELDS = {
    "MAIN": {"request", "host_path", "host_sha256", "approval_path", "approval_sha256"},
    "CAROUSEL": {"batch", "files"},
    "SKU": {"owner_facts", "templates", "canvas_ratio", "photo_bytes", "photo_sha256", "render"},
}


def _need(condition, code, reason):
    if not condition:
        raise TaskError(code, reason)


def _read(path, pin):
    raw = Path(path).read_bytes()
    _need(sha256(raw).hexdigest() == pin, "CODEX_DISPATCH_SOURCE_CHANGED", str(path))
    return strict_json(raw)


def _record(path, pin, version):
    value = _read(path, pin)
    _need(value.get("version") == version and value.get("record_sha256") ==
          digest({key: item for key, item in value.items() if key != "record_sha256"}),
          "CODEX_DISPATCH_RECORD_INVALID", str(path))
    return value


def _context(identity):
    return dict(product_id=identity.product_id, sku_id=identity.sku_id, production_line=identity.module,
                image_slot_id=identity.slot, task_id=identity.task_id, run_id=identity.run_id)


def _plan(order_path, order_sha256, style_path, style_sha256):
    order = _record(order_path, order_sha256, ORDER_VERSION)
    style = _record(style_path, style_sha256, STYLE_VERSION)
    _need(style["order_id"] == order["order_id"] and style["order_sha256"] == order_sha256
          and style["product_id"] == order["request"]["product_id"],
          "CODEX_DISPATCH_ORDER_MISMATCH", "Style binding belongs to another parent order")
    children, styled = order["child_orders"], style["child_orders"]
    _need(len(children) == len(styled), "CODEX_DISPATCH_CHILD_MISMATCH", "Child coverage differs")
    identities = []
    for child, bound in zip(children, styled, strict=True):
        line = child["order"]["production_line"]
        _need(child["child_order_id"] == bound["child_order_id"] and line == bound["production_line"]
              and child["parent_order_id"] == order["order_id"] and child["product_id"] == style["product_id"]
              and len(child["tasks"]) == len(bound["tasks"]),
              "CODEX_DISPATCH_CHILD_MISMATCH", "Child order or task coverage differs")
        for task, binding in zip(child["tasks"], bound["tasks"], strict=True):
            identity = TaskIdentity(**task["identity"])
            _need(identity.to_dict() == binding["identity"] and identity.module == line
                  and identity.product_id == style["product_id"],
                  "CODEX_DISPATCH_RUN_MISMATCH", "Task and style Run differ")
            if binding["status"] == "STYLE_REFERENCE_MATCHED":
                _need(binding["color_style"] == style["color_style"] and
                      binding["style_requirement"]["expected_reference"] == style["color_style"]["style_reference"],
                      "CODEX_DISPATCH_STYLE_MISMATCH", "Task differs from the shared color lock")
            identities.append(identity)
    validate_batch(identities)
    return order, style


def prepare_codex_task_assets(*, order_path, order_sha256, style_path, style_sha256, run_id,
                              config_path, config_sha256, catalogs, visual_plan, visual_rule_plan, task_type,
                              constraint_inputs=None, prompt_inputs=None):
    """Build the existing daily asset host using the selected task and style."""
    from ecommerce_visual.entrypoints.specification_work_order import (
        prepare_specification_work_order, prepare_specification_daily_assets, bind_specification_main_order,
    )

    order, style = _plan(order_path, order_sha256, style_path, style_sha256)
    _need(config_sha256 == order["catalog_sha256"] and catalogs["style"]["sha256"] == style["style_catalog_sha256"],
          "CODEX_DISPATCH_CATALOG_MISMATCH", "Use the original product and style catalog pins")
    for child, styled in zip(order["child_orders"], style["child_orders"], strict=True):
        for task, binding in zip(child["tasks"], styled["tasks"], strict=True):
            identity = TaskIdentity(**task["identity"])
            if identity.run_id != run_id:
                continue
            _need(binding["status"] == "STYLE_REFERENCE_MATCHED", "CODEX_DISPATCH_STYLE_REQUIRED", run_id)
            plan = deepcopy(visual_plan)
            supplied = plan["requirements"].get("STYLE")
            expected = binding["style_requirement"]
            if supplied is None:
                plan["requirements"]["STYLE"] = deepcopy(expected)
            elif supplied != expected:
                _need(identity.module == "MAIN" and type(supplied) is dict and set(supplied) == set(expected)
                      and supplied["expected_reference"] == expected["expected_reference"]
                      and supplied["tags"] == expected["tags"]
                      and supplied["uses"] in (["lighting", "tone"], ["tone", "lighting"]),
                      "CODEX_DISPATCH_STYLE_MISMATCH", "Style plan cannot override the lock")
            root = Path(order_path).resolve().parent / "dispatch-inputs"
            root.mkdir(exist_ok=True)
            root = root / digest(identity.to_dict())
            root.mkdir(exist_ok=True)
            prepared = prepare_specification_work_order(config_path=config_path, config_sha256=config_sha256,
                work_root=root, **task["specification_request"])
            _need(prepared["identity"] == identity.to_dict(), "CODEX_DISPATCH_RUN_MISMATCH", "Specification identity differs")
            result = prepare_specification_daily_assets(prepared, catalogs=catalogs, visual_plan=plan,
                visual_rule_plan=visual_rule_plan, task_type=task_type, work_root=root,
                constraint_inputs=constraint_inputs, prompt_inputs=prompt_inputs)
            _need(result["work_order"] == _context(identity), "CODEX_DISPATCH_RUN_MISMATCH", "Asset selection differs")
            if identity.module == "MAIN":
                host = bind_specification_main_order(prepared, host_path=root / "pc01-host.json")
                result = dict(result, pc01_host_path=str(root / "pc01-host.json"), pc01_host_sha256=host["host_sha256"])
            return result
    raise TaskError("CODEX_DISPATCH_UNKNOWN_RUN", run_id)


def _verify_native_packet(identity, binding, style, child, packet):
    from ecommerce_visual.entrypoints.codex_daily_assets import load_daily_dispatcher

    _need(type(packet) is dict and _HOST_FIELDS | _REQUIRED_FIELDS[identity.module] <= set(packet)
          and set(packet) <= _INPUT_FIELDS[identity.module] | _HOST_FIELDS,
          "CODEX_DISPATCH_INPUT_SCOPE", "Native inputs must belong to the requested line")
    if identity.module == "SKU" and packet.get("reconcile") is not None:
        _need(callable(packet["reconcile"]), "IMAGE_EXECUTION_POLICY_INVALID", "SKU result lookup must be callable")
    if identity.module == 'SKU' and packet.get('shared_subject_evidence') is not None:
        from ecommerce_visual.production.candidates.sku_svg_renderer import SkuSvgRenderer
        _need(type(packet['render']) is SkuSvgRenderer, 'SKU_RENDER_SCOPE_INVALID',
              'Shared subject orders require the native SKU SVG renderer')
    host = _read(packet["pc03_host_path"], packet["pc03_host_sha256"])
    order = _context(identity)
    requirement = host["visual_plan"]["requirements"]["STYLE"]
    checked = binding["style_requirement"]
    _need(host["work_order"] == order, "CODEX_DISPATCH_RUN_MISMATCH", "PC03 host belongs to another Run")
    _need(host["catalogs"]["style"]["sha256"] == style["style_catalog_sha256"]
          and requirement.get("expected_reference") == checked["expected_reference"]
          and set(checked["uses"]) <= set(requirement.get("uses", []))
          and set(checked["tags"]) <= set(requirement.get("tags", [])),
          "CODEX_DISPATCH_STYLE_MISMATCH", "Native style plan differs from the confirmed reference")
    dispatcher, selection = load_daily_dispatcher(pc03_host_path=packet["pc03_host_path"],
                                                   pc03_host_sha256=packet["pc03_host_sha256"])
    selected = selection.read()["visual"]["roles"].get("STYLE", {})
    _need(dispatcher.work_order == order and selected.get("requested_context") == order
          and selected.get("reference") == checked["expected_reference"]
          and selected.get("evidence", {}).get("palette") == binding["color_style"]["palette"],
          "CODEX_DISPATCH_STYLE_MISMATCH", "Saved selection differs from the locked Run or palette")

    if identity.module == "MAIN":
        request = packet["request"]
        _need(request["identity"] == identity.to_dict(), "CODEX_DISPATCH_RUN_MISMATCH", "MAIN request differs")
        m07 = request["compiled"]["module_outputs"]["M07"]
        _need(all(m07["parameters"].get(key) == value for key, value in binding["color_style"]["palette"].items())
              and m07["style"]["style_source"] == checked["expected_reference"]["asset_id"]
              and m07["style"]["style_version"] == checked["expected_reference"]["version"],
              "CODEX_DISPATCH_STYLE_MISMATCH", "MAIN compiled palette differs")
    elif identity.module == "CAROUSEL":
        batch = packet["batch"]
        expected = [task["identity"] for task in child["tasks"]]
        snapshots = [task.read() for task in batch.tasks]
        _need([task["identity"] for task in snapshots] == expected and batch.product_id == identity.product_id,
              "CODEX_DISPATCH_RUN_MISMATCH", "Carousel batch differs from its child order")
        _need(all(task["inputs"].get("color_style") == binding["color_style"] for task in snapshots),
              "CODEX_DISPATCH_STYLE_MISMATCH", "Carousel batch palette differs")

    if identity.module != "MAIN" and packet.get("compiled_result") is not None:
        compiled = packet["compiled_result"]
        if compiled.get("compile_status") == "PASS":
            slots = compiled["slot_inputs"]
            visual = slots["SLOT-VISUAL_PARAMETER"]["exchange"]["slot_payload"]
            confirmed = slots["SLOT-STYLE_CONFIRMATION"]["exchange"]["slot_payload"]
            _need(all(visual.get(key) == value for key, value in binding["color_style"]["palette"].items())
                  and confirmed["style_source"] == checked["expected_reference"]["asset_id"]
                  and confirmed["style_version"] == checked["expected_reference"]["version"],
                  "CODEX_DISPATCH_STYLE_MISMATCH", "Compiled palette differs")
    return dict(work_order=order, content_binding=dispatcher.content_binding, selection_sha256=selection.sha256,
                pc03_host_sha256=packet["pc03_host_sha256"])


def _call_native(identity, packet, binding, root):
    arguments = dict(packet, manifest_dir=root / "manifests")
    if identity.module == "MAIN":
        from ecommerce_visual.entrypoints.main_imagegen_daily import prepare_daily_main_imagegen
        return prepare_daily_main_imagegen(**arguments, work_root=root)
    if identity.module == "CAROUSEL":
        from ecommerce_visual.entrypoints.carousel_imagegen_handoff import prepare_daily_carousel_imagegen
        return prepare_daily_carousel_imagegen(**arguments, slot=identity.slot)
    from ecommerce_visual.entrypoints.sku_work_order import render_daily_sku_work_order
    from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings, SkuStyleAssignment

    ref = binding["color_style"]["style_reference"]
    assignment = SkuStyleAssignment(**ref, production_lines=("SKU",))
    bindings = SkuRunBindings([identity], styles={identity.run_id: assignment})
    if callable(arguments.get("render")):
        from ecommerce_visual.adapters.image_generation.native_adapters import locked_sku_render_callback
        renderer = arguments['render']
        arguments["render"] = locked_sku_render_callback(work_root=root.parent.parent,
            manifest_dir=arguments["manifest_dir"], renderer=renderer, reconcile=arguments.pop("reconcile", None))
        if arguments.get('shared_subject_evidence') is not None:
            arguments['render'].shared_subject_backend = renderer
    return render_daily_sku_work_order(**arguments, bindings=bindings, identity=identity)


def _verify_native_result(identity, result):
    status = result["status"]
    expected_status = {"MAIN": "READY_FOR_CODEX_IMAGEGEN", "CAROUSEL": "READY_FOR_HOST_HANDOFF",
                       "SKU": "RENDERED_LOCAL_REVIEW"}[identity.module]
    _need(status in ("BLOCKED", expected_status), "CODEX_DISPATCH_NATIVE_STATUS", "Result status belongs to another production entrance")
    if status in ("READY_FOR_CODEX_IMAGEGEN", "READY_FOR_HOST_HANDOFF"):
        receipt = result["receipt_identity"]
    elif status == "RENDERED_LOCAL_REVIEW":
        receipt = result["receipt"]
    else:
        _need(status == "BLOCKED" and result.get("constraint_handoff_ready") is False,
              "CODEX_DISPATCH_NATIVE_STATUS", str(status))
        actual = result["identity"]
        _need(actual in (identity.to_dict(), _context(identity)), "CODEX_DISPATCH_RETURN_MISMATCH", "Native block belongs to another Run")
        return
    _need(receipt["identity"] == identity.to_dict() and isinstance(receipt.get("frozen_sha256"), str)
          and re.fullmatch(r"[0-9a-f]{64}", receipt["frozen_sha256"]) is not None,
          "CODEX_DISPATCH_RETURN_MISMATCH", "Native receipt belongs to another Run or lacks a frozen digest")
    if "frozen" in result:
        receipt = result["receipt"] if status == "RENDERED_LOCAL_REVIEW" else result["receipt_identity"]
        verify_return_identity(result["frozen"], receipt)


def dispatch_codex_order(*, order_path, order_sha256, style_path, style_sha256, native_inputs_by_run):
    """Route prepared native packets; no subprocess pool or cross-line state.

    The caller supplies line-specific native inputs from the existing planning
    and asset preparation steps. A per-Run reservation prevents concurrent
    entry calls. Definite pre-render blocks can be retried; uncertain outcomes
    keep their reservation for reconciliation rather than duplicate rendering.
    SKU may reopen a reservation with an existing immutable rendering lock.
    """
    from ecommerce_visual.entrypoints.codex_order_receipts import capture_dispatch_result, capture_dispatch_failure
    from ecommerce_visual.execution.image_generation.recovery import _exclusive_run

    order, style = _plan(order_path, order_sha256, style_path, style_sha256)
    known_runs = {task["identity"]["run_id"] for child in order["child_orders"] for task in child["tasks"]}
    _need(type(native_inputs_by_run) is dict and set(native_inputs_by_run) <= known_runs,
          "CODEX_DISPATCH_UNKNOWN_RUN", "Inputs contain a Run outside the order")
    output = []
    dispatch_root = Path(order_path).resolve().parent / "dispatch-runs"
    dispatch_root.mkdir(exist_ok=True)
    for child, styled in zip(order["child_orders"], style["child_orders"], strict=True):
        rows = []
        for task, binding in zip(child["tasks"], styled["tasks"], strict=True):
            identity = TaskIdentity(**task["identity"])
            row = dict(identity=identity.to_dict(), status=binding["status"], generation_authorized=False)
            if binding["status"] == "STYLE_REFERENCE_MATCHED":
                packet = native_inputs_by_run.get(identity.run_id)
                if packet is None:
                    row["status"] = "WAITING_NATIVE_INPUTS"
                else:
                    reserved = False
                    native_called = False
                    root = dispatch_root / digest(identity.to_dict())
                    try:
                        native_binding = _verify_native_packet(identity, binding, style, child, packet)
                        root.mkdir(exist_ok=True)
                        with _exclusive_run(root / "native-invocation"):
                            reservation = root / "reserved"
                            try:
                                reservation.mkdir()
                            except FileExistsError:
                                # Only SKU can reopen its already pinned rendering call.
                                # The inner execution journal decides whether to replay,
                                # retry, or reconcile, and rejects changed frozen inputs.
                                lock_path = root.parent.parent / "image-runs" / digest(dict(run_id=identity.run_id)) / "execution.json"
                                if identity.module != "SKU" or not lock_path.is_file():
                                    raise TaskError("CODEX_DISPATCH_RUN_RESERVED", "Run already entered native execution")
                            reserved = True
                            native_called = True
                            result = _call_native(identity, packet, binding, root)
                            _verify_native_result(identity, result)
                            receipt = capture_dispatch_result(order=order, order_sha256=order_sha256, style_sha256=style_sha256,
                                child=child, identity=identity, root=root, result=result, expected_native_binding=native_binding)
                            if result["status"] == "BLOCKED":
                                reservation.rmdir()
                                reserved = False
                            row.update(status=result["status"], native_result=result, dispatch_receipt=receipt)
                    except Exception as error:
                        if getattr(error, "code", None) == "IMAGE_EXECUTION_BUSY":
                            error = TaskError("CODEX_DISPATCH_RUN_RESERVED", "Run already entered native execution")
                        row.update(status="RECONCILIATION_REQUIRED" if reserved else "BLOCKED", error=dict(code=getattr(error, "code", "CODEX_DISPATCH_NATIVE_FAILED"),
                                                                  message=str(error)))
                        try:
                            row["dispatch_receipt"] = capture_dispatch_failure(order=order, order_sha256=order_sha256,
                                style_sha256=style_sha256, child=child, identity=identity, root=root, row=row,
                                native_called=native_called)
                        except (ValueError, OSError) as receipt_error:
                            row["receipt_error"] = str(receipt_error)
            rows.append(row)
        statuses = {row["status"] for row in rows}
        child_status = child["status"] if not rows else (next(iter(statuses)) if len(statuses) == 1 else "REQUIRES_ATTENTION")
        output.append(dict(child_order_id=child["child_order_id"], production_line=child["order"]["production_line"],
                           status=child_status, tasks=rows))
    return dict(version=VERSION, order_id=order["order_id"], order_sha256=order_sha256,
                style_sha256=style_sha256, child_orders=output, production_authorized=False)
