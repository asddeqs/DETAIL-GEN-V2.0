"""Connect a completed C03 MAIN-01 run to the existing QA engine."""

from dataclasses import replace
import re
from pathlib import Path

from ecommerce_visual.production.candidates.main_edge61_bridge import (
    check_render_evidence, verify_png,
)
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.quality.engine_r01 import MAIN_QA_PROFILE, is_report_current, run_qa
from ecommerce_visual.quality.engine_r01.profiles import TECHNICAL
from product_structure_review import ProductStructureReview


class MainHandoffError(ValueError):
    """A completed technical render did not meet the handoff contract."""


def _require(condition, code):
    if not condition:
        raise MainHandoffError(code)


def assess_completed_main_output(
    run_record, *, expected_identity, request_sha256, candidate_commit, expected_profile,
    expected_target, report_directory, structure_review=None,
):
    """Check a trusted RunStateStore read result and run the MAIN QA profile."""
    _require(isinstance(expected_identity, TaskIdentity) and expected_identity.module == "MAIN"
             and expected_identity.slot == "MAIN-01", "MAIN_01_REQUIRED")
    _require(isinstance(run_record, dict) and run_record.get("state") == "COMPLETED"
             and run_record.get("manual_reconciliation_required") is False, "COMPLETED_RUN_REQUIRED")
    expected = expected_identity.to_dict()
    _require(run_record.get("identity") == expected and run_record.get("run_id") == expected["run_id"]
             and run_record.get("task_id") == expected["task_id"], "RUN_IDENTITY_MISMATCH")
    _require(type(request_sha256) is str and re.fullmatch(r"[0-9a-f]{64}", request_sha256)
             and run_record.get("request_sha") == request_sha256, "REQUEST_MISMATCH")
    receipt = run_record.get("receipt")
    _require(isinstance(receipt, dict), "RUN_RECEIPT_REQUIRED")
    result = receipt.get("result")
    _require(isinstance(result, dict) and result.get("ok") is True
             and result.get("engine_id") == "MAIN-GEN-C03", "C03_SUCCESS_REQUIRED")
    attempt = run_record.get("attempt")
    _require(type(attempt) is str and bool(attempt) and receipt.get("attempt") == attempt
             and receipt.get("manual_reconciliation_required") is False, "ATTEMPT_MISMATCH")
    _require(receipt.get("identity") == result.get("identity") == expected, "RECEIPT_IDENTITY_MISMATCH")
    # This is the approval-bound request digest in the persistent Run receipt.
    # The nested Worker digest binds its attempt-specific transport request.
    _require(receipt.get("request_sha256") == request_sha256 and
             type(result.get("request_sha256")) is str and
             re.fullmatch(r"[0-9a-f]{64}", result["request_sha256"]), "RECEIPT_REQUEST_MISMATCH")
    _require(result.get("code_commit") == candidate_commit, "CANDIDATE_MISMATCH")
    supervision = result.get("supervision")
    _require(isinstance(supervision, dict) and supervision.get("job_empty_verified") is True,
             "WORKER_EXIT_UNVERIFIED")
    target = Path(expected_target)
    report_dir = Path(report_directory)
    _require(target.is_absolute() and report_dir.is_absolute(), "ABSOLUTE_PATHS_REQUIRED")
    output_root = target.parent.resolve()
    report_root = report_dir.resolve()
    _require(not report_root.is_relative_to(output_root)
             and not output_root.is_relative_to(report_root), "QA_OUTPUT_PATH_OVERLAP")
    _require(all(value == str(target) for value in (
        run_record.get("target"), receipt.get("target_path"), result.get("target_path"),
    )), "TARGET_MISMATCH")
    check_render_evidence(result, expected_profile)
    digest = verify_png(target, result, expected_profile)
    _require(result.get("verified_png_sha256") == digest, "PARENT_PNG_SHA_MISMATCH")

    size = (expected_profile["width"], expected_profile["height"])
    context = {
        "product_id": expected["product_id"], "task_id": expected["task_id"], "run_id": expected["run_id"],
        "production_line": expected["module"], "slot_id": expected["slot"], "sku_id": expected["sku_id"],
        "c03_evidence": {
            "attempt": attempt, "request_sha256": request_sha256,
            "worker_request_sha256": result["request_sha256"], "code_commit": candidate_commit,
            "output_sha256": digest,
        },
    }
    assets = [{
        "asset_id": f'{expected["run_id"]}--{expected["slot"]}', "slot_id": expected["slot"],
        "product_id": expected["product_id"], "image_path": str(target), "expected_sha256": digest,
    }]
    structure = structure_review if structure_review is not None else ProductStructureReview()
    _require(isinstance(structure, ProductStructureReview), "INVALID_STRUCTURE_REVIEW")
    facts = structure.task_facts(expected["product_id"])
    if facts is not None:
        context["facts"] = facts
    profile = replace(
        MAIN_QA_PROFILE, expected_slots=(expected["slot"],), expected_size=size, min_pixels=size[0] * size[1],
        allowed_formats=("PNG",), filename_pattern=re.escape(target.name),
        delivery_root=str(output_root), report_dir=str(report_root),
        detectors={"product_structure": structure},
    )
    report = run_qa(context, assets, profile)
    current = is_report_current(report, context, assets, profile)
    technical = [rule for rule in report["assets"][0]["rule_results"] if rule["rule_id"] in TECHNICAL]
    file_checks_pass = current and report["report_path"] is not None and all(
        rule["status"] == "PASS" for rule in technical
    ) and len(technical) == len(TECHNICAL)
    return {
        "identity": expected, "request_sha256": request_sha256, "attempt": attempt,
        "image_sha256": digest, "report_current": current, "file_checks_pass": file_checks_pass,
        "qa_status": report["overall_status"], "release_authorized": False,
        "qa_context": context, "qa_assets": assets, "qa_report": report,
    }
