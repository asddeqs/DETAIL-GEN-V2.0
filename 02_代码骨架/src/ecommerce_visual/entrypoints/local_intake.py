"""Initialize a local workspace and register a three-line Codex intake."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

from PIL import Image

from ecommerce_visual.entrypoints.codex_work_orders import create_codex_work_order
from ecommerce_visual.entrypoints.local_product_catalog import _write, register_migration_catalog
from ecommerce_visual.entrypoints.product_asset_query import query_product_assets
from ecommerce_visual.execution.image_generation.recovery import _exclusive_run
from ecommerce_visual.models.asset.asset_model import SCHEMA_VERSION
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


ROOTS = ("PROJECT_ROOT", "RESOURCE_ROOT", "PRODUCT_ROOT", "TEMPLATE_ROOT", "RULE_ROOT",
         "WORKSPACE_ROOT", "OUTPUT_ROOT", "LOG_ROOT", "CACHE_ROOT")
SKU_FIELDS = ("color", "size", "piece_count")
FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}


def initialize(workspace):
    """Create only the local directories needed by registration and its readers."""
    root = Path(workspace).resolve()
    locations = {
        "PROJECT_ROOT": root,
        "RESOURCE_ROOT": root / "photos",
        "PRODUCT_ROOT": root / "products",
    }
    for name in ROOTS:
        locations.setdefault(name, root / name.lower())
        locations[name].mkdir(parents=True, exist_ok=True)
    device = dict(device_id="codex-local-intake", roots={name: str(path) for name, path in locations.items()})
    device_path = root / ("device-" + digest(device) + ".json")
    pin = _write(device_path, canonical(device))
    return root, dict(path=str(device_path), sha256=pin)


def _reference(path, payload):
    return dict(path=str(path), sha256=_write(path, canonical(payload)))


def _replace_current(path, record):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(canonical(record))
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def _text(value, name):
    if type(value) is not str or not value.strip():
        raise TaskError("LOCAL_INTAKE_FIELD_INVALID", name)
    return value.strip()


def _still_suffix(image):
    if image.format == "MPO" and image.n_frames == 2 and image.mode == "RGB":
        # An iPhone HDR JPEG can carry a grayscale gain map alongside the primary.
        width, height = image.size
        image.seek(1)
        gain = (image.mode == "L" and image.width <= width and image.height <= height
                and b"urn:com:apple:photo:2020:aux:hdrgainmap" in image.info.get("xmp", b""))
        image.seek(0)
        if gain:
            image.load()
            return ".jpg"
    if getattr(image, "n_frames", 1) != 1 or image.format not in FORMATS:
        raise ValueError("Expected a still image")
    image.verify()
    return FORMATS[image.format]


def _register_photos(root, product_id, paths, device):
    rows = {}
    for path in paths:
        source = Path(path)
        raw = source.read_bytes()
        try:
            with Image.open(BytesIO(raw), formats=list(FORMATS)) as image:
                suffix = _still_suffix(image)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise TaskError("LOCAL_INTAKE_PHOTO_INVALID", str(source)) from error
        pin = sha256(raw).hexdigest()
        relative = f"{product_id}/{pin}{suffix}"
        destination = root / "photos" / relative
        _write(destination, raw)
        created = datetime.fromtimestamp(destination.stat().st_mtime, timezone.utc).isoformat()
        rows[pin] = dict(asset_id=f"{product_id}-PHOTO-{pin}", asset_name=f"{product_id} {pin[:12]}",
            asset_type="REAL_PRODUCT_PHOTO", category="PRODUCT_ASSET", relative_path=relative,
            resource_root="RESOURCE_ROOT", sha256=pin, product_id=product_id, sku_id=None,
            version="R01", source="USER_PROVIDED", provenance="Submitted as a product photo in local intake",
            status="REFERENCE_ONLY", evidence_level="USER_PROVIDED_REFERENCE", usage_permission="REVIEW_REQUIRED",
            usage_scope=[], usage_restrictions=["Local intake reference pending scope review"],
            created_at=created, source_refs=[])
    if not rows:
        return None, []
    assets = [rows[key] for key in sorted(rows)]
    folder = root / "products" / product_id
    registry = dict(schema_version=SCHEMA_VERSION, registry_id=f"{product_id}-LOCAL-PHOTO",
                    created_at=assets[0]["created_at"], assets=assets)
    registry_path = folder / ("photos-" + digest(registry) + ".json")
    registry_pin = _write(registry_path, canonical(registry))
    catalog = dict(registry_file=registry_path.name,
        registry_ref=dict(root="PROJECT_ROOT", relative_path=registry_path.relative_to(root).as_posix()),
        device_config=device["path"], expected_device_id="codex-local-intake",
        expected_config_sha256=device["sha256"], expected_registry_sha256=registry_pin)
    ref = _reference(folder / ("photo-catalog-" + digest(catalog) + ".json"), catalog)
    checked = query_product_assets(catalog_path=ref["path"], catalog_sha256=ref["sha256"], product_id=product_id)
    return ref, checked["candidates"]


def register_intake(request, workspace):
    """Merge submissions into one intake, then bind the native order once SKU facts exist."""
    if type(request) is not dict or set(request) - {"product_id", "intent_id", "product_name", "photos", "sku", "presentation", "sku_sample_sha256"}:
        raise TaskError("LOCAL_INTAKE_REQUEST_INVALID", "Expected product_id, optional product_name, intent_id, photos and sku")
    product_id = _text(request.get("product_id"), "product_id")
    if not re.fullmatch(r"[A-Za-z0-9]{1,48}", product_id):
        raise TaskError("LOCAL_INTAKE_FIELD_INVALID", "product_id must use 1–48 ASCII letters or digits")
    intent_id = _text(request.get("intent_id", product_id), "intent_id")
    supplied = request.get("sku", {})
    if type(supplied) is not dict or set(supplied) - {*SKU_FIELDS, "size_or_spec", "sku_id", "display_name"}:
        raise TaskError("LOCAL_INTAKE_FIELD_INVALID", "sku")
    supplied = dict(supplied)
    if "size_or_spec" in supplied:
        specification = _text(supplied.pop("size_or_spec"), "sku.size_or_spec")
        if "size" in supplied and _text(supplied["size"], "sku.size") != specification:
            raise TaskError("LOCAL_INTAKE_FIELD_INVALID", "sku.size and sku.size_or_spec differ")
        supplied["size"] = specification
    paths = request.get("photos", [])
    if type(paths) is not list:
        raise TaskError("LOCAL_INTAKE_FIELD_INVALID", "photos")
    root, device = initialize(workspace)
    intake_key = digest(dict(product_id=product_id, intent_id=intent_id))
    folder = root / "workspace_root" / intake_key[:32]
    with _exclusive_run(folder):
        latest_path = folder / "current.json"
        previous = strict_json(latest_path.read_bytes()) if latest_path.exists() else {}
        presentation = request.get("presentation", previous.get("presentation", "product_only"))
        if presentation not in ("product_only", "worn"):
            raise TaskError("LOCAL_INTAKE_FIELD_INVALID", "presentation")
        sku = dict(previous.get("sku_input", {}))
        for key, value in supplied.items():
            if key == "piece_count":
                if type(value) is not int or value < 1:
                    raise TaskError("LOCAL_INTAKE_FIELD_INVALID", "sku.piece_count")
                sku[key] = value
            else:
                sku[key] = _text(value, "sku." + key)
        name = _text(request.get("product_name", previous.get("product_name", product_id)), "product_name")
        if previous.get("order") and (sku != previous["sku_input"] or name != previous["product_name"]):
            raise TaskError("LOCAL_INTAKE_FACTS_ALREADY_BOUND", "Order already bound to product and SKU facts; use a new intent to change them")
        saved = []
        for item in previous.get("photos", []):
            path = Path(item["file_path"])
            if sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                raise TaskError("LOCAL_INTAKE_PHOTO_CHANGED", str(path))
            saved.append(str(path))
        photo_catalog, photos = _register_photos(root, product_id,
            saved + [_text(path, "photos") for path in paths], device)
        missing = [field for field in SKU_FIELDS if field not in sku]
        blockers = [dict(kind="SPECIFICATION", line="SKU", field=field) for field in missing]
        if not photos:
            blockers.append(dict(kind="PHOTO_REQUIRED", slots=["MAIN-01", "CAR-01", "CAR-02", "CAR-03", "CAR-04", "SKU"]))
        else:
            blockers.append(dict(kind="PHOTO_USE_REVIEW_REQUIRED", asset_ids=[item["asset_id"] for item in photos]))
        product_catalog, order_ref, slots = None, None, []
        if not missing:
            sku_id = sku.get("sku_id") or "LOCAL-" + digest(dict(product_id=product_id, **{k:sku[k] for k in SKU_FIELDS}))[:24]
            row = dict(sku,sku_id=sku_id,display_name=sku.get("display_name") or
                       f'{sku["color"]} {sku["size"]} {sku["piece_count"]}件装')
            source = dict(product_id=product_id, working_name=name, color=sku["color"], skus=[row],
                          sku_id_kind="SUPPLIED" if "sku_id" in sku else "LOCAL_SPECIFICATION")
            product_root = root / "products" / product_id / digest(source)[:24]
            original = _reference(product_root / "input.json", source)
            config = product_root / "product-catalog.json"
            registered = register_migration_catalog(original=original["path"], original_sha256=original["sha256"],
                root=product_root, config_path=config)
            product_catalog = dict(path=str(config), sha256=registered["config_sha256"], sku_id=sku_id,
                                   sku_id_kind=source["sku_id_kind"])
            order_request = dict(product_id=product_id, orders=[dict(production_line="MAIN"),
                dict(production_line="CAROUSEL"), dict(production_line="SKU",sku_ids=[sku_id])])
            order = create_codex_work_order(order_request, config_path=config, config_sha256=product_catalog["sha256"],
                work_root=folder, intent_id=intake_key)
            if order["status"] != "WAITING_PREFLIGHT":
                raise TaskError("LOCAL_INTAKE_ORDER_BLOCKED", str([c.get("error",c["status"]) for c in order["child_orders"]]))
            order_path = folder / (order["order_id"] + ".json")
            order_ref = dict(path=str(order_path), sha256=sha256(order_path.read_bytes()).hexdigest(), order_id=order["order_id"])
            slots = [task["identity"] for child in order["child_orders"] for task in child["tasks"]]
        record = dict(status="WAITING_PREFLIGHT" if order_ref else "WAITING_SKU_FACTS", product_id=product_id,
            intent_id=intent_id, product_name=name, sku_input=sku, product_catalog=product_catalog,
            photos=photos, photo_catalog=photo_catalog, order=order_ref, tasks=slots, blockers=blockers,
            generation_authorized=False, production_authorized=False)
        record["presentation"] = presentation
        sample = request.get("sku_sample_sha256", previous.get("sku_sample_sha256"))
        if sample is not None:
            if not order_ref or sample not in [photo["sha256"] for photo in photos]:
                raise TaskError("SKU_SAMPLE_MISMATCH", "Specify a registered sample for the complete SKU")
            record["sku_sample_sha256"] = sample
        if order_ref:
            from ecommerce_visual.entrypoints.local_asset_lookup import lookup_assets
            lookup = lookup_assets(record, root, folder)
            record["asset_lookup"] = lookup
            record["blockers"] = [dict(slot=row["identity"]["slot"], **issue)
                for row in lookup["slots"] for issue in row.get("missing", [])]
            for row in lookup["slots"]:
                if "code" in row:
                    record["blockers"].append(dict(slot=row["identity"]["slot"], code=row["code"], detail=row["detail"]))
            if "code" in lookup:
                record["blockers"].append(dict(code=lookup["code"], detail=lookup["detail"], path=lookup["config"]))
            else:
                from ecommerce_visual.entrypoints.local_prompt import draft_order
                record["prompt_drafts"] = draft_order(record, folder)
                for item in record["prompt_drafts"]["slots"]:
                    if item["status"] == "BLOCKED":
                        record["blockers"].append(dict(slot=item["slot"], role="PROMPT", code=item["code"],
                                                       detail=item["detail"]))
        ref = _reference(folder / ("intake-" + digest(record) + ".json"), record)
        _replace_current(latest_path, record)
        return dict(record, receipt=ref)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--request", type=Path, help="Omit to initialize an empty workspace")
    options = parser.parse_args()
    try:
        if options.request is None:
            root, device = initialize(options.workspace)
            record = dict(status="INITIALIZED",workspace=str(root),device=device)
        else:
            request = strict_json(options.request.read_bytes())
            if type(request) is dict and type(request.get("photos")) is list:
                request["photos"] = [str(options.request.resolve().parent / _text(path,"photos")) for path in request["photos"]]
            record = register_intake(request,options.workspace)
    except (TaskError, ValueError, OSError) as error:
        print(json.dumps(dict(status="BLOCKED",code=getattr(error,"code","LOCAL_INTAKE_FAILED"),message=str(error)),
                         ensure_ascii=True))
        return 2
    print(json.dumps(record,ensure_ascii=True,indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
