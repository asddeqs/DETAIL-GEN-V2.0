"""Classify a local asset Registry before assembling the existing reader."""

from dataclasses import dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import stat
from typing import Literal

from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
from ecommerce_visual.models.asset.asset_model import SCHEMA_VERSION
from ecommerce_visual.repositories.asset.reader import MAX_REGISTRY_BYTES, ReaderFactory
from ecommerce_visual.repositories.asset.registry import JsonAssetRepository
from ecommerce_visual.validators.asset.registry_validator import validate_registry


class RegistryPreflightError(ValueError):
    def __init__(self, code, message, *, details=()):
        super().__init__(message)
        self.code = code
        self.details = details


@dataclass(frozen=True)
class RegistryPreflight:
    route: Literal["V1_PENDING_CONVERSION", "V2_PASS_THROUGH"]
    path: Path
    schema_version: str
    sha256: str
    record_count: int


def _fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _read_registry(path):
    try:
        before = path.stat()
        if not stat.S_ISREG(before.st_mode):
            raise RegistryPreflightError("REGISTRY_NOT_FILE", "Registry must be a regular file")
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            raw = stream.read(MAX_REGISTRY_BYTES + 1)
            after = os.fstat(stream.fileno())
        current = path.stat()
        if (_fingerprint(opened) != _fingerprint(after)
                or opened.st_ctime_ns != after.st_ctime_ns
                or _fingerprint(before) != _fingerprint(current)
                or _fingerprint(after) != _fingerprint(current)):
            raise RegistryPreflightError("REGISTRY_CHANGED", "Registry changed during the read")
        if len(raw) > MAX_REGISTRY_BYTES:
            raise RegistryPreflightError("REGISTRY_TOO_LARGE", "Registry exceeds the reader's size limit")
        return raw
    except OSError as exc:
        raise RegistryPreflightError("REGISTRY_READ_FAILED", str(exc)) from exc


def _unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _finite_number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("Nonfinite JSON number")
    return value


def inspect_registry_file(path, *, expected_sha256=None):
    """Classify one explicit file. A V1 result is evidence for conversion only."""
    result, _ = _inspect_with_data(path, expected_sha256=expected_sha256)
    return result


def _inspect_with_data(path, *, expected_sha256):
    path = Path(path).absolute()
    raw = _read_registry(path)
    digest = sha256(raw).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise RegistryPreflightError("REGISTRY_SHA_MISMATCH", "Registry differs from the expected SHA256")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys,
                          parse_constant=_finite_number, parse_float=_finite_number)
    except (ValueError, RecursionError) as exc:
        raise RegistryPreflightError("REGISTRY_JSON_INVALID", str(exc)) from exc
    if not isinstance(data, dict):
        raise RegistryPreflightError("REGISTRY_STRUCTURE_INVALID", "Registry must be a JSON object")
    version = data.get("schema_version")
    if version not in ("1.0", SCHEMA_VERSION):
        raise RegistryPreflightError("REGISTRY_VERSION_UNSUPPORTED", f"Unsupported Registry version: {version!r}")
    if version == SCHEMA_VERSION:
        check = validate_registry(data)
        if not check["valid"]:
            raise RegistryPreflightError("REGISTRY_V2_INVALID", "Registry failed the existing V2 schema",
                                         details=tuple(check["errors"]))
    registry_id, rows = data.get("registry_id"), data.get("assets")
    if not isinstance(registry_id, str) or not registry_id.strip() or not isinstance(rows, list):
        raise RegistryPreflightError("REGISTRY_STRUCTURE_INVALID", "Registry ID and assets array are required")
    seen = set()
    for index, row in enumerate(rows):
        asset_id = row.get("asset_id") if isinstance(row, dict) else None
        if not isinstance(asset_id, str) or not asset_id.strip():
            raise RegistryPreflightError("REGISTRY_STRUCTURE_INVALID", f"/assets/{index}/asset_id is required")
        if asset_id in seen:
            raise RegistryPreflightError("DUPLICATE_ASSET_ID", f"/assets/{index}/asset_id is repeated")
        seen.add(asset_id)
    route = "V2_PASS_THROUGH" if version == SCHEMA_VERSION else "V1_PENDING_CONVERSION"
    return RegistryPreflight(route, path, version, digest, len(rows)), data


def open_checked_v2_registry(check, *, registry_ref, device_config,
                             expected_config_sha256, expected_device_id):
    """Opt-in handoff to the existing factory and Repository using the original file."""
    if check.route != "V2_PASS_THROUGH":
        raise RegistryPreflightError("REGISTRY_CONVERSION_PENDING", "Only a checked V2 Registry can be opened")
    reader = ReaderFactory.create(device_config=device_config, registry_ref=registry_ref,
                                  expected_config_sha256=expected_config_sha256,
                                  expected_device_id=expected_device_id)
    bound = reader.device_config.describe()["registry_ref"]
    located = resolve_path(bound["root"], bound["relative_path"], reader.device_config["roots"])
    bound_path = Path(located["resolved_path"])
    if bound_path != check.path.resolve():
        raise RegistryPreflightError("REGISTRY_PATH_MISMATCH", "The Reader points to a different Registry")
    if sha256(_read_registry(bound_path)).hexdigest() != check.sha256:
        raise RegistryPreflightError("REGISTRY_SHA_MISMATCH", "Registry changed after preflight")
    repository = JsonAssetRepository.open(registry_ref, device_config=reader.device_config, reader=reader)
    if sha256(_read_registry(bound_path)).hexdigest() != check.sha256:
        raise RegistryPreflightError("REGISTRY_SHA_MISMATCH", "Registry changed during Repository assembly")
    return repository
