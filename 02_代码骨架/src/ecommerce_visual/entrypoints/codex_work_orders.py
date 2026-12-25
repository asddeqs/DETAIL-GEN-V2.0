"""Create immutable candidate parent and independent production work orders."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid4, uuid5

from ecommerce_visual.entrypoints.codex_order_intake import normalize_codex_order, query_codex_order
from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity, validate_batch
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-work-orders/1-candidate"


def _task(product_id, child_id, line, slot, sku=None):
    sku_id = sku["sku_id"] if sku is not None else None
    task_id = f"{child_id}-{slot}"
    if sku_id is not None:
        task_id += "-" + uuid5(NAMESPACE_URL, sku_id).hex
    identity = TaskIdentity(product_id, task_id, f"{task_id}-RUN-01", line, slot, sku_id)
    specification = dict(product_id=product_id, task_id=identity.task_id, run_id=identity.run_id,
                         production_line=line, image_slot_id=slot, sku_id=sku_id)
    if sku is not None:
        specification.update(color=sku["color"], size_or_spec=sku["size_or_spec"],
                             pieces_per_sales_unit=sku["packaging"]["pieces_per_sales_unit"])
    return dict(identity=identity.to_dict(), specification_request=specification,
                status="WAITING_PREFLIGHT", generation_authorized=False)


def _child(product_id, order_id, query):
    line = query["order"]["production_line"]
    child_id = f"{order_id}-{line}"
    child = dict(child_order_id=child_id, parent_order_id=order_id, product_id=product_id,
                 order=query["order"], status=query["status"], tasks=[])
    if query["status"] == "BLOCKED":
        child["error"] = query["error"]
        return child

    product = query["product_query"]
    child["product_evidence"] = dict(fingerprints=product["fingerprints"], evidence=product["evidence"])
    if query["status"] == "NEEDS_SKU_SELECTION":
        child["available_skus"] = query["available_skus"]
        child["specifications"] = query["specifications"]
        return child

    if line == "SKU":
        for selected in query["selected_skus"]:
            sku = selected["sku"]
            # The native SKU template scope uses the sales-unit object count.
            slot = f'SKU-{sku["packaging"]["pieces_per_sales_unit"]:02d}'
            task = _task(product_id, child_id, line, slot, sku)
            task["sku_evidence"] = dict(fingerprints=selected["fingerprints"], evidence=selected["evidence"])
            child["tasks"].append(task)
    else:
        slots = ("MAIN-01",) if line == "MAIN" else CAROUSEL_SLOTS
        child["tasks"] = [_task(product_id, child_id, line, slot) for slot in slots]
    child["status"] = "WAITING_PREFLIGHT"
    return child


def _read_existing(path, request, config_sha256, intent_id):
    record = strict_json(path.read_bytes())
    stored_digest = record.get("record_sha256")
    if stored_digest != digest({key: value for key, value in record.items() if key != "record_sha256"}):
        raise TaskError("CODEX_WORK_ORDER_CHANGED", "Stored work order checksum differs")
    if (record.get("version") != VERSION or record.get("intent_id") != intent_id
            or record.get("request") != request or record.get("catalog_sha256") != config_sha256
            or record.get("order_id") != path.stem):
        raise TaskError("CODEX_ORDER_INTENT_CONFLICT", "This intent already identifies another order")
    return record


def _publish_once(path, record):
    # A complete parent record includes all children. Publish once, without
    # locks or partially visible child files, even if processes overlap.
    raw = record if type(record) is bytes else canonical(record)
    stream = NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            os.rename(temporary, path)
        else:
            os.link(temporary, path)
    except FileExistsError:
        pass
    finally:
        temporary.unlink(missing_ok=True)


def create_codex_work_order(request, *, config_path, config_sha256, work_root, intent_id=None):
    """Read current facts and publish a candidate order with unique Task/Run IDs.

    An identical host intent can be retried safely. A fresh intent always gets
    a fresh parent and independent child identities. No renderer is invoked.
    """
    intake = normalize_codex_order(request)
    normalized = dict(product_id=intake["product_id"], orders=intake["orders"])
    if intent_id is None:
        intent_id = uuid4().hex
    if type(intent_id) is not str or not intent_id.strip() or intent_id != intent_id.strip():
        raise TaskError("CODEX_ORDER_INTENT_INVALID", "Expected an explicit intent identifier")
    root = Path(work_root)
    if not root.is_absolute() or not root.is_dir():
        raise TaskError("CODEX_ORDER_ROOT_INVALID", "Provide an existing absolute work directory")
    order_id = "ORDER-" + uuid5(NAMESPACE_URL, VERSION + ":" + intent_id).hex
    path = root / (order_id + ".json")
    if path.exists():
        return _read_existing(path, normalized, config_sha256, intent_id)

    checked = query_codex_order(normalized, config_path=config_path, config_sha256=config_sha256)
    children = [_child(intake["product_id"], order_id, query) for query in checked["query_results"]]
    validate_batch([TaskIdentity(**task["identity"]) for child in children for task in child["tasks"]])
    status = "WAITING_PREFLIGHT" if all(child["status"] == "WAITING_PREFLIGHT" for child in children) else "REQUIRES_ATTENTION"
    record = dict(version=VERSION, status=status, order_id=order_id, intent_id=intent_id,
                  request=normalized, catalog_sha256=config_sha256, child_orders=children,
                  generation_authorized=False, production_authorized=False)
    record["record_sha256"] = digest(record)
    _publish_once(path, record)
    return _read_existing(path, normalized, config_sha256, intent_id)
