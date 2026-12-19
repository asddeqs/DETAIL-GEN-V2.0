"""Host-injected adapters for the three independent image production lines.

There is no default ImageGen or renderer here. The Codex host supplies its
actual tool bridge; tests supply a simulated one. Calls consume locked inputs.
"""

from hashlib import sha256
from subprocess import TimeoutExpired

from ecommerce_visual.execution.image_generation.execution_lock import LockedImageExecution, lock_image_tool_execution
from ecommerce_visual.execution.image_generation.recovery import run_recoverable
from ecommerce_visual.execution.image_generation.tool_contract import (
    normalize_tool_return, prepare_imagegen_tool_call, prepare_sku_tool_call, tool_return_binding,
)
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


def _need(ok, code, reason):
    if not ok:
        raise TaskError(code, reason)


def _checked_call(locked, module, backend, receipt_context=None):
    _need(type(locked) is LockedImageExecution, "IMAGE_ADAPTER_LOCK_REQUIRED", "A locked execution record is required")
    identity = TaskIdentity(**locked.call.read()["receipt_identity"]["identity"])
    _need(identity.module == module, "IMAGE_ADAPTER_LINE_MISMATCH", "Adapter belongs to another production line")
    _need(callable(backend), "IMAGE_ADAPTER_UNAVAILABLE", "No host backend configured for this line")
    if receipt_context is not None:
        from ecommerce_visual.entrypoints.codex_order_receipts import verify_codex_receiver_handoff

        _need(type(receipt_context) is dict and set(receipt_context) == {"order_path", "order_sha256", "style_path", "style_sha256"},
              "IMAGE_ADAPTER_RECEIPT_CONTEXT_INVALID", "Expected explicit order and style pins")
        verify_codex_receiver_handoff(locked=locked, **receipt_context)
    return locked.invocation_arguments(), tool_return_binding(locked.call)


def _timeout(locked, binding, error):
    returned = dict(binding, status="TIMED_OUT", error=dict(code=getattr(error, "code", "IMAGE_ADAPTER_TIMEOUT"),
                                                            message=str(error) or "Tool outcome is unknown"))
    return normalize_tool_return(locked.call, returned)


def _receive(locked, result, receipt_context=None):
    from ecommerce_visual.execution.image_generation.result_receiver import receive_image_tool_result

    received = receive_image_tool_result(locked, result)
    output = dict(result, received=received)
    if receipt_context is not None:
        from ecommerce_visual.entrypoints.codex_order_receipts import submit_received_codex_execution_receipt, submit_received_codex_attempt

        if result["status"] == "RESULT_VERIFIED":
            output["receipt_submission"] = submit_received_codex_execution_receipt(locked=locked, **receipt_context)
        else:
            output["receipt_submission"] = submit_received_codex_attempt(locked=locked, attempt_sha256=received["record_sha256"],
                                                                         **receipt_context)
    return output


def prepare_locked_imagegen_handoff(*, expected_identity, native_result, manifest_dir, work_root, template_reader=None):
    """Connect the existing MAIN/CAROUSEL ready handoff to the input lock."""
    call = prepare_imagegen_tool_call(expected_identity=expected_identity, native_result=native_result,
                                      manifest_dir=manifest_dir)
    return lock_image_tool_execution(call, work_root=work_root, template_reader=template_reader)


def _invoke_imagegen(locked, module, host, receipt_context=None, reconcile=None, retry_failed=True):
    arguments, binding = _checked_call(locked, module, host, receipt_context)
    # The bridge associates this invocation with its original binding. Only
    # `arguments` go into the existing ImageGen tool signature.
    def execute():
        try:
            returned, png = host(binding, arguments)
        except (TimeoutError, TimeoutExpired) as error:
            return _timeout(locked, binding, error)
        return normalize_tool_return(locked.call, returned, png)
    # A file receipt may have completed while acquiring the invocation mutex.
    # Verify again before recording an attempt or calling the backend.
    before_execute = None if receipt_context is None else lambda: _checked_call(locked, module, host, receipt_context)
    result = run_recoverable(locked, execute, reconcile=reconcile, retry_failed=retry_failed, before_execute=before_execute)
    return _receive(locked, result, receipt_context)


def invoke_main_imagegen(locked, host, *, receipt_context=None, reconcile=None, retry_failed=True):
    """Call the host bridge using the existing MAIN ImageGen arguments."""
    return _invoke_imagegen(locked, "MAIN", host, receipt_context, reconcile, retry_failed)


def invoke_carousel_imagegen(locked, host, *, receipt_context=None, reconcile=None, retry_failed=True):
    """Call the host bridge for one independent CAROUSEL slot."""
    return _invoke_imagegen(locked, "CAROUSEL", host, receipt_context, reconcile, retry_failed)


def invoke_sku_renderer(locked, renderer, *, receipt_context=None, reconcile=None, retry_failed=True):
    """Reuse the existing SKU renderer's (frozen, template, photo) interface."""
    from ecommerce_visual.entrypoints.sku_work_order import verify_sku_renderer_return

    arguments, binding = _checked_call(locked, "SKU", renderer, receipt_context)
    call = locked.call
    def execute():
        try:
            returned = renderer(call.frozen, arguments["template_bytes"], arguments["photo_bytes"])
        except (TimeoutError, TimeoutExpired) as error:
            return _timeout(locked, binding, error)
        except TaskError as error:
            if error.code == "SKU_RENDER_FAILED":
                return normalize_tool_return(call, dict(binding, status="FAILED", error=dict(code=error.code, message=str(error))))
            if error.code != "SKU_RENDER_TIMEOUT":
                raise
            return _timeout(locked, binding, error)
        original = call.read()["receipt_identity"]
        png = verify_sku_renderer_return(frozen=call.frozen, receipt_identity=original, returned=returned,
                                         canvas=call.frozen.read()["inputs"]["canvas"])
        result = dict(binding, status="SUCCEEDED", output_reference="sku-" + original["frozen_sha256"] + ".png",
                      output_sha256=sha256(png).hexdigest())
        return normalize_tool_return(call, result, png)
    before_execute = None if receipt_context is None else lambda: _checked_call(locked, "SKU", renderer, receipt_context)
    result = run_recoverable(locked, execute, reconcile=reconcile, retry_failed=retry_failed, before_execute=before_execute)
    return _receive(locked, result, receipt_context)


_ADAPTERS = {"MAIN": invoke_main_imagegen, "CAROUSEL": invoke_carousel_imagegen, "SKU": invoke_sku_renderer}


def invoke_locked_image_tool(locked, *, backends, receipt_context=None, reconcile=None, retry_failed=True):
    """Route one Run, with no cross-line fallback, pool, or shared wait."""
    _need(type(locked) is LockedImageExecution, "IMAGE_ADAPTER_LOCK_REQUIRED", "A locked execution record is required")
    line = TaskIdentity(**locked.call.read()["receipt_identity"]["identity"]).module
    _need(type(backends) is dict and set(backends) <= set(_ADAPTERS) and line in backends,
          "IMAGE_ADAPTER_UNAVAILABLE", "Configure the exact production-line backend")
    return _ADAPTERS[line](locked, backends[line], receipt_context=receipt_context, reconcile=reconcile, retry_failed=retry_failed)


def locked_sku_render_callback(*, work_root, manifest_dir, renderer, reconcile=None):
    """Bridge the existing daily SKU callback to locked execution and its native receipt."""
    def render(frozen, template, photo):
        call = prepare_sku_tool_call(frozen=frozen, template_bytes=template, photo_bytes=photo, manifest_dir=manifest_dir)
        locked = lock_image_tool_execution(call, work_root=work_root)
        result = invoke_sku_renderer(locked, renderer, reconcile=reconcile)
        if result["status"] != "RESULT_VERIFIED":
            error = result["error"]
            raise TaskError(error["code"], error["message"])
        return result["native_receipt"]
    return render
