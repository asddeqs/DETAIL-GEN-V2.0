"""Candidate Codex intake validation and read-only product resolution."""

from pathlib import Path

from ecommerce_visual.production.candidates.mcs_identity import TaskError


VERSION = "codex-order-intake/1-candidate"
PRODUCTION_LINES = ("MAIN", "CAROUSEL", "SKU")


def _text(value, field):
    if type(value) is not str or not value.strip():
        raise TaskError("CODEX_ORDER_FIELD_INVALID", field)
    return value.strip()


def normalize_codex_order(request):
    """Accept one product and independently requested production lines.

    Codex supplies structured intent. Missing SKU selections are deferred to
    specification resolution; this function never invents sales SKU IDs.
    No resources are opened, no work is scheduled, and no state is shared.
    """
    if type(request) is not dict or set(request) != {"product_id", "orders"}:
        raise TaskError("CODEX_ORDER_REQUEST_INVALID", "Expected product_id and orders")
    product_id = _text(request["product_id"], "product_id")
    orders = request["orders"]
    if type(orders) is not list or not 1 <= len(orders) <= len(PRODUCTION_LINES):
        raise TaskError("CODEX_ORDER_LINES_INVALID", "Choose one to three production lines")

    normalized = []
    seen = set()
    for order in orders:
        if type(order) is not dict or "production_line" not in order:
            raise TaskError("CODEX_ORDER_LINE_INVALID", "Each order needs a production_line")
        line = _text(order["production_line"], "production_line")
        if line not in PRODUCTION_LINES or line in seen:
            raise TaskError("CODEX_ORDER_LINE_INVALID", "Unknown or duplicate production line")
        fields = {"production_line", "requirements"}
        if line == "SKU":
            fields.add("sku_ids")
        if set(order) - fields:
            raise TaskError("CODEX_ORDER_SCOPE_INVALID", f"Unexpected fields for {line}")

        item = {"production_line": line}
        if "requirements" in order:
            item["requirements"] = _text(order["requirements"], "requirements")
        if line == "SKU" and "sku_ids" in order:
            sku_ids = order["sku_ids"]
            if type(sku_ids) is not list or not sku_ids:
                raise TaskError("CODEX_ORDER_SKUS_INVALID", "Provide nonempty sales SKU IDs")
            ids = [_text(value, "sku_id") for value in sku_ids]
            if len(set(ids)) != len(ids):
                raise TaskError("CODEX_ORDER_SKUS_INVALID", "Duplicate sales SKU ID")
            item["sku_ids"] = ids
        seen.add(line)
        normalized.append(item)

    return {
        "version": VERSION,
        "status": "ACCEPTED_FOR_PREPARATION",
        "product_id": product_id,
        "orders": normalized,
        "generation_authorized": False,
        "production_authorized": False,
    }


def query_codex_order(request, *, config_path, config_sha256):
    """Resolve each requested line against the existing pinned product catalog.

    Product-level lines never select a sales SKU. SKU selections are checked
    against the independent registered SKU source. No Task/Run is allocated
    until the subsequent work-order creation step.
    """
    from ecommerce_visual.entrypoints.product_query import query_product, _read_config
    from ecommerce_visual.repositories.product.reader import SourceRef
    from ecommerce_visual.repositories.product.repository_r02 import ProductRepository

    intake = normalize_codex_order(request)
    product_id = intake["product_id"]
    options = dict(config_path=config_path, config_sha256=config_sha256, product_id=product_id)
    results = []

    for order in intake["orders"]:
        try:
            product = query_product(**options)
            result = dict(order=order, status="PRODUCT_CHECKED", product_query=product)
            if order["production_line"] == "SKU":
                config, device = _read_config(Path(config_path).resolve(), config_sha256)
                repository = ProductRepository.open(device_binding=device,
                    descriptor_ref=SourceRef(**config["descriptor_ref"]))
                specifications = repository.list_matching_specifications(product_id,
                    expected_snapshot_id=product["evidence"]["repository_snapshot_id"],
                    master_ref=SourceRef(**product["evidence"]["master_ref"]))
                selected_ids = order.get("sku_ids")
                keys = selected_ids if selected_ids is not None else product["registered_sku_ids"]
                checked = [query_product(**options, sku_id=key) for key in keys]
                for item in checked:
                    if item["fingerprints"]["product_sha256"] != product["fingerprints"]["product_sha256"]:
                        raise TaskError("CODEX_ORDER_PRODUCT_CHANGED", product_id)
                if selected_ids is None:
                    result.update(status="NEEDS_SKU_SELECTION", specifications=specifications,
                                  available_skus=[item["sku"] for item in checked],
                                  selected_skus=[])
                else:
                    result.update(status="SPECIFICATIONS_CHECKED", specifications=specifications,
                                  selected_skus=checked)
            results.append(result)
        except (ValueError, OSError, KeyError, TypeError) as error:
            results.append(dict(order=order, status="BLOCKED", error=dict(
                code=getattr(error, "code", "CODEX_ORDER_QUERY_FAILED"), message=str(error))))

    status = "PRODUCT_QUERIES_CHECKED"
    if any(item["status"] not in ("PRODUCT_CHECKED", "SPECIFICATIONS_CHECKED") for item in results):
        status = "REQUIRES_ATTENTION"
    return dict(intake, status=status, query_results=results)
