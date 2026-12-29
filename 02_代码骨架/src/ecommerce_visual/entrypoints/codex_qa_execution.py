"""Execute one bound QA work order once, with independent recovery evidence."""

from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.codex_qa_standards import portable_profile
from ecommerce_visual.entrypoints.codex_work_orders import _publish_once
from ecommerce_visual.execution.image_generation.recovery import _exclusive_run
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.product_verification.identity import _require
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-qa-execution/1-candidate"


def _sealed(record):
    return dict(record, record_sha256=digest(record))


def _publish(path, record):
    raw = canonical(record)
    _publish_once(path, raw)
    _require(path.read_bytes() == raw, "QA_EXECUTION_CONFLICT", str(path))


def _read_record(path, binding):
    record = strict_json(path.read_bytes())
    _require(record.get("record_sha256") == digest({key: value for key, value in record.items() if key != "record_sha256"})
             and all(record.get(key) == value for key, value in binding.items()),
             "QA_EXECUTION_CONFLICT", "Saved execution belongs to another QA work order or standard")
    return record


def _verify_qa(task, receipt_path, report_root, qa_execution_id=None):
    source = task["qa_work_order"]["source"]
    standard = task["qa_standard"]
    receipt_path = Path(receipt_path).resolve()
    _require(receipt_path.is_relative_to(report_root) and receipt_path.name == "pc04-qa-receipt.json",
             "QA_EXECUTION_REPORT_MISMATCH", "Expected the original per-Run QA receipt")
    raw = receipt_path.read_bytes()
    qa = strict_json(raw)
    if qa_execution_id is not None:
        _require(qa["context"].get("qa_execution_id") == qa_execution_id,
                 "QA_EXECUTION_REPORT_MISMATCH", "Receipt belongs to a different QA execution")
    inspection = qa["context"]["pc04_inspection"]
    native_path, quality_path = Path(qa["qa_report"]), Path(qa["quality_report"])
    _require(native_path.resolve().parent == receipt_path.parent and quality_path.resolve().parent == receipt_path.parent,
             "QA_EXECUTION_REPORT_MISMATCH", "Native and quality reports must belong to the same attempt")
    native_raw = native_path.read_bytes()
    native = strict_json(native_raw)
    quality = strict_json(quality_path.read_bytes())
    _require(qa["receipt_sha256"] == digest({key: value for key, value in qa.items() if key != "receipt_sha256"})
             and native["report_sha256"] == qa["qa_report_sha256"] == digest({key: value for key, value in native.items() if key != "report_sha256"})
             and quality["report_sha256"] == qa["quality_report_sha256"] == digest({key: value for key, value in quality.items() if key != "report_sha256"})
             and quality["native_report"]["file_sha256"] == sha256(native_raw).hexdigest()
             and quality["native_report"]["report_sha256"] == native["report_sha256"],
             "QA_EXECUTION_REPORT_CHANGED", "Saved QA report or receipt checksum differs")
    _require(qa["status"] == "RECEIVED_BY_QA" and qa["identity"] == task["identity"]
             and qa["output_sha256"] == native["input_sha256"] == source["output_sha256"]
             and inspection["request_sha256"] == source["request_sha256"]
             and inspection["execution_receipt_sha256"] == source["execution_receipt_sha256"]
             and inspection["frozen_sha256"] == source["frozen_sha256"]
             and inspection["constraint_manifest"] == source["constraint_manifest"]
             and portable_profile(native["qa_profile"]["configuration"]) == standard["profile"]
             and digest({key: inspection[key] for key in standard["pc04"]["checklist_fields"]}) == standard["pc04"]["checklist_sha256"]
             and native["input_binding_sha256"] == digest(native["input_binding"])
             and native["qa_profile"]["sha256"] == native["input_binding"]["profile_sha256"] == digest(native["qa_profile"]["configuration"])
             and native["input_binding"]["context_sha256"] == qa["context_sha256"] == digest(qa["context"])
             and qa["delivery_authorized"] is False and qa["production_ready"] is False,
             "DAILY_QUALITY_RECEIPT_MISMATCH", "QA received different execution evidence")
    # This automatic entrance has no independently supplied visual observation
    # or approval. A later human-reviewed receipt is a separate operation.
    _require(inspection["observation_sha256"] is None and qa.get("pc04_review_sha256") is None
             and qa["qa_passed"] is False, "QA_EXECUTION_REVIEW_MISMATCH", "Unexpected reviewed QA receipt")
    return qa, sha256(raw).hexdigest()


def _completion(binding, qa, path, receipt_sha, report_root):
    return _sealed(dict(binding, status="RECEIVED_BY_QA",
        receipt_relative_path=path.resolve().relative_to(report_root).as_posix(), receipt_file_sha256=receipt_sha,
        qa_receipt_sha256=qa["receipt_sha256"], qa_status=qa["qa_status"], quality_status=qa["quality_status"],
        qa_passed=qa["qa_passed"], delivery_authorized=False))


def execute_codex_qa_task(task, args, submit):
    """Use one mutex and durable completion for each independent QA work order."""
    order, standard = task["qa_work_order"], task["qa_standard"]
    binding = dict(version=VERSION, qa_order_id=order["qa_order_id"], qa_order_sha256=order["record_sha256"],
                   standard_sha256=standard["record_sha256"], identity=task["identity"], output_sha256=order["source"]["output_sha256"])
    folder = Path(task["qa_order_path"]).parent / "executions" / order["qa_order_id"]
    report_root = Path(args["qa_profile"].report_dir).resolve()
    binding["report_root"] = str(report_root)
    qa_execution_id = digest(binding)
    started_path, completed_path = folder / "started.json", folder / "completed.json"
    try:
        with _exclusive_run(folder):
            _require(Path(task["qa_order_path"]).read_bytes() == canonical(order)
                     and Path(task["qa_standard_path"]).read_bytes() == canonical(standard),
                     "QA_EXECUTION_CONFLICT", "QA work order or standard changed before execution")
            if completed_path.is_file():
                completed = _read_record(completed_path, binding)
                path = report_root / completed["receipt_relative_path"]
                started = _read_record(started_path, binding) if started_path.is_file() else {}
                qa, receipt_sha = _verify_qa(task, path, report_root, started.get("qa_execution_id"))
                _require(completed == _completion(binding, qa, path, receipt_sha, report_root),
                         "QA_EXECUTION_REPORT_CHANGED", "Completed QA receipt changed")
                return qa, completed, True
            if started_path.is_file():
                started = _read_record(started_path, binding)
                _require(started.get("qa_execution_id", qa_execution_id) == qa_execution_id,
                         "QA_EXECUTION_CONFLICT", "Saved automatic QA execution ID changed")
                candidates = list(report_root.glob("pc04-qa-auto-" + qa_execution_id[:20] + "-*/pc04-qa-receipt.json"))
                if "qa_execution_id" not in started and not candidates:
                    legacy = [path for path in report_root.glob("pc04-qa-*/pc04-qa-receipt.json")
                              if path.parent.name not in started["prior_attempts"]]
                    _require(not legacy, "QA_EXECUTION_RECONCILIATION_REQUIRED", "Legacy unlinked QA receipt has no execution ID")
                # An interrupted caller may have finished the native QA and
                # persisted its receipt before this wrapper could link it.
                _require(len(candidates) <= 1, "QA_EXECUTION_RECONCILIATION_REQUIRED", "More than one unlinked QA receipt")
            else:
                if submit is None:
                    return None
                prior = sorted(path.name for path in report_root.glob("pc04-qa-*") if path.is_dir())
                _publish(started_path, _sealed(dict(binding, prior_attempts=prior, qa_execution_id=qa_execution_id)))
                candidates = []
            if candidates:
                path = candidates[0]
                qa, receipt_sha = _verify_qa(task, path, report_root, qa_execution_id)
            else:
                if submit is None:
                    return None
                returned = submit(**args, qa_execution_id=qa_execution_id)
                path = Path(returned["qa_report"]).parent / "pc04-qa-receipt.json"
                qa, receipt_sha = _verify_qa(task, path, report_root, qa_execution_id)
                _require(qa == returned, "QA_EXECUTION_REPORT_MISMATCH", "Native QA return differs from its saved receipt")
            completed = _completion(binding, qa, path, receipt_sha, report_root)
            _publish(completed_path, completed)
            return qa, completed, bool(candidates)
    except TaskError as error:
        if error.code == "IMAGE_EXECUTION_BUSY":
            raise TaskError("QA_EXECUTION_BUSY", "This QA work order is already executing; resume later") from error
        raise


def recover_codex_qa_task(task, args):
    """Recover a completed native QA receipt without invoking QA again."""
    return execute_codex_qa_task(task, args, None)
