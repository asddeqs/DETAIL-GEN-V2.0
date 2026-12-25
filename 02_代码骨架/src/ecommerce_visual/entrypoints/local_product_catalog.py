"""Register migration product facts and bind local review orders to PC01."""

import csv
from dataclasses import asdict
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import re

from ecommerce_visual.entrypoints.main_imagegen_daily import HOST_VERSION
from ecommerce_visual.entrypoints.main_imagegen_handoff import _publish_once
from ecommerce_visual.entrypoints.main_pc01_assembly import PROFILE, read_with_local_assembly
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.repositories.product.reader import COLUMNS, DESCRIPTOR_VERSION, INDEX_PROFILE, ProductSourceReader, SourceRef, strict_json
from ecommerce_visual.repositories.product.repository import ProductRepository
from ecommerce_visual.repositories.product.sku_source import (
    APPLICABILITY_VERSION, COLOR_PROFILE, SKU_VERSION, TEST_SCOPE, JsonSKUAuthoritySource, digest,
)


CATALOG_VERSION = "migration-product-catalog/1-local-review"


def _require(ok, code, detail):
    if not ok:
        raise TaskError(code, detail)


def _load(path):
    return json.loads(Path(path).read_bytes())


def _write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _publish_once(path, raw)
    except TaskError as error:
        raise TaskError("CATALOG_VERSION_CONFLICT", str(path)) from error
    return sha256(raw).hexdigest()


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _ref(root, relative, value, version):
    return asdict(SourceRef("PRODUCT_ROOT", relative, _write(root / relative, _json_bytes(value)), version))


def register_migration_catalog(*, original, original_sha256, root, config_path):
    """Import actual migration values; the generated evidence is only local test authority."""
    original, root, config_path = Path(original), Path(root).resolve(), Path(config_path).resolve()
    raw = original.read_bytes()
    _require(sha256(raw).hexdigest() == original_sha256, "MIGRATION_SOURCE_CHANGED", str(original))
    source = json.loads(raw)
    product_id = source["product_id"]
    _require(isinstance(product_id, str) and product_id.isascii() and product_id.isalnum(),
             "PRODUCT_ID_INVALID", "Expected a portable product ID")
    rows = source["skus"]
    _require(isinstance(rows, list) and rows, "SKU_FIELDS_INCOMPLETE", product_id)
    ids = [row["sku_id"] for row in rows]
    _require(all(isinstance(i, str) and i.strip() for i in ids) and len(set(ids)) == len(ids),
             "SKU_CONFLICT", product_id)
    colors = {row["color"] for row in rows}
    _require(len(colors) == 1 and all(isinstance(c, str) and c.strip() for c in colors),
             "SKU_MASTER_FACT_UNVERIFIED", "Common color must be explicit in all source rows")
    color = next(iter(colors))
    _require(source.get("color", color) == color, "SKU_MASTER_FACT_CONFLICT", product_id)
    for row in rows:
        _require(type(row["piece_count"]) is int and row["piece_count"] > 0
                 and all(isinstance(row[k], str) and row[k].strip() for k in ("size", "display_name")),
                 "SKU_FIELDS_INCOMPLETE", row["sku_id"])

    master = dict(source, version=CATALOG_VERSION, color=color)
    master_ref = _ref(root, f"商品主档/{product_id}.local-r01.json", master, CATALOG_VERSION)
    records = []
    for index, row in enumerate(rows):
        content = dict(product_id=product_id, sku_id=row["sku_id"], task_scope=None,
                       packaging=dict(pieces_per_sales_unit=row["piece_count"], unit="piece",
                                      sales_unit_label=row["display_name"]),
                       color=row["color"], size_or_spec=row["size"])
        review = _ref(root, f"SKU资料/local-r01/ownership-{index}.json", dict(
            version="R1", record_type="SKU_OWNERSHIP", scope=TEST_SCOPE, record_sha256=digest(content)), "R1")
        records.append(dict(content, field_sources={k: f"/records/{index}/{k}" for k in content},
                            ownership_review_ref=review))
    sku_ref = _ref(root, "SKU资料/local-r01/skus.json", dict(version=SKU_VERSION, records=records), SKU_VERSION)
    authority_ref = _ref(root, "SKU资料/local-r01/authority.json", dict(
        version="R1", record_type="SKU_SOURCE", scope=TEST_SCOPE, source_ref=sku_ref), "R1")
    csv_output = StringIO(newline="")
    writer = csv.writer(csv_output)
    writer.writerow(COLUMNS)
    writer.writerow([master_ref["relative_path"], product_id, source["working_name"], "LOCAL_REVIEW_ONLY",
                     master_ref["sha256"], "Migration source for local test", master_ref["relative_path"]])
    index_ref = asdict(SourceRef("PRODUCT_ROOT", "index.local-r01.csv",
        _write(root / "index.local-r01.csv", csv_output.getvalue().encode("utf-8")), CATALOG_VERSION))
    descriptor_ref = _ref(root, "descriptor.local-r01.json", dict(version=DESCRIPTOR_VERSION,
        index_profile=INDEX_PROFILE, master_profile="product-master-product-id/1.0.0", index=index_ref,
        masters=[dict(index_relative_path=master_ref["relative_path"], source=master_ref)]), DESCRIPTOR_VERSION)
    _ref(root, "migration-provenance.local-r01.json", dict(version="R1", source_sha256=original_sha256,
        product_id=product_id, sku_count=len(records), source_formal_release=source.get("formal_release"),
        mapping="Master color copied verbatim from identical SKU color descriptions; no missing facts added",
        scope=TEST_SCOPE), "R1")
    config = dict(version=CATALOG_VERSION, device_id="company-local-migration-r01", scope=TEST_SCOPE,
        roots={"PRODUCT_ROOT": os.path.relpath(root, config_path.parent).replace(os.sep, "/")},
        descriptor_ref=descriptor_ref, sku_source_ref=sku_ref, sku_authority_ref=authority_ref)
    config_sha = _write(config_path, _json_bytes(config))
    return dict(product_id=product_id, sku_ids=ids, config_sha256=config_sha, scope=TEST_SCOPE)


def append_migration_product(*, original, original_sha256, base_config, base_config_sha256,
                             config_path, revision):
    """Publish an additive catalog snapshot while retaining each previous master and SKU source."""
    base_config, config_path = Path(base_config).resolve(), Path(config_path).resolve()
    _require(base_config != config_path and re.fullmatch(r"r(?:0[2-9]|[1-9][0-9]+)", revision),
             "CATALOG_REVISION_INVALID", "Use a separate new version and configuration file")
    config_bytes = base_config.read_bytes()
    _require(sha256(config_bytes).hexdigest() == base_config_sha256, "CATALOG_CONFIG_CHANGED", str(base_config))
    base = strict_json(config_bytes)
    _require(base["version"] == CATALOG_VERSION and base["scope"] == TEST_SCOPE
             and base.get("catalog_revision", "r01") != revision,
             "CATALOG_SCOPE_INVALID", "New local catalog snapshot required")
    root = (base_config.parent / base["roots"]["PRODUCT_ROOT"]).resolve()
    device = dict(device_id=base["device_id"], scope=TEST_SCOPE, roots={"PRODUCT_ROOT": str(root)})
    reader = ProductSourceReader(roots=device["roots"])
    descriptor_ref = SourceRef(**base["descriptor_ref"])
    descriptor = reader.load_descriptor(descriptor_ref)
    index = reader.inspect_index(descriptor)
    repo = ProductRepository.open(device_binding=device, descriptor_ref=descriptor_ref)
    old_rows = [list(row) for row in index.rows]
    old_ids = [row[1] for row in old_rows]
    _require(len(old_ids) == len(set(old_ids)), "CATALOG_PRODUCT_CONFLICT", "Existing product IDs must be unique")
    for product_id in old_ids:
        _require(repo.get(product_id, expected_snapshot_id=repo.snapshot_id)["status"] == "OK",
                 "CATALOG_MASTER_UNVERIFIED", product_id)
    sku_ref = SourceRef(**base["sku_source_ref"])
    authority_ref = SourceRef(**base["sku_authority_ref"])
    sku_reader = JsonSKUAuthoritySource.open(device_binding=device, source_ref=sku_ref, authority_ref=authority_ref)
    sku_data = strict_json(reader.read_verified(sku_ref, expected_version=SKU_VERSION).raw)
    records = sku_data["records"]
    sku_ids = [row["sku_id"] for row in records]
    _require(len(sku_ids) == len(set(sku_ids)), "SKU_CONFLICT", "Existing SKU IDs must be unique")
    for row in records:
        _require(row["product_id"] in old_ids, "SKU_PRODUCT_MISMATCH", row["sku_id"])
        sku_reader.read_record(product_id=row["product_id"], sku_id=row["sku_id"], task_scope=row["task_scope"])

    raw = Path(original).read_bytes()
    _require(sha256(raw).hexdigest() == original_sha256, "MIGRATION_SOURCE_CHANGED", str(original))
    source = strict_json(raw)
    product_id = source["product_id"]
    _require(type(product_id) is str and product_id.isascii() and product_id.isalnum(),
             "PRODUCT_ID_INVALID", "Expected a portable product ID")
    _require(product_id not in old_ids, "CATALOG_PRODUCT_CONFLICT", product_id)
    new_rows = source.get("skus", [])
    _require(type(new_rows) is list, "SKU_FIELDS_INCOMPLETE", product_id)
    new_ids = [row["sku_id"] for row in new_rows]
    _require(all(type(i) is str and i.strip() for i in new_ids) and len(set(new_ids)) == len(new_ids)
             and not set(new_ids).intersection(sku_ids), "SKU_CONFLICT", product_id)
    for row in new_rows:
        _require(type(row["piece_count"]) is int and row["piece_count"] > 0
                 and all(type(row[k]) is str and row[k].strip() for k in ("size", "display_name", "color")),
                 "SKU_FIELDS_INCOMPLETE", row["sku_id"])
    # A product without explicit sales IDs retains its source size/package facts in the master.
    # No SKU record can be minted from a size/package combination alone.
    master = dict(source, version=CATALOG_VERSION)
    colors = {row["color"] for row in new_rows}
    if colors and len(colors) == 1:
        color = next(iter(colors))
        _require(source.get("color", color) == color, "SKU_MASTER_FACT_CONFLICT", product_id)
        master["color"] = color
    generation = f"local-{revision}"
    master_ref = _ref(root, f"商品主档/{product_id}.{generation}.json", master, CATALOG_VERSION)
    new_records = list(records)
    for row in new_rows:
        number = len(new_records)
        content = dict(product_id=product_id, sku_id=row["sku_id"], task_scope=None,
                       packaging=dict(pieces_per_sales_unit=row["piece_count"], unit="piece", sales_unit_label=row["display_name"]),
                       color=row["color"], size_or_spec=row["size"])
        review = _ref(root, f"SKU资料/{generation}/{product_id}/ownership-{number}.json", dict(
            version="R1", record_type="SKU_OWNERSHIP", scope=TEST_SCOPE, record_sha256=digest(content)), "R1")
        new_records.append(dict(content, field_sources={key: f"/records/{number}/{key}" for key in content},
                                ownership_review_ref=review))
    new_sku_ref, new_authority_ref = base["sku_source_ref"], base["sku_authority_ref"]
    if new_rows:
        new_sku_ref = _ref(root, f"SKU资料/{generation}/skus.json", dict(version=SKU_VERSION, records=new_records), SKU_VERSION)
        new_authority_ref = _ref(root, f"SKU资料/{generation}/authority.json", dict(
            version="R1", record_type="SKU_SOURCE", scope=TEST_SCOPE, source_ref=new_sku_ref), "R1")
    writer_buffer = StringIO(newline="")
    writer = csv.writer(writer_buffer)
    writer.writerow(COLUMNS)
    writer.writerows(old_rows)
    writer.writerow([master_ref["relative_path"], product_id, source.get("working_name") or source.get("formal_product_name")
                     or product_id, "LOCAL_REVIEW_ONLY", master_ref["sha256"], "Migration source for local test", master_ref["relative_path"]])
    index_name = f"index.{generation}.csv"
    new_index_ref = asdict(SourceRef("PRODUCT_ROOT", index_name,
        _write(root / index_name, writer_buffer.getvalue().encode("utf-8")), CATALOG_VERSION))
    new_descriptor_ref = _ref(root, f"descriptor.{generation}.json", dict(version=DESCRIPTOR_VERSION,
        index_profile=INDEX_PROFILE, master_profile=descriptor.master_profile, index=new_index_ref,
        masters=[dict(index_relative_path=path, source=asdict(ref)) for path, ref in descriptor.masters]
                + [dict(index_relative_path=master_ref["relative_path"], source=master_ref)]), DESCRIPTOR_VERSION)
    _ref(root, f"migration-provenance.{generation}.json", dict(version="R1", base_config_sha256=base_config_sha256,
        product_id=product_id, source_sha256=original_sha256, source_formal_release=source.get("formal_release"),
        registered_sku_ids=new_ids, sku_status="REGISTERED" if new_ids else "SOURCE_SKU_IDS_MISSING", scope=TEST_SCOPE), "R1")
    successor = dict(base, catalog_revision=revision, descriptor_ref=new_descriptor_ref, sku_source_ref=new_sku_ref,
        sku_authority_ref=new_authority_ref, roots={"PRODUCT_ROOT": os.path.relpath(root, config_path.parent).replace(os.sep, "/")})
    # Validate the newly published files before publishing their configuration pointer.
    successor_repo = ProductRepository.open(device_binding=device, descriptor_ref=SourceRef(**new_descriptor_ref))
    for key in [*old_ids, product_id]:
        _require(successor_repo.get(key, expected_snapshot_id=successor_repo.snapshot_id)["status"] == "OK",
                 "CATALOG_MASTER_UNVERIFIED", key)
    successor_sku = JsonSKUAuthoritySource.open(device_binding=device, source_ref=SourceRef(**new_sku_ref),
                                               authority_ref=SourceRef(**new_authority_ref))
    for row in new_records:
        successor_sku.read_record(product_id=row["product_id"], sku_id=row["sku_id"], task_scope=row["task_scope"])
    config_pin = _write(config_path, _json_bytes(successor))
    return dict(product_ids=[*old_ids, product_id], new_product_id=product_id, existing_sku_count=len(records),
                new_sku_ids=new_ids, sku_status="REGISTERED" if new_ids else "SOURCE_SKU_IDS_MISSING",
                config_sha256=config_pin, scope=TEST_SCOPE)


def register_existing_product_skus(*, registration_path, registration_sha256, base_config,
                                   base_config_sha256, config_path, revision):
    """Register explicitly confirmed SKUs for an existing product in a new catalog revision."""
    base_config, config_path = Path(base_config).resolve(), Path(config_path).resolve()
    _require(base_config != config_path and re.fullmatch(r"r(?:0[2-9]|[1-9][0-9]+)", revision),
             "CATALOG_REVISION_INVALID", "Use a separate successor configuration")
    base_raw = base_config.read_bytes()
    _require(sha256(base_raw).hexdigest() == base_config_sha256, "CATALOG_CONFIG_CHANGED", str(base_config))
    base = strict_json(base_raw)
    _require(base["version"] == CATALOG_VERSION and base["scope"] == TEST_SCOPE
             and base.get("catalog_revision", "r01") != revision,
             "CATALOG_SCOPE_INVALID", "Existing local catalog and new revision required")
    root = (base_config.parent / base["roots"]["PRODUCT_ROOT"]).resolve()
    device = dict(device_id=base["device_id"], scope=TEST_SCOPE, roots={"PRODUCT_ROOT": str(root)})
    reader = ProductSourceReader(roots=device["roots"])
    descriptor_ref = SourceRef(**base["descriptor_ref"])
    descriptor = reader.load_descriptor(descriptor_ref)
    index = reader.inspect_index(descriptor)
    repository = ProductRepository.open(device_binding=device, descriptor_ref=descriptor_ref)

    registration_path = Path(registration_path).resolve()
    registration_raw = registration_path.read_bytes()
    _require(sha256(registration_raw).hexdigest() == registration_sha256,
             "MIGRATION_SOURCE_CHANGED", str(registration_path))
    registration = strict_json(registration_raw)
    _require(registration.get("version") == "sku-registration/1-candidate"
             and registration.get("decision") == "REGISTER_SKU_IDENTIFIERS"
             and type(registration.get("skus")) is list and bool(registration["skus"]),
             "SKU_FIELDS_INCOMPLETE", "Explicit SKU registration required")
    product_id = registration["product_id"]
    _require(type(product_id) is str and product_id.isascii() and product_id.isalnum(),
             "PRODUCT_ID_INVALID", "Expected a portable product ID")
    result = repository.get(product_id, expected_snapshot_id=repository.snapshot_id)
    _require(result["status"] == "OK", "PRODUCT_NOT_FOUND", product_id)
    product = result["product"]
    _require(product["master_ref"] == registration["base_master_ref"],
             "SKU_MASTER_FACT_CONFLICT", product_id)
    master = dict(product["source_payload"])

    sku_ref, authority_ref = SourceRef(**base["sku_source_ref"]), SourceRef(**base["sku_authority_ref"])
    sku_reader = JsonSKUAuthoritySource.open(device_binding=device, source_ref=sku_ref, authority_ref=authority_ref)
    original_records = strict_json(reader.read_verified(sku_ref, expected_version=SKU_VERSION).raw)["records"]
    existing_ids = [row["sku_id"] for row in original_records]
    new_rows = registration["skus"]
    row_fields = {"sku_id", "size", "piece_count", "display_name", "color"}
    _require(all(type(row) is dict and set(row) == row_fields for row in new_rows),
             "SKU_FIELDS_INCOMPLETE", product_id)
    new_ids = [row["sku_id"] for row in new_rows]
    existing_master_rows = master.get("skus", [])
    _require(type(existing_master_rows) is list and
             all(type(row) is dict and type(row.get("sku_id")) is str for row in existing_master_rows),
             "SKU_FIELDS_INCOMPLETE", product_id)
    existing_master_ids = [row["sku_id"] for row in existing_master_rows]
    _require(all(type(key) is str and key.strip() and key == key.strip() for key in new_ids)
             and len(set(new_ids)) == len(new_ids) and len(set(existing_ids)) == len(existing_ids)
             and len(set(existing_master_ids)) == len(existing_master_ids)
             and not (set(existing_ids) | set(existing_master_ids)).intersection(new_ids),
             "SKU_CONFLICT", product_id)
    sizes = master.get("sizes", [])
    packs = {pack["quantity"]: pack["name"] for pack in master.get("packs", [])}
    color = master.get("color", master.get("sales_color"))
    from ecommerce_visual.product_facts.sales_unit import declared_sales_unit_count
    for row in new_rows:
        _require(row["size"] in sizes and type(row["piece_count"]) is int
                 and row["piece_count"] in packs and type(color) is str and bool(color.strip())
                 and row["color"] == color
                 and declared_sales_unit_count(row["display_name"], row["size"]) == row["piece_count"],
                 "SKU_MASTER_FACT_CONFLICT", row.get("sku_id"))
    for row in original_records:
        sku_reader.read_record(product_id=row["product_id"], sku_id=row["sku_id"], task_scope=row["task_scope"])
    master["color"] = color
    master["skus"] = existing_master_rows + new_rows

    generation = f"local-{revision}"
    master_ref = _ref(root, f"商品主档/{product_id}.{generation}.json", master, CATALOG_VERSION)
    records = list(original_records)
    for row in new_rows:
        number = len(records)
        content = dict(product_id=product_id, sku_id=row["sku_id"], task_scope=None,
                       packaging=dict(pieces_per_sales_unit=row["piece_count"], unit="piece",
                                      sales_unit_label=row["display_name"]),
                       color=row["color"], size_or_spec=row["size"])
        review = _ref(root, f"SKU资料/{generation}/{product_id}/ownership-{number}.json",
                      dict(version="R1", record_type="SKU_OWNERSHIP", scope=TEST_SCOPE,
                           record_sha256=digest(content)), "R1")
        records.append(dict(content, field_sources={key: f"/records/{number}/{key}" for key in content},
                            ownership_review_ref=review))
    new_sku_source = _ref(root, f"SKU资料/{generation}/skus.json",
                          dict(version=SKU_VERSION, records=records), SKU_VERSION)
    new_sku_authority = _ref(root, f"SKU资料/{generation}/authority.json",
                             dict(version="R1", record_type="SKU_SOURCE", scope=TEST_SCOPE,
                                  source_ref=new_sku_source), "R1")

    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(COLUMNS)
    for old_row in index.rows:
        row = list(old_row)
        if row[1] == product_id:
            row[0] = row[6] = master_ref["relative_path"]
            row[4] = master_ref["sha256"]
            row[5] = "User-confirmed SKU registration; local review scope"
        writer.writerow(row)
    index_name = f"index.{generation}.csv"
    index_ref = asdict(SourceRef("PRODUCT_ROOT", index_name,
        _write(root / index_name, buffer.getvalue().encode("utf-8")), CATALOG_VERSION))
    masters = [
        dict(index_relative_path=master_ref["relative_path"], source=master_ref)
        if asdict(ref) == product["master_ref"] else dict(index_relative_path=path, source=asdict(ref))
        for path, ref in descriptor.masters
    ]
    successor_descriptor = _ref(root, f"descriptor.{generation}.json",
        dict(version=DESCRIPTOR_VERSION, index_profile=INDEX_PROFILE, master_profile=descriptor.master_profile,
             index=index_ref, masters=masters), DESCRIPTOR_VERSION)
    _ref(root, f"migration-provenance.{generation}.json",
         dict(version="R1", base_config_sha256=base_config_sha256, product_id=product_id,
              base_master_ref=product["master_ref"], registration_sha256=registration_sha256,
              registered_sku_ids=new_ids, sku_status="REGISTERED", scope=TEST_SCOPE), "R1")

    successor = dict(base, catalog_revision=revision, descriptor_ref=successor_descriptor,
                     sku_source_ref=new_sku_source, sku_authority_ref=new_sku_authority,
                     roots={"PRODUCT_ROOT": os.path.relpath(root, config_path.parent).replace(os.sep, "/")})
    successor_repo = ProductRepository.open(device_binding=device, descriptor_ref=SourceRef(**successor_descriptor))
    for row in index.rows:
        _require(successor_repo.get(row[1], expected_snapshot_id=successor_repo.snapshot_id)["status"] == "OK",
                 "CATALOG_MASTER_UNVERIFIED", row[1])
    successor_sku = JsonSKUAuthoritySource.open(device_binding=device, source_ref=SourceRef(**new_sku_source),
                                                authority_ref=SourceRef(**new_sku_authority))
    for row in records:
        successor_sku.read_record(product_id=row["product_id"], sku_id=row["sku_id"], task_scope=row["task_scope"])
    _require(base_config.read_bytes() == base_raw and registration_path.read_bytes() == registration_raw,
             "CATALOG_CONFIG_CHANGED", "Registration or baseline changed during publication")
    from ecommerce_visual.product_constraints.legacy_review_compat import issue_registered_fact_confirmation
    registration_copy = f"SKU资料/{generation}/{product_id}/registration-evidence.json"
    registration_ref = SourceRef("PRODUCT_ROOT", registration_copy,
        _write(root / registration_copy, registration_raw), "sku-registration/1-candidate")
    confirmation = issue_registered_fact_confirmation(device_binding=device, registration_ref=registration_ref,
        master_ref=SourceRef(**master_ref), sku_source_ref=SourceRef(**new_sku_source))
    successor["registered_fact_confirmations"] = dict(base.get("registered_fact_confirmations", {}),
        **{product_id: asdict(confirmation)})
    config_pin = _write(config_path, _json_bytes(successor))
    return dict(product_id=product_id, registered_sku_ids=new_ids, config_sha256=config_pin,
                sku_status="REGISTERED", scope=TEST_SCOPE, production_authorized=False)


def bind_local_order(*, config_path, config_sha256, order, host_path):
    """Look up an independently supplied order, then publish its PC01 test host binding."""
    config_path = Path(config_path).resolve()
    raw = config_path.read_bytes()
    _require(sha256(raw).hexdigest() == config_sha256, "CATALOG_CONFIG_CHANGED", str(config_path))
    config = json.loads(raw)
    _require(config["version"] == CATALOG_VERSION and config["scope"] == TEST_SCOPE,
             "CATALOG_SCOPE_INVALID", "Local migration catalog required")
    root = (config_path.parent / config["roots"]["PRODUCT_ROOT"]).resolve()
    device = dict(device_id=config["device_id"], scope=TEST_SCOPE, roots={"PRODUCT_ROOT": str(root)})
    identity = TaskIdentity(**order["identity"])
    sku = order["sales_sku_id"]
    _require(identity.module == "MAIN", "MAIN_IMAGEGEN_SLOT_INVALID", "MAIN order required")
    scope = dict(task_id=identity.task_id, run_id=identity.run_id)
    repo = ProductRepository.open(device_binding=device, descriptor_ref=SourceRef(**config["descriptor_ref"]))
    result = repo.get(identity.product_id, expected_snapshot_id=repo.snapshot_id, task_scope=scope)
    _require(result["status"] == "OK", "PRODUCT_NOT_FOUND", identity.product_id)
    product = result["product"]
    source = JsonSKUAuthoritySource.open(device_binding=device, source_ref=SourceRef(**config["sku_source_ref"]),
                                          authority_ref=SourceRef(**config["sku_authority_ref"]))
    record = source.read_record(product_id=identity.product_id, sku_id=sku, task_scope=scope)
    master_rows = [row for row in product["source_payload"]["skus"] if row["sku_id"] == sku]
    _require(len(master_rows) == 1, "SKU_MASTER_FACT_CONFLICT", sku)
    row = master_rows[0]
    _require((row["size"], row["piece_count"], row["display_name"], row["color"]) ==
             (record["size_or_spec"], record["packaging"]["pieces_per_sales_unit"],
              record["packaging"]["sales_unit_label"], record["color"]), "SKU_MASTER_FACT_CONFLICT", sku)
    content = {k: record[k] for k in ("product_id", "sku_id", "task_scope", "packaging", "color", "size_or_spec")}
    binding = dict(product_id=identity.product_id, sku_id=sku, task_scope=scope, master_ref=product["master_ref"],
                   sku_source_ref=config["sku_source_ref"], sku_record_sha256=digest(content), fact_profile=COLOR_PROFILE)
    revision = config.get("catalog_revision", "r01")
    _require(type(revision) is str and re.fullmatch(r"r[0-9]+", revision), "CATALOG_REVISION_INVALID", str(revision))
    directory = f"SKU资料/local-{revision}/orders/" + digest(scope)
    evidence_ref = _ref(root, directory + "/applicability-evidence.json", dict(version="R1",
        record_type="SKU_MASTER_APPLICABILITY", scope=TEST_SCOPE, binding_sha256=digest(binding),
        master_color_sha256=digest(product["source_payload"]["color"]), sku_color_sha256=digest(record["color"])), "R1")
    applicability = _ref(root, directory + "/applicability.json", dict(version=APPLICABILITY_VERSION,
        bindings=[dict(binding, evidence_ref=evidence_ref)]), APPLICABILITY_VERSION)
    host = dict(version=HOST_VERSION, pc01_assembly=PROFILE, device_binding=device,
                descriptor_ref=config["descriptor_ref"], sku_source_ref=config["sku_source_ref"],
                sku_authority_ref=config["sku_authority_ref"], sku_master_binding_ref=applicability,
                order=dict(identity=identity.to_dict(), sales_sku_id=sku, master_ref=product["master_ref"]))
    facts = read_with_local_assembly(host)
    host_sha256 = _write(Path(host_path), _json_bytes(host))
    return dict(facts, host_sha256=host_sha256, identity=identity.to_dict(), production_authorized=False)
