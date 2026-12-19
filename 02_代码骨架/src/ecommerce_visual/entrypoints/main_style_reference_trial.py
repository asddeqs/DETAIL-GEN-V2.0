"""Exercise the MAIN reference input module with one reviewed style image offline."""

from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

from ecommerce_visual.entrypoints.asset_task import run_asset_task
from ecommerce_visual.entrypoints.visual_asset_selection import prepare_visual_selection
from ecommerce_visual.production.main.prompt_r01.registry import Blocked, invoke


_REGISTRY_ARGS = (
    "registry_file", "registry_ref", "device_config", "expected_config_sha256",
    "expected_device_id", "expected_registry_sha256",
)


def _trial_approval_problem(approval, now):
    if not isinstance(approval, dict) or approval.get("mode") != "SYNTHETIC_TEST_ONLY":
        return "TRIAL_APPROVAL_MODE_REQUIRED"
    if approval.get("status") != "APPROVED" or approval.get("revoked") is not False:
        return "TRIAL_APPROVAL_INACTIVE"
    try:
        start = datetime.fromisoformat(approval["valid_from"])
        expires = datetime.fromisoformat(approval["expires_at"])
        if (not isinstance(now, datetime) or now.utcoffset() is None
                or start.utcoffset() is None or expires.utcoffset() is None or start >= expires):
            return "TRIAL_APPROVAL_WINDOW_INVALID"
    except (KeyError, TypeError, ValueError):
        return "TRIAL_APPROVAL_WINDOW_INVALID"
    if now < start:
        return "TRIAL_APPROVAL_NOT_YET_VALID"
    if now >= expires:
        return "TRIAL_APPROVAL_EXPIRED"
    return None


def probe_main_style_handoff(*, task, selected_asset, allowed_uses, search_options,
                             approval_file, expected_approval_sha256, now):
    """Exercise M03 with verified bytes. The report cannot authorize or dispatch MAIN."""
    out = {"status": "BLOCKED", "mode": "SYNTHETIC_TEST_ONLY", "production_authorized": False,
           "main_reference_calls": 0, "diagnostics": []}

    def fail(code, **detail):
        out["diagnostics"].append({"code": code, **detail})
        return out

    if (not isinstance(task, dict) or not isinstance(task.get("task_id"), str)
            or not task["task_id"].startswith("SYN-")):
        return fail("TRIAL_TASK_REQUIRED")
    if approval_file is None or not expected_approval_sha256:
        return fail("TRIAL_APPROVAL_REQUIRED")
    try:
        raw = Path(approval_file).read_bytes()
    except OSError:
        return fail("APPROVAL_FILE_UNAVAILABLE")
    if sha256(raw).hexdigest() != expected_approval_sha256:
        return fail("APPROVAL_SHA_MISMATCH")
    try:
        approval = json.loads(raw)
    except (ValueError, RecursionError):
        return fail("APPROVAL_DOCUMENT_INVALID")
    problem = _trial_approval_problem(approval, now)
    if problem:
        return fail(problem)

    reviewed = prepare_visual_selection(task=task, selected_asset=selected_asset,
                                         allowed_uses=allowed_uses, search_options=search_options,
                                         approval_file=approval_file,
                                         expected_approval_sha256=expected_approval_sha256)
    if reviewed["status"] != "READY_FOR_REVIEW":
        return fail("SELECTION_NOT_READY", reasons=reviewed["diagnostics"])
    selection = reviewed["selection"]
    asset = selection["asset"]
    selected = run_asset_task(library_id="STYLE", asset_id=asset["asset_id"],
                              **{key: search_options[key] for key in _REGISTRY_ARGS})
    if selected["status"] != "OK" or len(selected["items"]) != 1:
        return fail("TRIAL_ASSET_UNAVAILABLE")
    inspected = selected["items"][0]
    record = inspected["record"]
    if (record["product_id"] != selection["task"]["product_id"]
            or any(record[key] != asset[key] for key in asset)
            or inspected["integrity"]["status"] != "MATCH"):
        return fail("TRIAL_ASSET_IDENTITY_MISMATCH")
    try:
        image = Path(inspected["file"]["resolved_path"]).read_bytes()
    except OSError:
        return fail("TRIAL_ASSET_UNAVAILABLE")
    if sha256(image).hexdigest() != asset["sha256"]:
        return fail("TRIAL_ASSET_BYTES_CHANGED")

    reference = {"asset_id": asset["asset_id"], "role": selection["role"],
                 "inherit": selection["uses"], "sha256": asset["sha256"]}
    out["main_reference_calls"] = 1
    try:
        # M03 also accepts product references. This trial covers only the style input.
        received = invoke("M03", {"references": [reference]}, {"M02": {"evidence": {"assets": {}}}})
    except Blocked as exc:
        return fail("MAIN_REFERENCE_REJECTED", reason=str(exc))
    if received["references"] != [reference]:
        return fail("MAIN_REFERENCE_CHANGED")
    out.update(status="MAIN_REFERENCE_ACCEPTED_TEST_ONLY", task=selection["task"], asset=asset,
               approval_sha256=expected_approval_sha256, verified_image_bytes=len(image),
               main_reference=received["references"][0])
    return out
