"""File-based CAROUSEL handoff for a Codex session using ImageGen."""

from hashlib import file_digest
from pathlib import Path

from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS, prepare_carousel_batch
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.product_constraints.carousel_wearing_facts import PHOTO_TASKS


def _reference_file(files, key):
    if type(key) is not str or key not in files:
        raise TaskError("CAROUSEL_REFERENCE_UNKNOWN", "Choose an image from the supplied files")
    return _read_reference(Path(files[key]), key)


def _read_reference(path, key):
    if not path.is_absolute() or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise TaskError("CAROUSEL_REFERENCE_INVALID", f"Expected an absolute image path for {key}")
    try:
        path = path.resolve(strict=True)
        if not path.is_file():
            raise OSError("Reference is not a file")
        with path.open("rb") as stream:
            return path, file_digest(stream, "sha256").hexdigest()
    except OSError as error:
        raise TaskError("CAROUSEL_REFERENCE_UNAVAILABLE", f"Cannot read supplied image {key}") from error


def freeze_carousel_imagegen_plan(
    *, product_id, identities, plan, files, style_reference, style_file_id=None, color_style=None,
):
    """Snapshot Codex's four prompts and source image pins without device-local paths."""
    if type(plan) is not dict or set(plan) != set(CAROUSEL_SLOTS):
        raise TaskError("CAROUSEL_SLOT_COVERAGE", "Supply one Codex plan for each CAROUSEL slot")
    pins = {}
    if style_file_id is not None:
        _, style_sha = _reference_file(files, style_file_id)
        if type(style_reference) is not dict or style_reference.get("sha256") != style_sha:
            raise TaskError("CAROUSEL_STYLE_PIN_MISMATCH", "Shared style image differs from the style reference")
        pins[style_file_id] = style_sha
    frozen_inputs = {}
    for slot in CAROUSEL_SLOTS:
        item = plan[slot]
        if (type(item) is not dict or set(item) != {"focus", "prompt", "reference_ids"}
                or not all(type(item[key]) is str and item[key].strip() for key in ("focus", "prompt"))
                or type(item["reference_ids"]) is not list or not item["reference_ids"]
                or any(type(key) is not str for key in item["reference_ids"])
                or len(set(item["reference_ids"])) != len(item["reference_ids"])):
            raise TaskError("CAROUSEL_IMAGEGEN_PLAN_INVALID", f"{slot} needs a focus, prompt and distinct reference IDs")
        refs = []
        keys = item["reference_ids"]
        if style_file_id is not None and style_file_id not in keys:
            keys = [*keys, style_file_id]
        for key in keys:
            if key not in pins:
                _, pins[key] = _reference_file(files, key)
            refs.append({"file_id": key, "sha256": pins[key]})
        frozen_inputs[slot] = {"focus": item["focus"], "prompt": item["prompt"], "references": refs}
    return prepare_carousel_batch(
        product_id=product_id, identities=identities, inputs_by_slot=frozen_inputs,
        style_reference=style_reference, color_style=color_style,
    )


def _character_path(snapshot, resolve_character):
    inputs, identity = snapshot["inputs"], snapshot["identity"]
    if not callable(resolve_character):
        raise TaskError("REFERENCE_SCOPE", "Character use requires a current CAROUSEL authorization check")
    character = inputs["character"]
    reference = character.get("reference") if isinstance(character, dict) else None
    if not isinstance(reference, dict) or not isinstance(reference.get("sha256"), str):
        raise TaskError("REFERENCE_SCOPE", "Expected a pinned character reference")
    expected_digest = reference["sha256"]
    path = resolve_character({
        "product_id": identity["product_id"], "production_line": identity["module"],
        "task_id": identity["task_id"], "run_id": identity["run_id"], "image_slot_id": identity["slot"],
        "image_set_id": inputs.get("image_set_id"), "character": character,
    })
    if not isinstance(path, (str, Path)):
        raise TaskError("REFERENCE_SCOPE", "Character authorization did not resolve an image file")
    path, digest = _read_reference(Path(path), "character")
    if digest != expected_digest:
        raise TaskError("SOURCE_CHANGED", "The character reference differs from the frozen order")
    return str(path)


def build_carousel_imagegen_handoff(batch, *, slot, files, resolve_character=None):
    """Recheck supplied images and return one ImageGen call plus its receipt binding."""
    if slot not in CAROUSEL_SLOTS:
        raise TaskError("CAROUSEL_SLOT_INVALID", "Choose one of the four CAROUSEL slots")
    frozen = batch.tasks[CAROUSEL_SLOTS.index(slot)]
    return _build_carousel_run_handoff(frozen, slot, files, resolve_character)


def _build_carousel_run_handoff(frozen, slot, files, resolve_character):
    snapshot = frozen.read()
    inputs = snapshot["inputs"]
    if (snapshot["identity"]["slot"] != slot or snapshot["identity"]["module"] != "CAROUSEL"
            or not {"focus", "prompt", "references"} <= inputs.keys()):
        raise TaskError("CAROUSEL_IMAGEGEN_PLAN_REQUIRED", "Expected a frozen Codex ImageGen plan for this slot")
    paths = []
    for ref in inputs["references"]:
        path, digest = _reference_file(files, ref["file_id"])
        if digest != ref["sha256"]:
            raise TaskError("CAROUSEL_REFERENCE_CHANGED", f"{slot}: supplied image {ref['file_id']} changed")
        paths.append(str(path))
    if "character" in inputs:
        character_path = _character_path(snapshot, resolve_character)
        if character_path not in paths:
            paths.append(character_path)
    prompt = inputs["prompt"]
    # The bound daily prompt already contains the reviewed color instructions.
    # The prefix belongs only to the older, unbound handoff.
    if "color_style" in inputs and "constraint_manifest" not in inputs:
        palette = inputs["color_style"]["palette"]
        primary = "、".join(palette["primary_colors"])
        secondary = "、".join(palette["secondary_colors"])
        prompt = (
            f"沿用主图配色：{palette['color_system']}；主色 {primary}；辅助色 {secondary}。"
            "本图的光线、感光度和摄影角度按本图任务设定，主图只提供配色依据。\n"
            f"{prompt}"
        )
    return {
        "focus": inputs["focus"],
        "style_reference": inputs["style_reference"],
        "imagegen_args": {
            "prompt": prompt,
            "referenced_image_paths": paths,
            "transparent_background": False,
        },
        "receipt_identity": {"identity": snapshot["identity"], "frozen_sha256": frozen.sha256},
    }


def prepare_daily_carousel_imagegen(batch, *, slot, files, pc03_host_path=None,
                                   pc03_host_sha256=None, manifest_dir=None,
                                   compiled_result=None, resolve_character=None, dispatcher=None, selection=None):
    """Daily CAROUSEL entry: PC03 must clear the exact selected slot before host handoff."""
    from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity

    if slot not in CAROUSEL_SLOTS:
        raise TaskError("CAROUSEL_SLOT_INVALID", "Choose one of the four CAROUSEL slots")
    frozen = batch.tasks[CAROUSEL_SLOTS.index(slot)]
    snapshot = frozen.read()
    identity = TaskIdentity(**snapshot["identity"])
    if (identity.module, identity.slot, identity.product_id) != ("CAROUSEL", slot, batch.product_id):
        raise TaskError("CAROUSEL_DAILY_ORDER_MISMATCH", "Frozen slot differs from the batch")
    return prepare_daily_carousel_run(frozen, files=files, pc03_host_path=pc03_host_path,
        pc03_host_sha256=pc03_host_sha256, manifest_dir=manifest_dir, compiled_result=compiled_result,
        resolve_character=resolve_character, dispatcher=dispatcher, selection=selection)


def prepare_daily_carousel_run(frozen, *, files, pc03_host_path, pc03_host_sha256,
                              manifest_dir, compiled_result, resolve_character=None, dispatcher=None, selection=None):
    """Check a single CAROUSEL Run without requiring sibling slots to be ready."""
    from ecommerce_visual.entrypoints.daily_pc03 import check_daily_pc03, selected_roles, block_entry
    from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity

    snapshot = frozen.read()
    identity = TaskIdentity(**snapshot["identity"])
    if identity.module != "CAROUSEL":
        raise TaskError("CAROUSEL_DAILY_ORDER_MISMATCH", "Expected a CAROUSEL Run")
    checked = check_daily_pc03(identity=identity, pc03_host_path=pc03_host_path,
        pc03_host_sha256=pc03_host_sha256, manifest_dir=manifest_dir, compiled_result=compiled_result,
        dispatcher=dispatcher,selection=selection)
    roles = selected_roles(checked)
    inputs = snapshot["inputs"]
    reasons = []
    expected = set()
    for role in ("PHOTO", "STYLE", "ACTION"):
        record = roles.get(role)
        if record is not None:
            refs = record["evidence"] if role == "PHOTO" else [record["reference"]]
            expected.update((ref["asset_id"], ref["sha256"]) for ref in refs)
    actual = {(ref["file_id"], ref["sha256"]) for ref in inputs.get("references", [])}
    if (roles or checked["constraint_handoff_ready"]) and (actual != expected or "STYLE" not in roles or
                  inputs.get("style_reference") != roles["STYLE"]["reference"]):
        reasons.append("CAROUSEL_DAILY_REFERENCE_MISMATCH")
    character = roles.get("CHARACTER")
    if character is not None:
        actual_character = inputs.get("character", {})
        if (actual_character.get("reference") != character["reference"] or
                inputs.get("image_set_id") != character["requested_context"].get("image_set_id")):
            reasons.append("CAROUSEL_DAILY_CHARACTER_MISMATCH")
    elif "character" in inputs:
        reasons.append("CAROUSEL_DAILY_CHARACTER_MISMATCH")
    checked = block_entry(checked,reasons)
    if not checked["constraint_handoff_ready"]:
        return checked
    if checked["pc03"].get("dispatcher_selection_check", {}).get("status") != "PASS":
        raise TaskError("CAROUSEL_DAILY_DISPATCHER_REQUIRED", "Daily preparation requires the new dispatcher evidence")
    record = checked["pc03"]["constraint_manifest"]["manifest"]
    if inputs.get("prompt") != record["requirements"]["compiled_prompt"]["text"]:
        return block_entry(checked, ["CAROUSEL_DAILY_PROMPT_MISMATCH"])
    from ecommerce_visual.entrypoints.daily_manifest_order import bind_daily_frozen_order
    bound, receipt_identity = bind_daily_frozen_order(identity=identity, inputs=inputs, checked=checked)
    handoff = _build_carousel_run_handoff(bound, identity.slot, files, resolve_character)
    projection = (record.get("evidence", {}).get("prompt") or {}).get("base_image_prompt")
    if projection is not None:
        handoff["imagegen_args"]["prompt"] = projection["text"]
    elif record["requirements"].get("product_plan", {}).get("task_type") in PHOTO_TASKS:
        return block_entry(checked, ["CAROUSEL_BASE_IMAGE_PROMPT_REQUIRED"])
    return dict(handoff, status="READY_FOR_HOST_HANDOFF", pc03=checked,
                frozen=bound, receipt_identity=receipt_identity)
