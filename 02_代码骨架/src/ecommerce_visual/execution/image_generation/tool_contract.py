"""Candidate host contract for native image-tool calls and their returned bytes.

This module only prepares and validates messages. It never calls ImageGen,
starts a renderer, reserves a Run, or authorizes production.
"""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.daily_manifest_order import load_daily_manifest, read_daily_frozen_request
from ecommerce_visual.production.candidates.constraint_receipt import execution_receipt_identity, verify_execution_receipt
from ecommerce_visual.production.candidates.mcs_identity import FrozenTask, TaskError, TaskIdentity, validate_batch
from ecommerce_visual.product_constraints.work_order_manifest import WorkOrderConstraintManifest
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical


VERSION = "codex-image-tool/1-candidate"
ADAPTERS = {"MAIN": "MAIN_IMAGEGEN", "CAROUSEL": "CAROUSEL_IMAGEGEN", "SKU": "SKU_NATIVE_RENDERER"}


def _need(ok, code, reason):
    if not ok:
        raise TaskError(code, reason)


@dataclass(frozen=True, slots=True)
class ImageToolCall:
    """An immutable host message and the original native evidence behind it."""

    payload: bytes
    sha256: str
    frozen: FrozenTask
    manifest: WorkOrderConstraintManifest
    content_binding: bytes
    template_bytes: bytes | None = None
    photo_bytes: bytes | None = None

    def read(self):
        _need(sha256(self.payload).hexdigest() == self.sha256, "IMAGE_TOOL_CALL_CHANGED", "Call bytes differ")
        value = strict_json(self.payload)
        snapshot = self.frozen.read()
        identity = TaskIdentity(**snapshot["identity"])
        _need(value["version"] == VERSION and value["adapter"] == ADAPTERS[identity.module]
              and value["receipt_identity"]["identity"] == identity.to_dict()
              and value["receipt_identity"]["frozen_sha256"] == self.frozen.sha256,
              "IMAGE_TOOL_CALL_MISMATCH", "Call belongs to another native entrance")
        args = value["arguments"]
        if identity.module == "SKU":
            inputs = snapshot["inputs"]
            _need(type(self.template_bytes) is bytes and type(self.photo_bytes) is bytes and
                  args == dict(template_sha256=inputs["template_sha256"], photo_sha256=inputs["photo_sha256"])
                  and sha256(self.template_bytes).hexdigest() == args["template_sha256"]
                  and sha256(self.photo_bytes).hexdigest() == args["photo_sha256"],
                  "IMAGE_TOOL_SKU_INPUT_MISMATCH", "SKU call differs from its original input bytes")
        else:
            if identity.module == "MAIN":
                prompt_pin = snapshot["inputs"]["binding"].get("tool_prompt_sha256")
            else:
                manifest = self.manifest.read()
                projection = (manifest["evidence"].get("prompt") or {}).get("base_image_prompt")
                prompt_pin = (projection or manifest["requirements"]["compiled_prompt"])["sha256"]
            _need(self.template_bytes is None and self.photo_bytes is None and
                  sha256(args["prompt"].encode("utf8")).hexdigest() == prompt_pin,
                  "IMAGE_TOOL_PROMPT_MISMATCH", "Native call prompt differs from the original compiled handoff")
        return value

    def receipt_pins(self):
        value = self.read()
        expected = value["receipt_identity"]
        pins = dict(frozen=self.frozen, expected_frozen_sha256=expected["frozen_sha256"], manifest=self.manifest,
                    expected_reference=expected["constraint_manifest"], expected_content_binding=strict_json(self.content_binding))
        _need(execution_receipt_identity(**pins) == expected, "IMAGE_TOOL_RECEIPT_MISMATCH", "Native receipt binding changed")
        return pins


def _create_call(frozen, manifest_dir, arguments, template_bytes=None, photo_bytes=None):
    identity = TaskIdentity(**frozen.read()["identity"])
    binding = load_daily_manifest(frozen, manifest_dir)
    expected = execution_receipt_identity(frozen=frozen, expected_frozen_sha256=frozen.sha256, **binding)
    payload = canonical(dict(version=VERSION, adapter=ADAPTERS[identity.module], receipt_identity=expected,
                             arguments=arguments, production_authorized=False))
    call = ImageToolCall(payload, sha256(payload).hexdigest(), frozen, binding["manifest"],
                         canonical(binding["expected_content_binding"]), template_bytes, photo_bytes)
    call.read()
    return call


def prepare_imagegen_tool_call(*, expected_identity, native_result, manifest_dir):
    """Project the existing MAIN/CAROUSEL ready handoff into the common format."""
    from ecommerce_visual.entrypoints.codex_task_dispatch import _verify_native_result

    _need(type(expected_identity) is TaskIdentity and expected_identity.module in ("MAIN", "CAROUSEL"),
          "IMAGE_TOOL_ADAPTER_MISMATCH", "Expected MAIN or CAROUSEL")
    _verify_native_result(expected_identity, native_result)
    _need(native_result["status"] != "BLOCKED", "IMAGE_TOOL_HANDOFF_NOT_READY", "Native PC03 blocked the call")
    if expected_identity.module == "MAIN":
        raw = (Path(native_result["run_directory"]) / "dispatch.json").read_bytes()
        _need(sha256(raw).hexdigest() == native_result["request_sha256"],
              "IMAGE_TOOL_REQUEST_CHANGED", "Original MAIN dispatch changed")
        frozen = read_daily_frozen_request(raw, expected_identity)
    else:
        frozen = native_result["frozen"]
        _need(frozen.read()["identity"] == expected_identity.to_dict(), "IMAGE_TOOL_CALL_MISMATCH", "Carousel Run differs")

    args = native_result["imagegen_args"]
    _need(type(args) is dict and set(args) == {"prompt", "referenced_image_paths", "transparent_background"}
          and type(args["prompt"]) is str and bool(args["prompt"].strip())
          and type(args["referenced_image_paths"]) is list and bool(args["referenced_image_paths"])
          and all(type(path) is str and Path(path).is_absolute() for path in args["referenced_image_paths"])
          and args["transparent_background"] is False,
          "IMAGE_TOOL_ARGUMENTS_INVALID", "Expected native ImageGen prompt and reference paths")
    call = _create_call(frozen, manifest_dir, args)
    _need(call.read()["receipt_identity"] == native_result["receipt_identity"],
          "IMAGE_TOOL_RECEIPT_MISMATCH", "Native handoff differs from the original request")
    return call


def prepare_sku_tool_call(*, frozen, template_bytes, photo_bytes, manifest_dir):
    """Project the existing checked SKU render callback into the common format."""
    snapshot = frozen.read()
    identity = TaskIdentity(**snapshot["identity"])
    _need(identity.module == "SKU", "IMAGE_TOOL_ADAPTER_MISMATCH", "Expected SKU native renderer")
    inputs = snapshot["inputs"]
    _need(type(template_bytes) is bytes and type(photo_bytes) is bytes
          and sha256(template_bytes).hexdigest() == inputs.get("template_sha256")
          and sha256(photo_bytes).hexdigest() == inputs.get("photo_sha256"),
          "IMAGE_TOOL_SKU_INPUT_MISMATCH", "Native SKU photo or template changed")
    args = dict(template_sha256=inputs["template_sha256"], photo_sha256=inputs["photo_sha256"])
    return _create_call(frozen, manifest_dir, args, template_bytes, photo_bytes)


def tool_return_binding(call):
    """Fields the host must echo from its original call, even on failure."""
    value = call.read()
    call.receipt_pins()
    return dict(version=VERSION, adapter=value["adapter"], call_sha256=call.sha256, **value["receipt_identity"])


def normalize_tool_return(call, returned, png_bytes=None):
    """Validate the common result and convert success to existing native receipt fields."""
    binding = tool_return_binding(call)
    _need(type(returned) is dict and all(returned.get(key) == value for key, value in binding.items()),
          "IMAGE_TOOL_RETURN_MISMATCH", "Tool return belongs to another call, Run or manifest")
    status = returned.get("status")
    if status in ("FAILED", "TIMED_OUT"):
        error = returned.get("error")
        _need(set(returned) == set(binding) | {"status", "error"} and png_bytes is None
              and type(error) is dict and set(error) == {"code", "message"}
              and all(type(value) is str and value.strip() for value in error.values()),
              "IMAGE_TOOL_FAILURE_INVALID", "Failure must not contain a successful image receipt")
        return dict(binding, status="RECONCILIATION_REQUIRED" if status == "TIMED_OUT" else "TOOL_FAILED",
                    error=dict(error), native_receipt=None, production_authorized=False)

    _need(status == "SUCCEEDED" and set(returned) == set(binding) | {"status", "output_reference", "output_sha256"}
          and type(returned["output_reference"]) is str and bool(returned["output_reference"].strip()),
          "IMAGE_TOOL_RESULT_INVALID", "Expected a successful result with the original output reference")
    receipt = dict(call.read()["receipt_identity"])
    module = receipt["identity"]["module"]
    if module == "MAIN":
        from ecommerce_visual.entrypoints.main_imagegen_handoff import ENGINE
        receipt.update(engine=ENGINE, output_path=returned["output_reference"], output_sha256=returned["output_sha256"])
    else:
        receipt.update(render_status="SUCCEEDED", png_sha256=returned["output_sha256"])
        if module == "CAROUSEL":
            receipt["image"] = returned["output_reference"]
        else:
            receipt.update(scope=call.frozen.read()["inputs"]["scope"], png=png_bytes)
            style = call.frozen.read()["inputs"].get("style_reference")
            if style is not None:
                receipt["style_reference"] = style
    verified = verify_execution_receipt(**call.receipt_pins(), receipt=receipt, png_bytes=png_bytes)
    return dict(binding, status="RESULT_VERIFIED", output_reference=returned["output_reference"],
                output_sha256=verified["output_sha256"], native_receipt=receipt, png_bytes=png_bytes,
                production_authorized=False)


def normalize_tool_batch(calls, returns_by_run):
    """Correlate independent results without waiting for missing or failed siblings."""
    calls = tuple(calls)
    identities = [TaskIdentity(**call.frozen.read()["identity"]) for call in calls]
    validate_batch(identities)
    _need(bool(identities) and type(returns_by_run) is dict and set(returns_by_run) <= {item.run_id for item in identities},
          "IMAGE_TOOL_BATCH_INVALID", "Unknown Run in tool return group")
    rows = []
    for identity, call in zip(identities, calls, strict=True):
        try:
            call.read()
            if identity.run_id not in returns_by_run:
                rows.append(dict(identity=identity.to_dict(), status="WAITING_TOOL_RESULT", native_receipt=None))
                continue
            result, png = returns_by_run[identity.run_id]
            rows.append(normalize_tool_return(call, result, png))
        except (ValueError, TypeError, KeyError) as error:
            rows.append(dict(identity=identity.to_dict(), status="RESULT_REJECTED", native_receipt=None,
                             error=dict(code=getattr(error, "code", "IMAGE_TOOL_RESULT_INVALID"), message=str(error))))
    return rows
