"""Enable per-order QA and trigger it after each final execution receipt."""

import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ecommerce_visual.entrypoints.codex_daily_quality import submit_codex_order_quality
from ecommerce_visual.entrypoints.codex_task_dispatch import _plan
from ecommerce_visual.entrypoints.codex_work_orders import _publish_once
from ecommerce_visual.execution.image_generation.recovery import _exclusive_run
from ecommerce_visual.product_verification.identity import _require
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-auto-qa/1-candidate"


def _sealed(record):
    return dict(record, record_sha256=digest(record))


def _publish(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = canonical(record)
    _publish_once(path, raw)
    _require(path.read_bytes() == raw, "AUTO_QA_CONFIG_CONFLICT", "Automatic QA record differs")


def _config_path(work_root, order_id):
    return Path(work_root) / "qa-automation" / order_id / "config.json"


def _read_config(path):
    config = strict_json(path.read_bytes())
    _require(config.get("version") == VERSION and config.get("record_sha256") ==
             digest({key: value for key, value in config.items() if key != "record_sha256"}),
             "AUTO_QA_CONFIG_CHANGED", "Automatic QA configuration was changed")
    return config


def _configure(path, config):
    """An explicit configuration update retains earlier revisions."""
    with _exclusive_run(path.parent / "configuration"):
        if path.is_file():
            old = _read_config(path)
            _require(all(old[key] == config[key] for key in ("order_id", "order_sha256", "style_sha256")),
                     "AUTO_QA_ORDER_MISMATCH", "Cannot change the original production order")
            _publish(path.parent / "revisions" / (old["record_sha256"] + ".json"), old)
            if old == config:
                return
        _publish(path.parent / "revisions" / (config["record_sha256"] + ".json"), config)
        stream = NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False)
        temporary = Path(stream.name)
        try:
            with stream:
                stream.write(canonical(config))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _event(path, row):
    collected = row.get("qa_result") or {}
    record = _sealed(dict(version=VERSION, identity=row["identity"], status=row["status"],
        execution_status=row.get("execution_status"), error=row.get("error"),
        qa_execution_sha256=(row.get("qa_execution") or {}).get("record_sha256"),
        qa_result_sha256=collected.get("record_sha256"), disposition=collected.get("disposition"),
        repair_id=(collected.get("repair") or {}).get("repair_id"),
        quality_status=(row.get("qa_receipt") or {}).get("quality_status"), qa_passed=row.get("qa_passed", False)))
    _publish(path.parent / "events" / (record["record_sha256"] + ".json"), record)


def _run_config(path, config, run_ids):
    selected = set(run_ids)
    result = submit_codex_order_quality(order_path=config["order_path"], order_sha256=config["order_sha256"],
        style_path=config["style_path"], style_sha256=config["style_sha256"], quality_root=config["quality_root"],
        run_ids=list(run_ids), planned_sizes_by_run={run: size for run, size in config["planned_sizes_by_run"].items() if run in selected},
        planned_standards_by_run={run: plan for run, plan in config["planned_standards_by_run"].items() if run in selected})
    for row in result["tasks"]:
        _event(path, row)
    return result


def configure_codex_order_auto_qa(*, order_path, order_sha256, style_path, style_sha256, quality_root,
                                  run_ids=None, planned_sizes_by_run=None, planned_standards_by_run=None):
    """Enable future receipt-triggered checks and catch up already completed Runs."""
    order, _ = _plan(order_path, order_sha256, style_path, style_sha256)
    known = {task["identity"]["run_id"]: task["identity"] for child in order["child_orders"] for task in child["tasks"]}
    if run_ids is not None:
        _require(type(run_ids) in (list, tuple) and bool(run_ids) and all(type(run) is str for run in run_ids)
                 and len(set(run_ids)) == len(run_ids) and set(run_ids) <= set(known),
                 "DAILY_QUALITY_UNKNOWN_RUN", "Select Runs belonging to the original order")
    selected = [run for run in known if run_ids is None or run in run_ids]
    _require(bool(selected), "AUTO_QA_NO_RUNS", "The order has no selected production Runs")
    sizes = {} if planned_sizes_by_run is None else planned_sizes_by_run
    plans = {} if planned_standards_by_run is None else planned_standards_by_run
    _require(type(sizes) is dict and type(plans) is dict and set(sizes) <= set(selected) and set(plans) <= set(selected),
             "DAILY_QUALITY_UNKNOWN_RUN", "QA configuration contains a foreign Run")
    _require(all(type(plan) is dict and plan.get("identity") == known[run] for run, plan in plans.items()),
             "QA_STANDARD_RUN_MISMATCH", "Planned standards must identify their original Run")
    root = Path(quality_root)
    _require(root.is_absolute() and root.is_dir() and (root / "BadCase记录").is_dir(),
             "DAILY_QUALITY_LIBRARY_REQUIRED", "Configure the existing quality library")
    config = _sealed(dict(version=VERSION, order_id=order["order_id"], order_path=str(Path(order_path).resolve()),
        order_sha256=order_sha256, style_path=str(Path(style_path).resolve()), style_sha256=style_sha256,
        quality_root=str(root.resolve()), run_ids=selected, planned_sizes_by_run=sizes, planned_standards_by_run=plans))
    path = _config_path(Path(order_path).resolve().parent, order["order_id"])
    _configure(path, config)
    result = _run_config(path, config, selected)
    return dict(status="AUTO_QA_CONFIGURED", configuration_path=str(path), configuration_sha256=config["record_sha256"],
                qa_result=result, production_authorized=False, delivery_authorized=False)


def auto_qa_on_execution_receipt(work_root, completed):
    """Trigger one configured final Run; QA failure cannot invalidate generation."""
    if completed["status"] != "EXECUTION_RECEIPT_VERIFIED":
        return
    path = _config_path(work_root, completed["order_id"])
    if not path.is_file():
        return
    identity = completed["identity"]
    try:
        config = _read_config(path)
        _require(all(config[key] == completed[key] for key in ("order_id", "order_sha256", "style_sha256"))
                 and Path(config["order_path"]).resolve().parent == Path(work_root).resolve(),
                 "AUTO_QA_ORDER_MISMATCH", "Automatic QA belongs to another order")
        if identity["run_id"] in config["run_ids"]:
            _run_config(path, config, [identity["run_id"]])
    except Exception as error:
        # The image and original receipt are already durable. Preserve the
        # downstream failure separately so the QA entry can be retried.
        try:
            _event(path, dict(identity=identity, status="QA_ENTRY_BLOCKED", execution_status=completed["status"],
                              error=dict(code=getattr(error, "code", "AUTO_QA_FAILED"), message=str(error))))
        except (OSError, ValueError, TypeError):
            logging.getLogger(__name__).exception("Unable to record automatic QA failure for %s", identity["run_id"])
