"""Verify one task-bound product photo approval and hand off its reference to MAIN M03."""

from datetime import datetime
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref
from ecommerce_visual.production.main.prompt_r01.registry import Blocked, invoke
from ecommerce_visual.repositories.asset.registry import RepositoryError
from ecommerce_visual.repositories.product.reader import SourceReadError, strict_json


APPROVAL_SCHEMA = "main-product-photo-review-trial/1"
_TASK_FIELDS = {"product_id", "sku_id", "task_id", "run_id", "production_line", "image_slot_id"}
_PHOTO_FIELDS = {"asset_id", "version", "sha256"}
_USABLE_DECLARATIONS = {"APPROVED", "APPROVED_REFERENCE_USE", "USER_DESIGNATED_REFERENCE", "ALLOW_SCOPE"}


def handoff_main_product_photo(*, repository, task, photo, approval_file, expected_approval_sha256, now):
    """Exercise only the MAIN reference boundary, using a test approval pinned by the caller."""
    result = {"status": "BLOCKED", "mode": "FLOW_TEST_ONLY", "production_authorized": False,
              "main_reference_calls": 0}

    def block(code, **detail):
        return result | {"diagnostic": {"code": code, **detail}}

    if (not isinstance(task, dict) or set(task) != _TASK_FIELDS
            or not all(isinstance(value, str) and value.strip() for value in task.values())
            or (task["production_line"], task["image_slot_id"]) != ("MAIN", "MAIN-01")):
        return block("MAIN_PRODUCT_PHOTO_TASK_INVALID")
    if (not isinstance(photo, dict) or set(photo) != _PHOTO_FIELDS
            or not all(isinstance(value, str) and value.strip() for value in photo.values())
            or len(photo["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in photo["sha256"])):
        return block("MAIN_PRODUCT_PHOTO_REF_INVALID")
    if not approval_file or not expected_approval_sha256:
        return block("CURRENT_TASK_APPROVAL_REQUIRED")
    try:
        raw = Path(approval_file).read_bytes()
        if sha256(raw).hexdigest() != expected_approval_sha256:
            return block("APPROVAL_SHA_MISMATCH")
        approval = strict_json(raw)
    except OSError:
        return block("APPROVAL_FILE_UNAVAILABLE")
    except SourceReadError as exc:
        return block("APPROVAL_DOCUMENT_INVALID", reason=exc.code)
    if (approval.get("version") != APPROVAL_SCHEMA or approval.get("mode") != "FLOW_TEST_ONLY"
            or approval.get("status") != "APPROVED" or approval.get("revoked") is not False):
        return block("APPROVAL_INACTIVE_OR_UNSUPPORTED")
    if approval.get("binding") != {"task": task, "photo": photo, "use": "PRODUCT_REFERENCE"}:
        return block("APPROVAL_BINDING_MISMATCH")
    try:
        start = datetime.fromisoformat(approval["valid_from"])
        end = datetime.fromisoformat(approval["expires_at"])
        if any(value.utcoffset() is None for value in (start, now, end)) or start >= end:
            return block("APPROVAL_WINDOW_INVALID")
    except (KeyError, TypeError, ValueError, AttributeError):
        return block("APPROVAL_WINDOW_INVALID")
    if not start <= now < end:
        return block("APPROVAL_OUTSIDE_WINDOW")

    try:
        inspected = inspect_asset_ref(
            repository=repository, library_id="PRODUCT_ASSET", asset_id=photo["asset_id"],
            expected_version=photo["version"], expected_sha256=photo["sha256"], verify_sha=True,
            expected_product_id=task["product_id"], expected_sku_id=task["sku_id"],
        )
    except RepositoryError as exc:
        return block(exc.code, stage="photo")
    if inspected["status"] != "OK" or len(inspected["items"]) != 1:
        return block("PRODUCT_PHOTO_NOT_VERIFIED", reasons=inspected["diagnostics"])
    item = inspected["items"][0]
    record = item["record"]
    if (record["asset_type"] != "REAL_PRODUCT_PHOTO" or record["usage_permission"] not in _USABLE_DECLARATIONS
            or "PRODUCT_REFERENCE" not in record["usage_scope"]):
        return block("PRODUCT_PHOTO_USE_DENIED")
    if item["integrity"]["status"] != "MATCH" or item["integrity"]["actual"] != photo["sha256"]:
        return block("PRODUCT_PHOTO_SHA_MISMATCH")

    reference = {"asset_id": photo["asset_id"], "sha256": photo["sha256"], "role": "product",
                 "inherit": ["appearance", "structure", "color"]}
    result["main_reference_calls"] = 1
    try:
        received = invoke("M03", {"references": [reference]},
                          {"M02": {"evidence": {"assets": {photo["asset_id"]: photo["sha256"]}}}})
    except Blocked as exc:
        return block("MAIN_REFERENCE_REJECTED", reason=str(exc))
    if received["references"] != [reference]:
        return block("MAIN_REFERENCE_CHANGED")
    return result | {"status": "MAIN_PRODUCT_PHOTO_ACCEPTED_TEST_ONLY", "task": dict(task),
                     "reference": received["references"][0], "approval_sha256": expected_approval_sha256}
