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
                                badcase_root=None, badcase_batch_id=None, quality_root=None, qa_execution_id=None):
    """Read the independently pinned daily execution records and their original manifest."""
    from ecommerce_visual.entrypoints.daily_manifest_order import read_daily_frozen_request, load_daily_manifest
    from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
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
    inspection = inspect_manifest_output(frozen=frozen, expected_frozen_sha256=frozen.sha256,
        **binding, receipt=receipt, png_bytes=raw, observation_pin=observation_pin)
    inspection.update(scope="PC04_DAILY_MANIFEST_REVIEW", request_sha256=request_pin.sha256,
                      execution_receipt_sha256=receipt_pin.sha256,
                      content_binding=binding["expected_content_binding"],
                      mismatches=[row["check_id"] for row in inspection["checks"] if row["status"] == "MISMATCH"])
    quality = review_pc04_quality(inspection, review_pin, formal_authority_pin, frozen.read()["inputs"].get("scope"))
    if quality_root is not None:
        _require(badcase_root is None and badcase_batch_id is None,
                 "DAILY_QUALITY_LIBRARY_CONFLICT", "Quality library owns report and repair destinations")
        qa_profile, badcase_root = quality_library_profile(expected_identity, qa_profile, quality_root)
    _require(badcase_root is not None or badcase_batch_id is None,
             "BADCASE_ARCHIVE_ROOT_REQUIRED", "An archive root is required to plan repairs")
    repair = None if badcase_root is None else dict(expected_identity=expected_identity,request_pin=request_pin,
        receipt_pin=receipt_pin,manifest_dir=manifest_dir,archive_root=badcase_root,
        batch_id=expected_identity.task_id if badcase_batch_id is None else badcase_batch_id)
    return _submit_verified_inspection(inspection, qa_profile, path,
                                       quality=quality, repair=repair, qa_execution_id=qa_execution_id)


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


def _submit_verified_inspection(inspection, qa_profile, image_path, *, quality=None, repair=None, qa_execution_id=None):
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
    if repair is not None:
        from ecommerce_visual.quality.engine_r01.badcase_repair import RepairReview, archive_badcase_repairs
        candidate = RepairReview(expected_identity=repair["expected_identity"],request_pin=repair["request_pin"],
            receipt_pin=repair["receipt_pin"],manifest_dir=repair["manifest_dir"],quality_report_path=Path(unified["report_path"]),
            native_report=report,task_context=context,image_assets=assets,qa_profile=profile,pc04_decision=decision,
            legacy_evidence_pins=repair.get("legacy_evidence_pins",()))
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









