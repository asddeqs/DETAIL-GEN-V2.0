"""Shared read-only style-reference selection for MAIN, CAROUSEL, SKU, and DETAIL."""

from hashlib import sha256
from pathlib import Path

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref, query_assets
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
from ecommerce_visual.repositories.product.reader import strict_json

from ecommerce_visual.services.asset_registry_intake import open_asset_registry
from ecommerce_visual.services.visual_asset_candidates import _STYLE_TERMS


LINES = frozenset({"MAIN", "CAROUSEL", "SKU", "DETAIL"})
USES = frozenset({"lighting", "tone", "composition", "environment"})


class StyleQueryError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(f"{code}: {detail}")


def _need(ok, code, detail):
    if not ok:
        raise StyleQueryError(code, detail)


def _text(value):
    return type(value) is str and bool(value.strip()) and value.strip() == value


def _read(path, pin, code):
    raw = Path(path).read_bytes()
    _need(sha256(raw).hexdigest() == pin, code, str(path))
    return raw


def _source(ref, roots):
    found = resolve_path(ref["root"], ref["relative_path"], roots)
    _need(found["target_status"] == "FILE", "STYLE_EVIDENCE_MISSING", ref["relative_path"])
    return _read(found["resolved_path"], ref["sha256"], "STYLE_EVIDENCE_CHANGED")


def query_style(*, catalog_path, catalog_sha256, task_context, required_tags, required_uses,
                expected_style=None, require_offline_scope=False, main_review_pin=None, carousel_review_pin=None):
    """Select one byte-verified reference, keeping selection and use approval separate."""
    keys = {"product_id", "sku_id", "production_line", "image_slot_id", "task_id", "run_id"}
    _need(type(task_context) is dict and set(task_context) == keys
          and all(_text(task_context[key]) for key in keys - {"sku_id"})
          and (task_context["sku_id"] is None or _text(task_context["sku_id"])),
          "STYLE_CONTEXT_INVALID", "Explicit work-order context required")
    ctx = dict(task_context)
    _need(ctx["production_line"] in LINES, "STYLE_LINE_INVALID", ctx["production_line"])
    _need(ctx["production_line"] != "SKU" or ctx["sku_id"] is not None, "STYLE_SKU_REQUIRED", "SKU context required")
    _need(type(required_tags) is list and bool(required_tags) and all(_text(t) for t in required_tags)
          and len(set(required_tags)) == len(required_tags), "STYLE_TAGS_INVALID", "Explicit unique tags required")
    _need(type(required_uses) is list and bool(required_uses) and all(_text(u) for u in required_uses)
          and len(set(required_uses)) == len(required_uses) and set(required_uses) <= USES
          and type(require_offline_scope) is bool, "STYLE_USES_INVALID", "Choose supported style purposes")
    _need(expected_style is None or (type(expected_style) is dict and set(expected_style) == {"asset_id", "version", "sha256"}
          and all(_text(value) for value in expected_style.values())), "STYLE_PIN_INVALID", "Exact style ID/version/SHA required")
    main_review = None
    if main_review_pin is not None:
        _need(ctx["production_line"] == "MAIN" and expected_style is not None,
              "STYLE_MAIN_REVIEW_SCOPE_MISMATCH", "Explicit MAIN task and style required")
        review_path, review_sha256 = main_review_pin
        main_review = strict_json(_read(review_path, review_sha256, "STYLE_MAIN_REVIEW_CHANGED"))
        _need(_matches_main_review(main_review, ctx, expected_style, required_uses),
              "STYLE_MAIN_REVIEW_SCOPE_MISMATCH", "Review must match this task, style and use")
    if carousel_review_pin is not None:
        _need(ctx["production_line"] == "CAROUSEL" and expected_style is not None,
              "STYLE_CAROUSEL_REVIEW_SCOPE_MISMATCH", "Choose one carousel style for the exact work order")
        review_path, review_sha256 = carousel_review_pin
        review = strict_json(_read(review_path, review_sha256, "STYLE_CAROUSEL_REVIEW_CHANGED"))
        _need(type(review) is dict and _matches_registered_review(review, ctx, expected_style, required_uses),
              "STYLE_CAROUSEL_REVIEW_SCOPE_MISMATCH", "Review must match this work order, style and use")
    path = Path(catalog_path).resolve()
    catalog = strict_json(_read(path, catalog_sha256, "STYLE_CATALOG_CHANGED"))
    registry = (path.parent / catalog["registry_file"]).resolve()
    device = (path.parent / catalog["device_config"]).resolve()
    intake = open_asset_registry(source_path=registry, registry_ref=catalog["registry_ref"], device_config=device,
        expected_config_sha256=catalog["expected_config_sha256"], expected_device_id=catalog["expected_device_id"],
        expected_source_sha256=catalog["expected_registry_sha256"])
    roots = strict_json(_read(device, catalog["expected_config_sha256"], "STYLE_CONFIG_CHANGED"))["roots"]
    pages = [query_assets(repository=intake.repository, library_id="STYLE", product_id=key, limit=1000)
             for key in (ctx["product_id"], None)]
    _need(all(page["status"] in ("OK", "NO_MATCH", "EMPTY_LIBRARY") and len(page["items"]) < 1000 for page in pages),
          "STYLE_QUERY_INCOMPLETE", "Cannot guarantee complete candidate list")
    candidates = []
    for item in (item for page in pages for item in page["items"]):
        row = item["record"]
        if (row["category"] not in ("STYLE", "STYLE_REFERENCE") or row["asset_type"] != "STYLE_REFERENCE"
                or row["sku_id"] not in (None, ctx["sku_id"]) or row["usage_permission"] == "DENY"):
            continue
        ref = {key: row[key] for key in ("asset_id", "version", "sha256")}
        if expected_style is not None and expected_style != ref:
            continue
        evidence = catalog["style_tags"].get(row["asset_id"])
        _need(type(evidence) is dict and evidence.get("reference") == ref and type(evidence.get("tags")) is list
              and all(_text(tag) for tag in evidence["tags"]) and type(evidence.get("uses")) is list
              and set(evidence["uses"]) <= USES, "STYLE_TAG_EVIDENCE_INVALID", row["asset_id"])
        tags = evidence["tags"]
        if not all(any(tag in tags for tag in _STYLE_TERMS.get(term, (term,))) for term in required_tags):
            continue
        if not set(required_uses) <= set(evidence["uses"]):
            continue
        approval = None
        for source in row["source_refs"]:
            raw = _source(source, roots)
            try:
                document = strict_json(raw)
            except ValueError:
                continue
            if not isinstance(document, dict):
                continue
            if (_matches_registered_review(document, ctx, ref, required_uses)
                    or _matches_main_review(document, ctx, ref, required_uses)):
                _need(approval is None, "STYLE_APPROVAL_AMBIGUOUS", row["asset_id"])
                approval = source
        if approval is None and (main_review is not None or carousel_review_pin is not None):
            approval = dict(path=str(Path(review_path).resolve()), sha256=review_sha256)
        if require_offline_scope and approval is None:
            continue
        checked = inspect_asset_ref(repository=intake.repository, library_id="STYLE", asset_id=row["asset_id"],
            expected_product_id=row["product_id"], expected_sku_id=row["sku_id"], expected_version=ref["version"],
            expected_sha256=ref["sha256"], verify_sha=True)
        _need(checked["status"] == "OK" and len(checked["items"]) == 1 and checked["items"][0]["integrity"]["status"] == "MATCH",
              "STYLE_FILE_UNVERIFIED", row["asset_id"])
        candidates.append(dict(reference=ref, asset_product_id=row["product_id"], category=row["category"], tags=tags,
            palette=evidence.get("palette"), uses=list(required_uses), file_path=checked["items"][0]["file"]["resolved_path"],
            use_status="OFFLINE_SCOPE_MATCH" if approval else "REVIEW_REQUIRED", approval_ref=approval,
            usage_restrictions=row["usage_restrictions"]))
    _need(candidates, "STYLE_SCOPE_REQUIRED" if require_offline_scope else "STYLE_NO_MATCH", ctx["product_id"])
    _need(len(candidates) == 1, "STYLE_SELECTION_AMBIGUOUS", "More than one style matches; specify further tags or a verified pin")
    _read(registry, catalog["expected_registry_sha256"], "STYLE_REGISTRY_CHANGED")
    _read(device, catalog["expected_config_sha256"], "STYLE_CONFIG_CHANGED")
    _read(path, catalog_sha256, "STYLE_CATALOG_CHANGED")
    if main_review is not None:
        _read(review_path, review_sha256, "STYLE_MAIN_REVIEW_CHANGED")
    if carousel_review_pin is not None:
        _read(review_path, review_sha256, "STYLE_CAROUSEL_REVIEW_CHANGED")
    return dict(status="OK", contract_version="style-query/1-candidate", task_context=ctx, selected=candidates[0],
                production_authorized=False, generation_authorized=False)


def _matches_registered_review(document, context, reference, uses):
    line = context["production_line"]
    if line not in ("SKU", "CAROUSEL"):
        return False
    # Preserve SKU slot grants. Carousel grants name the individual work order.
    task_scope = (context if line == "CAROUSEL" else
                  {key: context[key] for key in ("product_id", "sku_id", "production_line", "image_slot_id")})
    binding = document.get("binding")
    return (document.get("version") == "style-use-approval/1-candidate"
            and document.get("scope") == f"OFFLINE_{line}_REFERENCE_CHECK"
            and document.get("decision") == "APPROVED" and document.get("revoked", False) is False
            and document.get("output_authorized") is False and document.get("commercial_release") is False
            and isinstance(binding, dict) and binding.get("task_scope") == task_scope
            and binding.get("style") == dict(resource_id=reference["asset_id"], version=reference["version"],
                                             sha256=reference["sha256"])
            and isinstance(binding.get("style_uses"), list)
            and all(isinstance(use, str) for use in binding["style_uses"])
            and set(uses) <= set(binding["style_uses"]))


def _matches_main_review(document, context, reference, uses):
    binding = document.get("binding")
    return (context["production_line"] == "MAIN"
            and document.get("version") == "user-approved-main-reference-use/1"
            and document.get("decision") == "APPROVED" and document.get("revoked", False) is False
            and document.get("scope") == "OFFLINE_MAIN_REFERENCE_CHECK_THROUGH_M07"
            and type(binding) is dict and binding.get("task") == context
            and binding.get("style") == dict(resource_id=reference["asset_id"], version=reference["version"],
                                             sha256=reference["sha256"])
            and type(binding.get("style_uses")) is list
            and all(type(use) is str and use in USES for use in binding["style_uses"])
            and set(uses) <= set(binding["style_uses"]))
