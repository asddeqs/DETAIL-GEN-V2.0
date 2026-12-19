"""MAIN product-level adapter for the preserved CORE visual review port."""
from copy import deepcopy

from .registry import check, digest
from ecommerce_visual.entrypoints.main_product_facts import _valid_value
from ecommerce_visual.product_constraints.evidence import na


def snapshot(context, product, request, style, tick):
    """Map verified MAIN facts to legacy visual fields without selecting a SKU."""
    from core_integration_r01.visual_spec_port import snapshot as legacy_snapshot

    if context["sku"] is not None:
        return legacy_snapshot(context, product, request, style, tick)

    check(context["production_line"] == "MAIN", "MAIN_ONLY")
    check(all(product.get(key) == context[key] for key in
              ("product_id", "task_id", "run_id", "production_line", "image_slot_id")),
          "PRODUCT_SCOPE")
    check(product["snapshot_sha256"] == digest({
        key: value for key, value in product.items() if key != "snapshot_sha256"
    }), "PRODUCT_DRIFT")
    check(product["validation_status"] == "VERIFIED_SYNTHETIC"
          and product["production_status"] == "BLOCKED"
          and not product["unresolved_fields"], "PRODUCT_SCOPE")

    facts = product["verified_facts"]
    check(_valid_value("sku_spec", facts.get("sku_spec"), None), "SKU_EVIDENCE")
    for field in ("structure", "materials", "color", "function"):
        check(field in facts and product["fact_states"].get(field) == "VERIFIED"
              and facts[field] not in ("", None, [], {}), "MISSING_FACT " + field)

    # The legacy port uses snapshot_sha256 as the original source reference,
    # not a digest of its boundary projection. Keep the original snapshot and
    # map only its detached visual view; the M02 facts are never overwritten.
    projection = deepcopy(product)
    inapplicable = {"status": "NOT_APPLICABLE",
                    "basis": "MAIN product-level work order has no selected sales SKU"}
    check(na(inapplicable), "FACT_BINDING")
    for field in ("size", "sku_spec", "package_quantity"):
        if facts.get(field) is None:
            projection["verified_facts"][field] = dict(inapplicable)
        else:
            check(product["fact_states"].get(field) == "VERIFIED"
                  and facts[field] not in ("", [], {}), "UNVERIFIED")

    result, ledger = legacy_snapshot(context, projection, request, style, tick)
    check(result["product_snapshot_sha256"] == product["snapshot_sha256"], "PRODUCT_DRIFT")
    return result, ledger
