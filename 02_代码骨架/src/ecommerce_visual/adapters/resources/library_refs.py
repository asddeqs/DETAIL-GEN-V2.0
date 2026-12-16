"""Thin, read-only library views over the existing AssetRepository.

Legacy field proposals are evidence-labelled data, never Registry admission.
No asset IO, directory scans, persistence, new Reader, or permission grants.
"""
from copy import deepcopy
import hashlib
import json
import re
from types import MappingProxyType

from ecommerce_visual.repositories.asset.registry import AssetRepository, RepositoryError
from ecommerce_visual.validators.asset.registry_validator import SCHEMA_PATH, SCHEMA_SHA256

CONTRACT_VERSION = "v2.asset-library-read-adapter/0.1.0"
PROPOSAL_VERSION = "v2.legacy-asset-field-proposal/0.1.0"
DECISION_VERSION = "v2.legacy-asset-field-decisions/0.1.0"
LIBRARY_CATEGORIES = MappingProxyType({name: name for name in (
    "CHARACTER", "PHOTOGRAPHY", "ACTION", "SCENE", "PRODUCT_ASSET",
    "STYLE", "DESIGN_ELEMENT", "HISTORICAL_OUTPUT",
)})
_STYLE_CATEGORIES = ("STYLE", "STYLE_REFERENCE")
_OMITTED = object()


class LibraryAdapterError(ValueError):
    def __init__(self, code, stage, location, message):
        self.code, self.stage, self.location, self.message = code, stage, location, message
        super().__init__(f"{code} [{stage}] {location}: {message}")

    def to_dict(self):
        return dict(contract_version=CONTRACT_VERSION, code=self.code,
                    stage=self.stage, location=self.location, message=self.message)


def _need(condition, code, stage, location, message):
    if not condition:
        raise LibraryAdapterError(code, stage, location, message)


def _schema():
    try:
        raw = SCHEMA_PATH.read_bytes()
        if hashlib.sha256(raw).hexdigest() != SCHEMA_SHA256:
            raise ValueError("Frozen Schema SHA mismatch")
        return json.loads(raw)
    except (OSError, ValueError) as exc:
        raise RepositoryError("SCHEMA_INVALID", "schema", str(SCHEMA_PATH), str(exc)) from exc


# Frozen lexical contracts, not another path resolver. Proposal calls do no IO.
_CONTRACT = _schema()
_REF_SPEC = deepcopy(_CONTRACT["$defs"]["sourceRef"])
_RELATIVE_PATTERN = _CONTRACT["$defs"]["relativePath"]["pattern"]
_SHA_PATTERN = _CONTRACT["$defs"]["sha256"]["pattern"]
_ROOTS = tuple(_REF_SPEC["properties"]["root"]["enum"])


def _library(library_id):
    _need(type(library_id) is str and library_id in LIBRARY_CATEGORIES,
          "ADAPTER_INVALID_LIBRARY", "request", "library_id", "Explicit supported library_id required")
    category = LIBRARY_CATEGORIES[library_id]
    schema = _schema()
    spec = schema["$defs"]["asset"]["properties"]["category"]
    while "$ref" in spec:
        target = schema
        for part in spec["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        spec = target
    allowed = (spec.get("type", "string") == "string"
               and len(category) >= spec.get("minLength", 0)
               and ("pattern" not in spec or re.search(spec["pattern"], category) is not None)
               and ("enum" not in spec or category in spec["enum"])
               and ("const" not in spec or category == spec["const"]))
    _need(allowed, "ADAPTER_CATEGORY_UNSUPPORTED", "request", "category",
          "Mapped category is not supported by the pinned Schema")
    return category


def _kwargs(**values):
    return {key: value for key, value in values.items() if value is not _OMITTED}


def _diagnostic(code, stage, location, message):
    return dict(code=code, stage=stage, location=location, message=message)


def _view(record, result):
    permission = record["usage_permission"]
    return dict(record=deepcopy(record), file=deepcopy(result["file"]),
                integrity=deepcopy(result["integrity"]), authorization=result["authorization"],
                fact_authority=result["fact_authority"],
                product_sku_ownership=result["product_sku_ownership"],
                permission_status=permission,
                permission_evaluation="DENIED" if permission == "DENY" else "NOT_EVALUATED",
                permission_diagnostics=[_diagnostic("PERMISSION_DENIED", "permission", "usage_permission",
                    "Explicit DENY retained; metadata listing grants no use") ] if permission == "DENY" else [])


def _result(operation, library_id, status, evidence):
    return dict(contract_version=CONTRACT_VERSION, operation=operation, library_id=library_id,
                status=status, items=[], checks=dict(version="NOT_REQUESTED", metadata_sha="NOT_REQUESTED"),
                pagination=None, repository_evidence=deepcopy(evidence), diagnostics=[])


def _query_style_assets(repository, filters, offset, limit):
    """Merge the two registered style categories before applying the requested page."""
    evidence = []
    entries = []
    page_end = offset + limit
    for category in _STYLE_CATEGORIES:
        start = 0
        while start < page_end:
            size = min(1000, page_end - start)
            page = repository.query(category=category, **filters, offset=start, limit=size)
            evidence.append(page)
            if page["status"] != "OK":
                return _result("query_assets", "STYLE", "BLOCKED", evidence)
            entries.extend((record, page) for record in page["records"])
            if len(page["records"]) < size:
                break
            start += size
    entries.sort(key=lambda entry: entry[0]["asset_id"])
    selected = entries[offset:page_end]
    status = "OK" if selected else "PAGE_EXHAUSTED" if entries else "EMPTY_LIBRARY"
    if not entries and filters:
        for category in _STYLE_CATEGORIES:
            probe = repository.query(category=category, offset=0, limit=1)
            evidence.append(probe)
            if probe["status"] != "OK":
                return _result("query_assets", "STYLE", "BLOCKED", evidence)
            if probe["records"]:
                status = "NO_MATCH"
                break
    result = _result("query_assets", "STYLE", status, evidence)
    result["items"] = [_view(record, page) for record, page in selected]
    result["pagination"] = dict(offset=offset, limit=limit, returned_count=len(selected), total=None, has_more=None)
    return result


def query_assets(*, repository: AssetRepository, library_id, product_id=_OMITTED,
                 sku_id=_OMITTED, asset_type=_OMITTED, offset=0, limit=100):
    category = _library(library_id)
    _need(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 1000,
          "ADAPTER_INVALID_REQUEST", "request", "pagination", "Valid integer offset and limit required")
    if category == "STYLE":
        return _query_style_assets(repository, _kwargs(product_id=product_id, sku_id=sku_id,
                                                      asset_type=asset_type), offset, limit)
    filters = _kwargs(category=category, product_id=product_id, sku_id=sku_id, asset_type=asset_type)
    primary = repository.query(**filters, offset=offset, limit=limit)
    evidence = [primary]
    if primary["status"] != "OK":
        return _result("query_assets", library_id, "BLOCKED", evidence)
    records = primary["records"]
    status = "OK"
    if not records:
        first = primary
        if offset:
            first = repository.query(**filters, offset=0, limit=1)
            evidence.append(first)
        if first["status"] != "OK":
            return _result("query_assets", library_id, "BLOCKED", evidence)
        if first["records"]:
            status = "PAGE_EXHAUSTED"
        else:
            library_first = first
            if len(filters) != 1:
                library_first = repository.query(category=category, offset=0, limit=1)
                evidence.append(library_first)
            if library_first["status"] != "OK":
                return _result("query_assets", library_id, "BLOCKED", evidence)
            status = "NO_MATCH" if library_first["records"] else "EMPTY_LIBRARY"
    result = _result("query_assets", library_id, status, evidence)
    # Core query already performs exact filtering, sorting and pagination.
    result["items"] = [_view(record, primary) for record in records]
    result["pagination"] = dict(offset=offset, limit=limit, returned_count=len(records), total=None, has_more=None)
    return result


def get_asset_ref(*, repository: AssetRepository, library_id, asset_id,
                  expected_version=_OMITTED, expected_sha256=_OMITTED,
                  expected_product_id=_OMITTED, expected_sku_id=_OMITTED):
    category = _library(library_id)
    for name, value in (("expected_version", expected_version), ("expected_sha256", expected_sha256)):
        if value is not _OMITTED:
            _need(type(value) is str and bool(value.strip()), "ADAPTER_INVALID_REQUEST", "request", name,
                  "Explicit nonempty text pin required")
            if name == "expected_sha256":
                _need(re.fullmatch(_SHA_PATTERN, value) is not None,
                      "ADAPTER_INVALID_REQUEST", "request", name, "Lowercase SHA256 required")
    primary = repository.get(asset_id, **_kwargs(expected_product_id=expected_product_id,
                                                expected_sku_id=expected_sku_id))
    result = _result("get_asset_ref", library_id, primary["status"], [primary])
    if primary["status"] != "OK":
        result["checks"] = dict(version="NOT_CHECKED", metadata_sha="NOT_CHECKED")
        return result
    record = primary["records"][0]
    allowed_categories = _STYLE_CATEGORIES if category == "STYLE" else (category,)
    if record["category"] not in allowed_categories:
        result["status"] = "BLOCKED"
        result["diagnostics"].append(_diagnostic("LIBRARY_MISMATCH", "context", "category",
                                                 "Record differs from requested context"))
    checks = [("version", expected_version, "VERSION_MISMATCH", "version"),
              ("sha256", expected_sha256, "EXPECTED_SHA_MISMATCH", "metadata_sha")]
    for field, expected, code, check in checks:
        if expected is _OMITTED:
            continue
        matches = record[field] == expected
        if check:
            result["checks"][check] = "MATCH" if matches else "MISMATCH"
        if not matches:
            result["status"] = "BLOCKED"
            result["diagnostics"].append(_diagnostic(code, "context", field, "Record differs from requested context"))
    if result["status"] == "OK":
        result["items"] = [_view(record, primary)]
    return result


def inspect_asset_ref(*, repository: AssetRepository, library_id, asset_id, verify_sha=False,
                      expected_version=_OMITTED, expected_sha256=_OMITTED,
                      expected_product_id=_OMITTED, expected_sku_id=_OMITTED):
    _need(type(verify_sha) is bool, "ADAPTER_INVALID_REQUEST", "request", "verify_sha", "Boolean required")
    result = get_asset_ref(repository=repository, library_id=library_id, asset_id=asset_id,
                          expected_version=expected_version, expected_sha256=expected_sha256,
                          expected_product_id=expected_product_id, expected_sku_id=expected_sku_id)
    result["operation"] = "inspect_asset_ref"
    if result["status"] != "OK":
        return result
    record = result["items"][0]["record"]
    if record["usage_permission"] == "DENY":
        result.update(status="BLOCKED", items=[])
        result["diagnostics"].append(_diagnostic("PERMISSION_DENIED", "permission", "usage_permission",
                                               "Explicit DENY; no file inspection performed"))
        return result
    inspected = repository.inspect_file(asset_id, verify_sha=verify_sha,
        **_kwargs(expected_product_id=expected_product_id, expected_sku_id=expected_sku_id))
    result["repository_evidence"].append(deepcopy(inspected))
    result["items"] = []
    if (not inspected["records"] or any(inspected["records"][0].get(k) != record[k]
                                      for k in ("asset_id", "version", "sha256", "category", "product_id", "sku_id"))):
        result["status"] = "BLOCKED"
        result["diagnostics"].append(_diagnostic("RESULT_IDENTITY_CHANGED", "consistency", "records/0",
                                               "Inspection differs from the selected snapshot"))
    elif inspected["status"] != "OK":
        result["status"] = "BLOCKED"
    else:
        result["items"] = [_view(inspected["records"][0], inspected)]
    return result


def classify_failure(error):
    """Describe, never catch/replace the caller's original exception."""
    code = getattr(error, "code", None)
    category = ("CONFIG_ERROR" if code and (code.startswith("CONFIG_") or code in {
        "DEVICE_ID_MISMATCH", "DEVICE_ID_INVALID", "READER_NOT_VALIDATED", "REGISTRY_REF_MISMATCH"}) else
        "PATH_RESOLUTION_FAILED" if code == "PATH_RESOLUTION_FAILED" else
        "SCHEMA_INVALID" if code in {"SCHEMA_INVALID", "REGISTRY_INVALID"} else
        "PERMISSION_DENIED" if code == "PERMISSION_DENIED" else "UNKNOWN_ERROR")
    return dict(category=category, original=error.to_dict() if hasattr(error, "to_dict") else
                dict(type=type(error).__name__, message=str(error)),
                cause=dict(type=type(error.__cause__).__name__, code=getattr(error.__cause__, "code", None),
                           message=str(error.__cause__)) if error.__cause__ else None)


def _legacy_need(condition, location, message):
    _need(condition, "ADAPTER_LEGACY_INPUT_INVALID", "legacy_input", location, message)


def _sha_text(value):
    return type(value) is str and re.fullmatch(_SHA_PATTERN, value) is not None


def _ref_shape(value):
    # Exact frozen lexical pattern only; never claims file existence or safety.
    return (type(value) is dict and {"root", "relative_path", "sha256"} <= set(value)
            <= {"root", "relative_path", "sha256", "field"}
            and type(value["root"]) is str and value["root"] in _ROOTS
            and type(value["relative_path"]) is str
            and re.fullmatch(_RELATIVE_PATTERN, value["relative_path"]) is not None
            and re.search(r"\.zip!", value["relative_path"], re.I) is None
            and _sha_text(value["sha256"])
            and ("field" not in value or type(value["field"]) is str and bool(value["field"].strip())))


def _proposal(record, identity):
    return dict(contract_version=PROPOSAL_VERSION, legacy_record=deepcopy(record), legacy_identity=deepcopy(identity),
                proposed_fields=dict(category=None, resource_root=None, source_refs=None), field_evidence={},
                unresolved_fields=[], diagnostics=[], status="INSUFFICIENT_EVIDENCE", field_status="NEEDS_EVIDENCE",
                runtime_readable=False, full_registry_validation="NOT_RUN", authorization="NOT_EVALUATED",
                locator_runtime_validation="NOT_RUN", source_integrity="DECLARED_NOT_VERIFIED")


def plan_legacy_record(*, legacy_record, legacy_identity, field_decisions):
    """Pure per-record proposals; no Registry construction, imports or IO."""
    _legacy_need(type(legacy_record) is dict, "legacy_record", "One explicit record object required")
    _legacy_need(type(legacy_identity) is dict, "legacy_identity", "Explicit original/member identity required")
    required = {"archive_sha256", "member_path", "member_sha256", "registry_id", "record_pointer",
                "asset_id", "version", "asset_sha256", "legacy_record_payload_sha256"}
    _legacy_need(required <= set(legacy_identity) <= required | {"declared_original_source_sha256"},
                 "legacy_identity", "Exact identity fields required")
    for k in ("archive_sha256", "member_sha256", "asset_sha256", "legacy_record_payload_sha256"):
        _legacy_need(_sha_text(legacy_identity[k]), k, "Lowercase digest required")
    if "declared_original_source_sha256" in legacy_identity:
        _legacy_need(_sha_text(legacy_identity["declared_original_source_sha256"]),
                     "declared_original_source_sha256", "Source digest is a separate declaration")
    for k in ("member_path", "registry_id", "asset_id"):
        _legacy_need(type(legacy_identity[k]) is str and bool(legacy_identity[k].strip()), k, "Text identity required")
    _legacy_need(type(legacy_identity["record_pointer"]) is str and re.fullmatch(r"/assets/(0|[1-9][0-9]*)",
        legacy_identity["record_pointer"]) is not None, "record_pointer", "Explicit record pointer required")
    try:
        raw = json.dumps(legacy_record, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise LibraryAdapterError("ADAPTER_LEGACY_INPUT_INVALID", "legacy_input", "legacy_record", str(exc)) from exc
    _legacy_need(hashlib.sha256(raw).hexdigest() == legacy_identity["legacy_record_payload_sha256"],
                 "legacy_record_payload_sha256", "Record payload differs from explicit pin")
    for field, key in (("asset_id", "asset_id"), ("version", "version"), ("sha256", "asset_sha256")):
        _legacy_need(field in legacy_record and legacy_record[field] == legacy_identity[key], field, "Record identity mismatch")
    _legacy_need(legacy_record["version"] is None or type(legacy_record["version"]) is str,
                 "version", "Legacy text/null version required; no value is repaired")
    _legacy_need(type(field_decisions) is dict, "field_decisions", "Explicit decision set required")
    allowed = {"contract_version", "subject", "category", "resource_root", "source_refs", "out_of_scope"}
    _legacy_need({"contract_version", "subject"} <= set(field_decisions) <= allowed,
                 "field_decisions", "Unknown/missing decision fields")
    _legacy_need(field_decisions["contract_version"] == DECISION_VERSION, "contract_version", "Unsupported decision contract")
    result = _proposal(legacy_record, legacy_identity)
    subject = dict(registry_member_sha256=legacy_identity["member_sha256"],
                   record_pointer=legacy_identity["record_pointer"], record_payload_sha256=legacy_identity["legacy_record_payload_sha256"],
                   asset_id=legacy_identity["asset_id"], version=legacy_identity["version"], asset_sha256=legacy_identity["asset_sha256"])
    if field_decisions["subject"] != subject:
        result.update(status="CONFLICT", field_status="CONFLICT")
        result["diagnostics"].append(_diagnostic("FIELD_DECISION_CONFLICT", "legacy_mapping", "subject", "Decision is for another record"))
        return result
    if "out_of_scope" in field_decisions:
        out = field_decisions["out_of_scope"]
        _legacy_need(not set(field_decisions) & {"category", "resource_root", "source_refs"}, "out_of_scope", "Exclusive decision required")
        _legacy_need(type(out) is dict and set(out) == {"reason", "decision_ref"}
                     and type(out["reason"]) is str and bool(out["reason"].strip()) and _ref_shape(out["decision_ref"]),
                     "out_of_scope", "Reason and declared evidence required")
        result.update(status="NOT_APPLICABLE", field_status="OUT_OF_SCOPE")
        result["field_evidence"]["out_of_scope"] = deepcopy(out)
        return result
    for field, code in (("category", "CATEGORY_UNRESOLVED"), ("resource_root", "RESOURCE_BINDING_UNRESOLVED"),
                        ("source_refs", "SOURCE_REFS_UNRESOLVED")):
        decision = field_decisions.get(field)
        decision_keys = {"value", "locator", "decision_ref"} if field == "resource_root" else {"value", "decision_ref"}
        if type(decision) is dict:
            _legacy_need(set(decision) <= decision_keys, field, "Unknown decision keys are not validation credentials")
        valid = type(decision) is dict and set(decision) == decision_keys
        valid = valid and _ref_shape(decision["decision_ref"])
        value = decision.get("value") if type(decision) is dict else None
        if field == "category":
            valid = valid and type(value) is str and value in LIBRARY_CATEGORIES
        elif field == "source_refs":
            valid = valid and type(value) is list and bool(value) and all(_ref_shape(r) for r in value)
        else:
            locator = decision.get("locator") if type(decision) is dict else None
            valid = (valid and value == "RESOURCE_ROOT" and type(locator) is dict
                     and set(locator) == {"expected_device_id", "config_sha256", "logical_root", "relative_path"}
                     and type(locator["expected_device_id"]) is str and bool(locator["expected_device_id"].strip())
                     and _sha_text(locator["config_sha256"]) and locator["logical_root"] == "RESOURCE_ROOT"
                     and locator["relative_path"] == legacy_record.get("relative_path")
                     and type(locator["relative_path"]) is str and re.fullmatch(_RELATIVE_PATTERN, locator["relative_path"]) is not None)
        if not valid:
            if field == "source_refs" and type(value) is list and not value:
                result["proposed_fields"][field] = []
            result["unresolved_fields"].append(field)
            result["diagnostics"].append(_diagnostic(code, "legacy_mapping", field, "Explicit consistent field evidence required"))
            if field == "resource_root" and type(decision) is dict and type(decision.get("locator")) is dict:
                if decision["locator"].get("relative_path") != legacy_record.get("relative_path"):
                    result["diagnostics"].append(_diagnostic("SEPARATE_PATH_DECISION_REQUIRED", "legacy_mapping", "relative_path", "Fourth field is not changed"))
            continue
        if field in legacy_record and legacy_record[field] != value:
            result["diagnostics"].append(_diagnostic("FIELD_DECISION_CONFLICT", "legacy_mapping", field, "Existing field differs; never overwrite"))
            result.update(status="CONFLICT", field_status="CONFLICT")
            continue
        result["proposed_fields"][field] = deepcopy(value)
        result["field_evidence"][field] = dict(decision=deepcopy(decision), integrity="DECLARED_NOT_VERIFIED")
    if result["status"] == "CONFLICT":
        return result
    if not result["unresolved_fields"]:
        result.update(status="PROPOSED", field_status="FIELD_PROPOSAL_COMPLETE")
        if legacy_record["version"] is None:
            result["status"] = "NEEDS_REVIEW"
            result["diagnostics"].append(_diagnostic("OTHER_CONTRACT_REVIEW_REQUIRED", "legacy_mapping", "version", "Null version preserved, not repaired"))
    return result


def propose_legacy_mapping(record, *, legacy_identity=None, field_decisions=None):
    """R02 convenience name; absent evidence never triggers guessed defaults."""
    _legacy_need(type(record) is dict, "record", "One explicit record required")
    if legacy_identity is None or field_decisions is None:
        result = _proposal(record, legacy_identity)
        result["unresolved_fields"] = ["category", "resource_root", "source_refs"]
        result["diagnostics"].append(_diagnostic("LEGACY_EVIDENCE_REQUIRED", "legacy_mapping", "legacy_identity", "No record identity/decisions supplied"))
        return result
    return plan_legacy_record(legacy_record=record, legacy_identity=legacy_identity, field_decisions=field_decisions)


# R02 names refer to the same implementation, not separate query engines.
query_library = query_assets
get_library_item = get_asset_ref
inspect_library_item = inspect_asset_ref
