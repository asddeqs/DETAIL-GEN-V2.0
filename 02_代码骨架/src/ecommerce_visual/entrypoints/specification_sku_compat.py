"""Read-only compatibility entry for internal specification and legacy SKU identities."""
from ecommerce_visual.production.candidates.sku_owner_facts import SkuOwnerFacts
from ecommerce_visual.repositories.product.reader import SourceRef
from ecommerce_visual.repositories.product.repository_r02 import ProductRepository
from ecommerce_visual.repositories.product.sku_source import require


VERSION = "specification-sku-compatibility/1-candidate"


def _identifier(value):
    return type(value) is str and bool(value.strip()) and value == value.strip()


def resolve_specification_sku(repository, *, roots, expected_snapshot_id, product_id,
                              specification_id=None, sku_id=None, color=None, size_or_spec=None,
                              pieces_per_sales_unit=None, sku_source=None, confirmation_ref=None,
                              master_ref=None, task_scope=None):
    """Translate either identity using live master and independent fact evidence.

    Registered combinations retain their existing sales code. A combination
    without one receives its portable specification ID in the compatibility
    field, without registering a new sales SKU or granting production authority.
    """
    require(type(repository) is ProductRepository, "SPECIFICATION_REPOSITORY_REQUIRED", product_id,
            "Expected the current specification repository")
    require((specification_id is None or _identifier(specification_id)) and (sku_id is None or _identifier(sku_id)),
            "SPECIFICATION_COMPAT_QUERY_INVALID", product_id, "Exact optional identity strings required")
    result = repository.list_matching_specifications(product_id, expected_snapshot_id=expected_snapshot_id,
        color=color, size_or_spec=size_or_spec, pieces_per_sales_unit=pieces_per_sales_unit,
        master_ref=master_ref, task_scope=task_scope)
    pinned_master = SourceRef(**result["master_ref"])
    product = repository.get(product_id, expected_snapshot_id=expected_snapshot_id,
                             master_ref=pinned_master, task_scope=task_scope)["product"]
    require(product is not None and product["master_ref"] == result["master_ref"],
            "SPECIFICATION_COMPAT_SOURCE_MISMATCH", product_id, "Selected product master changed")
    master_rows = product["source_payload"]["skus"]
    codes = [row.get("sku_id") for row in master_rows if row.get("sku_id") is not None]
    require(all(_identifier(code) for code in codes) and len(codes) == len(set(codes)),
            "SPECIFICATION_COMPAT_CODE_CONFLICT", product_id, "Original SKU codes must be exact and unique")
    candidates = []
    for row in result["matches"]:
        source_row = master_rows[int(row["source_pointer"].rsplit("/", 1)[-1])]
        source_code = source_row.get("sku_id")
        internal_id = row["specification_id"]
        require(internal_id not in codes or source_code == internal_id, "SPECIFICATION_COMPAT_CODE_CONFLICT",
                product_id, "Internal identity collides with another registered code")
        if specification_id is not None and internal_id != specification_id:
            continue
        if sku_id is not None and sku_id != source_code and (sku_id in codes or sku_id != internal_id):
            continue
        candidates.append((row, source_code))
    require(bool(candidates), "SPECIFICATION_COMPAT_IDENTITY_MISMATCH", product_id,
            "Requested identity and specification do not identify the same explicit combination")
    require(len(candidates) == 1, "PRODUCT_SPECIFICATION_SELECTION_AMBIGUOUS", product_id,
            "Choose a single explicit combination")
    combination, source_code = candidates[0]
    # A registered code must still pass the existing independent source check.
    # A missing code uses the independent candidate specification evidence.
    intake = SkuOwnerFacts(roots=roots, master_ref=pinned_master,
                           confirmation_ref=confirmation_ref if source_code is None else None)
    checked = intake.read_for_specification(repository, expected_snapshot_id=expected_snapshot_id,
        product_id=product_id, specification_id=combination["specification_id"], color=combination["color"],
        size_or_spec=combination["size_or_spec"], pieces_per_sales_unit=combination["pieces_per_sales_unit"],
        task_scope=task_scope, sku_source=sku_source if source_code is not None else None)
    facts = checked["facts"]
    if source_code is not None:
        legacy_record = sku_source.read_record(product_id=product_id, sku_id=source_code, task_scope=task_scope)
        require((legacy_record["color"], legacy_record["size_or_spec"], legacy_record["packaging"]["pieces_per_sales_unit"],
                 legacy_record["packaging"]["sales_unit_label"]) == (facts["color"], facts["size_or_spec"],
                 facts["pieces_per_sales_unit"], combination["display_name"]),
                "SPECIFICATION_COMPAT_FACT_CONFLICT", product_id, "Registered SKU differs from checked master facts")
        compatibility_sku_id = source_code
        mode = "REGISTERED_CODE"
    else:
        compatibility_sku_id = combination["specification_id"]
        legacy_record = dict(product_id=product_id, sku_id=compatibility_sku_id, task_scope=task_scope,
            color=facts["color"], size_or_spec=facts["size_or_spec"],
            packaging=dict(pieces_per_sales_unit=facts["pieces_per_sales_unit"], unit="piece",
                           sales_unit_label=combination["display_name"]))
        mode = "INTERNAL_ALIAS"
    return dict(version=VERSION, status="CHECKED_CANDIDATE", product_id=product_id,
                specification_id=combination["specification_id"], sku_id=compatibility_sku_id,
                compatibility_mode=mode, legacy_registry_readable=source_code is not None,
                specification=combination, legacy_sku=legacy_record, fact_check=checked,
                master_ref=result["master_ref"], snapshot_id=result["snapshot_id"],
                production_authorized=False, generation_authorized=False)
