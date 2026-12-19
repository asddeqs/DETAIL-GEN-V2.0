"""Candidate receipt ledger for independently dispatched Codex work orders."""

from hashlib import sha256
from pathlib import Path
import re

from ecommerce_visual.entrypoints.codex_work_orders import _publish_once
from ecommerce_visual.entrypoints.daily_manifest_order import read_daily_frozen_request, load_daily_manifest
from ecommerce_visual.production.candidates.constraint_receipt import execution_receipt_identity, verify_execution_receipt
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-order-receipts/1-candidate"


def _need(ok, code, reason):
    if not ok:
        raise TaskError(code, reason)


def _publish(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    _publish_once(path, raw)
    _need(path.read_bytes() == raw, "CODEX_RECEIPT_CONFLICT", str(path))


def _seal(record):
    return dict(record, record_sha256=digest(record))


def _read_record(path, context):
    record = strict_json(path.read_bytes())
    _need(record.get("record_sha256") == digest({k: v for k, v in record.items() if k != "record_sha256"})
          and all(record.get(key) == value for key, value in context.items()),
          "CODEX_RECEIPT_ORDER_MISMATCH", "Receipt record or original order binding changed")
    return record


def _context(order, style_sha256, child, identity, order_sha256):
    return dict(version=VERSION, order_id=order["order_id"], order_sha256=order_sha256,
                style_sha256=style_sha256, child_order_id=child["child_order_id"], identity=identity.to_dict())


def _request(root, identity, handoff):
    raw = (root / "receipts" / "original-request.json").read_bytes()
    _need(sha256(raw).hexdigest() == handoff["request_sha256"], "CODEX_RECEIPT_REQUEST_CHANGED", identity.run_id)
    if identity.module == "MAIN":
        run_directory = (root / handoff["main_run_directory"]).resolve()
        _need(run_directory.is_relative_to(root.resolve()) and (run_directory / "dispatch.json").read_bytes() == raw,
              "CODEX_RECEIPT_REQUEST_CHANGED", identity.run_id)
    frozen = read_daily_frozen_request(raw, identity)
    scene = identity.module == "MAIN" and "scene_plan" in frozen.read()["inputs"].get("binding", {})
    _need(handoff["execution_stage"] == ("MAIN_SCENE" if scene else "IMAGE_OUTPUT"),
          "CODEX_RECEIPT_STAGE_MISMATCH", identity.run_id)
    binding = load_daily_manifest(frozen, root / "manifests")
    pins = dict(frozen=frozen, expected_frozen_sha256=handoff["receipt_identity"]["frozen_sha256"], **binding)
    expected = execution_receipt_identity(**pins)
    _need(expected == handoff["receipt_identity"], "CODEX_RECEIPT_HANDOFF_MISMATCH", identity.run_id)
    if handoff.get("native_binding") is not None:
        _verify_native_binding(binding, expected, handoff["native_binding"])
    return pins


def _verify_native_binding(binding, receipt_identity, expected):
    manifest = binding["manifest"].read()
    _need(manifest["work_order"] == expected["work_order"] and
          binding["expected_content_binding"] == expected["content_binding"] and
          receipt_identity.get("dispatcher_selection_sha256") == expected["selection_sha256"],
          "CODEX_RECEIPT_NATIVE_BINDING_MISMATCH", "Receipt differs from the selection or product content sent to PC03")


def _save_execution(root, identity, context, handoff, receipt, png, receipt_raw=None):
    from ecommerce_visual.execution.image_generation.recovery import _exclusive_run

    pins = _request(root, identity, handoff)
    verified = verify_execution_receipt(**pins, receipt=receipt, png_bytes=png)
    # The native SKU receipt may embed bytes. Persist the JSON fields plus the
    # exact independently checked PNG, without a second copy inside JSON.
    raw = receipt_raw if receipt_raw is not None else canonical({k: v for k, v in receipt.items() if k != "png"})
    receipt_sha = sha256(raw).hexdigest()
    output_sha = verified["output_sha256"]
    folder = root / "receipts"
    status = "SCENE_RECEIPT_VERIFIED" if handoff["execution_stage"] == "MAIN_SCENE" else "EXECUTION_RECEIPT_VERIFIED"
    record = _seal(dict(context, status=status, execution_stage=handoff["execution_stage"], handoff_sha256=handoff["record_sha256"],
                        request_sha256=handoff["request_sha256"], execution_receipt_sha256=receipt_sha,
                        output_sha256=output_sha, correlation=verified, qa_passed=False, production_authorized=False))
    completed_path = folder / "completed.json"
    # Serialize competing receipt writers for this Run only. Reject a conflict
    # before publishing any alternative receipt or image to its ledger.
    with _exclusive_run(folder / "publication"):
        if completed_path.is_file():
            _need(completed_path.read_bytes() == canonical(record), "CODEX_RECEIPT_CONFLICT", str(completed_path))
        _publish(folder / ("execution-" + receipt_sha + ".json"), raw)
        _publish(folder / ("output-" + output_sha + ".png"), png)
        _publish(completed_path, canonical(record))
    return record


def _after_final_receipt(root, completed):
    """Only fully published final receipts may trigger opt-in automatic QA."""
    if completed["status"] == "EXECUTION_RECEIPT_VERIFIED":
        work_root = root.parent.parent
        config = work_root / "qa-automation" / completed["order_id"] / "config.json"
        try:
            if config.is_file():
                from ecommerce_visual.entrypoints.codex_auto_qa import auto_qa_on_execution_receipt

                auto_qa_on_execution_receipt(work_root, completed)
        except Exception:
            import logging

            logging.getLogger(__name__).exception("Automatic QA trigger failed for %s", completed["identity"]["run_id"])
    return completed


def capture_dispatch_result(*, order, order_sha256, style_sha256, child, identity, root, result, expected_native_binding=None):
    """Record one verified native dispatch outcome before releasing its reservation."""
    from ecommerce_visual.entrypoints.codex_task_dispatch import _verify_native_result

    _verify_native_result(identity, result)
    context = _context(order, style_sha256, child, identity, order_sha256)
    status = result["status"]
    folder = root / "receipts"
    if status == "BLOCKED":
        record = dict(context, status="BLOCKED", native_status=status, native_called=True,
                      block_reasons=result.get("block_reasons", []),
                      entry_binding_reasons=result.get("entry_binding_reasons", []))
        if expected_native_binding is not None:
            record["native_binding"] = expected_native_binding
        record = _seal(record)
        _publish(folder / ("attempt-" + record["record_sha256"] + ".json"), canonical(record))
        return record

    if identity.module == "MAIN":
        run_directory = Path(result["run_directory"]).resolve()
        _need(run_directory.is_relative_to(root.resolve()), "CODEX_RECEIPT_RUN_DIRECTORY_MISMATCH", identity.run_id)
        raw = (run_directory / "dispatch.json").read_bytes()
        _need(sha256(raw).hexdigest() == result["request_sha256"], "CODEX_RECEIPT_REQUEST_CHANGED", identity.run_id)
    else:
        raw = result["frozen"].payload
    frozen = read_daily_frozen_request(raw, identity)
    binding = load_daily_manifest(frozen, root / "manifests")
    expected = execution_receipt_identity(frozen=frozen, expected_frozen_sha256=frozen.sha256, **binding)
    if expected_native_binding is None:
        _need(frozen.read()["inputs"].get("scope") == "SYNTHETIC_TEST_ONLY", "CODEX_RECEIPT_NATIVE_BINDING_REQUIRED",
              "Actual native execution requires independently pinned PC03 evidence")
    else:
        _verify_native_binding(binding, expected, expected_native_binding)
        checked = result.get("pc03")
        manifest_record = (checked or {}).get("pc03", {}).get("constraint_manifest", {})
        _need(isinstance(checked, dict) and checked.get("identity") == expected_native_binding["work_order"]
              and checked.get("constraint_handoff_ready") is True and manifest_record.get("status") == "CREATED"
              and manifest_record.get("reference") == expected["constraint_manifest"],
              "CODEX_RECEIPT_PC03_RESULT_MISMATCH", "Native result differs from its current PC03 manifest")
    returned = result["receipt"] if status == "RENDERED_LOCAL_REVIEW" else result["receipt_identity"]
    _need(all(returned.get(key) == value for key, value in expected.items()),
          "CODEX_RECEIPT_HANDOFF_MISMATCH", "Native return differs from the original frozen request")
    record = dict(context, status="HANDOFF_RECEIPT_VERIFIED", native_status=status,
                  request_sha256=sha256(raw).hexdigest(), receipt_identity=expected,
                  execution_stage="MAIN_SCENE" if identity.module == "MAIN" and
                  "scene_plan" in frozen.read()["inputs"].get("binding", {}) else "IMAGE_OUTPUT")
    if expected_native_binding is not None:
        record["native_binding"] = expected_native_binding
    if identity.module == "MAIN":
        record["main_run_directory"] = run_directory.relative_to(root.resolve()).as_posix()
    record = _seal(record)
    _publish(folder / "original-request.json", raw)
    _publish(folder / "handoff.json", canonical(record))
    if status == "RENDERED_LOCAL_REVIEW":
        # The production SKU callback now persists its output before the native
        # entrance returns. Link that exact result after the native handoff exists.
        work_root = root.parent.parent
        lock_path = work_root / "image-runs" / digest(dict(run_id=identity.run_id)) / "execution.json"
        if lock_path.is_file():
            from ecommerce_visual.execution.image_generation.execution_lock import load_locked_image_execution

            locked = load_locked_image_execution(work_root=work_root, identity=identity,
                                                 call_sha256=strict_json(lock_path.read_bytes())["call_sha256"])
            locked, received = _verified_receiver(root, identity, record, locked)
            raw_receipt = canonical({key: value for key, value in returned.items() if key != "png"})
            _need(received["native_receipt_sha256"] == sha256(raw_receipt).hexdigest() and
                  received["output_sha256"] == sha256(returned["png"]).hexdigest(),
                  "CODEX_RECEIVER_NATIVE_MISMATCH", "Saved SKU output differs from its native return")
            return _commit_received(root, identity, context, record, locked, received)
        completed = _save_execution(root, identity, context, record, returned, returned["png"])
        return _after_final_receipt(root, completed)
    return record


def capture_dispatch_failure(*, order, order_sha256, style_sha256, child, identity, root, row, native_called):
    context = _context(order, style_sha256, child, identity, order_sha256)
    record = _seal(dict(context, status=row["status"], native_called=native_called, error=row["error"]))
    _publish(root / "receipts" / ("attempt-" + record["record_sha256"] + ".json"), canonical(record))
    return record


def _find(order_path, order_sha256, style_path, style_sha256, run_id=None):
    from ecommerce_visual.entrypoints.codex_task_dispatch import _plan

    order, style = _plan(order_path, order_sha256, style_path, style_sha256)
    for child, bound in zip(order["child_orders"], style["child_orders"], strict=True):
        for task, binding in zip(child["tasks"], bound["tasks"], strict=True):
            identity = TaskIdentity(**task["identity"])
            if run_id is None or identity.run_id == run_id:
                root = Path(order_path).resolve().parent / "dispatch-runs" / digest(identity.to_dict())
                yield child, binding, identity, root, _context(order, style_sha256, child, identity, order_sha256)


def _read_execution_files(identity, receipt_path, receipt_sha256, image_path):
    from ecommerce_visual.product_verification.identity import _pinned_bytes, _PROFILES
    from ecommerce_visual.quality.engine_r01.core import _read
    from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin

    limit = _PROFILES[identity.module].max_file_bytes
    raw = _pinned_bytes(EvidencePin(Path(receipt_path), receipt_sha256), limit, "execution receipt")
    png, error, _ = _read(Path(image_path), limit)
    _need(png is not None, "CODEX_RECEIPT_OUTPUT_UNAVAILABLE", str(error))
    return raw, png


def submit_codex_execution_receipt(*, order_path, order_sha256, style_path, style_sha256,
                                   run_id, receipt_path, receipt_sha256, image_path):
    """Correlate external MAIN/CAROUSEL output to the recorded native handoff."""
    matches = list(_find(order_path, order_sha256, style_path, style_sha256, run_id))
    _need(len(matches) == 1, "CODEX_RECEIPT_UNKNOWN_RUN", run_id)
    _, _, identity, root, context = matches[0]
    handoff_path = root / "receipts" / "handoff.json"
    _need(handoff_path.is_file(), "CODEX_RECEIPT_HANDOFF_REQUIRED", run_id)
    handoff = _read_record(handoff_path, context)
    raw, png = _read_execution_files(identity, receipt_path, receipt_sha256, image_path)
    # A manually submitted receipt must not displace an image already saved
    # by the automatic tool receiver, even before its order receipt exists.
    from ecommerce_visual.execution.image_generation.execution_lock import load_locked_image_execution
    from ecommerce_visual.execution.image_generation.recovery import _exclusive_run
    from ecommerce_visual.execution.image_generation.result_receiver import load_received_tool_result

    work_root = root.parent.parent
    lock_path = work_root / "image-runs" / digest(dict(run_id=identity.run_id)) / "execution.json"
    # Use the same stable Run mutex even if automatic input locking has not
    # started yet. A file receipt and a tool invocation cannot win together.
    with _exclusive_run(lock_path.parent / "invocation"):
        if not lock_path.is_file():
            completed = _save_execution(root, identity, context, handoff, strict_json(raw), png, raw)
            return _after_final_receipt(root, completed)
        locked = load_locked_image_execution(work_root=work_root, identity=identity,
            call_sha256=strict_json(lock_path.read_bytes())["call_sha256"])
        locked = _bound_receiver(root, identity, handoff, locked)
        try:
            received = load_received_tool_result(locked)
        except TaskError as error:
            if error.code != "IMAGE_RECEIVE_PENDING":
                raise
            _need(not (locked.run_directory / "invocation" / "journal.json").is_file(),
                  "CODEX_RECEIVER_RESULT_REQUIRED", "Reconcile the original tool invocation before submitting its receipt")
            completed = _save_execution(root, identity, context, handoff, strict_json(raw), png, raw)
            return _after_final_receipt(root, completed)
        _need(received["native_receipt_sha256"] == sha256(raw).hexdigest() and received["output_sha256"] == sha256(png).hexdigest(),
              "CODEX_RECEIPT_CONFLICT", "External receipt differs from the committed tool output")
        return _commit_received(root, identity, context, handoff, locked, received)


def _bound_receiver(root, identity, handoff, locked):
    from ecommerce_visual.execution.image_generation.execution_lock import LockedImageExecution, load_locked_image_execution

    _need(type(locked) is LockedImageExecution and locked.call.read()["receipt_identity"]["identity"] == identity.to_dict(),
          "CODEX_RECEIVER_RUN_MISMATCH", "Locked tool call belongs to another Run")
    current = load_locked_image_execution(work_root=root.parent.parent, identity=identity, call_sha256=locked.call.sha256)
    _need(current.run_directory == locked.run_directory and current.record_bytes == locked.record_bytes,
          "CODEX_RECEIVER_ORDER_MISMATCH", "Lock belongs to another order workspace")
    original = _request(root, identity, handoff)
    selected = current.call.receipt_pins()
    _need(current.call.read()["receipt_identity"] == handoff["receipt_identity"]
          and selected["frozen"].payload == original["frozen"].payload
          and selected["manifest"].payload == original["manifest"].payload
          and selected["expected_content_binding"] == original["expected_content_binding"],
          "CODEX_RECEIVER_HANDOFF_MISMATCH", "Saved tool call differs from the native handoff")
    return current


def _verified_receiver(root, identity, handoff, locked):
    from ecommerce_visual.execution.image_generation.result_receiver import load_received_tool_result

    current = _bound_receiver(root, identity, handoff, locked)
    received = load_received_tool_result(current)
    _need(received["execution_stage"] == handoff["execution_stage"], "CODEX_RECEIPT_STAGE_MISMATCH", identity.run_id)
    return current, received


def _commit_received(root, identity, context, handoff, locked, received):
    raw, png = _read_execution_files(identity, received["receipt_path"], received["native_receipt_sha256"], received["image_path"])
    _need(sha256(png).hexdigest() == received["output_sha256"], "CODEX_RECEIVER_OUTPUT_CHANGED", identity.run_id)
    completed = _save_execution(root, identity, context, handoff, strict_json(raw), png, raw)
    link = _seal(dict(context, status="TOOL_RESULT_LINKED", call_sha256=locked.call.sha256,
                      lock_sha256=received["lock_sha256"], received_record_sha256=received["record_sha256"],
                      execution_record_sha256=completed["record_sha256"], output_sha256=completed["output_sha256"],
                      execution_receipt_sha256=completed["execution_receipt_sha256"]))
    _publish(root / "receipts" / "receiver-link.json", canonical(link))
    return _after_final_receipt(root, completed)


def _receiver_handoff(*, order_path, order_sha256, style_path, style_sha256, locked):
    identity = TaskIdentity(**locked.call.read()["receipt_identity"]["identity"])
    matches = list(_find(order_path, order_sha256, style_path, style_sha256, identity.run_id))
    _need(len(matches) == 1, "CODEX_RECEIPT_UNKNOWN_RUN", identity.run_id)
    _, _, original, root, context = matches[0]
    _need(identity == original, "CODEX_RECEIVER_RUN_MISMATCH", identity.run_id)
    path = root / "receipts" / "handoff.json"
    _need(path.is_file(), "CODEX_RECEIPT_HANDOFF_REQUIRED", identity.run_id)
    handoff = _read_record(path, context)
    current = _bound_receiver(root, identity, handoff, locked)
    return identity, root, context, handoff, current


def verify_codex_receiver_handoff(*, order_path, order_sha256, style_path, style_sha256, locked):
    """Check an explicitly pinned parent before invoking its host tool."""
    identity, root, _, handoff, current = _receiver_handoff(order_path=order_path, order_sha256=order_sha256,
        style_path=style_path, style_sha256=style_sha256, locked=locked)
    if (root / "receipts" / "completed.json").is_file():
        _need((current.run_directory / "tool-results" / "committed" / "received.json").is_file(),
              "CODEX_RECEIVER_ALREADY_COMPLETED", identity.run_id)
    return handoff


def submit_received_codex_execution_receipt(*, order_path, order_sha256, style_path, style_sha256, locked):
    """Submit the committed receiver result through the original native receipt verifier."""
    identity, root, context, handoff, current = _receiver_handoff(order_path=order_path, order_sha256=order_sha256,
        style_path=style_path, style_sha256=style_sha256, locked=locked)
    current, received = _verified_receiver(root, identity, handoff, current)
    return _commit_received(root, identity, context, handoff, current, received)


def submit_received_codex_attempt(*, order_path, order_sha256, style_path, style_sha256, locked, attempt_sha256):
    """Retain failed tool attempts without manufacturing a successful native receipt."""
    from ecommerce_visual.execution.image_generation.result_receiver import load_received_tool_attempt

    identity, root, context, handoff, current = _receiver_handoff(order_path=order_path, order_sha256=order_sha256,
        style_path=style_path, style_sha256=style_sha256, locked=locked)
    attempt = load_received_tool_attempt(current, attempt_sha256)
    record = _seal(dict(context, status=attempt["status"], handoff_sha256=handoff["record_sha256"],
                        call_sha256=current.call.sha256, lock_sha256=attempt["lock_sha256"],
                        received_record_sha256=attempt_sha256, error=attempt["error"]))
    _publish(root / "receipts" / ("receiver-attempt-" + record["record_sha256"] + ".json"), canonical(record))
    return record


def _receiver_links(root, identity, context, handoff, completed=None, *, link_exists):
    from ecommerce_visual.execution.image_generation.execution_lock import load_locked_image_execution
    from ecommerce_visual.execution.image_generation.result_receiver import load_received_tool_attempt

    folder = root / "receipts"
    attempts = []
    for path in sorted(folder.glob("receiver-attempt-*.json")):
        if strict_json(path.read_bytes()).get("style_sha256") != context["style_sha256"]:
            continue
        record = _read_record(path, context)
        _need(record["handoff_sha256"] == handoff["record_sha256"], "CODEX_RECEIVER_HANDOFF_MISMATCH", identity.run_id)
        locked = load_locked_image_execution(work_root=root.parent.parent, identity=identity, call_sha256=record["call_sha256"])
        current = _bound_receiver(root, identity, handoff, locked)
        attempt = load_received_tool_attempt(current, record["received_record_sha256"])
        _need(attempt["status"] == record["status"] and attempt["lock_sha256"] == record["lock_sha256"]
              and attempt["error"] == record["error"], "CODEX_RECEIVER_ATTEMPT_MISMATCH", identity.run_id)
        attempts.append(record)
    link_path = folder / "receiver-link.json"
    if not link_exists:
        return attempts, None
    _need(completed is not None, "CODEX_RECEIVER_EXECUTION_REQUIRED", identity.run_id)
    link = _read_record(link_path, context)
    _need(link["execution_record_sha256"] == completed["record_sha256"] and link["status"] == "TOOL_RESULT_LINKED",
          "CODEX_RECEIVER_EXECUTION_MISMATCH", identity.run_id)
    locked = load_locked_image_execution(work_root=root.parent.parent, identity=identity, call_sha256=link["call_sha256"])
    _, received = _verified_receiver(root, identity, handoff, locked)
    _need(received["record_sha256"] == link["received_record_sha256"] and received["lock_sha256"] == link["lock_sha256"]
          and received["output_sha256"] == link["output_sha256"] == completed["output_sha256"]
          and received["native_receipt_sha256"] == link["execution_receipt_sha256"] == completed["execution_receipt_sha256"],
          "CODEX_RECEIVER_EXECUTION_MISMATCH", identity.run_id)
    return attempts, link


def _summarize_run(root, identity, context, binding):
    folder = root / "receipts"
    attempts = []
    for path in sorted(folder.glob("attempt-*.json")):
        # Failed attempts under an earlier style revision must not be reused.
        candidate = strict_json(path.read_bytes())
        if candidate.get("style_sha256") == context["style_sha256"]:
            attempts.append(_read_record(path, context))
    row = dict(identity=identity.to_dict(), attempts=attempts, qa_passed=False)
    handoff_path, completed_path = folder / "handoff.json", folder / "completed.json"
    # Writers publish handoff, then completion, then receiver link. Observe
    # those immutable markers in reverse order so a newly published dependent
    # marker cannot appear without its prerequisite in this summary snapshot.
    link_exists = (folder / "receiver-link.json").is_file()
    completed_exists = completed_path.is_file()
    handoff_exists = handoff_path.is_file()
    if handoff_exists:
        handoff = _read_record(handoff_path, context)
        pins = _request(root, identity, handoff)
        row["handoff"] = handoff
        completed = None
        if completed_exists:
            completed = _read_record(completed_path, context)
            _need(completed["handoff_sha256"] == handoff["record_sha256"] and completed["request_sha256"] == handoff["request_sha256"],
                  "CODEX_RECEIPT_HANDOFF_MISMATCH", identity.run_id)
            _need(all(type(completed.get(key)) is str and re.fullmatch(r"[0-9a-f]{64}", completed[key])
                      for key in ("execution_receipt_sha256", "output_sha256")),
                  "CODEX_RECEIPT_INVALID", "Invalid original content pin")
            receipt_raw = (folder / ("execution-" + completed["execution_receipt_sha256"] + ".json")).read_bytes()
            png = (folder / ("output-" + completed["output_sha256"] + ".png")).read_bytes()
            _need(sha256(receipt_raw).hexdigest() == completed["execution_receipt_sha256"],
                  "CODEX_RECEIPT_SOURCE_CHANGED", identity.run_id)
            verified = verify_execution_receipt(**pins, receipt=strict_json(receipt_raw), png_bytes=png)
            _need(verified == completed["correlation"] and verified["output_sha256"] == completed["output_sha256"],
                  "CODEX_RECEIPT_EXECUTION_MISMATCH", identity.run_id)
            status = "SCENE_RECEIPT_VERIFIED" if handoff["execution_stage"] == "MAIN_SCENE" else "EXECUTION_RECEIPT_VERIFIED"
            _need(completed["status"] == status and completed["execution_stage"] == handoff["execution_stage"],
                  "CODEX_RECEIPT_STAGE_MISMATCH", identity.run_id)
            row.update(status=status, execution=completed,
                       request_path=str(folder / "original-request.json"), manifest_dir=str(root / "manifests"),
                       receipt_path=str(folder / ("execution-" + completed["execution_receipt_sha256"] + ".json")),
                       image_path=str(folder / ("output-" + completed["output_sha256"] + ".png")))
            if identity.module == "MAIN":
                row["main_run_directory"] = str((root / handoff["main_run_directory"]).resolve())
        else:
            row["status"] = "RECONCILIATION_REQUIRED" if handoff["native_status"] == "RENDERED_LOCAL_REVIEW" else "WAITING_EXECUTION_RECEIPT"
        receiver_attempts, receiver_link = _receiver_links(root, identity, context, handoff, completed, link_exists=link_exists)
        if receiver_attempts:
            row["tool_attempts"] = receiver_attempts
            if completed is None:
                row["status"] = ("RECONCILIATION_REQUIRED" if any(attempt["status"] == "RECONCILIATION_REQUIRED" for attempt in receiver_attempts)
                                 else "TOOL_FAILED")
        if receiver_link is not None:
            row["received_result"] = receiver_link
    elif completed_exists or link_exists:
        raise TaskError("CODEX_RECEIPT_HANDOFF_REQUIRED", identity.run_id)
    elif any(attempt["status"] == "RECONCILIATION_REQUIRED" for attempt in attempts):
        row["status"] = "RECONCILIATION_REQUIRED"
    elif (root / "reserved").exists():
        row["status"] = "DISPATCH_RESERVED"
    elif attempts:
        row["status"] = "BLOCKED"
    else:
        row["status"] = "WAITING_DISPATCH" if binding["status"] == "STYLE_REFERENCE_MATCHED" else binding["status"]
    # Historical failure receipts remain available, but the latest durable
    # invocation state determines whether another attempt is safe.
    journal_root = root.parent.parent / "image-runs" / digest(dict(run_id=identity.run_id))
    if (journal_root / "invocation" / "journal.json").is_file():
        from ecommerce_visual.execution.image_generation.execution_lock import load_locked_image_execution
        from ecommerce_visual.execution.image_generation.recovery import inspect_image_execution

        locked = load_locked_image_execution(work_root=root.parent.parent, identity=identity,
            call_sha256=strict_json((journal_root / "execution.json").read_bytes())["call_sha256"])
        if handoff_exists:
            locked = _bound_receiver(root, identity, handoff, locked)
        recovery = inspect_image_execution(locked)
        row["recovery"] = recovery
        if recovery["status"] == "RESULT_SAVED" and not link_exists:
            # Completion is written before its receiver link. An interrupted
            # link publication still needs resume, even when the ledger image
            # and native receipt were already published.
            if completed_exists:
                from ecommerce_visual.execution.image_generation.result_receiver import load_received_tool_result

                saved = load_received_tool_result(locked)
                _need(saved["output_sha256"] == completed["output_sha256"] and
                      saved["native_receipt_sha256"] == completed["execution_receipt_sha256"],
                      "CODEX_RECEIVER_EXECUTION_MISMATCH", identity.run_id)
            row["status"] = "RESULT_SAVED_PENDING_RECEIPT"
        elif not completed_exists:
            row["status"] = recovery["status"]
    return row


def summarize_codex_order_receipts(*, order_path, order_sha256, style_path, style_sha256):
    """Read all independent Run records and recheck completed native receipts."""
    from ecommerce_visual.entrypoints.codex_task_dispatch import _plan

    order, _ = _plan(order_path, order_sha256, style_path, style_sha256)
    children = [dict(child_order_id=child["child_order_id"], production_line=child["order"]["production_line"],
                     status=child["status"], tasks=[]) for child in order["child_orders"]]
    by_id = {child["child_order_id"]: child for child in children}
    for child, binding, identity, root, context in _find(order_path, order_sha256, style_path, style_sha256):
        try:
            row = _summarize_run(root, identity, context, binding)
        except (ValueError, OSError, KeyError, TypeError) as error:
            row = dict(identity=identity.to_dict(), status="RECEIPT_INVALID", qa_passed=False,
                       error=dict(code=getattr(error, "code", "CODEX_RECEIPT_INVALID"), message=str(error)))
        by_id[child["child_order_id"]]["tasks"].append(row)

    counts = {}
    for child in children:
        statuses = {row["status"] for row in child["tasks"]}
        if statuses:
            child["status"] = next(iter(statuses)) if len(statuses) == 1 else "REQUIRES_ATTENTION"
        for row in child["tasks"]:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
    complete = bool(children) and all(child["status"] == "EXECUTION_RECEIPT_VERIFIED" for child in children)
    result = _seal(dict(version=VERSION, status="EXECUTION_RECEIPTS_VERIFIED" if complete else "REQUIRES_ATTENTION",
                        order_id=order["order_id"], order_sha256=order_sha256, style_sha256=style_sha256,
                        counts=counts, child_orders=children, qa_passed=False, production_authorized=False))
    path = Path(order_path).resolve().parent / ("RECEIPTS-" + result["record_sha256"] + ".json")
    _publish(path, canonical(result))
    return result
