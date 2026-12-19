"""Persist one independently verified tool result for each locked Run."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import os
import re
from tempfile import TemporaryDirectory
import warnings

from PIL import Image

from ecommerce_visual.entrypoints.codex_work_orders import _publish_once
from ecommerce_visual.execution.image_generation.execution_lock import LockedImageExecution
from ecommerce_visual.execution.image_generation.tool_contract import normalize_tool_return, tool_return_binding
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.quality.engine_r01.core import _read
from ecommerce_visual.quality.engine_r01.legacy_image_details import _image_details
from ecommerce_visual.quality.engine_r01.profiles import MAIN_QA_PROFILE, CAROUSEL_QA_PROFILE, SKU_QA_PROFILE
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-image-receiver/1-candidate"
_PROFILES = {"MAIN": MAIN_QA_PROFILE, "CAROUSEL": CAROUSEL_QA_PROFILE, "SKU": SKU_QA_PROFILE}


def _need(ok, code, reason):
    if not ok:
        raise TaskError(code, reason)


def _publish(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    _publish_once(path, raw)
    _need(path.read_bytes() == raw, "IMAGE_RECEIVE_CONFLICT", path.name)


def _seal(record):
    return dict(record, record_sha256=digest(record))


def _context(locked):
    _need(type(locked) is LockedImageExecution, "IMAGE_RECEIVE_LOCK_REQUIRED", "Expected an independent locked Run")
    locked.invocation_arguments()
    binding = tool_return_binding(locked.call)
    record = locked.read()
    return dict(version=VERSION, identity=binding["identity"], adapter=binding["adapter"],
                call_sha256=binding["call_sha256"], lock_sha256=record["record_sha256"],
                receipt_identity=locked.call.read()["receipt_identity"])


def _stage(locked):
    snapshot = locked.call.frozen.read()
    scene = snapshot["identity"]["module"] == "MAIN" and "scene_plan" in snapshot["inputs"].get("binding", {})
    return "MAIN_SCENE" if scene else "IMAGE_OUTPUT"


def _png_size(png, line):
    profile = _PROFILES[line]
    _need(type(png) is bytes and 0 < len(png) <= profile.max_file_bytes,
          "IMAGE_RECEIVE_SIZE_LIMIT", "Output exceeds the existing image byte budget")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(png), formats=("PNG",)) as image:
                _need(image.width * image.height <= profile.max_decode_pixels,
                      "IMAGE_RECEIVE_SIZE_LIMIT", "Output exceeds the existing image pixel budget")
        size, mime = _image_details(png)
    except TaskError:
        raise
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise TaskError("IMAGE_RECEIVE_PNG_INVALID", "Output cannot be decoded as a complete PNG") from error
    _need(mime == "image/png", "IMAGE_RECEIVE_PNG_INVALID", "Expected a PNG output")
    return list(size)


def _recheck(locked, result):
    binding = tool_return_binding(locked.call)
    _need(type(result) is dict and all(result.get(key) == value for key, value in binding.items()),
          "IMAGE_RECEIVE_RUN_MISMATCH", "Result belongs to another locked call")
    status = result.get("status")
    if status == "RESULT_VERIFIED":
        raw = dict(binding, status="SUCCEEDED", output_reference=result["output_reference"], output_sha256=result["output_sha256"])
        verified = normalize_tool_return(locked.call, raw, result["png_bytes"])
    elif status in ("TOOL_FAILED", "RECONCILIATION_REQUIRED"):
        raw = dict(binding, status="FAILED" if status == "TOOL_FAILED" else "TIMED_OUT", error=result["error"])
        verified = normalize_tool_return(locked.call, raw)
    else:
        raise TaskError("IMAGE_RECEIVE_STATUS_INVALID", str(status))
    _need(all(result.get(key) == value for key, value in verified.items()) and
          (status == "RESULT_VERIFIED" or result.get("png_bytes") is None),
          "IMAGE_RECEIVE_RESULT_MISMATCH", "Adapter result or native receipt changed")
    return verified


def _with_paths(folder, record):
    return dict(record, result_path=str(folder / "received.json"),
                image_path=str(folder / ("output-" + record["output_sha256"] + ".png")),
                receipt_path=str(folder / ("native-" + record["native_receipt_sha256"] + ".json")))


def load_received_tool_result(locked):
    """Reopen the one committed output and recheck the original native receipt."""
    context = _context(locked)
    folder = locked.run_directory / "tool-results" / "committed"
    path = folder / "received.json"
    _need(path.is_file(), "IMAGE_RECEIVE_PENDING", "No committed image return for this Run")
    record = strict_json(path.read_bytes())
    _need(record.get("record_sha256") == digest({key: value for key, value in record.items() if key != "record_sha256"})
          and all(record.get(key) == value for key, value in context.items()),
          "IMAGE_RECEIVE_RECORD_MISMATCH", "Saved result belongs to another execution")
    _need(all(type(record.get(key)) is str and re.fullmatch(r"[0-9a-f]{64}", record[key])
              for key in ("output_sha256", "native_receipt_sha256")),
          "IMAGE_RECEIVE_RECORD_MISMATCH", "Invalid output or receipt pin")
    saved = _with_paths(folder, record)
    limit = _PROFILES[context["identity"]["module"]].max_file_bytes
    raw, error, _ = _read(Path(saved["receipt_path"]), limit)
    _need(raw is not None and sha256(raw).hexdigest() == record["native_receipt_sha256"],
          "IMAGE_RECEIVE_RECEIPT_CHANGED", str(error))
    png, error, _ = _read(Path(saved["image_path"]), limit)
    _need(png is not None and sha256(png).hexdigest() == record["output_sha256"], "IMAGE_RECEIVE_OUTPUT_CHANGED", str(error))
    binding = tool_return_binding(locked.call)
    verified = normalize_tool_return(locked.call, dict(binding, status="SUCCEEDED",
        output_reference=record["output_reference"], output_sha256=record["output_sha256"]), png)
    receipt = {key: val for key, val in verified["native_receipt"].items() if key != "png"}
    stage = _stage(locked)
    _need(raw == canonical(receipt) and record["execution_stage"] == stage
          and record["status"] == ("SCENE_OUTPUT_SAVED" if stage == "MAIN_SCENE" else "OUTPUT_SAVED")
          and record["image_size"] == _png_size(png, context["identity"]["module"])
          and record["byte_count"] == len(png) and record["qa_passed"] is False and record["production_authorized"] is False,
          "IMAGE_RECEIVE_RECORD_MISMATCH", "Saved image, receipt or stage changed")
    return saved


def load_received_tool_attempt(locked, record_sha256):
    """Recheck a persisted failure or uncertain outcome without claiming an image."""
    context = _context(locked)
    _need(type(record_sha256) is str and re.fullmatch(r"[0-9a-f]{64}", record_sha256),
          "IMAGE_RECEIVE_RECORD_MISMATCH", "Invalid attempt pin")
    path = locked.run_directory / "tool-results" / ("attempt-" + record_sha256 + ".json")
    record = strict_json(path.read_bytes())
    _need(record.get("record_sha256") == record_sha256 and
          record_sha256 == digest({key: value for key, value in record.items() if key != "record_sha256"})
          and all(record.get(key) == value for key, value in context.items())
          and record.get("status") in ("TOOL_FAILED", "RECONCILIATION_REQUIRED"),
          "IMAGE_RECEIVE_RECORD_MISMATCH", "Attempt belongs to another locked execution")
    raw = dict(tool_return_binding(locked.call), status="FAILED" if record["status"] == "TOOL_FAILED" else "TIMED_OUT",
               error=record["error"])
    verified = normalize_tool_return(locked.call, raw)
    expected = _seal(dict(context, status=verified["status"], error=verified["error"], qa_passed=False, production_authorized=False))
    _need(record == expected, "IMAGE_RECEIVE_RECORD_MISMATCH", "Failure record changed")
    return dict(record, result_path=str(path))


def receive_image_tool_result(locked, result):
    """Save exactly one successful output or an independent failure attempt.

    The original tool output reference is retained as evidence, never used as
    a destination filename. A complete receipt marker is published last; no
    other Run or partially written result can be mistaken for finished output.
    """
    context = _context(locked)
    verified = _recheck(locked, result)
    folder = locked.run_directory / "tool-results"
    if verified["status"] != "RESULT_VERIFIED":
        record = _seal(dict(context, status=verified["status"], error=verified["error"],
                            qa_passed=False, production_authorized=False))
        path = folder / ("attempt-" + record["record_sha256"] + ".json")
        _publish(path, canonical(record))
        return dict(record, result_path=str(path))

    png = verified["png_bytes"]
    size = _png_size(png, context["identity"]["module"])
    receipt = canonical({key: val for key, val in verified["native_receipt"].items() if key != "png"})
    receipt_sha = sha256(receipt).hexdigest()
    output_sha = verified["output_sha256"]
    stage = _stage(locked)
    record = _seal(dict(context, status="SCENE_OUTPUT_SAVED" if stage == "MAIN_SCENE" else "OUTPUT_SAVED",
                        execution_stage=stage, output_reference=verified["output_reference"],
                        output_sha256=output_sha, native_receipt_sha256=receipt_sha,
                        image_size=size, byte_count=len(png), qa_passed=False, production_authorized=False))
    committed = folder / "committed"
    marker = committed / "received.json"
    if marker.exists():
        _need(marker.read_bytes() == canonical(record), "IMAGE_RECEIVE_CONFLICT", "Run already has another saved output")
        return load_received_tool_result(locked)
    _need(not committed.exists() or marker.is_file(), "IMAGE_RECEIVE_CONFLICT", "Existing result directory is incomplete")
    folder.mkdir(exist_ok=True)
    # Publish the complete, nonempty result directory in one same-volume
    # atomic rename. Concurrent contenders cannot leave extra accepted PNGs.
    with TemporaryDirectory(dir=folder, prefix="pending-") as temp:
        candidate = Path(temp)
        _publish(candidate / ("output-" + output_sha + ".png"), png)
        _publish(candidate / ("native-" + receipt_sha + ".json"), receipt)
        _publish(candidate / "received.json", canonical(record))
        try:
            os.rename(candidate, committed)
        except OSError:
            if not marker.is_file():
                raise
            _need(marker.read_bytes() == canonical(record), "IMAGE_RECEIVE_CONFLICT", "Run already has another saved output")
    return load_received_tool_result(locked)
