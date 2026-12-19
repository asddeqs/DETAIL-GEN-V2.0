"""Durable, per-Run invocation control for the injected image tools."""

from contextlib import contextmanager
import os
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import NamedTemporaryFile

from ecommerce_visual.execution.image_generation.result_receiver import (
    load_received_tool_attempt, load_received_tool_result, receive_image_tool_result,
)
from ecommerce_visual.execution.image_generation.tool_contract import normalize_tool_return, tool_return_binding
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


MAX_ATTEMPTS = 3


@contextmanager
def _exclusive_run(folder):
    """OS releases the lock on process exit; a competing caller never waits."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "invocation.lock").open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise TaskError("IMAGE_EXECUTION_BUSY", "This Run is already executing; resume later") from error
        # Closing the descriptor releases the lock, including on exceptions.
        yield


def _save(path, binding, attempts):
    record = dict(binding=binding, attempts=attempts)
    raw = canonical(dict(record, record_sha256=digest(record)))
    stream = NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _load(path, binding, locked):
    if not path.exists():
        # Older receivers may have saved an uncertain result before invocation
        # journalling existed. Require reconciliation before a fresh call.
        legacy = any((locked.run_directory / "tool-results").glob("attempt-*.json"))
        return [dict(status="PENDING")] if legacy else []
    record = strict_json(path.read_bytes())
    attempts = record.get("attempts") if type(record) is dict else None
    if (type(attempts) is not list or not attempts or len(attempts) > MAX_ATTEMPTS or record.get("binding") != binding
            or record.get("record_sha256") != digest(dict(binding=binding, attempts=attempts))):
        raise TaskError("IMAGE_EXECUTION_JOURNAL_CHANGED", "Invalid Run retry journal")
    for index, attempt in enumerate(attempts):
        if type(attempt) is not dict:
            raise TaskError("IMAGE_EXECUTION_JOURNAL_CHANGED", "Invalid attempt record")
        status = attempt.get("status")
        if status == "RESULT_VERIFIED" and index == len(attempts) - 1:
            if load_received_tool_result(locked)["record_sha256"] != attempt.get("record_sha256"):
                raise TaskError("IMAGE_EXECUTION_JOURNAL_CHANGED", "Committed result differs")
            continue
        if status == "PENDING" and attempt == {"status": "PENDING"} and index == len(attempts) - 1:
            continue
        if status not in ("TOOL_FAILED", "RECONCILIATION_REQUIRED") or (index < len(attempts) - 1 and status != "TOOL_FAILED"):
            raise TaskError("IMAGE_EXECUTION_JOURNAL_CHANGED", "Invalid attempt sequence")
        saved = load_received_tool_attempt(locked, attempt.get("record_sha256"))
        if saved["status"] != status:
            raise TaskError("IMAGE_EXECUTION_JOURNAL_CHANGED", "Attempt result differs")
    return attempts


def _restore(locked, saved):
    binding = tool_return_binding(locked.call)
    if "image_path" in saved:
        return normalize_tool_return(locked.call, dict(binding, status="SUCCEEDED",
            output_reference=saved["output_reference"], output_sha256=saved["output_sha256"]),
            Path(saved["image_path"]).read_bytes())
    return normalize_tool_return(locked.call, dict(binding,
        status="FAILED" if saved["status"] == "TOOL_FAILED" else "TIMED_OUT", error=saved["error"]))


def inspect_image_execution(locked):
    """Read the latest durable retry state without waiting for the running tool."""
    path = locked.run_directory / "invocation" / "journal.json"
    if not path.is_file():
        return None
    attempts = _load(path, tool_return_binding(locked.call), locked)
    try:
        load_received_tool_result(locked)
        status = "RESULT_SAVED"
    except TaskError as error:
        if error.code != "IMAGE_RECEIVE_PENDING":
            raise
        status = "TOOL_FAILED" if attempts and attempts[-1]["status"] == "TOOL_FAILED" else "RECONCILIATION_REQUIRED"
    return dict(status=status, attempts=attempts, max_attempts=MAX_ATTEMPTS)


def run_recoverable(locked, execute, *, reconcile=None, retry_failed=True, before_execute=None):
    """Run at most three confirmed attempts. Unknown outcomes need a host lookup.

    `reconcile(binding, attempt_number)` must query the original invocation and
    return the existing (tool return, PNG) protocol; it must never generate.
    A FAILED reconciliation confirms the prior attempt ended without output.
    """
    if (reconcile is not None and not callable(reconcile)) or type(retry_failed) is not bool:
        raise TaskError("IMAGE_EXECUTION_POLICY_INVALID", "Invalid recovery callback or retry policy")
    binding = tool_return_binding(locked.call)
    folder = locked.run_directory / "invocation"
    path = folder / "journal.json"
    with _exclusive_run(folder):
        try:
            saved = load_received_tool_result(locked)
        except TaskError as error:
            if error.code != "IMAGE_RECEIVE_PENDING":
                raise
        else:
            # A committed image is authoritative. An interruption between its
            # atomic save and the journal update must not leave a stale attempt.
            if path.is_file():
                attempts = _load(path, binding, locked)
                if attempts[-1]["status"] in ("PENDING", "RECONCILIATION_REQUIRED"):
                    attempts[-1] = dict(status="RESULT_VERIFIED", record_sha256=saved["record_sha256"])
                    _save(path, binding, attempts)
            return _restore(locked, saved)
        attempts = _load(path, binding, locked)
        if attempts and attempts[-1]["status"] != "TOOL_FAILED":
            if reconcile is None:
                if attempts[-1]["status"] == "RECONCILIATION_REQUIRED":
                    return _restore(locked, load_received_tool_attempt(locked, attempts[-1]["record_sha256"]))
                result = normalize_tool_return(locked.call, dict(binding, status="TIMED_OUT", error=dict(
                    code="IMAGE_EXECUTION_INTERRUPTED", message="Original invocation outcome is unknown")))
            else:
                try:
                    returned, png = reconcile(binding, len(attempts))
                except (TimeoutError, TimeoutExpired) as error:
                    returned, png = dict(binding, status="TIMED_OUT", error=dict(
                        code="IMAGE_RECONCILIATION_TIMEOUT", message=str(error) or "Result lookup timed out")), None
                result = normalize_tool_return(locked.call, returned, png)
                if result["status"] == "RESULT_VERIFIED" and binding["identity"]["module"] == "SKU":
                    from ecommerce_visual.entrypoints.sku_work_order import verify_sku_renderer_return

                    verify_sku_renderer_return(frozen=locked.call.frozen,
                        receipt_identity=locked.call.read()["receipt_identity"], returned=result["native_receipt"],
                        canvas=locked.call.frozen.read()["inputs"]["canvas"])
            saved = receive_image_tool_result(locked, result)
            if result["status"] == "RESULT_VERIFIED":
                attempts[-1] = dict(status=result["status"], record_sha256=saved["record_sha256"])
                _save(path, binding, attempts)
                return result
            attempts[-1] = dict(status=result["status"], record_sha256=saved["record_sha256"])
            _save(path, binding, attempts)
            if result["status"] != "TOOL_FAILED" or not retry_failed:
                return result

        # Confirmed failures may be retried, with the same locked inputs.
        while len(attempts) < MAX_ATTEMPTS:
            locked.invocation_arguments()
            if before_execute is not None:
                before_execute()
            attempts.append(dict(status="PENDING"))
            _save(path, binding, attempts)
            result = execute()
            saved = receive_image_tool_result(locked, result)
            attempts[-1] = dict(status=result["status"], record_sha256=saved["record_sha256"])
            _save(path, binding, attempts)
            if result["status"] == "RESULT_VERIFIED":
                return result
            if result["status"] != "TOOL_FAILED" or not retry_failed:
                return result
        return _restore(locked, load_received_tool_attempt(locked, attempts[-1]["record_sha256"]))
