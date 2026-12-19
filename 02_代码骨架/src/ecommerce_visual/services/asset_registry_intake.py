"""Route a checked Registry to the existing Repository or a V1 read-only trial."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ecommerce_visual.infrastructure.paths.path_resolver import PathResolutionError, resolve_path
from ecommerce_visual.repositories.asset.reader import ReaderFactory
from ecommerce_visual.repositories.asset.registry import JsonAssetRepository

from .asset_registry_legacy_conversion import convert_legacy_record
from .asset_registry_preflight import (
    RegistryPreflight, RegistryPreflightError, _inspect_with_data,
    inspect_registry_file, open_checked_v2_registry,
)


@dataclass(frozen=True)
class LegacyAssetTrial:
    asset_id: str
    legacy_identity: dict
    field_decisions: dict
    candidate_ref: dict
    registry_id: str
    created_at: str
    historical_approval_sha256: str | None = None


@dataclass(frozen=True)
class RegistryIntake:
    source: RegistryPreflight
    active: RegistryPreflight
    repository: JsonAssetRepository
    diagnostics: tuple = ()


def _read_bound_file(root, relative, roots, *, location):
    try:
        located = resolve_path(root, relative, roots)
        if located["target_status"] != "FILE":
            raise RegistryPreflightError("LEGACY_FILE_UNAVAILABLE", f"{location}: {located['target_status']}")
        return Path(located["resolved_path"]).read_bytes()
    except (OSError, PathResolutionError) as exc:
        raise RegistryPreflightError("LEGACY_FILE_UNAVAILABLE", f"{location}: {exc}") from exc


def _verify_ref(ref, roots, location):
    raw = _read_bound_file(ref["root"], ref["relative_path"], roots, location=location)
    if sha256(raw).hexdigest() != ref["sha256"]:
        raise RegistryPreflightError("LEGACY_EVIDENCE_SHA_MISMATCH", location)
    return raw


def _verify_source_record(data, row, identity, refs, roots):
    linked = False
    index = int(identity["record_pointer"].split("/")[-1])
    for ref in refs:
        raw = _verify_ref(ref, roots, "source_refs")
        if ref["sha256"] != identity["member_sha256"]:
            continue
        try:
            snapshot = json.loads(raw)
            linked |= (snapshot["registry_id"] == data["registry_id"]
                       and snapshot["assets"][index] == row)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise RegistryPreflightError("LEGACY_RECORD_EVIDENCE_INVALID", identity["record_pointer"]) from exc
    if not linked:
        raise RegistryPreflightError("LEGACY_RECORD_EVIDENCE_MISMATCH", identity["record_pointer"])


def _verify_historical_approval(trial, row, roots):
    if row["usage_permission"] in ("DENY", "REVIEW_REQUIRED"):
        return
    if not row.get("approval_source") or not trial.historical_approval_sha256:
        raise RegistryPreflightError("APPROVAL_SOURCE_MISSING", "Historical approval path and SHA256 are required")
    raw = _verify_ref({"root": "PROJECT_ROOT", "relative_path": row["approval_source"],
                       "sha256": trial.historical_approval_sha256}, roots, "approval_source")
    try:
        approval = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise RegistryPreflightError("APPROVAL_SOURCE_INVALID", "Historical approval is not readable JSON") from exc
    if not isinstance(approval, dict) or approval.get("product_id", row["product_id"]) != row["product_id"]:
        raise RegistryPreflightError("APPROVAL_SOURCE_INVALID", "Historical approval has the wrong structure or product")


def _publish_candidate(path, data):
    raw = (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(raw)
        # Windows rename rejects an existing destination. POSIX rename replaces
        # it, so use an exclusive hard link there to publish without overwrite.
        if os.name == "nt":
            temporary.rename(path)
        else:
            os.link(temporary, path)
    except FileExistsError as exc:
        raise RegistryPreflightError("LEGACY_CANDIDATE_EXISTS", str(path)) from exc
    except OSError as exc:
        raise RegistryPreflightError("LEGACY_CANDIDATE_WRITE_FAILED", str(exc)) from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return inspect_registry_file(path, expected_sha256=sha256(raw).hexdigest())


def open_asset_registry(*, source_path, registry_ref, device_config, expected_config_sha256,
                        expected_device_id, expected_source_sha256=None, legacy_trial=None):
    """Open V2 unchanged or create and open one evidenced V1 trial record."""
    source, data = _inspect_with_data(source_path, expected_sha256=expected_source_sha256)
    reader_args = dict(device_config=device_config, expected_config_sha256=expected_config_sha256,
                       expected_device_id=expected_device_id)
    if source.route == "V2_PASS_THROUGH":
        repository = open_checked_v2_registry(source, registry_ref=registry_ref, **reader_args)
        return RegistryIntake(source, source, repository)

    if legacy_trial is None:
        raise RegistryPreflightError("REGISTRY_CONVERSION_PENDING", "V1 requires explicit conversion evidence")
    if expected_source_sha256 is None:
        raise RegistryPreflightError("LEGACY_SOURCE_PIN_MISSING", "V1 requires the expected source SHA256")
    trial = legacy_trial
    row = next((item for item in data["assets"] if item["asset_id"] == trial.asset_id), None)
    if row is None:
        raise RegistryPreflightError("LEGACY_ASSET_NOT_FOUND", trial.asset_id)
    identity = trial.legacy_identity
    if (identity.get("registry_id") != data["registry_id"]
            or identity.get("declared_original_source_sha256", identity.get("member_sha256")) != source.sha256):
        raise RegistryPreflightError("LEGACY_SOURCE_EVIDENCE_MISMATCH", "Mapping refers to a different Registry")
    for key in ("relative_path", "usage_permission", "usage_scope", "product_id"):
        if key not in row:
            raise RegistryPreflightError("LEGACY_FIELD_MISSING", key)
    reader = ReaderFactory.create(registry_ref=trial.candidate_ref, **reader_args)
    config = reader.device_config
    roots = config["roots"]
    content = _read_bound_file("RESOURCE_ROOT", row["relative_path"], roots, location="asset")
    result = convert_legacy_record(legacy_record=row, legacy_identity=identity,
                                   field_decisions=trial.field_decisions, asset_bytes=content,
                                   registry_id=trial.registry_id, created_at=trial.created_at)
    if result["registry"] is None:
        raise RegistryPreflightError("LEGACY_CONVERSION_BLOCKED", "V1 conversion was rejected",
                                     details=tuple(result["diagnostics"]))

    fields = result["field_evidence"]
    locator = fields["resource_root"]["decision"]["locator"]
    if locator["config_sha256"] != expected_config_sha256 or locator["expected_device_id"] != expected_device_id:
        raise RegistryPreflightError("LEGACY_RESOURCE_BINDING_MISMATCH", "Resource mapping is for another device config")
    for name, field in fields.items():
        _verify_ref(field["decision"]["decision_ref"], roots, name)
    _verify_source_record(data, row, identity, fields["source_refs"]["decision"]["value"], roots)
    _verify_historical_approval(trial, row, roots)

    bound = config.describe()["registry_ref"]
    located = resolve_path(bound["root"], bound["relative_path"], roots)
    if located["target_status"] != "MISSING":
        raise RegistryPreflightError("LEGACY_CANDIDATE_EXISTS", bound["relative_path"])
    candidate = _publish_candidate(Path(located["resolved_path"]), result["registry"])
    repository = open_checked_v2_registry(candidate, registry_ref=trial.candidate_ref, **reader_args)
    return RegistryIntake(source, candidate, repository, tuple(result["diagnostics"]))
