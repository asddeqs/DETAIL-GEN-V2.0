"""Shared, read-only product and SKU lookup for all four production lines."""

from hashlib import sha256
from pathlib import Path

from ecommerce_visual.repositories.product.reader import SourceRef, ProductSourceReader, strict_json
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.repositories.product.sku_source import JsonSKUAuthoritySource, TEST_SCOPE, SKU_VERSION, digest
from ecommerce_visual.repositories.product.content_fingerprint import (
    VERSION as FINGERPRINT_VERSION, calculate_product_fingerprint,
)


CATALOG_VERSION = "migration-product-catalog/1-local-review"
QUERY_VERSION = "product-query/2-candidate"
LINES = frozenset({"MAIN", "CAROUSEL", "SKU", "DETAIL"})


class ProductQueryError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(f"{code}: {detail}")


def _require(condition, code, detail):
    if not condition:
        raise ProductQueryError(code, detail)


def _identifier(value):
    return type(value) is str and bool(value.strip()) and value == value.strip()


def _context(product_id, sku_id, context):
    _require(_identifier(product_id) and (sku_id is None or _identifier(sku_id)),
             "PRODUCT_QUERY_ID_INVALID", "Exact product and optional SKU ID required")
    if context is None:
        return None, None
    _require(type(context) is dict and set(context) == {"product_id", "sku_id", "production_line", "task_id", "run_id"}
             and all(_identifier(context[key]) for key in ("product_id", "production_line", "task_id", "run_id")),
             "PRODUCT_QUERY_CONTEXT_INVALID", "Expected explicit task and Run identifiers")
    _require(context["production_line"] in LINES, "PRODUCT_QUERY_LINE_INVALID", context["production_line"])
    _require(context["product_id"] == product_id and context["sku_id"] == sku_id,
             "PRODUCT_QUERY_CONTEXT_MISMATCH", "Product or SKU differs from the work order")
    _require(context["production_line"] != "SKU" or sku_id is not None,
             "PRODUCT_QUERY_SKU_REQUIRED", "SKU orders require an explicit sales SKU")
    return dict(context), {key: context[key] for key in ("task_id", "run_id")}


def _read_config(path, expected):
    raw = path.read_bytes()
    _require(sha256(raw).hexdigest() == expected, "PRODUCT_QUERY_CONFIG_CHANGED", str(path))
    config = strict_json(raw)
    _require(type(config) is dict and config.get("version") == CATALOG_VERSION and config.get("scope") == TEST_SCOPE,
             "PRODUCT_QUERY_CONFIG_UNSUPPORTED", "Expected the registered migration catalog")
    root = (path.parent / config["roots"]["PRODUCT_ROOT"]).resolve()
    device = dict(device_id=config["device_id"], scope=config["scope"], roots={"PRODUCT_ROOT": str(root)})
    return config, device


def query_product(*, config_path, config_sha256, product_id, sku_id=None, task_context=None):
    """Read registered facts, optionally verify against an independent work-order context.

    This does not issue a constraint view, execution approval, or a production dispatch.
    Every call owns its reader and reads the immutable catalog snapshot supplied by its caller.
    """
    context, scope = _context(product_id, sku_id, task_context)
    path = Path(config_path).resolve()
    config, device = _read_config(path, config_sha256)
    descriptor = SourceRef(**config["descriptor_ref"])
    repo = ProductRepository.open(device_binding=device, descriptor_ref=descriptor)
    product_result = repo.get(product_id, expected_snapshot_id=repo.snapshot_id, task_scope=scope)
    _require(product_result["status"] == "OK", "PRODUCT_NOT_FOUND", product_id)
    product = product_result["product"]
    master = product["source_payload"]

    sku_ref = SourceRef(**config["sku_source_ref"])
    authority_ref = SourceRef(**config["sku_authority_ref"])
    source = JsonSKUAuthoritySource.open(device_binding=device, source_ref=sku_ref, authority_ref=authority_ref)
    source_reader = ProductSourceReader(roots=device["roots"])
    sku_evidence = source_reader.read_verified(sku_ref, expected_version=SKU_VERSION)
    sku_data = strict_json(sku_evidence.raw)
    records = [row for row in sku_data["records"] if row["product_id"] == product_id
               and (row["task_scope"] is None or row["task_scope"] == scope)]
    registered_ids = [row["sku_id"] for row in records]
    _require(len(registered_ids) == len(set(registered_ids)), "SKU_CONFLICT", product_id)
    master_rows = master.get("skus", [])
    _require(type(master_rows) is list, "PRODUCT_QUERY_SKU_MASTER_INVALID", product_id)

    def verified_sku(key):
        record = source.read_record(product_id=product_id, sku_id=key, task_scope=scope)
        matching = [row for row in master_rows if row["sku_id"] == key]
        _require(len(matching) == 1, "SKU_MASTER_FACT_CONFLICT", key)
        row = matching[0]
        _require((row["size"], row["piece_count"], row["display_name"], row["color"]) ==
                 (record["size_or_spec"], record["packaging"]["pieces_per_sales_unit"],
                  record["packaging"]["sales_unit_label"], record["color"]), "SKU_MASTER_FACT_CONFLICT", key)
        return record

    selected = verified_sku(sku_id) if sku_id is not None else None
    for key in registered_ids:
        if key != sku_id:
            verified_sku(key)
    # Derive content identity only from the same original pinned bytes used by
    # the verified lookup. Keep the device binding as independent read evidence.
    master_ref = SourceRef(**product["master_ref"])
    master_evidence = source_reader.read_verified(master_ref, expected_version=master_ref.version)
    _require(master_evidence.raw == product["source_raw"],
             "PRODUCT_QUERY_SOURCE_CHANGED", product_id)
    product_fingerprint = calculate_product_fingerprint(
        product_id=product_id, master_evidence=master_evidence)
    sku_fingerprint = calculate_product_fingerprint(
        product_id=product_id, master_evidence=master_evidence, sku_id=sku_id,
        sku_evidence=sku_evidence, task_scope=scope) if selected is not None else None
    fingerprints = dict(version=FINGERPRINT_VERSION,
                        product_sha256=product_fingerprint["fingerprint"],
                        sku_sha256=sku_fingerprint["fingerprint"] if sku_fingerprint else None,
                        device_binding_sha256=digest(device))
    # A concurrent catalog update cannot silently substitute facts or a different snapshot.
    _require(repo.get(product_id, expected_snapshot_id=repo.snapshot_id, task_scope=scope) == product_result,
             "PRODUCT_QUERY_SOURCE_CHANGED", product_id)
    source_reader.read_verified(sku_ref, expected_version=SKU_VERSION)
    source_reader.read_verified(authority_ref, expected_version=authority_ref.version)
    _read_config(path, config_sha256)
    return dict(status="OK", contract_version=QUERY_VERSION, product_id=product_id, sku_id=sku_id,
                task_context=context, product=master, sku=selected, registered_sku_ids=registered_ids,
                sku_status="REGISTERED" if registered_ids else "SOURCE_SKU_IDS_MISSING", fingerprints=fingerprints,
                evidence=dict(catalog_sha256=config_sha256, repository_snapshot_id=repo.snapshot_id,
                              master_ref=product["master_ref"], sku_source_ref=config["sku_source_ref"],
                              source_scope=config["scope"]), production_authorized=False)

