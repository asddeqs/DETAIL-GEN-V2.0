"""Shared PRODUCT_ASSET lookup, with separate file inspection and material-use checks."""

from hashlib import sha256
from pathlib import Path

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref, query_assets
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.services.asset_registry_intake import open_asset_registry


LINES = frozenset({"MAIN", "CAROUSEL", "SKU", "DETAIL"})
TYPES = frozenset({"REAL_PRODUCT_PHOTO", "PRODUCT_STRUCTURE_REFERENCE", "SKU_PRODUCT_IMAGE"})


class ProductAssetQueryError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(f"{code}: {detail}")


def _require(ok, code, detail):
    if not ok:
        raise ProductAssetQueryError(code, detail)


def _text(value):
    return type(value) is str and bool(value.strip()) and value.strip() == value


def _read_checked(path, pin, code):
    raw = Path(path).read_bytes()
    _require(sha256(raw).hexdigest() == pin, code, str(path))
    return raw


def _read_ref(ref, roots):
    located = resolve_path(ref["root"], ref["relative_path"], roots)
    _require(located["target_status"] == "FILE", "PRODUCT_ASSET_EVIDENCE_UNAVAILABLE", ref["relative_path"])
    return _read_checked(located["resolved_path"], ref["sha256"], "PRODUCT_ASSET_EVIDENCE_CHANGED")


def _shared_subject_grants(record, approval):
    asset = dict(resource_id=record["asset_id"], version=record["version"], sha256=record["sha256"])
    if (type(approval) is not dict or approval.get("version") != "product-material-use/1-candidate"
            or approval.get("scope") != "REGISTERED_MATERIAL" or approval.get("decision") != "APPROVED"
            or approval.get("revoked", False) is not False or "binding" in approval
            or approval.get("assets") != [asset] or type(approval.get("bindings")) is not list):
        return None
    grants = approval["bindings"]
    seen = set()
    for grant in grants:
        if type(grant) is not dict or set(grant) - {"binding", "decision", "revoked"}:
            return None
        binding = grant.get("binding")
        if (type(binding) is not dict or set(binding) != {"product_id", "sku_id", "production_line", "image_slot_id", "use"}
                or binding["product_id"] != record["product_id"] or binding["production_line"] != "SKU"
                or binding["use"] != "PRODUCT_REFERENCE" or not _text(binding["sku_id"])
                or not _text(binding["image_slot_id"]) or grant.get("decision") not in ("APPROVED", "DENIED")
                or type(grant.get("revoked", False)) is not bool):
            return None
        key = (binding["sku_id"], binding["image_slot_id"])
        if key in seen:
            return None
        seen.add(key)
    return grants if grants else None


def prepare_shared_subject_registration(*, record, approval_ref, roots):
    """Attach one independently pinned grant document to a product-level registry record.

    The returned candidate can be included in the existing versioned Registry;
    this function neither issues permission nor publishes or rewrites a registry.
    """
    from copy import deepcopy

    _require(type(record) is dict and record.get("sku_id") is None and _text(record.get("product_id"))
             and record.get("asset_type") == "REAL_PRODUCT_PHOTO" and record.get("status") == "APPROVED_SCOPE"
             and record.get("usage_permission") == "ALLOW_SCOPE"
             and {"PRODUCT_REFERENCE", "TASK_GENERATION"} <= set(record.get("usage_scope", []))
             and type(record.get("source_refs")) is list and type(approval_ref) is dict
             and approval_ref.get("root") == "PROJECT_ROOT", "PRODUCT_ASSET_QUERY_INVALID", "Product-level record and pinned grant required")
    approval = strict_json(_read_ref(approval_ref, roots))
    _require(_shared_subject_grants(record, approval) is not None, "PRODUCT_ASSET_USE_DENIED", "Invalid shared subject grant")
    _read_ref(dict(root=record["resource_root"], relative_path=record["relative_path"], sha256=record["sha256"]), roots)
    candidate = deepcopy(record)
    refs = candidate["source_refs"]
    if approval_ref not in refs:
        _require(not any(ref["root"] == approval_ref["root"] and ref["relative_path"] == approval_ref["relative_path"]
                         for ref in refs), "PRODUCT_ASSET_EVIDENCE_CHANGED", "Conflicting grant reference")
        refs.append(deepcopy(approval_ref))
    candidate["approval_source"] = approval_ref["relative_path"]
    return candidate


def _use_status(record, context, docs, *, shared_sku_subject=False):
    if record["usage_permission"] == "DENY":
        return "DENIED"
    if record["usage_permission"] == "REVIEW_REQUIRED":
        return "REVIEW_REQUIRED"
    if (context is None or (record["sku_id"] is not None if shared_sku_subject else record["sku_id"] != context["sku_id"])
            or record["status"] != "APPROVED_SCOPE"
            or "PRODUCT_REFERENCE" not in record["usage_scope"]):
        return "OUT_OF_SCOPE"
    approval = docs.get(record.get("approval_source"))
    if not isinstance(approval, dict) or approval.get("revoked", False) is not False:
        return "REVIEW_REQUIRED"
    if shared_sku_subject:
        # One product-level asset, with explicit independently revocable SKU grants.
        # Legacy grants cannot silently become shared grants.
        grants = _shared_subject_grants(record, approval)
        binding = dict({key: context[key] for key in ("product_id", "sku_id", "production_line", "image_slot_id")},
                       use="PRODUCT_REFERENCE")
        if grants is None:
            return "REVIEW_REQUIRED"
        matches = [grant for grant in grants if grant["binding"] == binding]
        if len(matches) != 1 or matches[0].get("decision") != "APPROVED" or matches[0].get("revoked", False) is not False:
            return "OUT_OF_SCOPE"
        return _approval_status(record, context, dict(approval, binding=binding))
    status = _approval_status(record, context, approval)
    if status != "OUT_OF_SCOPE":
        return status
    # A successor grant may explicitly retain an independently pinned historical
    # preflight grant. It can never turn that grant into material authorization.
    preserved = approval.get("preserved_preflight_sources", [])
    if type(preserved) is not list or not all(_text(source) for source in preserved):
        return "REVIEW_REQUIRED"
    for source in preserved:
        previous = docs.get(source)
        if (isinstance(previous, dict) and previous.get("revoked", False) is False
                and previous.get("scope") == "ISOLATED_MAIN_PREFLIGHT_ONLY"
                and _approval_status(record, context, previous) == "PREFLIGHT_ONLY"):
            return "PREFLIGHT_ONLY"
    return "OUT_OF_SCOPE"


def _approval_status(record, context, approval):
    asset = dict(resource_id=record["asset_id"], version=record["version"], sha256=record["sha256"])
    binding = {key: context[key] for key in ("product_id", "sku_id", "production_line", "image_slot_id")}
    if approval.get("version") == "hx57-main-photo-commercial-approval/1":
        if (approval.get("decision") == "APPROVED" and asset in approval.get("assets", [])
                and approval.get("binding") == dict(binding, use="COMMERCIAL_LISTING_MAIN_IMAGE_MATERIAL")
                and "TASK_GENERATION" in record["usage_scope"]):
            return "MATERIAL_SCOPE_MATCH"
    elif approval.get("scope") == "ISOLATED_MAIN_PREFLIGHT_ONLY":
        expected = dict(product_id=binding["product_id"], sales_sku_id=binding["sku_id"],
                        production_line=binding["production_line"], image_slot_id=binding["image_slot_id"])
        if (all(approval.get(key) == value for key, value in expected.items()) and approval.get("asset_ref") == asset
                and approval.get("output_authorized") is False and approval.get("commercial_release") is False):
            return "PREFLIGHT_ONLY"
    elif approval.get("version") == "product-material-use/1-candidate":
        if (approval.get("decision") == "APPROVED"
                and approval.get("binding") == dict(binding, use="PRODUCT_REFERENCE")
                and asset in approval.get("assets", [])):
            if approval.get("scope") == "FLOW_TEST_ONLY":
                return "FLOW_TEST_SCOPE_MATCH"
            if approval.get("scope") == "REGISTERED_MATERIAL" and "TASK_GENERATION" in record["usage_scope"]:
                return "MATERIAL_SCOPE_MATCH"
    return "OUT_OF_SCOPE"


def _matches_carousel_photo_review(review, record, context):
    return (type(review) is dict and review.get("version") == "carousel-photo-use-approval/1-candidate"
            and review.get("scope") == "CAROUSEL_WORK_ORDER_REFERENCE"
            and review.get("decision") == "APPROVED" and review.get("revoked", False) is False
            and review.get("commercial_release") is False
            and review.get("work_order") == context
            and review.get("photo") == {key: record[key] for key in ("asset_id", "version", "sha256", "sku_id")}
            and record["product_id"] == context["product_id"]
            and record["asset_type"] == "REAL_PRODUCT_PHOTO"
            and record["status"] == "APPROVED_SCOPE" and record["usage_permission"] == "ALLOW_SCOPE"
            and {"PRODUCT_REFERENCE", "TASK_GENERATION"} <= set(record["usage_scope"]))


def query_product_assets(*, catalog_path, catalog_sha256, product_id, sku_id=None,
                         task_context=None, asset_type="REAL_PRODUCT_PHOTO", asset_id=None,
                         expected_version=None, expected_sha256=None, require_material=False,
                         shared_sku_subject=False, carousel_review_pin=None):
    """Return verified photo candidates for inspection, or material references within recorded scope.

    No renderer, PC01, or production module is invoked. Multiple candidates are returned
    for the caller to choose; a file's presence never implies approved use.
    """
    _require(_text(product_id) and (sku_id is None or _text(sku_id)) and asset_type in TYPES,
             "PRODUCT_ASSET_QUERY_INVALID", "Exact product, optional SKU and supported asset type required")
    _require(type(require_material) is bool and (asset_id is None or _text(asset_id))
             and ((expected_version is None and expected_sha256 is None) or
                  (_text(asset_id) and _text(expected_version) and _text(expected_sha256))),
             "PRODUCT_ASSET_QUERY_INVALID", "Use both version and SHA with an explicit asset ID")
    context = None
    if task_context is not None:
        keys = {"product_id", "sku_id", "production_line", "image_slot_id", "task_id", "run_id"}
        _require(type(task_context) is dict and set(task_context) == keys
                 and all(_text(task_context[key]) for key in keys - {"sku_id"}),
                 "PRODUCT_ASSET_CONTEXT_INVALID", "Explicit work-order context required")
        _require(task_context["production_line"] in LINES, "PRODUCT_ASSET_LINE_INVALID", task_context["production_line"])
        _require(task_context["product_id"] == product_id and task_context["sku_id"] == sku_id,
                 "PRODUCT_ASSET_CONTEXT_MISMATCH", "Product or SKU differs from the work order")
        _require(task_context["production_line"] != "SKU" or sku_id is not None,
                 "PRODUCT_ASSET_SKU_REQUIRED", "SKU order requires a registered SKU reference")
        context = dict(task_context)
    _require(not require_material or context is not None, "PRODUCT_ASSET_CONTEXT_INVALID", "Material use needs a work order")
    _require(type(shared_sku_subject) is bool and (not shared_sku_subject or
        (context is not None and context["production_line"] == "SKU" and _text(asset_id) and require_material)),
        "PRODUCT_ASSET_CONTEXT_INVALID", "Shared subject lookup needs an explicit asset and SKU material-use context")
    carousel_review = None
    if carousel_review_pin is not None:
        _require(context is not None and context["production_line"] == "CAROUSEL" and sku_id is None
                 and asset_type == "REAL_PRODUCT_PHOTO" and _text(asset_id) and not shared_sku_subject,
                 "PRODUCT_ASSET_CONTEXT_INVALID", "Carousel photo review requires one explicit carousel reference")
        review_path, review_pin = carousel_review_pin
        carousel_review = strict_json(_read_checked(review_path, review_pin, "CAROUSEL_PHOTO_REVIEW_CHANGED"))

    path = Path(catalog_path).resolve()
    catalog = strict_json(_read_checked(path, catalog_sha256, "PRODUCT_ASSET_CATALOG_CHANGED"))
    registry_path = (path.parent / catalog["registry_file"]).resolve()
    device_path = (path.parent / catalog["device_config"]).resolve()
    intake = open_asset_registry(source_path=registry_path, registry_ref=catalog["registry_ref"], device_config=device_path,
        expected_config_sha256=catalog["expected_config_sha256"], expected_device_id=catalog["expected_device_id"],
        expected_source_sha256=catalog["expected_registry_sha256"])
    roots = strict_json(_read_checked(device_path, catalog["expected_config_sha256"], "PRODUCT_ASSET_CONFIG_CHANGED"))["roots"]
    filters = dict(product_id=product_id, asset_type=asset_type)
    if sku_id is not None and not shared_sku_subject:
        filters["sku_id"] = sku_id
    result = query_assets(repository=intake.repository, library_id="PRODUCT_ASSET", limit=1000, **filters)
    _require(result["status"] == "OK", "PRODUCT_ASSET_NO_MATCH", f"{product_id}/{sku_id}")
    _require(len(result["items"]) < 1000, "PRODUCT_ASSET_QUERY_INCOMPLETE", "Candidate page limit exceeded")

    candidates = []
    for item in result["items"]:
        row = item["record"]
        if asset_id is not None and row["asset_id"] != asset_id:
            continue
        if shared_sku_subject and row["sku_id"] is not None:
            continue
        if expected_version is not None:
            _require((row["version"], row["sha256"]) == (expected_version, expected_sha256),
                     "PRODUCT_ASSET_PIN_MISMATCH", row["asset_id"])
        if row["usage_permission"] == "DENY":
            continue
        docs = {}
        evidence = {}
        for ref in row["source_refs"]:
            raw = _read_ref(ref, roots)
            if ref["root"] == "PROJECT_ROOT":
                evidence[ref["relative_path"]] = raw
        primary = row.get("approval_source")
        if primary in evidence:
            approval = strict_json(evidence[primary])
            docs[primary] = approval
            preserved = approval.get("preserved_preflight_sources", []) if isinstance(approval, dict) else []
            if type(preserved) is list and all(_text(source) for source in preserved):
                for source in preserved:
                    if source in evidence:
                        docs[source] = strict_json(evidence[source])
        status = _use_status(row, context, docs, shared_sku_subject=shared_sku_subject)
        if carousel_review_pin is not None:
            _require(_matches_carousel_photo_review(carousel_review, row, context),
                     "CAROUSEL_PHOTO_REVIEW_SCOPE_MISMATCH", asset_id)
            status = "MATERIAL_SCOPE_MATCH"
        if require_material and status != "MATERIAL_SCOPE_MATCH":
            continue
        checked = inspect_asset_ref(repository=intake.repository, library_id="PRODUCT_ASSET", asset_id=row["asset_id"],
            expected_product_id=product_id, expected_sku_id=row["sku_id"], expected_version=row["version"],
            expected_sha256=row["sha256"], verify_sha=True)
        _require(checked["status"] == "OK" and len(checked["items"]) == 1
                 and checked["items"][0]["integrity"]["status"] == "MATCH", "PRODUCT_ASSET_FILE_UNVERIFIED", row["asset_id"])
        verified = checked["items"][0]
        candidates.append(dict(asset_id=row["asset_id"], asset_name=row["asset_name"], product_id=product_id,
            sku_id=row["sku_id"], version=row["version"], sha256=row["sha256"],
            file_path=verified["file"]["resolved_path"], asset_type=row["asset_type"],
            use_status=status, material_authorized=status == "MATERIAL_SCOPE_MATCH",
            usage_restrictions=row["usage_restrictions"]))
        if carousel_review_pin is not None:
            candidates[-1]["carousel_review_sha256"] = review_pin
    _require(bool(candidates), "PRODUCT_ASSET_USE_DENIED" if require_material else "PRODUCT_ASSET_NO_MATCH",
             f"{product_id}/{sku_id}/{asset_id}")
    _read_checked(registry_path, catalog["expected_registry_sha256"], "PRODUCT_ASSET_REGISTRY_CHANGED")
    _read_checked(device_path, catalog["expected_config_sha256"], "PRODUCT_ASSET_CONFIG_CHANGED")
    _read_checked(path, catalog_sha256, "PRODUCT_ASSET_CATALOG_CHANGED")
    if carousel_review_pin is not None:
        _read_checked(review_path, review_pin, "CAROUSEL_PHOTO_REVIEW_CHANGED")
    return dict(status="OK", contract_version="product-asset-query/1-candidate", product_id=product_id,
        sku_id=sku_id, task_context=context, candidates=candidates, catalog_sha256=catalog_sha256,
        generation_authorized=False, production_authorized=False)
