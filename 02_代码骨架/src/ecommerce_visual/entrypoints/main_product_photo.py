"""Resolve a MAIN-01 order's product photograph from a checked product asset Registry."""

from hashlib import sha256
import json
from pathlib import Path

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref, query_assets
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.production.main.prompt_r01.registry import invoke
from ecommerce_visual.services.asset_registry_intake import open_asset_registry


def _require(ok, code, detail):
    if not ok:
        raise TaskError(code, detail)


def _read_ref(ref, roots):
    located = resolve_path(ref["root"], ref["relative_path"], roots)
    _require(located["target_status"] == "FILE", "PHOTO_EVIDENCE_UNAVAILABLE", ref["relative_path"])
    raw = Path(located["resolved_path"]).read_bytes()
    _require(sha256(raw).hexdigest() == ref["sha256"], "PHOTO_EVIDENCE_CHANGED", ref["relative_path"])
    return raw


def _approved_material(record, identity, sku, roots):
    if (record["usage_permission"] != "ALLOW_SCOPE" or record["status"] != "APPROVED_SCOPE"
            or not {"PRODUCT_REFERENCE", "TASK_GENERATION"} <= set(record["usage_scope"])):
        return False
    approval_refs = [ref for ref in record["source_refs"] if ref["root"] == "PROJECT_ROOT"
                     and ref["relative_path"] == record.get("approval_source")]
    _require(len(approval_refs) == 1, "PHOTO_APPROVAL_SOURCE_REQUIRED", record["asset_id"])
    approval = json.loads(_read_ref(approval_refs[0], roots))
    binding = dict(product_id=identity.product_id, sku_id=sku, production_line=identity.module,
                   image_slot_id=identity.slot, use="COMMERCIAL_LISTING_MAIN_IMAGE_MATERIAL")
    asset = dict(resource_id=record["asset_id"], version=record["version"], sha256=record["sha256"])
    return (approval.get("version") == "hx57-main-photo-commercial-approval/1"
            and approval.get("decision") == "APPROVED" and approval.get("revoked", False) is False
            and approval.get("binding") == binding and asset in approval.get("assets", []))


def query_main_product_photo(*, order, registry_file, registry_ref, device_config,
                            expected_config_sha256, expected_device_id, expected_registry_sha256):
    """Find one approved product photo. Returns reference data, never a dispatch or release."""
    identity = TaskIdentity(**order["identity"])
    sku = order["sales_sku_id"]
    _require((identity.module, identity.slot) == ("MAIN", "MAIN-01"), "PHOTO_SLOT_UNSUPPORTED", identity.slot)
    _require(type(sku) is str and sku.strip(), "PHOTO_SKU_REQUIRED", "Exact sales SKU required")
    intake = open_asset_registry(source_path=registry_file, registry_ref=registry_ref, device_config=device_config,
        expected_config_sha256=expected_config_sha256, expected_device_id=expected_device_id,
        expected_source_sha256=expected_registry_sha256)
    raw_config = Path(device_config).read_bytes()
    _require(sha256(raw_config).hexdigest() == expected_config_sha256, "PHOTO_CONFIG_CHANGED", str(device_config))
    roots = json.loads(raw_config)["roots"]
    result = query_assets(repository=intake.repository, library_id="PRODUCT_ASSET", product_id=identity.product_id,
                          sku_id=sku, asset_type="REAL_PRODUCT_PHOTO", limit=1000)
    _require(result["status"] == "OK", "PHOTO_NO_MATCH", f"{identity.product_id}/{sku}")
    _require(len(result["items"]) < 1000, "PHOTO_QUERY_INCOMPLETE", "Too many candidates for complete selection")
    candidates = []
    for item in result["items"]:
        row = item["record"]
        if not _approved_material(row, identity, sku, roots):
            continue
        source_documents = [_read_ref(ref, roots) for ref in row["source_refs"]]
        checked = inspect_asset_ref(repository=intake.repository, library_id="PRODUCT_ASSET", asset_id=row["asset_id"],
            expected_product_id=identity.product_id, expected_sku_id=sku, expected_version=row["version"],
            expected_sha256=row["sha256"], verify_sha=True)
        _require(checked["status"] == "OK" and len(checked["items"]) == 1, "PHOTO_FILE_UNVERIFIED", row["asset_id"])
        verified = checked["items"][0]
        _require(verified["integrity"]["status"] == "MATCH", "PHOTO_SHA_MISMATCH", row["asset_id"])
        square = False
        for raw in source_documents:
            try:
                doc = json.loads(raw)
            except (UnicodeError, ValueError):
                continue
            if not isinstance(doc, dict):
                continue
            canvas = doc.get("canvas_size")
            square |= (doc.get("product_id") == identity.product_id and doc.get("sku_id") == sku
                       and doc.get("output_sha256") == row["sha256"] and doc.get("photo_pixels_unchanged") is True
                       and doc.get("frame_object_id") == "mg-main-01-photo"
                       and isinstance(canvas, list) and len(canvas) == 2 and canvas[0] == canvas[1]
                       and doc.get("source_asset_id") in row.get("source_asset_ids", [])
                       and doc.get("source_sha256") == row.get("source_asset_sha256"))
        candidates.append(dict(verified, square_main_derivative=square))
    _require(candidates, "PHOTO_USE_DENIED", f"{identity.product_id}/{sku}")

    # Prefer the uniquely registered MAIN-01 square derivative of the verified original.
    ids = {item["record"]["asset_id"] for item in candidates}
    preferred = [item for item in candidates if item["square_main_derivative"]
                 and set(item["record"].get("source_asset_ids", [])) == ids - {item["record"]["asset_id"]}
                 and ids - {item["record"]["asset_id"]}
                 and all(other["record"]["sha256"] == item["record"].get("source_asset_sha256")
                         for other in candidates if other is not item)]
    _require(len(candidates) == 1 or len(preferred) == 1, "PHOTO_SELECTION_AMBIGUOUS", "Choose a verified reference")
    selected = (preferred or candidates)[0]
    row = selected["record"]
    reference = dict(asset_id=row["asset_id"], sha256=row["sha256"], role="product",
                     inherit=["structure", "appearance", "color"])
    received = invoke("M03", {"references": [reference]}, {"M02": {"evidence": {"assets": {row["asset_id"]: row["sha256"]}}}})
    _require(received["references"] == [reference], "PHOTO_REFERENCE_CHANGED", row["asset_id"])
    return dict(status="OK", identity=identity.to_dict(), sales_sku_id=sku, reference=reference,
                selected_version=row["version"], files={row["asset_id"]: selected["file"]["resolved_path"]},
                candidates=[dict(asset_id=item["record"]["asset_id"], version=item["record"]["version"],
                                 sha256=item["record"]["sha256"]) for item in candidates],
                material_authorized=True, generation_authorized=False, imagegen_calls=0)


def query_configured_main_photo(*, order, catalog_path, catalog_sha256):
    path = Path(catalog_path).resolve()
    raw = path.read_bytes()
    _require(sha256(raw).hexdigest() == catalog_sha256, "PHOTO_CATALOG_CHANGED", str(path))
    catalog = json.loads(raw)
    for field in ("registry_file", "device_config"):
        catalog[field] = (path.parent / catalog[field]).resolve()
    return query_main_product_photo(order=order, **catalog)
