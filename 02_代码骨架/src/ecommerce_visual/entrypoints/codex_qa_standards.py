"""Resolve the existing technical profile and original PC04 checklist per QA Run."""

from pathlib import Path
import re

from ecommerce_visual.entrypoints.codex_work_orders import _publish_once
from ecommerce_visual.entrypoints.daily_manifest_order import load_daily_manifest
from ecommerce_visual.entrypoints.pc04_qa_connection import quality_library_profile
from ecommerce_visual.product_verification.identity import _require
from ecommerce_visual.product_verification.manifest_inspection import build_manifest_checklist
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.quality.engine_r01.task_profiles import build_task_qa_profile
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-qa-standard/1-candidate"
_PLAN_FIELDS = {"expected_size", "min_pixels", "min_dpi", "required_visual_rules"}


def portable_profile(configuration):
    """Exclude device paths and dynamically registered review detectors."""
    return strict_json(canonical({key: value for key, value in configuration.items()
                                  if key not in {"delivery_root", "report_dir", "detectors"}}))


def _declared_plan(identity, planned_size, planned_standard):
    plan = {}
    if planned_standard is not None:
        _require(type(planned_standard) is dict and set(planned_standard) <= _PLAN_FIELDS | {"identity"}
                 and planned_standard.get("identity") == identity.to_dict(),
                 "QA_STANDARD_RUN_MISMATCH", "Planned standards must identify their exact source Run")
        plan = {key: value for key, value in planned_standard.items() if key != "identity"}
    if planned_size is not None:
        _require(type(planned_size) in (list, tuple), "DAILY_QUALITY_PLAN_REQUIRED", "Expected planned width and height")
        _require("expected_size" not in plan or list(plan["expected_size"]) == list(planned_size),
                 "DAILY_QUALITY_PLAN_MISMATCH", "Two supplied plans disagree on dimensions")
        plan["expected_size"] = list(planned_size)
    if "required_visual_rules" in plan:
        rules = plan["required_visual_rules"]
        _require(type(rules) in (list, tuple) and all(type(rule) is str for rule in rules),
                 "QA_STANDARD_PLAN_INVALID", "Use existing QA rule IDs")
        plan["required_visual_rules"] = sorted(set(rules))
    return strict_json(canonical(plan))


def _geometry(identity, inputs):
    if identity.module == "MAIN":
        return inputs.get("binding", {}).get("expected_size"), "MAIN_FROZEN_OUTPUT"
    if identity.module == "SKU":
        canvas = inputs.get("canvas", {})
        return ([canvas["width"], canvas["height"]] if type(canvas) is dict and {"width", "height"} <= set(canvas) else None,
                "SKU_TEMPLATE_CANVAS")
    return inputs.get("expected_size"), "CAROUSEL_FROZEN_OUTPUT"


def resolve_codex_qa_standard(*, qa_order, qa_order_path, frozen, manifest_dir, image_path, quality_root,
                              planned_size=None, planned_standard=None, existing_only=False):
    """Bind one standard snapshot; no independent facts or numeric limits are invented."""
    identity = TaskIdentity(**qa_order["identity"])
    source = qa_order["source"]
    _require(frozen.read()["identity"] == identity.to_dict() and frozen.sha256 == source["frozen_sha256"],
             "QA_STANDARD_RUN_MISMATCH", "Frozen request differs from the QA order")
    folder = Path(qa_order_path).parent / "standards"
    path = folder / (qa_order["qa_order_id"] + ".json")
    if existing_only and not path.is_file():
        return None, None, path
    declared = _declared_plan(identity, planned_size, planned_standard)
    if path.is_file():
        saved = strict_json(path.read_bytes())
        _require(saved.get("record_sha256") == digest({key: value for key, value in saved.items() if key != "record_sha256"})
                 and saved.get("qa_order_sha256") == qa_order["record_sha256"]
                 and saved.get("identity") == identity.to_dict(),
                 "QA_STANDARD_CONFLICT", "Stored standard is changed or belongs to another QA order")
        # Reopening a Run does not require resupplying its original plan. A
        # later caller cannot replace any previously selected requirement.
        original = saved["declared_plan"]
        for key, value in declared.items():
            if key in original:
                matches = original[key] == value
            elif key == "required_visual_rules":
                matches = all(saved["profile"]["modes"].get(rule) in ("required", "blocking") for rule in value)
            else:
                matches = saved["profile"].get(key) == value
            _require(matches,
                     "QA_STANDARD_CONFLICT", "A different standard is already bound to this Run")
        declared = original

    inputs = frozen.read()["inputs"]
    size, geometry_source = _geometry(identity, inputs)
    _require(identity.module == "CAROUSEL" or size is not None or inputs.get("scope") == "SYNTHETIC_TEST_ONLY",
             "DAILY_QUALITY_PLAN_REQUIRED", "The original MAIN or SKU request must declare its geometry")
    if size is not None and "expected_size" in declared:
        _require(list(size) == list(declared["expected_size"]),
                 "DAILY_QUALITY_PLAN_MISMATCH", "Planned dimensions differ from the frozen Run")
    if size is None:
        size, geometry_source = declared.get("expected_size"), "DECLARED_RUN_PLAN"
    _require(type(size) in (list, tuple) and len(size) == 2 and all(type(value) is int and value > 0 for value in size),
             "DAILY_QUALITY_PLAN_REQUIRED", "Supply the original planned dimensions for this Run")
    # Use the explicit task plan or original frozen values. Never derive DPI
    # or the minimum resolution from the observed image's metadata.
    main_binding = inputs.get("binding") if type(inputs.get("binding")) is dict else {}
    frozen_dpi = inputs.get("min_dpi", main_binding.get("min_dpi"))
    frozen_pixels = inputs.get("min_pixels", main_binding.get("min_pixels"))
    for key, frozen_value in (("min_dpi", frozen_dpi), ("min_pixels", frozen_pixels)):
        if frozen_value is not None and key in declared:
            _require(declared[key] == frozen_value, "DAILY_QUALITY_PLAN_MISMATCH", "Plan conflicts with frozen " + key)
    min_dpi = frozen_dpi if frozen_dpi is not None else declared.get("min_dpi")
    min_pixels = frozen_pixels if frozen_pixels is not None else declared.get("min_pixels")
    image = Path(image_path)
    profile = build_task_qa_profile(production_line=identity.module, expected_slots=(identity.slot,), expected_size=size,
        min_dpi=min_dpi, min_pixels=min_pixels, required_visual_rules=declared.get("required_visual_rules", ()),
        delivery_root=str(image.parent), filename_pattern=re.escape(image.name), report_dir=str(quality_root / "质检报告"))
    # Reuse the actual daily quality-library rule modes, including its required
    # visual extensions. The downstream PC04 call uses this same policy.
    profile, _ = quality_library_profile(identity, profile, quality_root)
    binding = load_daily_manifest(frozen, manifest_dir)
    checklist = build_manifest_checklist(frozen=frozen, expected_frozen_sha256=source["frozen_sha256"], **binding)
    _require(checklist["identity"] == identity.to_dict() and checklist["constraint_manifest"] == source["constraint_manifest"],
             "QA_STANDARD_RUN_MISMATCH", "Constraint manifest differs from the QA order")
    task_type = binding["manifest"].read()["requirements"]["product_plan"]["task_type"]
    record = dict(version=VERSION, qa_order_id=qa_order["qa_order_id"], qa_order_sha256=qa_order["record_sha256"],
        identity=identity.to_dict(), constraint_manifest=source["constraint_manifest"],
        frozen_sha256=source["frozen_sha256"], output_sha256=source["output_sha256"], geometry_source=geometry_source,
        declared_plan=declared, profile=portable_profile(profile.descriptor()),
        pc04=dict(task_type=task_type, checklist_sha256=digest(checklist), required_locks=checklist["required_locks"],
                  checklist_fields=sorted(checklist),
                  checks=[dict(check_id=row["check_id"], kind=row["kind"]) for row in checklist["rows"]]),
        qa_passed=False, production_authorized=False, delivery_authorized=False)
    record["record_sha256"] = digest(record)
    raw = canonical(record)
    if not existing_only:
        folder.mkdir(parents=True, exist_ok=True)
        _publish_once(path, raw)
    _require(path.read_bytes() == raw, "QA_STANDARD_CONFLICT", "Stored QA standard differs from the selected rule configuration")
    return profile, record, path
