"""Recheck a visual candidate and record the requested MAIN use."""

from hashlib import sha256
import json
from pathlib import Path

from ecommerce_visual.entrypoints.visual_asset_search import search_visual_assets
from ecommerce_visual.services.visual_asset_selection import record_visual_selection


def prepare_visual_selection(*, task, selected_asset, allowed_uses, search_options,
                             approval_file=None, expected_approval_sha256=None):
    """Return a review record or a named rejection without handing off to MAIN."""
    def blocked(code):
        return {"status": "BLOCKED", "selection": None, "diagnostics": [{"code": code}]}

    approval = None
    source = None
    if approval_file is not None or expected_approval_sha256 is not None:
        if approval_file is None or expected_approval_sha256 is None:
            return blocked("APPROVAL_SOURCE_UNVERIFIED")
        try:
            path = Path(approval_file)
            raw = path.read_bytes()
        except OSError:
            return blocked("APPROVAL_FILE_UNAVAILABLE")
        digest = sha256(raw).hexdigest()
        if digest != expected_approval_sha256:
            return blocked("APPROVAL_SHA_MISMATCH")
        try:
            approval = json.loads(raw)
        except (ValueError, RecursionError):
            return blocked("APPROVAL_DOCUMENT_INVALID")
        if not isinstance(approval, dict):
            return blocked("APPROVAL_DOCUMENT_INVALID")
        source = {"file_name": path.name, "sha256": digest}
    if not isinstance(task, dict) or not isinstance(task.get("product_id"), str) or not task["product_id"].strip():
        return blocked("SELECTION_IDENTITY_INVALID")
    if "product_id" in search_options and search_options["product_id"] != task["product_id"]:
        return blocked("SELECTION_PRODUCT_MISMATCH")
    candidates = search_visual_assets(**(search_options | {"product_id": task["product_id"]}))
    try:
        result = record_visual_selection(task=task, selected_asset=selected_asset, allowed_uses=allowed_uses,
                                         search_result=candidates, approval=approval, approval_source=source)
    except ValueError:
        return blocked("SELECTION_IDENTITY_INVALID")
    if result["status"] == "BLOCKED" and candidates["status"] != "OK":
        result["diagnostics"].extend(candidates["diagnostics"])
    return result
