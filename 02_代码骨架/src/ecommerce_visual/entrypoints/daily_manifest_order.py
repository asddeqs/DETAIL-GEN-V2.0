"""Daily work order binding shared by the execution and QA entrypoints."""
from pathlib import Path
import re

from ecommerce_visual.product_constraints.work_order_manifest import WorkOrderConstraintManifest
from ecommerce_visual.production.candidates.constraint_manifest_binding import freeze_manifest_bound_task
from ecommerce_visual.production.candidates.constraint_receipt import execution_receipt_identity
from ecommerce_visual.production.candidates.mcs_identity import FrozenTask, TaskError, TaskIdentity
from ecommerce_visual.repositories.product.reader import strict_json


def _require(ok, code, detail):
    if not ok:
        raise TaskError(code, detail)


def bind_daily_frozen_order(*, identity, inputs, checked):
    """Freeze the live PC03 evidence with independent work-order content identity."""
    _require(checked["constraint_handoff_ready"] is True and checked["status"] == "READY_FOR_HOST_HANDOFF",
             "DAILY_MANIFEST_BLOCKED", "PC03 must clear before freezing execution inputs")
    record = checked["pc03"]["constraint_manifest"]
    reference = record["reference"]
    manifest = WorkOrderConstraintManifest(Path(record["path"]).read_bytes(), reference["sha256"])
    content = checked["pc03"]["content_binding"] if "content_binding" in checked["pc03"] else checked.get("content_binding")
    _require(type(content) is dict and "constraint_content_binding" not in inputs,
             "DAILY_CONTENT_BINDING_REQUIRED", "Original checked product content required")
    planned = dict(inputs, constraint_content_binding=content)
    dispatcher_style = manifest.read()["evidence"]["admission"].get("dispatcher_style")
    if dispatcher_style is not None:
        _require("dispatcher_style" not in planned, "DAILY_DISPATCHER_STYLE_MISMATCH", "Original PC03 dispatcher evidence required")
        planned["dispatcher_style"] = dispatcher_style
    dispatcher_selection = manifest.read()["evidence"]["admission"].get("dispatcher_selection")
    if dispatcher_selection is not None:
        _require("dispatcher_selection" not in planned, "DAILY_DISPATCHER_SELECTION_MISMATCH", "Original PC03 selection required")
        planned["dispatcher_selection"] = dispatcher_selection
    frozen = freeze_manifest_bound_task(identity=identity, inputs=planned,
        manifest=manifest, expected_reference=reference, expected_content_binding=content)
    receipt_identity = execution_receipt_identity(frozen=frozen, expected_frozen_sha256=frozen.sha256,
        manifest=manifest, expected_reference=reference, expected_content_binding=content)
    return frozen, receipt_identity


def read_daily_frozen_request(raw, expected_identity):
    """Read native MAIN dispatch envelope or canonical CAROUSEL/SKU request bytes."""
    value = strict_json(raw)
    if expected_identity.module == "MAIN":
        _require(type(value) is dict and set(value) == {"payload", "sha256"} and type(value["payload"]) is str,
                 "DAILY_QA_REQUEST_INVALID", "Expected original MAIN dispatch")
        frozen = FrozenTask(value["payload"].encode("utf8"), value["sha256"])
    else:
        from hashlib import sha256
        frozen = FrozenTask(raw, sha256(raw).hexdigest())
    _require(frozen.read()["identity"] == expected_identity.to_dict(),
             "DAILY_QA_ORDER_MISMATCH", "Original work order differs")
    return frozen


def load_daily_manifest(frozen, manifest_dir):
    """Resolve the content-addressed original manifest from the frozen request."""
    inputs = frozen.read()["inputs"]
    reference = inputs.get("constraint_manifest")
    content = inputs.get("constraint_content_binding")
    _require(type(reference) is dict and set(reference) == {"manifest_id", "sha256", "version"}
             and type(reference["sha256"]) is str and re.fullmatch("[0-9a-f]{64}",reference["sha256"])
             and reference["manifest_id"] == "constraint-" + reference["sha256"]
             and type(content) is dict,
             "DAILY_QA_MANIFEST_REQUIRED", "Original bound manifest and content identity required")
    directory = Path(manifest_dir)
    _require(directory.is_absolute(), "DAILY_QA_MANIFEST_DIRECTORY_INVALID", "Explicit manifest directory required")
    path = directory / (reference["manifest_id"] + ".json")
    _require(path.is_file(), "DAILY_QA_MANIFEST_MISSING", "Original manifest is missing")
    manifest = WorkOrderConstraintManifest(path.read_bytes(), reference["sha256"])
    _require(manifest.reference() == reference, "DAILY_QA_MANIFEST_MISMATCH", "Original manifest changed")
    return dict(manifest=manifest, expected_reference=reference, expected_content_binding=content)
