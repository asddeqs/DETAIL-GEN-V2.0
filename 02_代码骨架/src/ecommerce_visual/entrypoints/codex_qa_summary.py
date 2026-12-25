"""Summarize the original order's independently collected QA results."""

from pathlib import Path

from ecommerce_visual.entrypoints.codex_daily_quality import collect_codex_order_quality_results
from ecommerce_visual.entrypoints.codex_work_orders import _publish_once
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity, validate_batch
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-qa-summary/1-candidate"


def _need(condition, code, detail):
    if not condition:
        raise TaskError(code, detail)


def _count(rows):
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return counts


def _status(counts, expected, has_empty_child=False):
    """A collected receipt is distinct from a passing quality disposition."""
    if counts.get("QA_FAILED"):
        return "QA_REPAIR_REQUIRED"
    if counts.get("QA_ENTRY_BLOCKED") or counts.get("QA_RESULT_BLOCKED"):
        return "QA_BLOCKED"
    if not expected or has_empty_child or counts.get("WAITING_EXECUTION_RECEIPT") or counts.get("WAITING_QA_EXECUTION"):
        return "QA_INCOMPLETE"
    if counts.get("QA_WAITING_REVIEW"):
        return "QA_WAITING_REVIEW"
    return "QA_ALL_PASSED" if counts.get("QA_PASSED", 0) == expected else "QA_INCOMPLETE"


def _collected_disposition(result, receipt):
    if result["qa_passed"]:
        _need(result["quality_status"] == "PASS" and result["disposition"] == "RETAIN_UNCHANGED"
              and receipt["qa_passed"] is True and receipt["decision"] == "FORMAL_QA_PASS"
              and receipt["product_facts_verified"] is True,
              "QA_SUMMARY_PASS_MISMATCH", "A formal pass requires an exact verified quality receipt")
        return "QA_PASSED"
    if result["quality_status"] == "FAIL" or result["disposition"] == "REPAIR_DRAFT":
        return "QA_FAILED"
    return "QA_WAITING_REVIEW"


def _summarize_task(batch, child, source, collected):
    identity = TaskIdentity(**source["identity"]).to_dict()
    row = dict(identity=identity, execution_status=source["execution_status"],
               execution_record_sha256=source["execution_record_sha256"], output_sha256=source["output_sha256"],
               collection_status=collected["status"], qa_passed=False)
    try:
        _need(collected["identity"] == identity and collected["execution_status"] == source["execution_status"]
              and identity["module"] == child["production_line"],
              "QA_SUMMARY_RUN_MISMATCH", "Result does not match its source child and production Run")
        if collected["status"] != "QA_RESULT_COLLECTED":
            _need(collected["status"] in ("WAITING_EXECUTION_RECEIPT", "WAITING_QA_EXECUTION", "QA_ENTRY_BLOCKED", "QA_RESULT_BLOCKED"),
                  "QA_SUMMARY_STATUS_INVALID", "Unexpected QA result status")
            row["status"] = collected["status"]
            if "error" in collected:
                row["error"] = collected["error"]
            return row

        order, standard = collected["qa_work_order"], collected["qa_standard"]
        execution, qa, result = collected["qa_execution"], collected["qa_receipt"], collected["qa_result"]
        _need(source["execution_status"] == "EXECUTION_RECEIPT_VERIFIED"
              and all(item["identity"] == identity for item in (order, standard, execution, qa, result))
              and order["parent_order_id"] == batch["order_id"] and order["parent_order_sha256"] == batch["order_sha256"]
              and order["style_sha256"] == batch["style_sha256"] and order["source_child_order_id"] == child["child_order_id"]
              and order["source"]["execution_record_sha256"] == result["execution_record_sha256"] == source["execution_record_sha256"]
              and order["source"]["output_sha256"] == result["output_sha256"] == source["output_sha256"] == qa["output_sha256"]
              and result["qa_order_id"] == order["qa_order_id"] and result["qa_order_sha256"] == order["record_sha256"]
              and result["standard_sha256"] == standard["record_sha256"] and result["qa_execution_sha256"] == execution["record_sha256"]
              and result["qa_receipt_sha256"] == qa["receipt_sha256"] and result["quality_status"] == qa["quality_status"]
              and result["qa_status"] == qa["qa_status"] and result["decision"] == qa["decision"]
              and result["native_report_sha256"] == qa["qa_report_sha256"] and result["quality_report_sha256"] == qa["quality_report_sha256"]
              and result["repair_plan_sha256"] == qa["badcase_repair_plan_sha256"]
              and result["qa_passed"] == qa["qa_passed"] and result["record_sha256"] ==
                  digest({key: value for key, value in result.items() if key != "record_sha256"}),
              "QA_SUMMARY_RUN_MISMATCH", "QA order, standard, receipt, or archive belongs to a different Run")
        status = _collected_disposition(result, qa)
        row.update(status=status, qa_order_id=order["qa_order_id"], qa_order_sha256=order["record_sha256"],
                   standard_sha256=standard["record_sha256"], qa_execution_sha256=execution["record_sha256"],
                   qa_receipt_sha256=qa["receipt_sha256"], qa_result_sha256=result["record_sha256"],
                   native_report_sha256=result["native_report_sha256"], quality_report_sha256=result["quality_report_sha256"],
                   quality_status=result["quality_status"], qa_status=result["qa_status"], decision=result["decision"],
                   overall_quality_score_pct=qa.get("overall_quality_score_pct"),
                   disposition=result["disposition"], repair=result["repair"], repair_plan_sha256=result["repair_plan_sha256"],
                   qa_passed=status == "QA_PASSED")
    except (ValueError, KeyError, TypeError) as error:
        row.update(status="QA_RESULT_BLOCKED", error=dict(code=getattr(error, "code", "QA_SUMMARY_RESULT_INVALID"), message=str(error)))
    return row


def summarize_codex_order_quality(*, order_path, order_sha256, style_path, style_sha256, quality_root,
                                  planned_sizes_by_run=None, planned_standards_by_run=None):
    """Recover and summarize all expected Runs of a parent without executing QA."""
    batch = collect_codex_order_quality_results(order_path=order_path, order_sha256=order_sha256,
        style_path=style_path, style_sha256=style_sha256, quality_root=quality_root,
        planned_sizes_by_run=planned_sizes_by_run, planned_standards_by_run=planned_standards_by_run)
    sources = batch["source_child_orders"]
    identities = [TaskIdentity(**task["identity"]) for child in sources for task in child["tasks"]]
    validate_batch(identities)
    by_run = {row["identity"]["run_id"]: row for row in batch["tasks"]}
    _need(len(by_run) == len(batch["tasks"]) and set(by_run) == {identity.run_id for identity in identities},
          "QA_SUMMARY_COVERAGE_MISMATCH", "Summary must cover every expected Run exactly once")
    children, rows = [], []
    for child in sources:
        tasks = [_summarize_task(batch, child, source, by_run[source["identity"]["run_id"]]) for source in child["tasks"]]
        counts = _count(tasks)
        children.append(dict(child_order_id=child["child_order_id"], production_line=child["production_line"],
            execution_status=child["execution_status"], status=_status(counts, len(tasks)),
            expected_tasks=len(tasks), collected_tasks=sum("qa_result_sha256" in task for task in tasks),
            counts=counts, tasks=tasks, qa_passed=bool(tasks) and all(task["qa_passed"] for task in tasks)))
        rows.extend(tasks)
    counts = _count(rows)
    status = _status(counts, len(rows), not children or any(not child["tasks"] for child in children))
    result = dict(version=VERSION, status=status, order_id=batch["order_id"], order_sha256=order_sha256,
                  style_sha256=style_sha256, source_receipt_summary_sha256=batch["source_receipt_summary_sha256"],
                  expected_tasks=len(rows), collected_tasks=sum(child["collected_tasks"] for child in children),
                  counts=counts, child_orders=children, qa_passed=status == "QA_ALL_PASSED",
                  production_authorized=False, delivery_authorized=False)
    result["record_sha256"] = digest(result)
    path = Path(order_path).resolve().parent / ("QA-SUMMARY-" + result["record_sha256"] + ".json")
    raw = canonical(result)
    _publish_once(path, raw)
    _need(path.read_bytes() == raw, "QA_SUMMARY_CONFLICT", "Stored quality summary differs")
    return result
