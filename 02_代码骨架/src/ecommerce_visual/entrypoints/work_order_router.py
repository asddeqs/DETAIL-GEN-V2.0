"""Read-only version and purpose detection for already frozen work orders.

The route is a recommendation to the caller. It creates no new identity,
changes no original evidence and does not authorize rendering or QA.
"""
from pathlib import Path
import re

from ecommerce_visual.entrypoints.daily_manifest_order import read_daily_frozen_request, load_daily_manifest
from ecommerce_visual.production.candidates.constraint_manifest_binding import verify_manifest_bound_task
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require

VERSION = "work-order-router/1-candidate"
QA_EXISTING_OUTPUT = "QA_EXISTING_OUTPUT"
REGENERATE = "REGENERATE"
_LIMIT = 8 * 1024 * 1024


def _sha(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _legacy_shape(identity, inputs):
    """Recognize only the existing historical per-line request formats."""
    line = identity.module
    if line == "MAIN":
        binding = inputs.get("binding")
        return (inputs.get("scope") == "MAIN01_CODEX_IMAGEGEN_LOCAL_REVIEW" and
                inputs.get("engine") == "CODEX_IMAGEGEN" and
                type(binding) is dict and
                {"identity","sales_sku_id","references","expected_size","prompt_sha256"} <= set(binding) and
                binding["identity"] == identity.to_dict() and
                _sha(binding["prompt_sha256"]) and _sha(inputs.get("approval_sha256")) and
                type(binding["references"]) is list and
                type(binding["expected_size"]) is list and len(binding["expected_size"]) == 2 and
                all(type(n) is int and n > 0 for n in binding["expected_size"]))
    if line == "CAROUSEL":
        return (inputs.get("scope") in ("LOCAL_REVIEW_ONLY","REAL_PRODUCT_LOCAL_REVIEW") and
                _sha(inputs.get("work_order_sha256")) and _sha(inputs.get("template_sha256")))
    return (line == "SKU" and inputs.get("scope") == "REAL_PRODUCT_LOCAL_REVIEW" and
            {"facts","fact_sources","canvas","photo_sha256","template_id","template_version","template_sha256"} <= set(inputs) and
            type(inputs["facts"]) is dict and
            {"size_or_spec","pieces_per_sales_unit","color"} <= set(inputs["facts"]) and
            _sha(inputs.get("photo_sha256")) and _sha(inputs.get("template_sha256")) and
            type(inputs["facts"]["pieces_per_sales_unit"]) is int and inputs["facts"]["pieces_per_sales_unit"] > 0)


def route_work_order(*, expected_identity, request_pin, purpose, manifest_dir=None):
    """Identify a known request and route it by the explicitly declared purpose."""
    _require(type(expected_identity) is TaskIdentity, "WORK_ORDER_IDENTITY_REQUIRED", "Existing TaskIdentity required")
    _require(purpose in (QA_EXISTING_OUTPUT, REGENERATE), "WORK_ORDER_PURPOSE_INVALID", "Explicit QA or regeneration purpose required")
    raw = _pinned_bytes(request_pin, _LIMIT, "original work order")
    frozen = read_daily_frozen_request(raw, expected_identity)
    snapshot = frozen.read()
    _require(snapshot.get("candidate_version") == "mcs-identity/0.1.0" and type(snapshot.get("inputs")) is dict,
             "WORK_ORDER_FORMAT_UNSUPPORTED", "Unknown frozen request format")
    inputs = snapshot["inputs"]
    markers = {"constraint_manifest", "constraint_content_binding"}
    present = markers & inputs.keys()
    if present:
        _require(present == markers, "WORK_ORDER_MANIFEST_INCOMPLETE", "Partial manifest fields cannot be treated as legacy")
        _require(manifest_dir is not None, "WORK_ORDER_MANIFEST_DIRECTORY_REQUIRED", "Manifest directory required for a bound order")
        binding = load_daily_manifest(frozen, Path(manifest_dir))
        checked = verify_manifest_bound_task(frozen=frozen, **binding)
        _require(not checked["review_only"], "WORK_ORDER_REVIEW_ONLY", "Review envelope is not a completed or executable order")
        order_version = "MANIFEST_BOUND"
        reference = binding["expected_reference"]
    else:
        _require(not ({"dispatcher_selection","dispatcher_style"} & inputs.keys()),
                 "WORK_ORDER_MANIFEST_INCOMPLETE", "Dispatcher evidence without its original manifest")
        _require(_legacy_shape(expected_identity, inputs), "WORK_ORDER_FORMAT_UNSUPPORTED",
                 "No recognized historical request contract")
        order_version = "LEGACY"
        reference = None
    regenerate = purpose == REGENERATE
    route = "NEW_ORDER_PREPARE" if regenerate else ("LEGACY_QA" if order_version == "LEGACY" else "DAILY_QA")
    return dict(version=VERSION, status="ROUTED", order_version=order_version, purpose=purpose, route=route,
                original_identity=expected_identity.to_dict(), original_request_sha256=request_pin.sha256,
                original_frozen_sha256=frozen.sha256, constraint_manifest=reference,
                requires_new_run=regenerate, new_run_id=None, qa_authorized=False,
                generation_authorized=False, delivery_authorized=False)

