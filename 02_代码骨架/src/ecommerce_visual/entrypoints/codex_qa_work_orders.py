"""Bind independently persisted QA work orders to verified production Runs."""

from pathlib import Path

from ecommerce_visual.entrypoints.codex_order_receipts import summarize_codex_order_receipts
from ecommerce_visual.entrypoints.codex_work_orders import _publish_once
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity, validate_batch
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-qa-work-order/1-candidate"
BATCH_VERSION = "codex-qa-work-orders/1-candidate"


def _need(condition, code, detail):
    if not condition:
        raise TaskError(code, detail)


def _store_qa_work_order(root, summary, child, row, identity, *, existing_only=False):
    handoff, execution = row["handoff"], row["execution"]
    # The QA order has its own ID while the source Task/Run remains exact.
    # A retry of the same Run must reopen this record, even if a caller
    # supplies a different receipt or style pin later.
    identity_dict = identity.to_dict()
    order_id = "QA-" + digest(dict(parent_order_id=summary["order_id"], identity=identity_dict))
    _need(execution["identity"] == identity_dict and handoff["identity"] == identity_dict
          and execution["execution_stage"] == "IMAGE_OUTPUT"
          and execution["handoff_sha256"] == handoff["record_sha256"]
          and execution["request_sha256"] == handoff["request_sha256"],
          "QA_WORK_ORDER_SOURCE_MISMATCH", "QA requires the exact completed native Run")
    record = dict(version=VERSION, qa_order_id=order_id, status="WAITING_QA", identity=identity_dict,
        parent_order_id=summary["order_id"], parent_order_sha256=summary["order_sha256"],
        source_child_order_id=child["child_order_id"], style_sha256=summary["style_sha256"],
        source=dict(handoff_sha256=handoff["record_sha256"], request_sha256=execution["request_sha256"],
                    frozen_sha256=handoff["receipt_identity"]["frozen_sha256"],
                    constraint_manifest=handoff["receipt_identity"]["constraint_manifest"],
                    execution_record_sha256=execution["record_sha256"],
                    execution_receipt_sha256=execution["execution_receipt_sha256"],
                    output_sha256=execution["output_sha256"]),
        qa_passed=False, delivery_authorized=False, production_authorized=False)
    record["record_sha256"] = digest(record)
    folder = root / "qa-work-orders" / identity.module
    path = folder / (order_id + ".json")
    # Reuse the production work-order publisher. The complete record becomes
    # visible atomically, so overlapping hosts cannot replace its source pins.
    raw = canonical(record)
    if existing_only:
        if not path.is_file():
            return None, path
    else:
        folder.mkdir(parents=True, exist_ok=True)
        _publish_once(path, raw)
    _need(path.read_bytes() == raw, "QA_WORK_ORDER_CONFLICT", "Stored QA work order differs from its original execution")
    return record, path


def _prepare_codex_qa_work_orders(*, order_path, order_sha256, style_path, style_sha256, run_ids=None, existing_only=False):
    summary = summarize_codex_order_receipts(order_path=order_path, order_sha256=order_sha256,
                                             style_path=style_path, style_sha256=style_sha256)
    entries = [(child, row, TaskIdentity(**row["identity"])) for child in summary["child_orders"] for row in child["tasks"]]
    validate_batch([identity for _, _, identity in entries])
    known = {identity.run_id for _, _, identity in entries}
    if run_ids is not None:
        _need(type(run_ids) in (list, tuple) and bool(run_ids) and all(type(run) is str for run in run_ids)
              and len(set(run_ids)) == len(run_ids) and set(run_ids) <= known,
              "DAILY_QUALITY_UNKNOWN_RUN", "Select distinct Runs belonging to the original order")
    selected = known if run_ids is None else set(run_ids)
    root = Path(order_path).resolve().parent
    tasks, rows = [], {}
    for child, row, identity in entries:
        if identity.run_id not in selected:
            continue
        rows[identity.run_id] = row
        task = dict(identity=identity.to_dict(), execution_status=row["status"], qa_passed=False)
        if row["status"] == "RECEIPT_INVALID":
            task.update(status="QA_ENTRY_BLOCKED", error=row["error"])
        elif row["status"] != "EXECUTION_RECEIPT_VERIFIED":
            task["status"] = "WAITING_EXECUTION_RECEIPT"
        else:
            try:
                record, path = _store_qa_work_order(root, summary, child, row, identity, existing_only=existing_only)
                if record is None:
                    task["status"] = "WAITING_QA_EXECUTION"
                else:
                    task.update(status="WAITING_QA", qa_work_order=record, qa_order_path=str(path))
            except (ValueError, OSError, KeyError, TypeError) as error:
                task.update(status="QA_ENTRY_BLOCKED", error=dict(code=getattr(error, "code", "QA_WORK_ORDER_FAILED"),
                                                                    message=str(error)))
        tasks.append(task)
    counts = {}
    for task in tasks:
        counts[task["status"]] = counts.get(task["status"], 0) + 1
    batch = dict(version=BATCH_VERSION, order_id=summary["order_id"], order_sha256=order_sha256,
                 style_sha256=style_sha256, counts=counts, tasks=tasks,
                 source_receipt_summary_sha256=summary["record_sha256"],
                 source_child_orders=[dict(child_order_id=child["child_order_id"], production_line=child["production_line"],
                     execution_status=child["status"], tasks=[dict(identity=row["identity"], execution_status=row["status"],
                         execution_record_sha256=(row.get("execution") or {}).get("record_sha256"),
                         output_sha256=(row.get("execution") or {}).get("output_sha256")) for row in child["tasks"]])
                     for child in summary["child_orders"]],
                 status="QA_WORK_ORDERS_READY" if tasks and all(task["status"] == "WAITING_QA" for task in tasks) else "REQUIRES_ATTENTION",
                 production_authorized=False, delivery_authorized=False)
    return batch, rows


def create_codex_qa_work_orders(*, order_path, order_sha256, style_path, style_sha256, run_ids=None):
    """Create one immutable QA work order per completed selected production image."""
    batch, _ = _prepare_codex_qa_work_orders(order_path=order_path, order_sha256=order_sha256,
        style_path=style_path, style_sha256=style_sha256, run_ids=run_ids)
    return batch
