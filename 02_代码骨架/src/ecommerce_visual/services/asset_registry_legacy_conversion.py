"""Build a one-record V2 Registry for a read-only migration trial."""

from copy import deepcopy
from hashlib import sha256

from ecommerce_visual.adapters.resources.library_refs import LibraryAdapterError, plan_legacy_record
from ecommerce_visual.models.asset.asset_model import SCHEMA_VERSION
from ecommerce_visual.validators.asset.registry_validator import validate_registry


_PRESERVED_FIELDS = (
    "asset_id", "asset_name", "asset_type", "product_id", "sku_id", "relative_path",
    "sha256", "source", "provenance", "evidence_level", "usage_restrictions",
    "version", "status", "created_at",
)


def convert_legacy_record(*, legacy_record, legacy_identity, field_decisions,
                          asset_bytes, registry_id, created_at):
    """Return a candidate Registry and diagnostics. Production permission is outside this trial."""
    try:
        plan = plan_legacy_record(legacy_record=legacy_record, legacy_identity=legacy_identity,
                                  field_decisions=field_decisions)
    except LibraryAdapterError as exc:
        return {"registry": None, "diagnostics": [exc.to_dict()]}

    diagnostics = list(plan["diagnostics"])
    result = {
        "registry": None,
        "diagnostics": diagnostics,
        "field_evidence": plan["field_evidence"],
        "legacy_identity": plan["legacy_identity"],
        "historical_permission": {
            key: deepcopy(legacy_record.get(key))
            for key in ("usage_permission", "usage_scope", "approval_source")
        },
    }
    if plan["status"] != "PROPOSED":
        if not diagnostics:
            diagnostics.append({"code": "LEGACY_MAPPING_BLOCKED", "location": "field_decisions",
                                "message": f"Mapping status: {plan['status']}"})
        return result

    if asset_bytes is None:
        diagnostics.append({"code": "ASSET_BYTES_MISSING", "location": "relative_path"})
        return result
    if sha256(asset_bytes).hexdigest() != legacy_identity["asset_sha256"]:
        diagnostics.append({"code": "ASSET_SHA_MISMATCH", "location": "sha256"})
        return result

    candidate = {key: deepcopy(legacy_record[key]) for key in _PRESERVED_FIELDS if key in legacy_record}
    candidate.update(deepcopy(plan["proposed_fields"]))
    for key in ("source_asset_ids", "source_asset_sha256"):
        if key in legacy_record:
            candidate[key] = deepcopy(legacy_record[key])

    permission = legacy_record.get("usage_permission")
    candidate["usage_permission"] = "DENY" if permission == "DENY" else "REVIEW_REQUIRED"
    candidate["usage_scope"] = []
    if permission not in ("DENY", "REVIEW_REQUIRED"):
        diagnostics.append({
            "code": "CURRENT_USAGE_NOT_ESTABLISHED", "location": "usage_permission",
            "message": "This read-only conversion records historical permission separately.",
        })
        if not legacy_record.get("approval_source"):
            diagnostics.append({"code": "APPROVAL_SOURCE_MISSING", "location": "approval_source"})

    proposed_registry = {
        "schema_version": SCHEMA_VERSION, "registry_id": registry_id,
        "created_at": created_at, "assets": [candidate],
    }
    validation = validate_registry(proposed_registry)
    if validation["valid"]:
        result["registry"] = proposed_registry
    else:
        diagnostics.extend({"code": "REGISTRY_V2_INVALID", **error} for error in validation["errors"])
    return result
