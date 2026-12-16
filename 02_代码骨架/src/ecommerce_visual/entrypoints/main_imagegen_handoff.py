"""MAIN-01 local review handoff for the Codex ImageGen tool."""

import json
import os
import re
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from ecommerce_visual.production.candidates.mcs_identity import (
    FrozenTask, TaskError, TaskIdentity, freeze_candidate, verify_return_identity,
)
from ecommerce_visual.production.main.reference_roles import ROLES
from ecommerce_visual.quality.engine_r01 import MAIN_QA_PROFILE, is_report_current, run_qa
from ecommerce_visual.quality.engine_r01.main_imagegen_review import ImagegenStructureReview


SCOPE = "MAIN01_CODEX_IMAGEGEN_LOCAL_REVIEW"
ENGINE = "CODEX_IMAGEGEN"
PNG_NAME = "MAIN-01-review.png"


def _require(condition, code, message):
    if not condition:
        raise TaskError(code, message)


def _digest(raw):
    return sha256(raw).hexdigest()


def _encode(record):
    return json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")


def _image(path, extensions):
    path = Path(path)
    _require(path.is_absolute() and path.suffix.lower() in extensions,
             "MAIN_IMAGE_PATH_INVALID", "An absolute path with a supported image extension is required")
    path = path.resolve(strict=True)
    _require(path.is_file(), "MAIN_IMAGE_PATH_INVALID", "Expected a regular image file")
    limit = MAIN_QA_PROFILE.max_file_bytes
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    _require(0 < len(raw) <= limit, "MAIN_IMAGE_SIZE_INVALID", "Image is empty or exceeds the QA byte limit")
    return path, raw


def _publish_once(path, data):
    """Atomically publish bytes, or accept an identical earlier write."""
    stream = NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            if os.name == "nt":
                os.rename(temporary, path)
            else:
                os.link(temporary, path)
        except FileExistsError:
            _require(path.read_bytes() == data, "MAIN_IMAGEGEN_RESULT_CONFLICT", "Run already has different bytes")
    finally:
        temporary.unlink(missing_ok=True)


def _tool_prompt(prompt, references):
    rows = [
        f"{index}. {ref['asset_id']} ({ref['role']}), only use: {', '.join(ref['inherit'])}."
        for index, ref in enumerate(references, start=1)
    ]
    return prompt + "\n\nReference images in supplied order:\n" + "\n".join(rows)


def main_imagegen_review_binding(identity, compiled):
    """Extract the identity and references from the existing MAIN compiler output."""
    _require(isinstance(identity, TaskIdentity) and (identity.module, identity.slot) == ("MAIN", "MAIN-01"),
             "MAIN_IMAGEGEN_SLOT_INVALID", "Expected MAIN-01")
    task = compiled["task"]
    evidence = compiled["evidence"]
    _require(task["product_id"] == identity.product_id and task["task_id"] == identity.task_id
             and task["production_line"] == identity.module and task["image_slot_id"] == identity.slot
             and evidence["run_id"] == identity.run_id and type(task["sku_id"]) is str and task["sku_id"].strip(),
             "MAIN_IMAGEGEN_TASK_MISMATCH", "Compiled instructions belong to a different order")
    prompt = compiled["final_prompt"]
    _require(type(prompt) is str and prompt.strip() and compiled["native"]["compile_status"] == "PASS"
             and compiled["prompt_fingerprint"] == _digest(prompt.encode("utf-8")),
             "MAIN_IMAGEGEN_PROMPT_INVALID", "A current compiled MAIN prompt is required")
    references = compiled["reference_rules"]
    _require(type(references) is list and references, "MAIN_IMAGEGEN_REFERENCE_REQUIRED", "Product reference required")
    ids = set()
    for ref in references:
        _require(type(ref) is dict and ref.keys() == {"asset_id", "role", "inherit", "sha256"}
                 and type(ref["asset_id"]) is str and ref["asset_id"].strip() and ref["asset_id"] not in ids
                 and type(ref["role"]) is str and ref["role"] in ROLES
                 and type(ref["inherit"]) is list and ref["inherit"]
                 and all(type(field) is str and field in ROLES[ref["role"]] for field in ref["inherit"])
                 and type(ref["sha256"]) is str and re.fullmatch("[0-9a-f]{64}", ref["sha256"]),
                 "MAIN_IMAGEGEN_REFERENCE_INVALID", "Invalid asset identity or reference scope")
        ids.add(ref["asset_id"])
    _require(any(ref["role"] == "product" for ref in references), "MAIN_IMAGEGEN_REFERENCE_REQUIRED",
             "At least one approved product reference is required")
    size = [task["width"], task["height"]]
    _require(all(type(value) is int and value > 0 for value in size)
             and size[0] * size[1] <= MAIN_QA_PROFILE.max_decode_pixels,
             "MAIN_IMAGEGEN_SIZE_INVALID", "Compiled canvas is outside the QA size limit")
    return dict(identity=identity.to_dict(), sales_sku_id=task["sku_id"], prompt_sha256=compiled["prompt_fingerprint"],
                tool_prompt_sha256=_digest(_tool_prompt(prompt, references).encode("utf-8")),
                references=references, expected_size=size)


def prepare_main_imagegen(*, identity, compiled, files, approval_path, approval_sha256, work_root):
    """Reserve one ImageGen call and return the arguments for the Codex host."""
    binding = main_imagegen_review_binding(identity, compiled)
    approval_bytes = Path(approval_path).read_bytes()
    _require(_digest(approval_bytes) == approval_sha256, "MAIN_IMAGEGEN_APPROVAL_CHANGED",
             "Host-configured approval pin differs")
    approval = json.loads(approval_bytes)
    _require(type(approval) is dict and approval.get("scope") == SCOPE and approval.get("decision") == "APPROVED"
             and approval.get("binding") == binding, "MAIN_IMAGEGEN_APPROVAL_REQUIRED",
             "The host approval must cover this prompt, Run, canvas and all selected references")
    _require(type(files) is dict and files.keys() == {ref["asset_id"] for ref in binding["references"]},
             "MAIN_IMAGEGEN_REFERENCE_INVALID", "Supply only the approved reference files")
    references = []
    for ref in binding["references"]:
        path, raw = _image(files[ref["asset_id"]], {".png", ".jpg", ".jpeg", ".webp"})
        _require(_digest(raw) == ref["sha256"], "MAIN_IMAGEGEN_REFERENCE_CHANGED",
                 f"Reference file differs for {ref['asset_id']}")
        references.append((path.suffix.lower(), raw))

    root = Path(work_root)
    _require(root.is_absolute() and root.is_dir(), "MAIN_IMAGEGEN_WORK_ROOT_INVALID",
             "Configure an existing absolute host work directory")
    run_dir = root.resolve() / ("main-imagegen-" + _digest(identity.run_id.encode("utf-8")))
    frozen = freeze_candidate(identity, dict(scope=SCOPE, engine=ENGINE, binding=binding,
                                            approval_sha256=approval_sha256))
    try:
        run_dir.mkdir()
    except FileExistsError as error:
        raise TaskError("MAIN_IMAGEGEN_ALREADY_RESERVED", "Inspect the existing Run before any new image call") from error
    references_dir = run_dir / "references"
    references_dir.mkdir()
    paths = []
    for index, (extension, raw) in enumerate(references, start=1):
        path = references_dir / f"reference-{index}{extension}"
        _publish_once(path, raw)
        paths.append(str(path))
    _publish_once(run_dir / "dispatch.json", _encode(dict(payload=frozen.payload.decode("utf-8"), sha256=frozen.sha256)))
    return dict(status="READY_FOR_CODEX_IMAGEGEN", run_directory=str(run_dir),
                imagegen_args=dict(prompt=_tool_prompt(compiled["final_prompt"], binding["references"]),
                                   referenced_image_paths=paths,
                                   transparent_background=False),
                receipt_identity=dict(identity=identity.to_dict(), frozen_sha256=frozen.sha256))


def submit_main_imagegen_qa(*, run_directory, tool_result, structure_facts=None, structure_review=None):
    """Accept a Codex-host result once and persist a report in the existing MAIN QA."""
    run_dir = Path(run_directory)
    _require(run_dir.is_absolute() and run_dir.is_dir(), "MAIN_IMAGEGEN_RUN_INVALID", "Expected a reserved Run directory")
    dispatch = json.loads((run_dir / "dispatch.json").read_bytes())
    frozen = FrozenTask(dispatch["payload"].encode("utf-8"), dispatch["sha256"])
    snapshot = frozen.read()
    inputs = snapshot["inputs"]
    identity = snapshot["identity"]
    _require(run_dir.name == "main-imagegen-" + _digest(identity["run_id"].encode("utf-8"))
             and inputs.get("scope") == SCOPE and inputs.get("engine") == ENGINE
             and type(tool_result) is dict
             and tool_result.keys() == {"identity", "frozen_sha256", "engine", "output_path", "output_sha256"}
             and tool_result["engine"] == ENGINE, "MAIN_IMAGEGEN_RESULT_INVALID", "Expected a Codex-host result")
    verify_return_identity(frozen, tool_result)
    _, raw = _image(tool_result["output_path"], {".png"})
    digest = _digest(raw)
    _require(digest == tool_result["output_sha256"], "MAIN_IMAGEGEN_OUTPUT_CHANGED",
             "Returned PNG differs from the Codex-host result")
    _require(raw.startswith(b"\x89PNG\r\n\x1a\n"), "MAIN_IMAGEGEN_OUTPUT_FORMAT", "Expected PNG bytes")

    directory = run_dir.resolve() / "image"
    directory.mkdir(exist_ok=True)
    target = directory / PNG_NAME
    _publish_once(target, raw)
    receipt = dict(engine=ENGINE, identity=identity, frozen_sha256=frozen.sha256, output_sha256=digest,
                   output_path=str(target), delivery_authorized=False, publication_authorized=False)
    _publish_once(run_dir / "receipt.json", _encode(receipt))
    width, height = inputs["binding"]["expected_size"]
    context = dict(product_id=identity["product_id"], task_id=identity["task_id"], run_id=identity["run_id"],
                   production_line="MAIN", slot_id="MAIN-01", imagegen_receipt=receipt)
    detector = ImagegenStructureReview(structure_facts, structure_review)
    facts = detector.task_facts(identity["product_id"])
    if facts is not None:
        context["facts"] = facts
    assets = [dict(asset_id=f"{identity['run_id']}--MAIN-01", product_id=identity["product_id"], slot_id="MAIN-01",
                   image_path=str(target), expected_sha256=digest)]
    profile = replace(MAIN_QA_PROFILE, expected_slots=("MAIN-01",), expected_size=(width, height),
                      aspect_ratio=(width, height), min_pixels=width * height, allowed_formats=("PNG",),
                      filename_pattern=re.escape(PNG_NAME), delivery_root=str(directory), report_dir=str(run_dir / "qa"),
                      detectors={"product_structure": detector})
    report = run_qa(context, assets, profile)
    _require(report["report_path"] and is_report_current(report, context, assets, profile),
             "MAIN_IMAGEGEN_QA_NOT_RECEIVED", "QA did not persist a report for this PNG")
    checks = {rule["rule_id"]: rule for rule in report["assets"][0]["rule_results"]}
    return dict(status="RECEIVED_BY_QA", qa_status=report["overall_status"], qa_report=report["report_path"],
                receipt=receipt, dimensions=checks["dimensions"], product_structure=checks["product_structure"])
