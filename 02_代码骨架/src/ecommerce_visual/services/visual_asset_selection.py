"""Bind a reviewed visual candidate to one MAIN task for approval review."""

from ecommerce_visual.production.main.prompt_r01.modules.references import ROLES


_TASK_FIELDS = ("task_id", "product_id", "production_line", "image_slot_id")
_ASSET_FIELDS = ("asset_id", "version", "sha256")


def _identity(value, fields):
    if not isinstance(value, dict):
        raise ValueError("Identity must be an object")
    if any(not isinstance(value.get(key), str) or not value[key].strip() for key in fields):
        raise ValueError("Incomplete identity: " + ", ".join(fields))
    return {key: value[key] for key in fields}


def record_visual_selection(*, task, selected_asset, allowed_uses, search_result,
                            approval=None, approval_source=None):
    """Record an exact task/asset/use match without issuing authorization."""
    task_identity = _identity(task, _TASK_FIELDS)
    asset_identity = _identity(selected_asset, _ASSET_FIELDS)
    result = dict(status="BLOCKED", selection=None, diagnostics=[])

    def finish(status, code=None):
        result["status"] = status
        if code:
            result["diagnostics"].append({"code": code})
        return result

    if task_identity["production_line"] != "MAIN":
        return finish("BLOCKED", "SELECTION_LINE_UNSUPPORTED")
    if (not isinstance(allowed_uses, (list, tuple)) or not allowed_uses
            or any(not isinstance(use, str) or use not in ROLES["light"] for use in allowed_uses)
            or len(set(allowed_uses)) != len(allowed_uses)):
        return finish("BLOCKED", "SELECTION_USE_UNSUPPORTED")
    if (search_result["status"] != "OK" or search_result["product_id"] != task_identity["product_id"]
            or search_result["library_id"] != "STYLE"):
        return finish("BLOCKED", "SELECTION_CANDIDATES_UNAVAILABLE")
    candidate = next((item for item in search_result["candidates"] if item["asset_id"] == asset_identity["asset_id"]), None)
    if candidate is None:
        return finish("BLOCKED", "SELECTION_NOT_A_CANDIDATE")
    if _identity(candidate, _ASSET_FIELDS) != asset_identity:
        return finish("BLOCKED", "SELECTION_ASSET_CHANGED")
    if candidate["permission"] == "DENY":
        return finish("BLOCKED", "SELECTION_PERMISSION_DENIED")

    binding = {
        "task": task_identity, "asset": asset_identity,
        "role": "light", "uses": sorted(allowed_uses),
    }
    result["selection"] = {
        **binding, "asset_name": candidate["name"], "approval_source": approval_source,
        "approval_evidence": "NOT_VERIFIED", "production_handoff": "BLOCKED",
    }
    if approval is None:
        return finish("PENDING_APPROVAL", "CURRENT_TASK_APPROVAL_MISSING")
    if approval_source is None:
        return finish("BLOCKED", "APPROVAL_SOURCE_UNVERIFIED")
    if not isinstance(approval, dict):
        return finish("BLOCKED", "APPROVAL_DOCUMENT_INVALID")
    if "binding" not in approval:
        return finish("PENDING_APPROVAL", "APPROVAL_DOES_NOT_BIND_CURRENT_TASK")
    if approval.get("status") != "APPROVED":
        return finish("BLOCKED", "APPROVAL_STATUS_NOT_APPROVED")
    if approval["binding"] != binding:
        return finish("BLOCKED", "APPROVAL_BINDING_MISMATCH")
    result["selection"]["approval_evidence"] = "BINDING_MATCHED"
    return finish("READY_FOR_REVIEW", "PRODUCTION_APPROVAL_NOT_ESTABLISHED")
