"""Resolve photo lookup identity through the checked product specification."""
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.product_asset_query import ProductAssetQueryError, query_product_assets
from ecommerce_visual.entrypoints.product_query import _read_config, query_product
from ecommerce_visual.entrypoints.specification_sku_compat import resolve_specification_sku
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.repository_r02 import ProductRepository
from ecommerce_visual.repositories.product.sku_source import JsonSKUAuthoritySource


PHOTO_R02_SHA256 = "e44ac13de6a732533b273b9ef836ce495fbe59c9bf5d7e710b4bce3434b26542"
PHOTO_R03_SHA256 = "9946f81c0f24588479a79913ba85056845db307da25cdd8596ad2993d0b4acc5"
PHOTO_R04_SHA256 = "082b01e00126bbe606c6362a3d7c7e7a4bdbe8960abbad741b9081f8953f963f"


def photo_catalog_for_order(catalogs, order):
    """Select a pinned successor for new orders, leaving explicit historical reads unchanged."""
    photo = catalogs.get("photo")
    sku_id = order.get("sku_id")
    if not photo or not isinstance(sku_id, str) or not sku_id:
        return catalogs
    pin = photo.get("sha256")
    if order.get("production_line") == "SKU" and pin in (PHOTO_R02_SHA256, PHOTO_R03_SHA256):
        successor_name, successor_pin = "catalog.product-assets.r04.json", PHOTO_R04_SHA256
    elif sku_id.startswith("SPEC-") and pin == PHOTO_R02_SHA256:
        # Retain the historical compatibility route for the other production lines.
        successor_name, successor_pin = "catalog.product-assets.r03.json", PHOTO_R03_SHA256
    else:
        return catalogs
    original = Path(photo["path"]).resolve()
    successor = original.with_name(successor_name)
    try:
        matches = sha256(original.read_bytes()).hexdigest() == pin and sha256(successor.read_bytes()).hexdigest() == successor_pin
    except OSError as error:
        raise ProductAssetQueryError("PRODUCT_ASSET_CATALOG_CHANGED", "Pinned material catalog is unavailable") from error
    if not matches:
        raise ProductAssetQueryError("PRODUCT_ASSET_CATALOG_CHANGED", "Compatibility catalog differs from the pinned source")
    return dict(catalogs, photo=dict(path=str(successor), sha256=successor_pin))


def query_specification_photos(*, catalogs, task_context, asset_id=None):
    """Translate a checked internal specification into the recorded photo lookup code.

    Preserve the original photo record and the use decision checked against
    the equivalent registered specification and the current order's scope.
    """
    order = task_context
    product_path, product_pin = catalogs["product"]
    photo_path, photo_pin = catalogs["photo"]
    raw = Path(photo_path).read_bytes()
    if sha256(raw).hexdigest() != photo_pin:
        raise ProductAssetQueryError("PRODUCT_ASSET_CATALOG_CHANGED", str(photo_path))
    photo_catalog = strict_json(raw)
    reference = photo_catalog.get("specification_product_catalog")
    if reference is None:
        raise ProductAssetQueryError("PRODUCT_ASSET_NO_MATCH", order["sku_id"])
    if type(reference) is not dict or set(reference) != {"relative_path", "sha256"}:
        raise ProductAssetQueryError("PRODUCT_ASSET_SPECIFICATION_SOURCE_INVALID", "Expected pinned reference catalog")
    context = {key:order[key] for key in order if key != "image_slot_id"}
    product = query_product(config_path=product_path,config_sha256=product_pin,product_id=order["product_id"],
                            sku_id=order["sku_id"],task_context=context)
    record = product["sku"]
    if record is None:
        raise ProductAssetQueryError("PRODUCT_ASSET_SPECIFICATION_SOURCE_INVALID", "Bound specification required")
    reference_path = (Path(photo_path).resolve().parent/reference["relative_path"]).resolve()
    config, device = _read_config(reference_path,reference["sha256"])
    repo = ProductRepository.open(device_binding=device,descriptor_ref=SourceRef(**config["descriptor_ref"]))
    source = JsonSKUAuthoritySource.open(device_binding=device,source_ref=SourceRef(**config["sku_source_ref"]),
                                         authority_ref=SourceRef(**config["sku_authority_ref"]))
    scope = {key:order[key] for key in ("task_id","run_id")}
    mapping = resolve_specification_sku(repo,roots=device["roots"],expected_snapshot_id=repo.snapshot_id,
        product_id=order["product_id"],specification_id=order["sku_id"],color=record["color"],size_or_spec=record["size_or_spec"],
        pieces_per_sales_unit=record["packaging"]["pieces_per_sales_unit"],sku_source=source,task_scope=scope)
    if mapping["compatibility_mode"] != "REGISTERED_CODE":
        raise ProductAssetQueryError("PRODUCT_ASSET_SPECIFICATION_SOURCE_INVALID", "Equivalent recorded photo lookup identity required")
    lookup_id = mapping["sku_id"]
    lookup_context = dict(order,sku_id=lookup_id)
    lookup = query_product_assets(catalog_path=photo_path,catalog_sha256=photo_pin,product_id=order["product_id"],
                                  sku_id=lookup_id,task_context=lookup_context,asset_id=asset_id)
    binding = dict(product_id=order["product_id"],specification_id=order["sku_id"],lookup_sku_id=lookup_id,
                   task_context=order,product_catalog_sha256=product_pin,reference_catalog_sha256=reference["sha256"],
                   reference_master_ref=mapping["master_ref"],facts=mapping["fact_check"]["facts"])
    for item in lookup["candidates"]:
        if item["product_id"] != order["product_id"] or item["sku_id"] != lookup_id:
            raise ProductAssetQueryError("PRODUCT_ASSET_SPECIFICATION_MISMATCH", item["asset_id"])
        item["specification_binding"] = binding
        item["source_use_status"] = item["use_status"]
    return dict(lookup,sku_id=order["sku_id"],task_context=order,specification_binding=binding)
