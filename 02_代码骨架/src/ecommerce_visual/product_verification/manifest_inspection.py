"""PC04 candidate: use the generation-time manifest and correlated receipt."""
from io import BytesIO

from PIL import Image

from ecommerce_visual.product_constraints.engine_r03 import TASKS, _LOCKS
from ecommerce_visual.product_constraints.carousel_wearing_facts import PHOTO_TASKS
from ecommerce_visual.production.candidates.constraint_manifest_binding import verify_manifest_bound_task
from ecommerce_visual.production.candidates.constraint_receipt import verify_execution_receipt
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical

VERSION = "pc04-original-manifest/1-candidate"


def build_manifest_checklist(*, frozen, expected_frozen_sha256, manifest,
                             expected_reference, expected_content_binding):
    """Reconstruct expected checks from the exact original frozen manifest."""
    binding = verify_manifest_bound_task(
        frozen=frozen, manifest=manifest, expected_reference=expected_reference,
        expected_content_binding=expected_content_binding)
    _require(frozen.sha256 == expected_frozen_sha256,
             "PC04_FREEZE_PIN_MISMATCH", "Original frozen request differs")
    body = manifest.read()
    plan = body["requirements"]["product_plan"]
    visual = body["requirements"]["visual_plan"]["requirements"]
    frozen_inputs = frozen.read()["inputs"]
    scene = frozen_inputs.get("scene") if frozen_inputs.get("scope") == "SKU_SCENE_LOCAL_REVIEW" else None
    product = body["evidence"]["product"] or {}
    wearing = plan["task_type"] in PHOTO_TASKS and binding["identity"]["module"] == "CAROUSEL"
    scope = ("selling_points",) if wearing else TASKS.get(plan["task_type"])
    lock_ids = dict(_LOCKS, selling_points="SELLING_POINTS") if wearing else _LOCKS
    _require(scope is not None, "PC04_TASK_PROFILE_INVALID", plan["task_type"])
    rows = []
    for kind in scope:
        if kind == "specification":
            spec = product.get("expected_specification")
            expected = (dict(size_or_spec=spec.get("size_or_spec"),
                             pieces_per_sales_unit=spec.get("pieces_per_sales_unit"))
                        if type(spec) is dict else None)
        else:
            expected = plan["proposal"].get(kind)
        rows.append(dict(check_id=lock_ids[kind], kind=kind, expected=expected))
    for role, requirement in sorted(visual.items()):
        if scene is not None and role == "STYLE":
            requirement = dict(scene_reference_sha256=scene["reference_sha256"])
        if scene is not None and role == "TEMPLATE":
            requirement = dict(layout="SKU_SCENE_UPPER_LEFT_V1", aspect_ratio="1:1")
        rows.append(dict(check_id="VISUAL-" + role, kind="visual", expected=requirement))
    result = dict(version=VERSION, identity=binding["identity"],
                frozen_sha256=frozen.sha256, constraint_manifest=binding["constraint_manifest"],
                constraint_decision=binding["constraint_decision"], review_only=binding["review_only"],
                required_locks=["LOCK-01", *(lock_ids[kind] for kind in scope)],
                compiled_prompt=body["requirements"]["compiled_prompt"],
                rows=rows, qa_passed=False, production_ready=False)
    dispatcher_style = body["evidence"]["admission"].get("dispatcher_style")
    if dispatcher_style is not None:
        result["dispatcher_style"] = dispatcher_style
    dispatcher_selection = body["evidence"]["admission"].get("dispatcher_selection")
    if dispatcher_selection is not None:
        result["dispatcher_selection"] = dispatcher_selection
    return result


def inspect_manifest_output(*, frozen, expected_frozen_sha256, manifest,
                            expected_reference, expected_content_binding,
                            receipt, png_bytes, observation_pin=None):
    """Compare pinned observations to the projected original requirements.

    Observations are independent review inputs. Matching visible declarations
    does not establish material composition, measurements or delivery approval.
    """
    args = dict(frozen=frozen, expected_frozen_sha256=expected_frozen_sha256,
                manifest=manifest, expected_reference=expected_reference,
                expected_content_binding=expected_content_binding)
    checklist = build_manifest_checklist(**args)
    correlation = verify_execution_receipt(**args, receipt=receipt, png_bytes=png_bytes)
    try:
        with Image.open(BytesIO(png_bytes), formats=("PNG",)) as image:
            image.verify()
        with Image.open(BytesIO(png_bytes), formats=("PNG",)) as image:
            image.load()
    except (OSError, ValueError, SyntaxError) as exc:
        _require(False, "PC04_MANIFEST_PNG_INVALID", str(exc))
    expected_ids = {row["check_id"] for row in checklist["rows"]}
    if observation_pin is None:
        seen = dict.fromkeys(expected_ids)
    else:
        observation = strict_json(_pinned_bytes(observation_pin, 1024*1024, "manifest observation"))
        _require(type(observation) is dict and
                 observation.get("scope") == "LOCAL_MANIFEST_OBSERVATION" and
                 all(observation.get(key) == correlation[key] for key in
                     ("identity", "frozen_sha256", "constraint_manifest", "output_sha256")),
                 "PC04_MANIFEST_OBSERVATION_MISMATCH", "Observation belongs to another work order or output")
        seen = observation.get("observed")
        _require(type(seen) is dict and set(seen) == expected_ids,
                 "PC04_MANIFEST_OBSERVATION_FIELDS", "Observation must cover the original checklist")
    checks = [dict(check_id="LOCK-01", status="IDENTITY_MATCH")]
    if "dispatcher_style" in checklist:
        checks.append(dict(check_id="DISPATCHER-STYLE-IDENTITY", status="IDENTITY_MATCH",
                           reference=checklist["dispatcher_style"]["reference"],
                           selection_sha256=correlation["dispatcher_selection_sha256"]))
    if "dispatcher_selection" in checklist:
        checks.append(dict(check_id="DISPATCHER-SELECTION-IDENTITY",status="IDENTITY_MATCH",
                           selection_sha256=correlation["dispatcher_selection_sha256"]))
    for row in checklist["rows"]:
        value = seen[row["check_id"]]
        expected = row["expected"]
        if expected is None or expected == {} or value is None:
            status = "NOT_VERIFIED"
        elif canonical(value) != canonical(expected):
            status = "MISMATCH"
        elif row["kind"] == "materials":
            status = "MATERIAL_EVIDENCE_REQUIRED"
        else:
            status = "OBSERVED_MATCH"
        checks.append(dict(row, observed=value, status=status))
    status = ("REJECTED_MISMATCH" if any(row["status"] == "MISMATCH" for row in checks)
              else "PENDING_EVIDENCE" if any(row["status"] in
                  ("NOT_VERIFIED", "MATERIAL_EVIDENCE_REQUIRED") for row in checks)
              else "OBSERVATIONS_MATCH")
    return dict(checklist, status=status, checks=checks,
                output_sha256=correlation["output_sha256"],
                observation_sha256=observation_pin.sha256 if observation_pin else None, host_authenticated=False,
                product_facts_verified=False, qa_passed=False, delivery_authorized=False)
