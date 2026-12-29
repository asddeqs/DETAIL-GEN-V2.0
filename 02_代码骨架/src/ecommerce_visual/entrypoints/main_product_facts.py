"""Prepare an offline MAIN-01 product facts candidate from pinned review evidence."""

from dataclasses import asdict

from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceReadError, SourceRef
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.repositories.product.sku_source import (
    TEST_SCOPE, ProductReadError, owned_reader, text, verified_object,
)


REVIEW_VERSION = "main-product-facts-synthetic-review/1"
REQUIRED_FACTS = ("structure", "materials", "appearance", "color", "proportion",
                  "logo_position", "key_structures", "sku_spec")
_TASK_FIELDS = {"task_id", "run_id", "product_id", "production_line", "image_slot_id", "sku_id"}


def _valid_value(field, value, sku_id):
    if field == "sku_spec":
        return value == sku_id
    if field == "key_structures":
        return isinstance(value, list) and bool(value) and all(text(item) for item in value)
    if field == "structure" and isinstance(value, dict):
        return bool(value)
    return text(value)


def prepare_main_product_facts(*, task, repository, expected_snapshot_id,
                               review_ref=None, synthetic_review_pins=frozenset(),
                               review_device_binding=None):
    """Read the master, then verify a synthetic review fixed by the offline harness."""
    result = {"status": "BLOCKED", "mode": TEST_SCOPE, "production_authorized": False,
              "required_fields": list(REQUIRED_FACTS), "facts": {}}

    def block(code, **detail):
        return result | {"blockers": [{"code": code, **detail}]}

    if (type(task) is not dict or set(task) != _TASK_FIELDS
            or not all(text(task[key]) for key in _TASK_FIELDS - {"sku_id"})
            or (task["sku_id"] is not None and not text(task["sku_id"]))
            or not task["task_id"].startswith("SYN-") or not task["run_id"].startswith("SYN-")
            or (task["production_line"], task["image_slot_id"]) != ("MAIN", "MAIN-01")):
        return block("SYNTHETIC_MAIN_PRODUCT_TASK_REQUIRED")
    if type(repository) is not ProductRepository:
        return block("PRODUCT_REPOSITORY_REQUIRED")
    result["task"] = dict(task)
    query = {"expected_snapshot_id": expected_snapshot_id,
             "task_scope": {"task_id": task["task_id"], "run_id": task["run_id"]}}
    try:
        product = repository.get(task["product_id"], **query)
    except ProductReadError as exc:
        return block(exc.code, stage="product", location=exc.location)
    if product["status"] != "OK":
        return block(product["status"], stage="product")
    source = {"repository_snapshot_id": product["snapshot_id"],
              "master_ref": product["product"]["master_ref"]}
    result["product_source"] = source

    if review_ref is None:
        return block("PRODUCT_FACT_REVIEW_REQUIRED")
    if (type(review_ref) is not SourceRef or review_ref.version != REVIEW_VERSION
            or type(synthetic_review_pins) is not frozenset or review_ref not in synthetic_review_pins):
        return block("PRODUCT_FACT_REVIEW_UNTRUSTED")
    try:
        reader = owned_reader(ProductSourceReader, review_device_binding)
        _, review = verified_object(reader, review_ref)
    except (SourceReadError, ProductReadError) as exc:
        return block(exc.code, stage="review", location=exc.location)
    if (review.get("mode") != TEST_SCOPE or review.get("status") != "APPROVED"
            or review.get("task") != task or review.get("product_source") != source
            or type(review.get("facts")) is not dict):
        return block("PRODUCT_FACT_REVIEW_MISMATCH")

    result["review_ref"] = asdict(review_ref)
    blockers = []
    facts = {}
    for field in REQUIRED_FACTS:
        entry = review["facts"].get(field)
        if type(entry) is not dict or entry.get("status") != "VERIFIED" or "value" not in entry:
            blockers.append({"field": field, "code": "PRODUCT_FACT_UNVERIFIED"})
        elif not _valid_value(field, entry["value"], task["sku_id"]):
            blockers.append({"field": field, "code": "PRODUCT_FACT_INVALID"})
        else:
            facts[field] = {"value": entry["value"], "evidence_field": f"/facts/{field}"}

    try:
        current = repository.get(task["product_id"], **query)
    except ProductReadError as exc:
        return block(exc.code, stage="product_recheck", location=exc.location)
    if current["status"] != "OK" or current["product"]["master_ref"] != source["master_ref"]:
        return block("PRODUCT_SOURCE_CHANGED")
    if blockers:
        return result | {"facts": facts, "blockers": blockers}
    return result | {"status": "PRODUCT_FACTS_READY_TEST_ONLY", "facts": facts, "blockers": []}
