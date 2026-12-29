"""PC04 step 4 candidate: hand verified inspection evidence to native QA."""
from pathlib import Path
from copy import deepcopy
from tempfile import mkdtemp

from ecommerce_visual.product_verification.inspection import inspect_product_image
from ecommerce_visual.product_verification.detail_identity import verify_detail_output_identity
from ecommerce_visual.entrypoints.product_pc01 import open_product_pc01
from ecommerce_visual.product_verification.identity import _require
from ecommerce_visual.product_verification.qa_review_bridge import review_pc04_quality, FORMAL_SCOPE
from ecommerce_visual.quality.engine_r01.core import canonical, sha, run_qa, is_report_current
from ecommerce_visual.quality.engine_r01.quality_reporting import publish_quality_report
from ecommerce_visual.quality.engine_r01.profiles import QAProfile
from ecommerce_visual.repositories.product.reader import strict_json
from dataclasses import replace


VERSION = "pc04-qa-connection/1-candidate"
DAILY_VERSION = "pc04-qa-connection/2-candidate"
SUMMARY_VERSION = "pc04-qa-connection/3-candidate"
FORMAL_SUMMARY_VERSION = "pc04-qa-connection/4-candidate"


class PC04FormalVisualDetector:
    """Read exact image-bound findings of the independently approved QA review."""

    def __init__(self, reviewed, original=None):
        self._reviewed = deepcopy(reviewed)
        self._original = original

    @property
    def descriptor(self):
        return dict(id="pc04-formal-visual-review", version="1-candidate",
                    code_sha256=sha(Path(__file__).read_bytes()),
                    review_sha256=self._reviewed["review_sha256"],
                    approval_sha256=self._reviewed["formal_approval_sha256"],
                    original_detector=dict(self._original.descriptor) if self._original is not None else None)

    def check(self, rule_id, snapshot, task_context, binding):
        reviewed = self._reviewed
        _require(task_context.get("pc04_quality") == reviewed and task_context.get("scope") == FORMAL_SCOPE
                 and snapshot["input_sha256"] == reviewed["binding"]["output_sha256"]
                 and sha(snapshot["image_bytes"]) == snapshot["input_sha256"],
                 "PC04_FORMAL_VISUAL_BINDING_MISMATCH", "Visual review belongs to another image")
        finding = reviewed["visual_findings"][rule_id]
        if finding["status"] == "PASS" and self._original is not None:
            return self._original.check(rule_id, snapshot, task_context, binding)
        return dict(status=finding["status"], code="PC04_FORMAL_VISUAL_" + finding["status"],
                    reason=finding["observation"], evidence=finding,
                    **{key:snapshot[key] for key in ("input_sha256","asset_id","slot_id")}, **binding)


class PC04ObservationDetector:
    """Native QA detector adapter for a local PC04 inspection, with no fact promotion."""

    def __init__(self, inspection, reviewed=None):
        self._inspection = deepcopy(inspection)
        self._reviewed = deepcopy(reviewed)

    @property
    def descriptor(self):
        result = dict(id="pc04-local-observation", version=DAILY_VERSION if self._reviewed is not None else VERSION,
                    code_sha256=sha(Path(__file__).read_bytes()),
                    inspection_sha256=sha(canonical(self._inspection)))
        if self._reviewed is not None:
            result["review_sha256"] = self._reviewed["review_sha256"]
            from ecommerce_visual.product_verification import qa_review_bridge
            result["review_bridge_sha256"] = sha(Path(qa_review_bridge.__file__).read_bytes())
        return result

    def check(self, rule_id, snapshot, task_context, binding):
        review = self._inspection
        identity = review["identity"]
        _require(task_context.get("pc04_inspection") == review
                 and task_context["run_id"] == identity["run_id"]
                 and task_context["task_id"] == identity["task_id"]
                 and snapshot["slot_id"] == identity["slot"]
                 and snapshot["product_id"] == identity["product_id"]
                 and snapshot["input_sha256"] == review["output_sha256"]
                 and sha(snapshot["image_bytes"]) == review["output_sha256"],
                 "PC04_QA_OBSERVATION_MISMATCH", "Detector received different evidence")
        if self._reviewed is not None:
            reviewed = self._reviewed
            _require(task_context.get("pc04_quality") == reviewed and task_context.get("facts") == reviewed["facts"],
                     "PC04_QA_REVIEW_BINDING_MISMATCH", "Review and QA fact input differ")
            return dict(status=reviewed["status"], code=("PC04_FORMAL_REVIEW_" if reviewed["scope"] == FORMAL_SCOPE else "PC04_SYNTHETIC_REVIEW_") + reviewed["status"],
                        reason="Original checklist and independently attributed structure review",
                        evidence={"rows": reviewed["rows"], "structure_status": reviewed["structure_status"],
                                  "review_sha256": reviewed["review_sha256"]},
                        **{key:snapshot[key] for key in ("input_sha256","asset_id","slot_id")}, **binding)
        return dict(status="FAIL" if review["mismatches"] else "BLOCKED",
                    code="PC04_VISUAL_MISMATCH" if review["mismatches"] else "PC04_FACTS_PENDING",
                    reason="PC04 local observation requires formal fact confirmation",
                    evidence={"checks":review["checks"], "mismatches":review["mismatches"]},
                    **{key:snapshot[key] for key in ("input_sha256","asset_id","slot_id")},
                    **binding)


def submit_product_inspection_to_qa(*, qa_profile, **inspection_args):
    """Run native QA against the same image and seal the inspection alongside it.

    The historical inspection contains local observations only. Its pending
    facts must not be converted into the native QA formal-facts contract.
    """
    inspection = inspect_product_image(**inspection_args)
    return _submit_verified_inspection(inspection, qa_profile, inspection_args["image_path"])


def identity_key(identity):
    """Portable directory name bound to the whole order identity."""
    return identity.module + "-" + sha(canonical(identity.to_dict()))


def quality_library_profile(identity, qa_profile, quality_root):
    """Use the existing quality library for both original and historical QA."""
    from ecommerce_visual.quality.engine_r01.profiles import VISUAL_EXTENSIONS
    _require(isinstance(qa_profile, QAProfile) and qa_profile.production_line == identity.module
             and qa_profile.expected_slots == (identity.slot,),
             "DAILY_QA_PROFILE_MISMATCH", "Expected the order's exact line and slot")
    root = Path(quality_root)
    _require(root.is_absolute() and root.is_dir() and (root/"BadCase记录").is_dir(),
             "DAILY_QUALITY_LIBRARY_REQUIRED", "An existing quality library with its BadCase directory is required")
    reports = root/"质检报告"/identity_key(identity)
    reports.mkdir(parents=True, exist_ok=True)
    profile = replace(qa_profile, report_dir=str(reports),
                      modes={**qa_profile.modes, **{rule:"required" for rule in VISUAL_EXTENSIONS}})
    return profile, root/"BadCase记录"

def submit_daily_manifest_to_qa(*, expected_identity, request_pin, receipt_pin, manifest_dir,
                                image_path, qa_profile, observation_pin=None, review_pin=None, formal_authority_pin=None,
                                badcase_root=None, badcase_batch_id=None, quality_root=None, qa_execution_id=None,
                                carousel_composite=None, anatomy_review_pin=None, text_region_pin=None, sku_replay=None,
                                sku_scene_replay=None, sku_scene_review_pin=None,
                                carousel_product_catalog=None, carousel_structure_observer=None,
                                carousel_structure_observation_pin=None, carousel_structure_scope_pin=None):
    """Read the independently pinned daily execution records and their original manifest."""
    from ecommerce_visual.entrypoints.daily_manifest_order import read_daily_frozen_request, load_daily_manifest
    from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
    from ecommerce_visual.product_constraints.carousel_wearing_facts import PHOTO_TASKS
    from ecommerce_visual.product_verification.identity import _pinned_bytes
    from ecommerce_visual.product_verification.manifest_inspection import inspect_manifest_output
    from ecommerce_visual.quality.engine_r01.core import _read

    _require(type(expected_identity) is TaskIdentity and isinstance(qa_profile, QAProfile)
             and qa_profile.production_line == expected_identity.module
             and qa_profile.expected_slots == (expected_identity.slot,),
             "DAILY_QA_PROFILE_MISMATCH", "Expected the daily order's exact line and slot")
    frozen = read_daily_frozen_request(_pinned_bytes(request_pin, qa_profile.max_file_bytes, "daily request"),
                                       expected_identity)
    binding = load_daily_manifest(frozen, manifest_dir)
    receipt = strict_json(_pinned_bytes(receipt_pin, qa_profile.max_file_bytes, "daily execution receipt"))
    path = Path(image_path)
    _require(path.is_absolute(), "PC04_IMAGE_PATH_INVALID", "Explicit local image path required")
    raw, error, _ = _read(path, qa_profile.max_file_bytes)
    _require(raw is not None, "PC04_IMAGE_UNAVAILABLE", str(error))
    base = raw
    composition = None
    task_type = binding["manifest"].read()["requirements"]["product_plan"]["task_type"]
    if expected_identity.module == "CAROUSEL" and task_type in PHOTO_TASKS and formal_authority_pin is not None:
        _require(carousel_composite is not None, "PC04_CAROUSEL_COMPOSITION_REQUIRED",
                 "Formal carousel review requires the final image with its template")
    if anatomy_review_pin is not None or text_region_pin is not None:
        _require(carousel_composite is not None and expected_identity.module == "CAROUSEL"
                 and (anatomy_review_pin is None or task_type == "CAROUSEL_WEARING"),
                 "PC04_CAROUSEL_REVIEW_SCOPE", "Expected a composed carousel and applicable review")
    if carousel_composite is not None:
        from ecommerce_visual.entrypoints.carousel_composite import render_locked_carousel
        from ecommerce_visual.execution.image_generation.result_receiver import load_received_tool_result
        from ecommerce_visual.product_verification.carousel_visual_gates import read_text_regions

        locked = carousel_composite["locked"]
        _require(expected_identity.module == "CAROUSEL" and locked.call.frozen == frozen
                 and locked.call.manifest.reference() == binding["expected_reference"],
                 "PC04_COMPOSED_CAROUSEL_MISMATCH", "Composition belongs to another Run")
        original = load_received_tool_result(locked)
        base, base_error, _ = _read(Path(original["image_path"]), qa_profile.max_file_bytes)
        _require(base is not None, "PC04_IMAGE_UNAVAILABLE", str(base_error))
        regions = read_text_regions(text_region_pin, expected_identity.to_dict(), sha(raw))
        rendered, composition = render_locked_carousel(**carousel_composite, protected_regions=regions)
        _require(rendered == raw and composition["input_sha256"] == sha(base),
                 "PC04_COMPOSED_CAROUSEL_MISMATCH", "Final PNG differs from the verified template render")
    inspection = inspect_manifest_output(frozen=frozen, expected_frozen_sha256=frozen.sha256,
        **binding, receipt=receipt, png_bytes=base, observation_pin=observation_pin)
    verified_sku = expected_identity.module == "SKU" and frozen.read()["inputs"].get("shared_subject_render") is not None
    _require(sku_replay is None or verified_sku, "SKU_QA_REPLAY_MISMATCH", "Expected a locked shared-subject SKU")
    if verified_sku:
        from ecommerce_visual.product_verification.sku_structure_replay import sku_structure_check

        inspection["checks"].append(sku_structure_check(frozen=frozen,
            manifest_reference=binding["expected_reference"], png_bytes=raw, replay=sku_replay))
    scene_sku = expected_identity.module == "SKU" and frozen.read()["inputs"].get("scope") == "SKU_SCENE_LOCAL_REVIEW"
    _require(scene_sku or (sku_scene_replay is None and sku_scene_review_pin is None),
             "SKU_SCENE_QA_SCOPE_MISMATCH", "Scene evidence must belong to a SKU scene Run")
    if scene_sku:
        from ecommerce_visual.entrypoints.sku_scene_work_order import compose_sku_scene

        _require(sku_scene_replay is not None, "SKU_SCENE_REPLAY_REQUIRED", "Provide the original generated plate")
        plate_pin, renderer = sku_scene_replay
        plate = _pinned_bytes(plate_pin, qa_profile.max_file_bytes, "SKU scene plate")
        recomposed, label = compose_sku_scene(frozen=frozen, plate=plate, renderer=renderer)
        _require(sha(plate) == receipt.get("scene_plate_sha256") and recomposed == raw and label == receipt.get("label"),
                 "SKU_SCENE_LABEL_MISMATCH", "Expected the original scene plate with the order's exact label")
        inspection["checks"].append(dict(check_id="SKU-SCENE-LABEL", status="OBSERVED_MATCH", observed=label))
        expected = dict(product_count=frozen.read()["inputs"]["facts"]["pieces_per_sales_unit"],
                        products_overlap=False, product_structure_matches=True)
        observed = dict.fromkeys(expected)
        if sku_scene_review_pin is not None:
            review = strict_json(_pinned_bytes(sku_scene_review_pin, 1024*1024, "SKU scene image review"))
            _require(review.get("identity") == expected_identity.to_dict() and review.get("output_sha256") == sha(raw)
                     and all(type(review.get(k)) is str and review[k].strip() for k in ("reviewer", "observation"))
                     and type(review.get("findings")) is dict and set(review["findings"]) == set(expected)
                     and type(review["findings"]["product_count"]) is int
                     and all(type(review["findings"][key]) is bool for key in ("products_overlap", "product_structure_matches")),
                     "SKU_SCENE_VISUAL_REVIEW_MISMATCH", "Provide visual findings for this exact image")
            observed = review["findings"]
            inspection["sku_scene_review_sha256"] = sku_scene_review_pin.sha256
        for field, value in expected.items():
            actual = observed[field]
            status = "NOT_VERIFIED" if actual is None else "OBSERVED_MATCH" if actual == value else "MISMATCH"
            inspection["checks"].append(dict(check_id="SKU-SCENE-" + field.upper(), status=status,
                                             expected=value, observed=actual))
    if composition is not None:
        from ecommerce_visual.product_verification.carousel_visual_gates import add_carousel_visual_gates

        inspection.update(native_output_sha256=inspection["output_sha256"], output_sha256=composition["output_sha256"],
                          composition=composition)
        add_carousel_visual_gates(inspection, wearing=task_type == "CAROUSEL_WEARING",
                                  anatomy_pin=anatomy_review_pin, text_region_pin=text_region_pin)
    _require(carousel_structure_observer is None or
             (callable(carousel_structure_observer) and carousel_product_catalog is not None),
             "CAROUSEL_STRUCTURE_OBSERVER_INVALID", "A structure observer needs the pinned product catalog")
    _require(carousel_structure_observation_pin is None or
             (carousel_product_catalog is not None and carousel_structure_observer is None),
             "CAROUSEL_STRUCTURE_OBSERVER_INVALID", "Use either the saved observation or an observer with the product catalog")
    _require(carousel_structure_scope_pin is None or carousel_product_catalog is not None,
             "CAROUSEL_STRUCTURE_SCOPE_INVALID", "A structure scope needs the pinned product catalog")
    structure_observation = None
    if carousel_product_catalog is not None:
        from ecommerce_visual.product_verification.carousel_structure_observation import (
            add_carousel_structure_check, carousel_structure_request,
        )
        from ecommerce_visual.production.candidates.mcs_identity import TaskError
        from ecommerce_visual.quality.engine_r01.carousel_openai_observer import observe_carousel_structure
        from ecommerce_visual.product_verification.carousel_review_handoff import attach_carousel_review_handoff
        _require(composition is not None and expected_identity.module == "CAROUSEL" and task_type in PHOTO_TASKS,
                 "CAROUSEL_STRUCTURE_SCOPE_INVALID", "Expected an original daily carousel with verified final composition")
        structure_request = carousel_structure_request(manifest=binding["manifest"], inspection=inspection,
            product_catalog=carousel_product_catalog, image_path=path, structure_scope_pin=carousel_structure_scope_pin)
        observer = carousel_structure_observer or observe_carousel_structure
        try:
            if carousel_structure_observation_pin is None:
                structure_observation = observer(deepcopy(structure_request))
            else:
                structure_observation = strict_json(_pinned_bytes(
                    carousel_structure_observation_pin, 1024 * 1024, "carousel structure observation"))
        except TaskError as error:
            add_carousel_structure_check(inspection, structure_request, None, observer_error=error.code)
            if error.code == "CODEX_VISUAL_REVIEW_PENDING" and hasattr(error, "packet"):
                inspection["codex_visual_request"] = error.packet
        else:
            add_carousel_structure_check(inspection, structure_request, structure_observation)
        attach_carousel_review_handoff(inspection)
    inspection.update(scope="PC04_DAILY_MANIFEST_REVIEW", request_sha256=request_pin.sha256,
                      execution_receipt_sha256=receipt_pin.sha256,
                      content_binding=binding["expected_content_binding"],
                      mismatches=[row["check_id"] for row in inspection["checks"] if row["status"] == "MISMATCH"])
    if inspection["mismatches"]:
        inspection["status"] = "REJECTED_MISMATCH"
    elif any(row["status"] == "NOT_VERIFIED" for row in inspection["checks"]):
        inspection["status"] = "PENDING_EVIDENCE"
    quality = review_pc04_quality(inspection, review_pin, formal_authority_pin, frozen.read()["inputs"].get("scope"))
    if quality_root is not None:
        _require(badcase_root is None and badcase_batch_id is None,
                 "DAILY_QUALITY_LIBRARY_CONFLICT", "Quality library owns report and repair destinations")
        qa_profile, badcase_root = quality_library_profile(expected_identity, qa_profile, quality_root)
    _require(badcase_root is not None or badcase_batch_id is None,
             "BADCASE_ARCHIVE_ROOT_REQUIRED", "An archive root is required to plan repairs")
    repair = None if badcase_root is None else dict(expected_identity=expected_identity,request_pin=request_pin,
        receipt_pin=receipt_pin,manifest_dir=manifest_dir,archive_root=badcase_root,
        batch_id=expected_identity.task_id if badcase_batch_id is None else badcase_batch_id,
        native_image_bytes=base if composition is not None else None)
    return _submit_verified_inspection(inspection, qa_profile, path,
                                       quality=quality, repair=repair, qa_execution_id=qa_execution_id,
                                       carousel_observation=structure_observation)


def submit_detail_product_identity_to_qa(*, qa_profile, expected_child_content_bindings=None,
                                        config_path=None, config_sha256=None, **identity_args):
    """Bind the native DETAIL batch and ordered page runs before entering QA."""
    verified = verify_detail_output_identity(**identity_args)
    if expected_child_content_bindings is not None:
        children = verified["children"]
        _require(type(expected_child_content_bindings) in (tuple, list)
                 and len(expected_child_content_bindings)==len(children)
                 and all(type(binding) is dict for binding in expected_child_content_bindings)
                 and config_path is not None and config_sha256 is not None,
                 "PC04_DETAIL_CONTENT_BINDINGS_REQUIRED", "Explicit content evidence for every original child required")
        bindings = []
        for child, expected in zip(children, expected_child_content_bindings):
            context = dict(product_id=verified["identity"]["product_id"], sku_id=None,
                           production_line="DETAIL", task_id=child["task_id"], run_id=child["run_id"])
            _require(expected.get("task_context") == context, "PC04_DETAIL_CONTENT_WORK_ORDER_MISMATCH",
                     "Child content binding belongs to another work order")
            _, receipt = open_product_pc01(config_path=config_path,config_sha256=config_sha256,
                product_id=context["product_id"],sku_id=None,task_context=context,expected_content_binding=expected)
            bindings.append(receipt["content_binding"])
        verified["child_content_bindings"] = bindings
    # Identity is verified; historical synthetic pages have no PC02 review/visual facts.
    inspection = dict(verified, status="IDENTITY_MATCH_PENDING_FACTS",
                      generation_time_pc02_binding="NOT_AVAILABLE_IN_HISTORICAL_OUTPUT",
                      checks={"structure":"NOT_CHECKED","color":"NOT_CHECKED",
                              "material_composition":"NOT_VERIFIED","actual_measurement":"NOT_VERIFIED",
                              "size_label":"NOT_CHECKED","visible_count":"NOT_CHECKED"},
                      mismatches=[], current_constraint_evidence_ready=False)
    return _submit_verified_inspection(inspection, qa_profile, identity_args["image_path"],
                                       quality=review_pc04_quality(inspection))


def _submit_verified_inspection(inspection, qa_profile, image_path, *, quality=None, repair=None, qa_execution_id=None,
                                carousel_observation=None):
    identity = inspection["identity"]
    _require(isinstance(qa_profile, QAProfile)
             and qa_profile.production_line == identity["module"]
             and qa_profile.expected_slots == (identity["slot"],),
             "PC04_QA_PROFILE_MISMATCH", "QA profile must address this exact line and slot")
    _require(qa_profile.rule_modes()["product_structure"] in {"required", "blocking"},
             "PC04_QA_REQUIRED_RULE", "Native product structure rule must be mandatory")
    _require(qa_profile.report_dir and Path(qa_profile.report_dir).is_absolute(),
             "PC04_QA_REPORT_ROOT_REQUIRED", "An explicit report root is required")
    root = Path(qa_profile.report_dir)
    root.mkdir(parents=True, exist_ok=True)
    _require(qa_execution_id is None or (type(qa_execution_id) is str and len(qa_execution_id) == 64
             and all(char in "0123456789abcdef" for char in qa_execution_id)),
             "QA_EXECUTION_ID_INVALID", "Expected a bound automatic QA execution ID")
    prefix = "pc04-qa-" if qa_execution_id is None else "pc04-qa-auto-" + qa_execution_id[:20] + "-"
    attempt = Path(mkdtemp(prefix=prefix, dir=root))
    reviewed = quality if quality is not None and quality["review_sha256"] is not None else None
    detector = PC04ObservationDetector(inspection, reviewed)
    profile = replace(qa_profile, report_dir=str(attempt),
                      detectors={**qa_profile.detectors, "product_structure":detector})
    formal = reviewed is not None and reviewed.get("scope") == FORMAL_SCOPE
    if formal:
        from ecommerce_visual.quality.engine_r01.profiles import VISUAL_EXTENSIONS
        visual = {rule:PC04FormalVisualDetector(reviewed, profile.detectors.get(rule)) for rule in VISUAL_EXTENSIONS}
        profile = replace(profile, detectors={**profile.detectors, **visual},
                          modes={**profile.modes, **{rule:"required" for rule in VISUAL_EXTENSIONS}})
    context = dict(task_id=identity["task_id"], run_id=identity["run_id"],
                   product_id=identity["product_id"], production_line=identity["module"],
                   sku_id=identity["sku_id"], slot_id=identity["slot"],
                   scope=inspection.get("scope", "PC04_LOCAL_REVIEW"), pc04_inspection=inspection)
    if quality is not None:
        context["pc04_quality"] = quality
    if qa_execution_id is not None:
        context["qa_execution_id"] = qa_execution_id
    if reviewed is not None:
        context.update(scope=reviewed["scope"], facts=reviewed["facts"])
    assets = [dict(asset_id=(f"{identity['task_id']}--{identity['slot']}" if identity["module"]=="DETAIL" else f"{identity['run_id']}--{identity['slot']}"),
                   slot_id=identity["slot"], product_id=identity["product_id"], sku_id=identity["sku_id"],
                   image_path=str(image_path),
                   expected_sha256=inspection["output_sha256"])]
    report = run_qa(context, assets, profile)
    _require(report["report_path"] and is_report_current(report, context, assets, profile)
             and report["input_sha256"] == inspection["output_sha256"],
             "PC04_QA_NOT_RECEIVED", "Native QA report missing or differently bound")
    persisted = strict_json(Path(report["report_path"]).read_bytes())
    _require(persisted == report, "PC04_QA_REPORT_MISMATCH", "Persisted QA report differs")
    # Preserve native QA status while recording the independent PC04 gate.
    decision = "REJECTED" if inspection["mismatches"] or report["overall_status"] == "FAIL" or (
        quality is not None and quality["status"] == "FAIL") else "PENDING_FACTS"
    if reviewed is not None and reviewed["status"] == "PASS" and report["overall_status"] == "PASS":
        decision = "FORMAL_QA_PASS" if formal else "SYNTHETIC_QA_PASS"
    unified = publish_quality_report(native_report=report, task_context=context, image_assets=assets,
                                     qa_profile=profile, pc04_decision=decision)
    summary = unified["report"]
    formal_pass = formal and decision == "FORMAL_QA_PASS" and summary["quality_status"] == "PASS"
    receipt = dict(version=FORMAL_SUMMARY_VERSION if formal else SUMMARY_VERSION, status="RECEIVED_BY_QA", decision=decision,
                   identity=identity, output_sha256=inspection["output_sha256"],
                   context=context, context_sha256=sha(canonical(context)),
                   qa_report=report["report_path"], qa_report_sha256=report["report_sha256"],
                   qa_status=report["overall_status"],
                   quality_report=unified["report_path"], quality_report_sha256=summary["report_sha256"],
                   quality_status=summary["quality_status"], overall_quality_score_pct=summary["overall_score_pct"],
                   product_facts_verified=bool(formal and reviewed["formal_facts_verified"]), qa_passed=bool(formal_pass), delivery_authorized=False, production_ready=False)
    if quality is not None:
        receipt["pc04_quality_status"] = quality["status"]
        receipt["pc04_review_sha256"] = quality["review_sha256"]
    if "carousel_structure" in inspection:
        from ecommerce_visual.entrypoints.local_product_catalog import _write

        structure = inspection["carousel_structure"]
        receipt["carousel_structure_status"] = structure["status"]
        receipt["carousel_structure_code"] = structure["code"]
        if "codex_visual_request" in inspection:
            receipt["codex_visual_request"] = inspection["codex_visual_request"]
        receipt["carousel_review_handoff"] = inspection["carousel_review_handoff"]
        observation_hash = structure.get("evidence", {}).get("observation_sha256")
        if carousel_observation is not None and observation_hash:
            raw = canonical(carousel_observation)
            _require(sha(raw) == observation_hash, "CAROUSEL_STRUCTURE_OBSERVATION_CHANGED", "Observation changed before saving")
            observation_path = root / "observations" / (observation_hash + ".json")
            _write(observation_path, raw)
            receipt["carousel_structure_observation_pin"] = dict(path=str(observation_path), sha256=observation_hash)
        if structure["code"] in ("STRUCTURE_NOT_VISIBLE", "STRUCTURE_DETAIL_REVIEW_REQUIRED") and decision != "REJECTED":
            pending = dict(status="PENDING_HUMAN_REVIEW", identity=identity, output_sha256=inspection["output_sha256"],
                request=structure["request"], findings={key: item for key, item in structure["evidence"]["findings"].items()
                                                        if item["status"] != "MATCH"})
            raw = canonical(pending)
            queue = root / "human-review" / ("carousel-structure-" + sha(raw) + ".json")
            _write(queue, raw)
            receipt["human_review"] = dict(status=pending["status"], path=str(queue), pending_checks=list(pending["findings"]))
    if repair is not None:
        from ecommerce_visual.quality.engine_r01.badcase_repair import RepairReview, archive_badcase_repairs
        candidate = RepairReview(expected_identity=repair["expected_identity"],request_pin=repair["request_pin"],
            receipt_pin=repair["receipt_pin"],manifest_dir=repair["manifest_dir"],quality_report_path=Path(unified["report_path"]),
            native_report=report,task_context=context,image_assets=assets,qa_profile=profile,pc04_decision=decision,
            legacy_evidence_pins=repair.get("legacy_evidence_pins",()),
            native_image_bytes=repair.get("native_image_bytes"))
        planned = archive_badcase_repairs(reviews=[candidate],expected_slots=(identity["slot"],),
            batch_id=repair["batch_id"],archive_root=repair["archive_root"])
        receipt.update(badcase_repair_plan=planned["plan_path"],badcase_repair_plan_sha256=planned["plan"]["plan_sha256"],
                       badcase_repair_plan_file_sha256=planned["plan_file_sha256"],
                       repair_slots=planned["plan"]["repair_slots"],pending_repair_slots=planned["plan"]["pending_slots"])
    receipt["receipt_sha256"] = sha(canonical(receipt))
    target = attempt / "pc04-qa-receipt.json"
    from ecommerce_visual.entrypoints.codex_work_orders import _publish_once

    _publish_once(target, canonical(receipt))
    _require(strict_json(target.read_bytes()) == receipt,
             "PC04_QA_RECEIPT_MISMATCH", "Persisted PC04 receipt differs")
    return receipt









