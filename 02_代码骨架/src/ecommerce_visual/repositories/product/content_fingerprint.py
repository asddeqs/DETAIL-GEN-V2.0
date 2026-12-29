"""Portable product-content fingerprint candidate.

Uses original verified bytes and the selected SKU's stable business fields.
Device ownership, source authorization and work-order admission remain separate.
"""
from hashlib import sha256

from ecommerce_visual.repositories.product.reader import ReadEvidence, SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import SKU_VERSION, digest, require, scope

VERSION = "product-content-fingerprint/1-candidate"
_SKU_FIELDS = ("product_id", "sku_id", "task_scope", "packaging", "color", "size_or_spec")


def _source(evidence, label):
    require(type(evidence) is ReadEvidence and type(evidence.source) is SourceRef
            and type(evidence.raw) is bytes, "PRODUCT_FINGERPRINT_SOURCE_REQUIRED", label,
            "Original source evidence required")
    actual = sha256(evidence.raw).hexdigest()
    require(actual == evidence.actual_sha256 == evidence.source.sha256,
            "PRODUCT_FINGERPRINT_SOURCE_CHANGED", label, "Original bytes differ from pinned SHA256")
    value = strict_json(evidence.raw, label)
    require(value.get("version") == evidence.source.version,
            "PRODUCT_FINGERPRINT_VERSION_MISMATCH", label, "Original source version differs")
    return value, dict(version=evidence.source.version, sha256=actual)


def calculate_product_fingerprint(*, product_id, master_evidence, sku_id=None, sku_evidence=None, task_scope=None):
    """Calculate a portable fingerprint from pinned source bytes.

    The product master is hashed byte-for-byte. For a selected SKU the shared
    SKU file is verified byte-for-byte, and just the selected row's business
    fields participate in the content fingerprint, so another product's row
    can change without changing this product's identity. The full file SHA
    remains returned as evidence. A scoped SKU retains its declared scope.
    """
    require(type(product_id) is str and bool(product_id) and product_id == product_id.strip()
            and (sku_id is None or type(sku_id) is str and bool(sku_id) and sku_id == sku_id.strip()),
            "PRODUCT_FINGERPRINT_ID_INVALID", "identity", "Exact product and optional SKU identity required")
    task_scope = scope(task_scope)
    master, master_source = _source(master_evidence, "master")
    identities = [master[key] for key in ("product_id", "id") if key in master]
    require(bool(identities) and all(value == product_id for value in identities),
            "PRODUCT_FINGERPRINT_PRODUCT_MISMATCH", "master", "Master belongs to another product")
    payload = dict(version=VERSION, product_id=product_id, master=master_source, sku=None)
    sources = dict(master=master_source)
    if sku_id is None:
        require(sku_evidence is None, "PRODUCT_FINGERPRINT_SKU_SCOPE_INVALID", "sku",
                "SKU bytes require a selected SKU identity")
    else:
        data, sku_source = _source(sku_evidence, "sku")
        require(data.get("version") == SKU_VERSION and type(data.get("records")) is list
                and all(type(row) is dict for row in data["records"]),
                "PRODUCT_FINGERPRINT_SKU_SOURCE_INVALID", "sku", "Supported original SKU records required")
        matches = [row for row in data["records"] if row.get("sku_id") == sku_id]
        require(bool(matches) and all(row.get("product_id") == product_id for row in matches),
                "PRODUCT_FINGERPRINT_SKU_MISMATCH", "sku", "SKU absent or belongs to another product")
        matches = [row for row in matches if "task_scope" in row and
                   (row["task_scope"] is None or row["task_scope"] == task_scope)]
        require(len(matches) == 1 and all(key in matches[0] for key in _SKU_FIELDS),
                "PRODUCT_FINGERPRINT_SKU_CONFLICT", "sku", "Unique and complete scoped SKU required")
        row = matches[0]
        scope(row["task_scope"])
        packaging = row["packaging"]
        require(type(packaging) is dict and set(packaging) == {"pieces_per_sales_unit", "unit", "sales_unit_label"}
                and type(packaging["pieces_per_sales_unit"]) is int and packaging["pieces_per_sales_unit"] > 0
                and packaging["unit"] == "piece" and type(packaging["sales_unit_label"]) is str
                and bool(packaging["sales_unit_label"].strip()),
                "PRODUCT_FINGERPRINT_SKU_SPEC_INVALID", "sku", "Exact sales packaging required")
        for field in ("size_or_spec", "color"):
            value = row[field]
            require((type(value) is str and bool(value.strip()) and value.strip().casefold() != "unknown")
                    or (type(value) is dict and set(value) == {"status", "reason"}
                        and value["status"] == "NOT_APPLICABLE" and type(value["reason"]) is str
                        and bool(value["reason"].strip())),
                    "PRODUCT_FINGERPRINT_SKU_SPEC_INVALID", field, "Explicit registered specification required")
        master_rows = master.get("skus")
        require(type(master_rows) is list and all(type(item) is dict for item in master_rows),
                "PRODUCT_FINGERPRINT_SKU_SPEC_INVALID", "master", "Master SKU records required")
        matching_master = [item for item in master_rows if item.get("sku_id") == sku_id]
        require(len(matching_master) == 1, "PRODUCT_FINGERPRINT_SKU_CONFLICT", "master", "Unique master SKU required")
        expected = matching_master[0]
        require((expected.get("size"), expected.get("piece_count"), expected.get("display_name"), expected.get("color"))
                == (row["size_or_spec"], packaging["pieces_per_sales_unit"], packaging["sales_unit_label"], row["color"])
                and type(expected.get("piece_count")) is int,
                "PRODUCT_FINGERPRINT_SKU_SPEC_MISMATCH", "sku", "Master and SKU source facts differ")
        content = {key: row[key] for key in _SKU_FIELDS}
        payload["sku"] = dict(sku_id=sku_id, source_version=sku_source["version"],
                              record_sha256=digest(content), specification=content)
        sources["sku"] = sku_source
    return dict(version=VERSION, fingerprint=digest(payload), identity=payload, source_evidence=sources,
                scope="CONTENT_IDENTITY_ONLY")
