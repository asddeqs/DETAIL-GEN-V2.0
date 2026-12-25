"""Bind a confirmed MAIN color reference to independent candidate work orders."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.codex_work_orders import VERSION as ORDER_VERSION, _publish_once
from ecommerce_visual.entrypoints.main_color_style import lock_main_color_style
from ecommerce_visual.entrypoints.style_query import query_style
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity, validate_batch
from ecommerce_visual.repositories.asset.registry import RepositoryError
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-order-style/1-candidate"


def _pinned(path, expected_sha256, label):
    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != expected_sha256:
        raise TaskError("CODEX_STYLE_SOURCE_CHANGED", label)
    return raw


def bind_codex_order_style(*, order_path, order_sha256, catalog_path, catalog_sha256,
                           main_review_path=None, main_review_sha256=None, main_m07_path=None):
    """Keep one exact color reference; independently check each selected task's usage.

    A previously confirmed MAIN style can serve a new standalone or combined
    order. If none exists, the order waits for MAIN style confirmation. This
    never copies its template, shooting parameters, permissions or Run ID.
    """
    order_path = Path(order_path)
    order = strict_json(_pinned(order_path, order_sha256, "work order"))
    if (order.get("version") != ORDER_VERSION
            or order.get("record_sha256") != digest({k: v for k, v in order.items() if k != "record_sha256"})):
        raise TaskError("CODEX_STYLE_ORDER_INVALID", "Expected an intact candidate work order")
    product_id = order["request"]["product_id"]
    supplied = (main_review_path, main_review_sha256, main_m07_path)
    if any(value is not None for value in supplied) and not all(value is not None for value in supplied):
        raise TaskError("CODEX_STYLE_MAIN_SOURCE_REQUIRED", "Provide the complete confirmed MAIN source")

    color_style, requirement = None, None
    if all(value is not None for value in supplied):
        review = strict_json(_pinned(main_review_path, main_review_sha256, "MAIN review"))
        m07 = _pinned(main_m07_path, review.get("m07_file_sha256"), "MAIN M07")
        color_style = lock_main_color_style(product_id=product_id, main_review=review, m07_bytes=m07)
        catalog = strict_json(_pinned(catalog_path, catalog_sha256, "style catalog"))
        ref = color_style["style_reference"]
        tags = catalog["style_tags"].get(ref["asset_id"])
        if type(tags) is not dict or tags.get("reference") != ref:
            raise TaskError("CODEX_STYLE_REFERENCE_MISMATCH", "Confirmed MAIN reference is not in the selected catalog")
        requirement = dict(tags=tags["tags"], uses=["tone"], expected_reference=ref)

    children = []
    identities = []
    for child in order["child_orders"]:
        line = child["order"]["production_line"]
        if child["product_id"] != product_id or child["parent_order_id"] != order["order_id"]:
            raise TaskError("CODEX_STYLE_ORDER_MISMATCH", "Child belongs to another order or product")
        child_result = dict(child_order_id=child["child_order_id"], production_line=line,
                            status=child["status"], tasks=[])
        for task in child["tasks"]:
            identity = TaskIdentity(**task["identity"])
            if identity.product_id != product_id or identity.module != line:
                raise TaskError("CODEX_STYLE_ORDER_MISMATCH", "Task identity differs from its child order")
            identities.append(identity)
            row = dict(identity=identity.to_dict(), status="WAITING_MAIN_STYLE_CONFIRMATION",
                       generation_authorized=False)
            if color_style is not None:
                context = dict(product_id=identity.product_id, sku_id=identity.sku_id,
                               production_line=line, image_slot_id=identity.slot,
                               task_id=identity.task_id, run_id=identity.run_id)
                try:
                    result = query_style(catalog_path=catalog_path, catalog_sha256=catalog_sha256,
                        task_context=context, required_tags=requirement["tags"], required_uses=requirement["uses"],
                        expected_style=requirement["expected_reference"])
                    selected = result["selected"]
                    if (result["task_context"] != context or selected["reference"] != color_style["style_reference"]
                            or selected["palette"] != color_style["palette"]):
                        raise TaskError("CODEX_STYLE_PALETTE_MISMATCH", "Catalog reference or palette differs from MAIN")
                    row.update(status="STYLE_REFERENCE_MATCHED", color_style=deepcopy(color_style),
                               style_requirement=deepcopy(requirement),
                               style_use_status=selected["use_status"], style_approval_ref=selected["approval_ref"])
                except (RepositoryError, ValueError, OSError, KeyError, TypeError) as error:
                    row.update(status="BLOCKED", error=dict(code=getattr(error, "code", "CODEX_STYLE_QUERY_FAILED"),
                                                            message=str(error)))
            child_result["tasks"].append(row)
        if child_result["tasks"]:
            statuses = {row["status"] for row in child_result["tasks"]}
            child_result["status"] = next(iter(statuses)) if len(statuses) == 1 else "REQUIRES_ATTENTION"
        children.append(child_result)
    validate_batch(identities)
    status = ("STYLE_REFERENCES_MATCHED" if children and
              all(child["status"] == "STYLE_REFERENCE_MATCHED" for child in children) else "REQUIRES_ATTENTION")
    record = dict(version=VERSION, status=status, order_id=order["order_id"], order_sha256=order_sha256,
                  product_id=product_id, main_review_sha256=main_review_sha256,
                  style_catalog_sha256=catalog_sha256, color_style=color_style, child_orders=children,
                  generation_authorized=False, production_authorized=False)
    record["record_sha256"] = digest(record)
    path = order_path.parent / ("STYLE-" + record["record_sha256"] + ".json")
    _publish_once(path, record)
    if path.read_bytes() != canonical(record):
        raise TaskError("CODEX_STYLE_RECORD_CONFLICT", "Existing binding differs")
    return record
