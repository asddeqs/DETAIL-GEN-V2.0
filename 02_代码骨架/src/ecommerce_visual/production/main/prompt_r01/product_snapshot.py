"""Map pinned repository facts into the MAIN review snapshot."""

from ecommerce_visual.entrypoints.main_product_facts import REQUIRED_FACTS, _valid_value
from ecommerce_visual.repositories.product.repository import ProductRepository

from .registry import check, digest


def read_product(task, repository, request, evidence):
    scope = {key: task[key] for key in ("task_id", "run_id")}
    sku_id = task["sku"]
    check(type(repository) is ProductRepository
          and task["mode"] == evidence["mode"] == "SYNTHETIC_ONLY"
          and task["production_line"] == "MAIN"
          and task["image_slot_id"] == "MAIN-01"
          and task.get("sku_id", sku_id) == sku_id
          and request == dict(requested_task_id=scope["task_id"], product_id=task["product_id"],
                              product_version=task["product_version"], requested_scope="PRODUCT_FACTS",
                              production_line="MAIN"),
          "MASTER_SCOPE")
    query = dict(expected_snapshot_id=evidence["snapshot_id"], task_scope=scope)
    product = repository.get(task["product_id"], **query)
    check(product["status"] == "OK", "MASTER_UNRESOLVED")
    master = product["product"]
    source = master["master_ref"]
    check(source["version"] == task["product_version"] and source["sha256"] == evidence["source_sha256"],
          "MASTER_SOURCE_CHANGED")
    raw = master["source_payload"]
    required = (set(REQUIRED_FACTS) - {"sku_spec"}) | {"component_colors", "function"}
    facts = {field: raw.get(field) for field in sorted(required)}
    sources = [source]
    if sku_id is not None:
        sku = repository.resolve_sku(task["product_id"], sku_id, **query)
        check(sku["source"]["sha256"] == evidence.get("sku_sha256") and sku["product_master_ref"] == source,
              "MASTER_SKU_SOURCE_CHANGED")
        sources.append(sku["source"])
        facts.update(sku_spec=sku_id, size=sku["size_or_spec"], package_quantity=sku["packaging"])
    else:
        check(evidence.get("sku_sha256") is None, "MASTER_SKU_SCOPE")
    signed_facts = dict(facts)
    for field in ("id", "version"):
        if field in evidence["facts"]:
            signed_facts[field] = raw[field]
    check(all(_valid_value(field, facts[field], sku_id) for field in set(REQUIRED_FACTS) & facts.keys())
          and type(facts["component_colors"]) is dict and bool(facts["component_colors"])
          and type(facts["function"]) is str and bool(facts["function"].strip())
          and evidence["facts"] == {field: digest(value) for field, value in signed_facts.items()},
          "MASTER_UNRESOLVED")
    check(repository.get(task["product_id"], **query) == product, "MASTER_SOURCE_CHANGED")
    result = dict(scope, product_id=task["product_id"], production_line="MAIN",
                  image_slot_id=task["image_slot_id"], repository_snapshot=product["snapshot_id"],
                  source_sha256=source["sha256"], fact_sources=sources, verified_facts=facts,
                  fact_states=dict.fromkeys(facts, "VERIFIED"), unresolved_fields=[],
                  validation_status="VERIFIED_SYNTHETIC", production_status="BLOCKED")
    return dict(result, snapshot_sha256=digest(result))
