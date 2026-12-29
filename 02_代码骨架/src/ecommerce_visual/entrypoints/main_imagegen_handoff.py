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
FULL_SCENE_TEMPLATE_ID = "MAIN01-FULL-CANVAS"
SCENE_NAME = "MAIN-01-scene.png"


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
    if os.name == "nt":
        value = os.path.abspath(path)
        if len(value) >= 260 and not value.startswith("\\\\?\\"):
            prefix = "\\\\?\\UNC\\" if value.startswith("\\\\") else "\\\\?\\"
            path = Path(prefix + (value[2:] if value.startswith("\\\\") else value))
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
    return path


def _tool_prompt(prompt, references, scene_plan=None):
    rows = [
        f"{index}. {ref['asset_id']} ({ref['role']}), only use: {', '.join(ref['inherit'])}."
        for index, ref in enumerate(references, start=1)
    ]
    result = prompt + "\n\nReference images in supplied order:\n" + "\n".join(rows)
    if scene_plan is not None:
        width, height = scene_plan["expected_size"]
        result += (f"\n\nFULL_SCENE_PHOTOGRAPHY: Deliver one opaque full-bleed scene photograph in {width}:{height} aspect ratio. "
                   "The scene must extend naturally to all four edges; no white padding, borders, empty framing or cutout-on-white layout. "
                   "Use the approved product references for exact product appearance, color, proportions, construction, logos and texture. "
                   "Keep the product natural and fully visible as required by the compiled constraints; do not stretch, recolor, invent or omit product details. "
                   "Use the character, action, environment and lighting references only for their listed inheritance scopes. "
                   "The product/person/scene should share coherent camera perspective, shadows and ambient light. "
                   "The compiled copy is reserved for later SVG rendering: do not paint marketing text, template graphics or invented branding into the photograph. "
                   "Keep the approved product's own markings. Compose the product and its critical features within the template safe area and keep the copy area visually quiet; "
                   "continue the photographic background through that area. "
                   f"Canvas-normalized template guide (x,y,width,height): subject {scene_plan['subject_box']}; copy {scene_plan['text_box']}.")
    return result


def main_full_scene_plan(*, identity, expected_size, catalog_path, catalog_sha256, template_ref,
                         require_approval=False, allow_local_template=False):
    """Read the selected current template through the existing registered template interface."""
    from xml.etree import ElementTree as ET
    from ecommerce_visual.entrypoints.template_query import query_template
    from ecommerce_visual.repositories.asset.reader import ReaderFactory
    from ecommerce_visual.repositories.product.reader import strict_json

    _require(isinstance(identity, TaskIdentity) and identity.module == "MAIN" and identity.slot == "MAIN-01",
             "MAIN_IMAGEGEN_SLOT_INVALID", "Full scene belongs to MAIN-01")
    _require(type(template_ref) is dict and set(template_ref) == {"asset_id", "version", "sha256"}
             and (template_ref["asset_id"] == FULL_SCENE_TEMPLATE_ID or allow_local_template),
             "MAIN_IMAGEGEN_REFERENCE_INVALID",
             "Use the explicitly registered full-canvas MAIN template")
    _require(type(expected_size) in (list, tuple) and len(expected_size) == 2
             and all(type(v) is int and v > 0 for v in expected_size),
             "MAIN_IMAGEGEN_SIZE_INVALID", "Explicit compiled canvas required")
    width, height = expected_size
    context = dict(product_id=identity.product_id, sku_id=identity.sku_id, production_line=identity.module,
                   image_slot_id=identity.slot, task_id=identity.task_id, run_id=identity.run_id)
    canvas = dict(width=width, height=height, view_box=[0, 0, width, height])
    selected = query_template(catalog_path=catalog_path, catalog_sha256=catalog_sha256, task_context=context,
        canvas_ratio=canvas, template_id=template_ref["asset_id"], template_version=template_ref["version"],
        expected_sha256=template_ref["sha256"], require_complete=True,
        require_approval=require_approval and not allow_local_template)["selected"]
    if allow_local_template:
        _require(selected["use_status"] == "OFFLINE_SCOPE_MATCH", "MAIN_IMAGEGEN_REFERENCE_INVALID",
                 "The selected MAIN template requires scoped local approval")
    catalog_file = Path(catalog_path).resolve()
    raw = catalog_file.read_bytes()
    _require(_digest(raw) == catalog_sha256, "MAIN_IMAGEGEN_REFERENCE_CHANGED", "Template catalog changed")
    catalog = strict_json(raw)
    descriptor = next(row["descriptor"] for row in catalog["templates"]
                      if (row["template_id"], row["version"]) == (template_ref["asset_id"], template_ref["version"]))
    slots = descriptor["image_slots"]
    _require(len(slots) == 1 and slots[0]["role"] == "PRODUCT"
             and slots[0]["fill_mode"] == "FIT_NO_CROP" and not slots[0]["transform_chain"]
             and [slots[0][key] for key in ("x", "y", "width", "height")] == canvas["view_box"]
             and descriptor["fill_rules"]["allow_product_crop"] is False,
             "MAIN_IMAGEGEN_SIZE_INVALID", "Full-frame non-cropping photo slot required")
    reader = ReaderFactory.create(device_config=(catalog_file.parent / catalog["device_config"]).resolve(),
        registry_ref=catalog["registry_ref"], expected_config_sha256=catalog["device_sha256"],
        expected_device_id=catalog["device_id"])
    source = selected["source_ref"]
    svg = reader.read_template_bytes(dict(root=source["root"],relative_path=source["relative_path"]),
        expected_sha256=source["sha256"],max_bytes=32*1024*1024)["bytes"]
    root = ET.fromstring(svg)
    metadata_nodes = [node for node in root if node.tag == "{http://www.w3.org/2000/svg}metadata"]
    _require(len(metadata_nodes) == 1 and type(metadata_nodes[0].text) is str,
             "MAIN_IMAGEGEN_REFERENCE_INVALID", "Template layout metadata required")
    metadata = strict_json(metadata_nodes[0].text.encode("utf8"))
    def box(key):
        value = metadata.get(key)
        _require(type(value) is list and len(value) == 4 and all(type(v) is int for v in value)
                 and value[0] >= 0 and value[1] >= 0 and value[2] > 0 and value[3] > 0
                 and value[0] + value[2] <= width and value[1] + value[3] <= height,
                 "MAIN_IMAGEGEN_SIZE_INVALID", "Template guide outside its canvas")
        # Normalize for a generator which may return a higher-resolution photograph.
        return [value[0]/width,value[1]/height,value[2]/width,value[3]/height]
    return dict(kind="FULL_SCENE_PHOTOGRAPHY", identity=identity.to_dict(),
                template_ref=dict(template_ref), template_catalog_sha256=catalog_sha256,
                expected_size=[width,height], subject_box=box("subject_safe_box"), text_box=box("text_box"),
                template_use_status=selected["use_status"])


def _check_scene_manifest(manifest, identity, scene_plan):
    body = manifest.read()
    template = body["evidence"]["visual"]["roles"].get("TEMPLATE")
    _require(template is not None and template["reference"] == scene_plan["template_ref"]
             and template["requested_context"] == body["work_order"]
             and template["use_status"] == scene_plan.get("template_use_status", "MATERIAL_SCOPE_MATCH")
             and template["use_status"] in {"MATERIAL_SCOPE_MATCH", "OFFLINE_SCOPE_MATCH"}
             and scene_plan["identity"] == identity,
             "MAIN_IMAGEGEN_REFERENCE_INVALID", "Frozen manifest scene template differs")


def main_imagegen_review_binding(identity, compiled, *, scene_plan=None):
    """Extract the identity and references from the existing MAIN compiler output."""
    _require(isinstance(identity, TaskIdentity) and (identity.module, identity.slot) == ("MAIN", "MAIN-01"),
             "MAIN_IMAGEGEN_SLOT_INVALID", "Expected MAIN-01")
    task = compiled["task"]
    evidence = compiled["evidence"]
    sku = task.get("sku_id")
    _require(task["product_id"] == identity.product_id and task["task_id"] == identity.task_id
             and task["production_line"] == identity.module and task["image_slot_id"] == identity.slot
             and evidence["run_id"] == identity.run_id
             and (sku is None or type(sku) is str and sku.strip() and sku == sku.strip()),
             "MAIN_IMAGEGEN_TASK_MISMATCH", "Compiled instructions belong to a different order")
    prompt = compiled["final_prompt"]
    _require(type(prompt) is str and prompt.strip() and compiled["native"]["compile_status"] == "PASS"
             and compiled["prompt_fingerprint"] == _digest(prompt.encode("utf-8")),
             "MAIN_IMAGEGEN_PROMPT_INVALID", "A current compiled MAIN prompt is required")
    expected_skus = [] if sku is None else [sku]
    slots = compiled["native"].get("slot_inputs")
    _require(type(slots) is dict and bool(slots)
             and all(type(row) is dict and
                     (row.get("exchange") is None or
                      type(row["exchange"]) is dict and row["exchange"].get("sku_ids") == expected_skus)
                     for row in slots.values())
             and any(row.get("exchange") is not None for row in slots.values()),
             "MAIN_IMAGEGEN_TASK_MISMATCH", "Native slot SKU context differs from the MAIN order")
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
    if scene_plan is not None:
        from math import gcd
        from ecommerce_visual.repositories.product.sku_source import digest
        native = compiled["native"]
        _require(scene_plan["identity"] == identity.to_dict() and scene_plan["expected_size"] == size
                 and native.get("compiled_prompt") == prompt
                 and native.get("compiled_prompt_sha256") == compiled["prompt_fingerprint"]
                 and all(native.get(key) == task.get(key) for key in
                         ("task_id","product_id","production_line","image_slot_id","sku_id")),
                 "MAIN_IMAGEGEN_TASK_MISMATCH", "Scene and native compiled order differ")
        divisor = gcd(*size)
        ratio = task.get("ratio", f"{size[0]//divisor}:{size[1]//divisor}")
        _require(type(ratio) is str and re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*",ratio),
                 "MAIN_IMAGEGEN_SIZE_INVALID", "Compiled aspect ratio required")
        a,b = map(int,ratio.split(":"))
        ratio_bindings = [row for row in native.get("variable_bindings",[])
                          if row.get("variable")=="ctx_image_ratio"]
        _require(a*size[1] == b*size[0] and len(ratio_bindings)==1
                 and ratio_bindings[0].get("field")=="image_ratio"
                 and ratio_bindings[0].get("source")=="task_context"
                 and ratio_bindings[0].get("used_in_prompt") is True
                 and ratio_bindings[0].get("value_sha256")==digest(ratio),
                 "MAIN_IMAGEGEN_SIZE_INVALID", "Compiled prompt and full-frame template ratio differ")
    binding = dict(identity=identity.to_dict(), sales_sku_id=sku, prompt_sha256=compiled["prompt_fingerprint"],
                tool_prompt_sha256=_digest(_tool_prompt(prompt, references, scene_plan).encode("utf-8")),
                references=references, expected_size=size)
    if scene_plan is not None:
        binding["scene_plan"] = scene_plan
    return binding


def prepare_main_imagegen(*, identity, compiled, files, approval_path, approval_sha256, work_root, checked_pc03=None,
                          scene_template=None):
    """Reserve one ImageGen call and return the arguments for the Codex host."""
    binding = main_imagegen_review_binding(identity, compiled)
    scene_plan = None
    template = None
    if checked_pc03 is not None:
        upstream = checked_pc03["pc03"].get("upstream")
        visual = upstream["prior"]["visual"] if upstream is not None else None
        template = visual["roles"].get("TEMPLATE") if visual is not None else None
        if template is not None and template["reference"]["asset_id"] == FULL_SCENE_TEMPLATE_ID:
            _require(scene_template is not None, "MAIN_IMAGEGEN_REFERENCE_INVALID",
                     "Full-canvas PC03 order requires its scene template")
    if scene_template is not None:
        allow_local = template is not None and template["use_status"] == "OFFLINE_SCOPE_MATCH"
        scene_plan = main_full_scene_plan(identity=identity, expected_size=binding["expected_size"],
                                          require_approval=True, allow_local_template=allow_local, **scene_template)
        if checked_pc03 is not None:
            _require(template is not None and template["reference"] == scene_plan["template_ref"]
                     and template["requested_context"] == checked_pc03["identity"]
                     and template["use_status"] == scene_plan["template_use_status"],
                     "MAIN_IMAGEGEN_REFERENCE_INVALID", "Current scene template differs from PC03")
        binding = main_imagegen_review_binding(identity, compiled, scene_plan=scene_plan)
    approval_bytes = Path(approval_path).read_bytes()
    _require(_digest(approval_bytes) == approval_sha256, "MAIN_IMAGEGEN_APPROVAL_CHANGED",
             "Host-configured approval pin differs")
    approval = json.loads(approval_bytes)
    _require(type(approval) is dict and approval.get("scope") == SCOPE and approval.get("decision") == "APPROVED"
             and approval.get("binding") == binding and approval.get("revoked", False) is False, "MAIN_IMAGEGEN_APPROVAL_REQUIRED",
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
    inputs = dict(scope=SCOPE, engine=ENGINE, binding=binding, approval_sha256=approval_sha256)
    if checked_pc03 is None:
        frozen = freeze_candidate(identity, inputs)
        receipt_identity = dict(identity=identity.to_dict(), frozen_sha256=frozen.sha256)
    else:
        from ecommerce_visual.entrypoints.daily_manifest_order import bind_daily_frozen_order
        frozen, receipt_identity = bind_daily_frozen_order(identity=identity, inputs=inputs, checked=checked_pc03)
        if scene_plan is not None:
            from ecommerce_visual.product_constraints.work_order_manifest import WorkOrderConstraintManifest
            record = checked_pc03["pc03"]["constraint_manifest"]
            manifest = WorkOrderConstraintManifest(Path(record["path"]).read_bytes(),record["reference"]["sha256"])
            _check_scene_manifest(manifest,identity.to_dict(),scene_plan)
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
    dispatch_bytes = _encode(dict(payload=frozen.payload.decode("utf-8"), sha256=frozen.sha256))
    _publish_once(run_dir / "dispatch.json", dispatch_bytes)
    result = dict(status="READY_FOR_CODEX_IMAGEGEN", run_directory=str(run_dir),
                imagegen_args=dict(prompt=_tool_prompt(compiled["final_prompt"], binding["references"], scene_plan),
                                   referenced_image_paths=paths,
                                   transparent_background=False),
                receipt_identity=receipt_identity)
    if checked_pc03 is not None or scene_plan is not None:
        result["request_sha256"] = _digest(dispatch_bytes)
    if scene_plan is not None:
        result["scene_plan"] = scene_plan
    return result


def _scene_review_references(run_dir, binding):
    """Verify the exact reserved reference bytes before preparing the scene review."""
    folder=run_dir/"references"
    paths = []
    for index,ref in enumerate(binding["references"],start=1):
        matches=list(folder.glob(f"reference-{index}.*"))
        _require(len(matches)==1 and not matches[0].is_symlink(),
                 "MAIN_IMAGEGEN_REFERENCE_CHANGED","Scene review reference unavailable or ambiguous")
        path,raw=_image(matches[0],{".png",".jpg",".jpeg",".webp"})
        _require(_digest(raw)==ref["sha256"],"MAIN_IMAGEGEN_REFERENCE_CHANGED",
                 f"Reserved reference changed for {ref['asset_id']}")
        paths.append(dict(ref,path=str(path)))
    return paths


def receive_main_scene_result(*, run_directory, request_sha256, tool_result, manifest_dir=None,
                              structure_facts=None, structure_review=None,
                              structure_observer=None, structure_observation=None):
    """Accept one correlated scene PNG for C03 review; keep it separate from final output."""
    from io import BytesIO
    from PIL import Image, ImageFile
    from ecommerce_visual.repositories.product.reader import strict_json

    run_dir = Path(run_directory)
    _require(run_dir.is_absolute() and run_dir.is_dir(), "MAIN_IMAGEGEN_RUN_INVALID", "Expected reserved Run")
    dispatch_raw = (run_dir / "dispatch.json").read_bytes()
    _require(_digest(dispatch_raw) == request_sha256, "MAIN_IMAGEGEN_RUN_INVALID", "Dispatch pin differs")
    dispatch = strict_json(dispatch_raw)
    frozen = FrozenTask(dispatch["payload"].encode("utf8"), dispatch["sha256"])
    snapshot = frozen.read()
    identity = snapshot["identity"]
    inputs = snapshot["inputs"]
    plan = inputs["binding"].get("scene_plan")
    _require(type(plan) is dict and plan["kind"] == "FULL_SCENE_PHOTOGRAPHY" and plan["identity"] == identity
             and inputs["scope"] == SCOPE and inputs["engine"] == ENGINE
             and run_dir.name == "main-imagegen-" + _digest(identity["run_id"].encode("utf8")),
             "MAIN_IMAGEGEN_RUN_INVALID", "Expected original scene dispatch")
    expected = dict(identity=identity,frozen_sha256=frozen.sha256)
    manifest = None
    if "constraint_manifest" in inputs:
        from ecommerce_visual.entrypoints.daily_manifest_order import load_daily_manifest
        from ecommerce_visual.production.candidates.constraint_receipt import execution_receipt_identity
        _require(manifest_dir is not None, "MAIN_DAILY_MANIFEST_REQUIRED", "Bound scene needs original manifest")
        original = load_daily_manifest(frozen,manifest_dir)
        manifest = original["manifest"]
        _check_scene_manifest(manifest,identity,plan)
        expected = execution_receipt_identity(frozen=frozen,expected_frozen_sha256=frozen.sha256,**original)
    _require(type(tool_result) is dict and set(tool_result) == set(expected) | {"engine","output_path","output_sha256"}
             and tool_result["engine"] == ENGINE, "MAIN_IMAGEGEN_RESULT_INVALID", "Original scene return required")
    verify_return_identity(frozen,tool_result)
    _require(all(tool_result[key] == value for key,value in expected.items()),
             "MAIN_IMAGEGEN_RESULT_INVALID", "Returned manifest or selection differs")
    references=_scene_review_references(run_dir,inputs["binding"])
    _, raw = _image(tool_result["output_path"],{".png"})
    digest = _digest(raw)
    _require(digest == tool_result["output_sha256"], "MAIN_IMAGEGEN_OUTPUT_CHANGED", "Scene bytes changed")
    _require(not ImageFile.LOAD_TRUNCATED_IMAGES, "MAIN_IMAGEGEN_OUTPUT_FORMAT", "Strict image decoding required")
    width,height = plan["expected_size"]
    try:
        with Image.open(BytesIO(raw), formats=("PNG",)) as image:
            w,h = image.size
            _require(getattr(image,"n_frames",1)==1 and not getattr(image,"is_animated",False)
                     and w*h <= MAIN_QA_PROFILE.max_decode_pixels and w>=width and h>=height
                     and w*height==h*width, "MAIN_IMAGEGEN_SIZE_INVALID", "Scene must match canvas ratio and resolution")
            image.verify()
        with Image.open(BytesIO(raw), formats=("PNG",)) as image:
            image.load()
            _require(image.convert("RGBA").getchannel("A").getextrema()==(255,255),
                     "MAIN_IMAGEGEN_OUTPUT_FORMAT", "Full scene must be opaque")
    except (OSError,ValueError,Image.DecompressionBombError) as error:
        if isinstance(error,TaskError):
            raise
        raise TaskError("MAIN_IMAGEGEN_OUTPUT_FORMAT", "Invalid scene PNG") from error
    directory = run_dir.resolve() / "scene"
    directory.mkdir(exist_ok=True)
    target = directory / SCENE_NAME
    _publish_once(target,raw)
    receipt = dict(expected,engine=ENGINE,output_sha256=digest,output_path=str(target),
                   scene_size=[w,h],template_ref=plan["template_ref"], delivery_authorized=False)
    _publish_once(run_dir / "scene-receipt.json",_encode(receipt))
    detector = ImagegenStructureReview(structure_facts,structure_review)
    facts = detector.task_facts(identity["product_id"])
    review = None
    from ecommerce_visual.quality.engine_r01.main_structure_observation import (
        check_structure_observation, scene_structure_request,
    )
    observation_request = scene_structure_request(manifest, receipt, references) if manifest is not None else None
    _require(not (structure_observer is not None and structure_observation is not None),
             "STRUCTURE_OBSERVER_CONFLICT", "Select one structure observation input")
    if structure_observer is not None or structure_observation is not None:
        _require(observation_request is not None and structure_review is None,
                 "STRUCTURE_OBSERVATION_INPUT_REQUIRED", "A verified structure checklist and one review route are required")
        if structure_observer is not None:
            from copy import deepcopy
            try:
                observation = structure_observer(deepcopy(observation_request))
            except TaskError as error:
                observation = None
                review = dict(status="BLOCKED", code=error.code, input_sha256=digest, source="STRUCTURE_OBSERVER")
        else:
            observation = structure_observation.read()
        if observation is not None:
            review = check_structure_observation(observation_request, observation)
            observation_bytes = _encode(observation)
            _publish_once(run_dir / ("structure-observation-" + _digest(observation_bytes) + ".json"), observation_bytes)
    elif facts is not None:
        review = detector.check("product_structure",
            dict(input_sha256=digest,asset_id=identity["run_id"]+"--SCENE",slot_id=identity["slot"]),
            dict(product_id=identity["product_id"],facts=facts,imagegen_receipt=receipt),{})
    elif observation_request is not None and structure_review is None:
        from ecommerce_visual.quality.engine_r01.carousel_openai_observer import observe_main_structure

        try:
            observation = observe_main_structure(observation_request)
        except TaskError as error:
            review = dict(status="BLOCKED", code=error.code, input_sha256=digest, source="STRUCTURE_OBSERVER")
        else:
            review = check_structure_observation(observation_request, observation)
            observation_bytes = _encode(observation)
            _publish_once(run_dir / ("structure-observation-" + _digest(observation_bytes) + ".json"), observation_bytes)
    from ecommerce_visual.quality.engine_r01.layout_quality import check_main_scene_quality
    quality=check_main_scene_quality(image_bytes=raw,scene_plan=plan,receipt=receipt,
                                     structure_result=review,structure_review_pin=structure_review)
    quality["review_request"]=dict(scene_path=str(target),references=references,
                                   binding=quality["binding"],
                                   observation_requirements=quality["observation_requirements"])
    if observation_request is not None:
        quality["structure_observation_request"] = observation_request
    if (review is not None and review["code"] in ("STRUCTURE_NOT_VISIBLE", "STRUCTURE_DETAIL_REVIEW_REQUIRED")
            and quality["status"] == "BLOCKED"):
        evidence = review["evidence"]
        pending = dict(status="PENDING_HUMAN_REVIEW", reason=review["code"],
                       scene_receipt=receipt, product_references=[ref for ref in references if ref["role"] == "product"],
                       findings={key: item for key, item in evidence["findings"].items()
                                 if item["status"] in ("NOT_VISIBLE", "MISMATCH")},
                       observation_sha256=evidence.get("observation_sha256", evidence.get("review_sha256")))
        queue = run_dir / "human-review"
        queue.mkdir(exist_ok=True)
        pending_bytes = _encode(pending)
        pending_path = _publish_once(queue / ("structure-" + _digest(pending_bytes) + ".json"), pending_bytes)
        quality["human_review"] = dict(status=pending["status"], path=str(pending_path),
                                       pending_checks=list(pending["findings"]))
    quality_bytes=_encode(quality)
    quality_path=run_dir/("scene-quality-"+_digest(quality_bytes)+".json")
    quality_path = _publish_once(quality_path,quality_bytes)
    ready=quality["status"]=="PASS"
    status=("SCENE_READY_FOR_C03_REVIEW" if ready else
            "SCENE_HUMAN_REVIEW_PENDING" if "human_review" in quality else
            "SCENE_STRUCTURE_REVIEW_REQUIRED" if review is None and quality["white_border"]["status"]=="PASS"
            else "SCENE_QUALITY_BLOCKED")
    c03_input = None
    if ready:
        c03_input = dict(image_path=str(target), image_sha256=digest, template_ref=plan["template_ref"])
        if manifest is not None:
            from ecommerce_visual.production.main.prompt_r01.mapping import COPY

            request = manifest.read()["requirements"]["reviewed_prompt_request"]
            copy_slot = request["slot_inputs"].get(COPY, {})
            copy = (copy_slot.get("exchange") or {}).get("slot_payload")
            fields = {"mg-main-01-category": "copy_content", "mg-main-01-headline": "headline",
                      "mg-main-01-subline": "subheadline"}
            if (type(copy) is dict and all(type(copy.get(key)) is str and copy[key].strip()
                                           for key in fields.values())):
                c03_input.update(identity=identity, request_sha256=request_sha256,
                                 scene_quality_sha256=_digest(quality_bytes),
                                 constraint_manifest=manifest.reference(),
                                 expected_size=plan["expected_size"],
                                 copy_by_object_id={slot: copy[key] for slot, key in fields.items()})
            else:
                status = "SCENE_C03_COPY_REQUIRED"
                c03_input = None
    return dict(status=status,scene_receipt=receipt,structure_review=review,expected_size=plan["expected_size"],
                scene_quality=quality,scene_quality_report=str(quality_path),
                c03_input=c03_input,
                production_authorized=False,delivery_authorized=False,host_authenticated=False,output_verified=True)


def submit_main_imagegen_qa(*, run_directory, tool_result, structure_facts=None, structure_review=None):
    """Accept a Codex-host result once and persist a report in the existing MAIN QA."""
    run_dir = Path(run_directory)
    _require(run_dir.is_absolute() and run_dir.is_dir(), "MAIN_IMAGEGEN_RUN_INVALID", "Expected a reserved Run directory")
    dispatch = json.loads((run_dir / "dispatch.json").read_bytes())
    frozen = FrozenTask(dispatch["payload"].encode("utf-8"), dispatch["sha256"])
    snapshot = frozen.read()
    inputs = snapshot["inputs"]
    identity = snapshot["identity"]
    _require("scene_plan" not in inputs["binding"], "MAIN_IMAGEGEN_RESULT_INVALID", "Use receive_main_scene_result before C03")
    _require("constraint_manifest" not in inputs, "MAIN_DAILY_QA_REQUIRED",
             "Use the daily manifest QA entry for this bound Run")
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


def submit_daily_main_imagegen_qa(*, run_directory, request_sha256, receipt_pin, manifest_dir,
                                  observation_pin=None, review_pin=None, formal_authority_pin=None, badcase_root=None,
                                  badcase_batch_id=None, quality_root=None, structure_facts=None, structure_review=None,
                                  structure_observer=None, structure_observation=None,
                                  template_catalog=None, scene_rasterize=None):
    """Daily MAIN QA: resolve the original PC03 manifest from its pinned dispatch."""
    from ecommerce_visual.entrypoints.pc04_qa_connection import submit_daily_manifest_to_qa
    from ecommerce_visual.product_verification.identity import _pinned_bytes
    from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
    from ecommerce_visual.quality.engine_r01.task_profiles import build_task_qa_profile
    from ecommerce_visual.repositories.product.reader import strict_json

    run_dir = Path(run_directory)
    _require(run_dir.is_absolute() and run_dir.is_dir(), "MAIN_IMAGEGEN_RUN_INVALID", "Expected an exact Run directory")
    request_pin = EvidencePin(run_dir / "dispatch.json", request_sha256)
    dispatch = strict_json(_pinned_bytes(request_pin, MAIN_QA_PROFILE.max_file_bytes, "daily MAIN dispatch"))
    frozen = FrozenTask(dispatch["payload"].encode("utf8"), dispatch["sha256"])
    snapshot = frozen.read()
    identity = TaskIdentity(**snapshot["identity"])
    _require((template_catalog is None) == (scene_rasterize is None), "MAIN_COMPOSITE_CONFIG_INVALID",
             "Supply both the registered template catalog and the local SVG renderer")
    if "scene_plan" in snapshot["inputs"]["binding"]:
        _require("constraint_manifest" in snapshot["inputs"] and
                 all(item is None for item in (observation_pin,review_pin,formal_authority_pin))
                 and (structure_review is None or structure_facts is not None),
                 "MAIN_IMAGEGEN_RESULT_INVALID", "Scene intake precedes final PC04 review")
        receipt = strict_json(_pinned_bytes(receipt_pin, MAIN_QA_PROFILE.max_file_bytes, "daily MAIN scene return"))
        scene = receive_main_scene_result(run_directory=run_dir, request_sha256=request_sha256,
                                          tool_result=receipt, manifest_dir=manifest_dir,
                                          structure_facts=structure_facts, structure_review=structure_review,
                                          structure_observer=structure_observer, structure_observation=structure_observation)
        if scene_rasterize is not None and scene["status"] == "SCENE_READY_FOR_C03_REVIEW":
            from ecommerce_visual.entrypoints.main_scene_composite import render_checked_main_scene
            scene_plan = snapshot["inputs"]["binding"]["scene_plan"]
            svg, png, final_qa = render_checked_main_scene(scene, scene_plan=scene_plan,
                template_catalog=template_catalog, rasterize=scene_rasterize)
            folder = run_dir / "composition"
            folder.mkdir(exist_ok=True)
            final_qa.update(identity=scene["scene_receipt"]["identity"],
                            frozen_sha256=scene["scene_receipt"]["frozen_sha256"],
                            constraint_manifest=scene["scene_receipt"]["constraint_manifest"],
                            svg_sha256=_digest(svg))
            final_qa["svg_path"] = str(_publish_once(folder / ("layout-" + _digest(svg) + ".svg"), svg))
            final_qa["image_path"] = str(_publish_once(folder / ("main-" + final_qa["output_sha256"] + ".png"), png))
            report = _encode(final_qa)
            report_path = _publish_once(folder / ("final-qa-" + _digest(report) + ".json"), report)
            return dict(scene, status="SCENE_FINAL_QA_" + final_qa["status"],
                        scene_quality_status=scene["scene_quality"]["status"], quality_status=final_qa["status"],
                        final_qa=final_qa, final_qa_report=str(report_path), qa_passed=False)
        return dict(scene, scene_quality_status=scene["scene_quality"]["status"],
                    quality_status="BLOCKED", qa_passed=False)
    _require(all(item is None for item in (structure_facts, structure_review, structure_observer,
                                         structure_observation, scene_rasterize)),
             "MAIN_IMAGEGEN_RESULT_INVALID",
             "Scene structure evidence requires a full-scene dispatch")
    _require(identity.module == "MAIN" and run_dir.name == "main-imagegen-" + _digest(identity.run_id.encode("utf8"))
             and snapshot["inputs"].get("scope") == SCOPE and snapshot["inputs"].get("engine") == ENGINE,
             "MAIN_IMAGEGEN_RUN_INVALID", "Dispatch belongs to a different Run")
    receipt = strict_json(_pinned_bytes(receipt_pin, MAIN_QA_PROFILE.max_file_bytes, "daily MAIN execution receipt"))
    path = Path(receipt["output_path"])
    size = tuple(snapshot["inputs"]["binding"]["expected_size"])
    profile = build_task_qa_profile(production_line="MAIN", expected_slots=(identity.slot,), expected_size=size,
        min_pixels=size[0]*size[1], allowed_formats=("PNG",),
        filename_pattern=re.escape(path.name),delivery_root=str(path.parent),report_dir=str(run_dir/"qa"))
    return submit_daily_manifest_to_qa(expected_identity=identity, request_pin=request_pin,
        receipt_pin=receipt_pin, manifest_dir=manifest_dir, image_path=path, qa_profile=profile,
        observation_pin=observation_pin, review_pin=review_pin,formal_authority_pin=formal_authority_pin,badcase_root=badcase_root,badcase_batch_id=badcase_batch_id,quality_root=quality_root)


