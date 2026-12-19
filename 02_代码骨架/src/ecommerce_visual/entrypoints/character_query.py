"""Common read-only character selection, with product and image-set separation."""

from hashlib import sha256
from pathlib import Path

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref, query_assets
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.services.asset_registry_intake import open_asset_registry


LINES = frozenset({"MAIN", "CAROUSEL", "SKU", "DETAIL"})


class CharacterQueryError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(f"{code}: {detail}")


def _require(ok, code, detail):
    if not ok:
        raise CharacterQueryError(code, detail)


def _text(value):
    return type(value) is str and bool(value.strip()) and value.strip() == value


def _read(path, pin, code):
    raw = Path(path).read_bytes()
    _require(sha256(raw).hexdigest() == pin, code, str(path))
    return raw


def _evidence(ref, roots):
    found = resolve_path(ref["root"], ref["relative_path"], roots)
    _require(found["target_status"] == "FILE", "CHARACTER_EVIDENCE_MISSING", ref["relative_path"])
    return _read(found["resolved_path"], ref["sha256"], "CHARACTER_EVIDENCE_CHANGED")


def query_character(*, catalog_path, catalog_sha256, task_context, required_tags,
                    expected_character=None, require_preview_scope=False):
    """Select one matching verified identity reference; no generation or approval issuance."""
    keys = {"product_id", "sku_id", "production_line", "image_slot_id", "task_id", "run_id", "image_set_id"}
    _require(type(task_context) is dict and set(task_context) == keys
             and all(_text(task_context[key]) for key in keys - {"sku_id"})
             and (task_context["sku_id"] is None or _text(task_context["sku_id"])),
             "CHARACTER_CONTEXT_INVALID", "Explicit product, image set and work order required")
    ctx = dict(task_context)
    _require(ctx["production_line"] in LINES, "CHARACTER_LINE_INVALID", ctx["production_line"])
    _require(ctx["production_line"] != "SKU" or ctx["sku_id"] is not None,
             "CHARACTER_SKU_REQUIRED", "SKU work order requires a SKU reference")
    _require(type(required_tags) is list and bool(required_tags) and all(_text(tag) for tag in required_tags)
             and len(set(required_tags)) == len(required_tags) and type(require_preview_scope) is bool,
             "CHARACTER_TAGS_INVALID", "Explicit unique identity-reference tags required")
    _require(expected_character is None or (type(expected_character) is dict
        and set(expected_character) == {"asset_id", "version", "sha256"}
        and all(_text(v) for v in expected_character.values())), "CHARACTER_PIN_INVALID", "Exact prior character pin required")
    path = Path(catalog_path).resolve()
    catalog = strict_json(_read(path, catalog_sha256, "CHARACTER_CATALOG_CHANGED"))
    registry = (path.parent / catalog["registry_file"]).resolve()
    device = (path.parent / catalog["device_config"]).resolve()
    intake = open_asset_registry(source_path=registry, registry_ref=catalog["registry_ref"], device_config=device,
        expected_config_sha256=catalog["expected_config_sha256"], expected_device_id=catalog["expected_device_id"],
        expected_source_sha256=catalog["expected_registry_sha256"])
    roots = strict_json(_read(device, catalog["expected_config_sha256"], "CHARACTER_CONFIG_CHANGED"))["roots"]
    # Product-specific identity references and deliberately global identity references are kept distinct.
    pages = [query_assets(repository=intake.repository, library_id="CHARACTER", product_id=key, limit=1000)
             for key in (ctx["product_id"], None)]
    _require(all(page["status"] in ("OK", "NO_MATCH", "EMPTY_LIBRARY") and len(page["items"]) < 1000 for page in pages),
             "CHARACTER_QUERY_INCOMPLETE", "Registry query cannot guarantee a complete candidate set")
    selected = []
    for item in (entry for page in pages for entry in page["items"]):
        row = item["record"]
        if (row["category"] != "CHARACTER" or row["asset_type"] != "VISUAL_REFERENCE"
                or row["sku_id"] not in (None, ctx["sku_id"]) or row["usage_permission"] == "DENY"):
            continue
        ref = {key: row[key] for key in ("asset_id", "version", "sha256")}
        if expected_character is not None and ref != expected_character:
            continue
        tags = catalog["character_tags"].get(row["asset_id"])
        _require(type(tags) is dict and tags.get("reference") == ref and type(tags.get("tags")) is list
                 and all(_text(tag) for tag in tags["tags"]), "CHARACTER_TAG_EVIDENCE_INVALID", row["asset_id"])
        if not set(required_tags) <= set(tags["tags"]):
            continue
        approved = []
        for source in row["source_refs"]:
            raw = _evidence(source, roots)
            try:
                document = strict_json(raw)
            except ValueError:
                continue
            if not isinstance(document, dict):
                continue
            if (document.get("approved_for") == "LOCAL_TEST_ONLY" and document.get("scope") == "TECHNICAL_PREVIEW"
                    and document.get("status") == "APPROVED" and document.get("revoked", False) is False
                    and document.get("product_id") == ctx["product_id"] and document.get("image_set_id") == ctx["image_set_id"]
                    and document.get("production_line") == ctx["production_line"] and document.get("role") == "model"
                    and document.get("reference") == dict(resource_id=ref["asset_id"],version=ref["version"],sha256=ref["sha256"])
                    and isinstance(document.get("uses"), list) and "identity" in document["uses"]
                    and set(document["uses"]) <= {"identity", "clothing"}
                    and row["usage_permission"] in {"ALLOW_SCOPE", "APPROVED", "APPROVED_REFERENCE_USE"}
                    and "TECHNICAL_PREVIEW" in row["usage_scope"]):
                approved.append(source)
        _require(len(approved) <= 1, "CHARACTER_APPROVAL_AMBIGUOUS", row["asset_id"])
        if require_preview_scope and not approved:
            continue
        inspected = inspect_asset_ref(repository=intake.repository, library_id="CHARACTER", asset_id=row["asset_id"],
            expected_product_id=row["product_id"], expected_sku_id=row["sku_id"], expected_version=ref["version"],
            expected_sha256=ref["sha256"], verify_sha=True)
        _require(inspected["status"] == "OK" and len(inspected["items"]) == 1
                 and inspected["items"][0]["integrity"]["status"] == "MATCH", "CHARACTER_FILE_UNVERIFIED", row["asset_id"])
        selected.append(dict(reference=ref, asset_product_id=row["product_id"], tags=tags["tags"],
            file_path=inspected["items"][0]["file"]["resolved_path"], use_status="TECHNICAL_PREVIEW_MATCH" if approved else "REVIEW_REQUIRED",
            approval_ref=approved[0] if approved else None))
    _require(selected, "CHARACTER_SCOPE_REQUIRED" if require_preview_scope else "CHARACTER_NO_MATCH", ctx["product_id"])
    _require(len(selected) == 1, "CHARACTER_SELECTION_AMBIGUOUS", "Choose a verified character ID")
    _read(registry, catalog["expected_registry_sha256"], "CHARACTER_REGISTRY_CHANGED")
    _read(device, catalog["expected_config_sha256"], "CHARACTER_CONFIG_CHANGED")
    _read(path, catalog_sha256, "CHARACTER_CATALOG_CHANGED")
    return dict(status="OK", contract_version="character-query/1-candidate", task_context=ctx,
                selected=selected[0], production_authorized=False, generation_authorized=False)
