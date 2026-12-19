"""PC01 R09.5 candidate bridge from the shared product query; review scope only."""
from pathlib import Path

from ecommerce_visual.entrypoints.product_query import query_product, _read_config, _require
from ecommerce_visual.entrypoints.local_product_catalog import _ref
from ecommerce_visual.product_facts import core_r09_5 as core
from ecommerce_visual.product_facts.content_binding import make_content_binding, verify_content_binding
from ecommerce_visual.repositories.product.reader import SourceRef
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.repositories.product.sku_source import (
    APPLICABILITY_VERSION, COLOR_PROFILE, TEST_SCOPE, JsonSKUAuthoritySource, digest,
)


VERSION = "product-pc01/1-candidate"


def open_product_pc01(*, config_path, config_sha256, product_id, sku_id=None, task_context, expected_content_binding=None):
    """Return a native PC01 view and independent lookup receipt for one work order."""
    _require(task_context is not None, "PC01_CONTEXT_REQUIRED", "A work order is required")
    request = dict(config_path=config_path, config_sha256=config_sha256,
                   product_id=product_id, sku_id=sku_id, task_context=task_context)
    query = query_product(**request)
    context = query["task_context"]
    content_binding = make_content_binding(context, query["fingerprints"])
    if expected_content_binding is not None:
        verify_content_binding(expected_content_binding, content_binding)
    scope = {key: context[key] for key in ("task_id", "run_id")}
    evidence = query["evidence"]
    config, device = _read_config(Path(config_path).resolve(), config_sha256)
    descriptor = SourceRef(**config["descriptor_ref"])
    master_ref = SourceRef(**evidence["master_ref"])
    repository = ProductRepository.open(device_binding=device, descriptor_ref=descriptor)
    _require(repository.snapshot_id == evidence["repository_snapshot_id"],
             "PC01_QUERY_SNAPSHOT_CHANGED", product_id)
    master = repository.get(product_id, expected_snapshot_id=repository.snapshot_id,
                            task_scope=scope, master_ref=master_ref)["product"]
    _require(master["source_payload"] == query["product"] and master["master_ref"] == evidence["master_ref"],
             "PC01_QUERY_MASTER_CHANGED", product_id)
    fields = [core.FactField("product_id", "/product_id")]
    expected = {"product_id": product_id}
    for key in ("color", "sales_color", "visual_color"):
        if isinstance(query["product"].get(key), str):
            fields.append(core.FactField(key, "/" + key))
            expected[key] = query["product"][key]
    if sku_id is not None:
        sku_source = JsonSKUAuthoritySource.open(device_binding=device,
            source_ref=SourceRef(**config["sku_source_ref"]), authority_ref=SourceRef(**config["sku_authority_ref"]))
        record = sku_source.read_record(product_id=product_id, sku_id=sku_id, task_scope=scope)
        _require(record == query["sku"], "PC01_QUERY_SKU_CHANGED", sku_id)
        _require("color" in query["product"], "PC01_MASTER_COLOR_MISSING", product_id)
        content = {key: record[key] for key in ("product_id", "sku_id", "task_scope", "packaging", "color", "size_or_spec")}
        binding = dict(product_id=product_id, sku_id=sku_id, task_scope=scope,
                       master_ref=evidence["master_ref"], sku_source_ref=config["sku_source_ref"],
                       sku_record_sha256=digest(content), fact_profile=COLOR_PROFILE)
        root = Path(device["roots"]["PRODUCT_ROOT"])
        directory = "SKU资料/pc01-r09.5-candidate/orders/" + digest(dict(config=config_sha256, context=context))
        proof = _ref(root, directory + "/applicability-evidence.json", dict(version="R1",
            record_type="SKU_MASTER_APPLICABILITY", scope=TEST_SCOPE, binding_sha256=digest(binding),
            master_color_sha256=digest(query["product"]["color"]), sku_color_sha256=digest(record["color"])), "R1")
        applicability = _ref(root, directory + "/applicability.json", dict(version=APPLICABILITY_VERSION,
            bindings=[dict(binding, evidence_ref=proof)]), APPLICABILITY_VERSION)
        repository = ProductRepository.open(device_binding=device, descriptor_ref=descriptor,
            sku_source=sku_source, sku_master_binding_ref=SourceRef(**applicability))
        fields.extend((core.FactField("sku_id", "/sku_id", origin="SKU"),
                       core.FactField("size", "/size_or_spec", origin="SKU"),
                       core.FactField("pieces", "/packaging/pieces_per_sales_unit", "INTEGER", "SKU"),
                       core.FactField("sku_color", "/color", origin="SKU")))
        expected.update(sku_id=sku_id, size=record["size_or_spec"],
                        pieces=record["packaging"]["pieces_per_sales_unit"], sku_color=record["color"])
    view = core.ProductFactReader.open(repository=repository, device_binding=device).read(
        product_id, fields=tuple(fields), expected_snapshot_id=repository.snapshot_id,
        sku_id=sku_id, master_ref=master_ref, task_scope=scope)
    view.identity_lock.verify(product_id=product_id, sku_id=sku_id, master_ref=master_ref, task_scope=scope)
    facts = [fact.to_dict() for fact in view.facts]
    _require({fact["attribute"]: fact["authoritative_value"] for fact in facts} == expected,
             "PC01_QUERY_FACT_MISMATCH", product_id)
    _require(query_product(**request) == query, "PC01_QUERY_SOURCE_CHANGED", product_id)
    view.verify_current()
    return view, dict(version=VERSION, status="PC01_IDENTITY_MATCH", task_context=context, facts=facts,
                      content_binding=content_binding, source_digest=view.source.digest, source_mode=view.source.to_dict()["mode"],
                      public_query_snapshot=evidence["repository_snapshot_id"],
                      pc01_repository_snapshot=repository.snapshot_id, sku_status=query["sku_status"],
                      production_authorized=False)

