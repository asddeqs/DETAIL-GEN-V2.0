"""Collect one QA receipt and its native BAD CASE result under the original Run."""

from pathlib import Path

from ecommerce_visual.entrypoints.codex_work_orders import _publish_once
from ecommerce_visual.product_verification.identity import _require
from ecommerce_visual.quality.engine_r01.badcase_repair import verify_badcase_repair_plan
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-qa-result/1-candidate"


def collect_qa_run_result(task, args, qa, execution):
    """Read the existing archive; do not rerun QA, render or select repairs."""
    order, standard = task["qa_work_order"], task["qa_standard"]
    identity, source = order["identity"], order["source"]
    _require(qa["identity"] == execution["identity"] == identity and
             qa["receipt_sha256"] == digest({key: value for key, value in qa.items() if key != "receipt_sha256"}) and
             execution["record_sha256"] == digest({key: value for key, value in execution.items() if key != "record_sha256"}) and
             execution["qa_order_sha256"] == order["record_sha256"] and
             execution["standard_sha256"] == standard["record_sha256"] and
             execution["qa_receipt_sha256"] == qa["receipt_sha256"] and
             execution["output_sha256"] == qa["output_sha256"] == source["output_sha256"],
             "QA_RESULT_RUN_MISMATCH", "QA execution belongs to another work order or output")
    _require(all(key in qa for key in ("badcase_repair_plan", "badcase_repair_plan_file_sha256",
                                      "badcase_repair_plan_sha256", "repair_slots", "pending_repair_slots")),
             "QA_RESULT_ARCHIVE_REQUIRED", "Native daily QA did not return its repair plan")
    library = Path(args["quality_root"]).resolve()
    archive_root = library / "BadCase记录"
    plan_path = Path(qa["badcase_repair_plan"])
    checked = verify_badcase_repair_plan(plan_pin=EvidencePin(plan_path, qa["badcase_repair_plan_file_sha256"]),
                                         archive_root=archive_root)
    plan, drafts = checked["plan"], checked["drafts"]
    _require(plan["plan_sha256"] == qa["badcase_repair_plan_sha256"] and
             plan["batch_id"] == identity["task_id"] and plan["product_id"] == identity["product_id"] and
             plan["production_line"] == identity["module"] and plan["expected_slots"] == [identity["slot"]] and
             plan["expected_identities"] == [identity] and len(plan["slots"]) == 1 and
             plan["repair_slots"] == qa["repair_slots"] and plan["pending_slots"] == qa["pending_repair_slots"],
             "QA_RESULT_ARCHIVE_MISMATCH", "Repair plan belongs to another production Run")
    slot = plan["slots"][0]
    _require(slot["identity"] == identity and slot["output_sha256"] == source["output_sha256"] and
             slot["native_report_sha256"] == qa["qa_report_sha256"] and slot["quality_report_sha256"] == qa["quality_report_sha256"] and
             slot["quality_status"] == qa["quality_status"] and slot["qa_scope"] == qa["context"]["scope"] and
             Path(slot["image_path"]).resolve() == Path(args["image_path"]).resolve(),
             "QA_RESULT_ARCHIVE_MISMATCH", "Repair plan differs from the original QA and image")
    repair = None
    if slot["action"] == "REPAIR_DRAFT":
        _require(len(drafts) == 1, "QA_RESULT_ARCHIVE_MISMATCH", "Expected one archived repair draft")
        draft = drafts[0]
        _require(draft["original_identity"] == identity and draft["original_request_sha256"] == source["request_sha256"] and
                 draft["original_receipt_sha256"] == source["execution_receipt_sha256"] and
                 draft["original_output_sha256"] == source["output_sha256"] and
                 draft["original_bindings"]["constraint_manifest"] == source["constraint_manifest"],
                 "QA_RESULT_ARCHIVE_MISMATCH", "Archived draft differs from the execution receipt")
        repair = dict(repair_id=draft["repair_id"], archive_case=slot["archive_case"], repair_mode=draft["repair_mode"],
                      new_run_required=draft["new_run_required"], new_run_id=None, failed_checks=draft["failed_checks"],
                      affected_layers=draft["affected_layers"],
                      archive_case_relative_path=(plan_path.parent / slot["archive_case"]).resolve().relative_to(library).as_posix(),
                      render_authorized=False)
    else:
        _require(not drafts, "QA_RESULT_ARCHIVE_MISMATCH", "Pending or retained images cannot have repair drafts")
    record = dict(version=VERSION, status="QA_RESULT_COLLECTED", qa_order_id=order["qa_order_id"],
        qa_order_sha256=order["record_sha256"], standard_sha256=standard["record_sha256"], identity=identity,
        execution_record_sha256=source["execution_record_sha256"], qa_execution_sha256=execution["record_sha256"],
        output_sha256=source["output_sha256"], qa_receipt_sha256=qa["receipt_sha256"],
        native_report_sha256=qa["qa_report_sha256"], quality_report_sha256=qa["quality_report_sha256"],
        quality_status=qa["quality_status"], qa_status=qa["qa_status"], decision=qa["decision"], disposition=slot["action"],
        repair_plan_relative_path=plan_path.resolve().relative_to(library).as_posix(),
        repair_plan_sha256=qa["badcase_repair_plan_sha256"], repair_plan_file_sha256=qa["badcase_repair_plan_file_sha256"],
        repair=repair, qa_passed=qa["qa_passed"], render_authorized=False, delivery_authorized=False, production_authorized=False)
    record["record_sha256"] = digest(record)
    folder = Path(task["qa_order_path"]).parent / "results"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (order["qa_order_id"] + ".json")
    raw = canonical(record)
    _publish_once(path, raw)
    _require(path.read_bytes() == raw, "QA_RESULT_CONFLICT", "Stored QA result differs from the original execution and archive")
    return record, path
