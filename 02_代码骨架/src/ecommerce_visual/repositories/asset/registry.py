"""Validated metadata snapshot with a factory-bound local Registry reader."""
from collections.abc import Mapping
from copy import deepcopy
import hashlib
import json
import os
import re
import stat
from typing import Protocol, TypedDict

from ecommerce_visual.models.asset.asset_model import AssetRegistry
from ecommerce_visual.infrastructure.paths.path_resolver import PathResolutionError, resolve_path
from ecommerce_visual.validators.asset.registry_validator import (
    SCHEMA_PATH, SCHEMA_SHA256, validate_registry,
)
from ecommerce_visual.repositories.asset.reader import validate_binding, check_current

RESULT_VERSION = "v2.asset-repository-result/0.1.0"
_UNSET = object()


class RepositoryResult(TypedDict):
    result_version: str
    operation: str
    status: str
    registry_id: str
    records: list[dict]
    file: dict | None
    integrity: dict
    context_check: str
    authorization: str
    fact_authority: str
    product_sku_ownership: str
    errors: list


class RepositoryError(Exception):
    def __init__(self, code, stage, location, message, upstream=None):
        self.code, self.stage, self.location = code, stage, location
        self.message, self.upstream = message, deepcopy(upstream)
        super().__init__(f"{code} [{stage}] {location}: {message}")

    def to_dict(self):
        return dict(result_version=RESULT_VERSION, code=self.code, stage=self.stage,
                    location=self.location, message=self.message, upstream=deepcopy(self.upstream))


class AssetRepository(Protocol):
    def get(self, asset_id, *, expected_product_id=_UNSET, expected_sku_id=_UNSET) -> RepositoryResult: ...
    def query(self, *, product_id=_UNSET, sku_id=_UNSET, asset_type=_UNSET,
              category=_UNSET, offset=0, limit=100) -> RepositoryResult: ...
    def inspect_file(self, asset_id, *, verify_sha=False,
                     expected_product_id=_UNSET, expected_sku_id=_UNSET) -> RepositoryResult: ...


def _fail(code, stage, location, message, upstream=None):
    cause = ValueError(message)
    raise RepositoryError(code, stage, location, message, upstream) from cause


class JsonAssetRepository:
    """Create via open() with one verified Reader/configuration identity."""
    __slots__ = ("__registry_id", "__index", "__identity", "__roots", "__reader")

    def __init__(self):
        raise TypeError("Use JsonAssetRepository.open with an explicit reader")

    @classmethod
    def open(cls, registry_ref, *, device_config, reader):
        if registry_ref is None or (isinstance(registry_ref, (str, Mapping)) and not registry_ref):
            _fail("REGISTRY_MISSING", "open", "registry_ref", "Explicit Registry reference required")
        if device_config is None:
            _fail("CONFIG_INVALID", "open", "device_config", "Previously validated device config required")
        if not callable(reader):
            _fail("REGISTRY_READ_FAILED", "read", "reader", "Explicit approved reader required")
        validate_binding(reader, device_config, registry_ref)
        try:
            data = reader(deepcopy(registry_ref))
        except RepositoryError:
            raise  # Preserve the factory Reader's code, location and original cause.
        except FileNotFoundError as exc:
            raise RepositoryError("REGISTRY_MISSING", "read", "registry_ref", str(exc),
                                  {"type": type(exc).__name__, "message": str(exc)}) from exc
        except Exception as exc:
            upstream = {"type": type(exc).__name__, "message": str(exc)}
            if hasattr(exc, "report"):
                upstream["report"] = deepcopy(exc.report)
            raise RepositoryError("REGISTRY_READ_FAILED", "read", "registry_ref", str(exc), upstream) from exc
        # Detach once; validation, ID uniqueness, and model see the same values.
        data = deepcopy(data)
        validation = validate_registry(data)
        if not validation["valid"]:
            schema_error = any(e.get("keyword") == "schema" for e in validation["errors"])
            _fail("SCHEMA_INVALID" if schema_error else "REGISTRY_INVALID", "validate", "",
                  "Registry validation failed", validation)
        # Validator also accepts the public model; preserve that compatibility.
        if isinstance(data, AssetRegistry):
            data = data.to_dict()
        ids = set()
        for i, asset in enumerate(data["assets"]):
            if asset["asset_id"] in ids:
                _fail("DUPLICATE_ASSET_ID", "index", f"/assets/{i}/asset_id", "Repeated asset_id")
            ids.add(asset["asset_id"])
        model = AssetRegistry.from_dict(data)
        try:
            raw = SCHEMA_PATH.read_bytes()
            if hashlib.sha256(raw).hexdigest() != SCHEMA_SHA256:
                raise ValueError("Frozen Schema SHA mismatch")
            identity = json.loads(raw)["$defs"]["identity"]
        except (OSError, ValueError, KeyError) as exc:
            raise RepositoryError("SCHEMA_INVALID", "schema", "$defs.identity", str(exc)) from exc
        obj = object.__new__(cls)
        obj.__registry_id = model.registry_id
        obj.__index = {a.asset_id: a for a in model.assets}
        obj.__identity = deepcopy(identity)
        obj.__roots = deepcopy(dict(device_config["roots"]))
        obj.__reader = reader
        return obj

    def _id(self, value, code, location, *, nullable=False):
        if nullable and value is None:
            return
        spec = self.__identity
        if (type(value) is not str or len(value) < spec["minLength"]
                or re.search(spec["pattern"], value) is None):
            _fail(code, "request", location, "Expected identity allowed by the pinned Schema")

    def _result(self, operation, records, status="OK", context="NOT_REQUESTED"):
        check_current(self.__reader)
        return dict(result_version=RESULT_VERSION, operation=operation, status=status,
                    registry_id=self.__registry_id, records=[a.to_dict() for a in records],
                    file=None, integrity=dict(status="NOT_CHECKED", expected=None, actual=None),
                    context_check=context, authorization="NOT_EVALUATED", fact_authority="NOT_EVALUATED",
                    product_sku_ownership="NOT_TESTED", errors=[])

    def get(self, asset_id, *, expected_product_id=_UNSET, expected_sku_id=_UNSET):
        self._id(asset_id, "INVALID_ASSET_ID", "asset_id")
        for name, value in [("expected_product_id", expected_product_id), ("expected_sku_id", expected_sku_id)]:
            if value is not _UNSET:
                self._id(value, "INVALID_QUERY", name, nullable=True)
        asset = self.__index.get(asset_id)
        if asset is None:
            return self._result("get", [], "NOT_FOUND")
        for field, value, code in [("product_id", expected_product_id, "PRODUCT_ID_MISMATCH"),
                                    ("sku_id", expected_sku_id, "SKU_ID_MISMATCH")]:
            if value is not _UNSET and getattr(asset, field) != value:
                _fail(code, "context", field, "Requested context differs from Registry metadata")
        requested = expected_product_id is not _UNSET or expected_sku_id is not _UNSET
        return self._result("get", [asset], context="MATCH" if requested else "NOT_REQUESTED")

    def query(self, *, product_id=_UNSET, sku_id=_UNSET, asset_type=_UNSET,
              category=_UNSET, offset=0, limit=100):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 1000:
            _fail("INVALID_QUERY", "request", "pagination", "offset >= 0 and limit 1..1000, non-bool integers")
        for name, value in [("product_id", product_id), ("sku_id", sku_id)]:
            if value is not _UNSET:
                self._id(value, "INVALID_QUERY", name, nullable=True)
        for name, value in [("asset_type", asset_type), ("category", category)]:
            if value is not _UNSET and (type(value) is not str or not value.strip()):
                _fail("INVALID_QUERY", "request", name, "Expected nonempty exact text filter")
        filters = dict(product_id=product_id, sku_id=sku_id, asset_type=asset_type, category=category)
        matches = [self.__index[key] for key in sorted(self.__index)
                   if all(value is _UNSET or getattr(self.__index[key], name) == value for name, value in filters.items())]
        return self._result("query", matches[offset:offset + limit])

    def inspect_file(self, asset_id, *, verify_sha=False,
                     expected_product_id=_UNSET, expected_sku_id=_UNSET) -> RepositoryResult:
        """Inspect only the selected asset, never expand source/approval refs.

        Resolver results are preserved, including sha_status=NOT_CHECKED.
        Hashing is separate. Rechecks detect ordinary file replacement/change;
        this is not an OS sandbox against adversarial concurrent link mutation.
        Use only controlled local directories until that threat is reviewed.
        """
        if type(verify_sha) is not bool:
            _fail("INVALID_QUERY", "request", "verify_sha", "Expected bool")
        result = self.get(asset_id, expected_product_id=expected_product_id,
                          expected_sku_id=expected_sku_id)
        result["operation"] = "inspect_file"
        if result["status"] == "NOT_FOUND":
            return result
        record = result["records"][0]

        def resolve():
            try:
                return resolve_path(record["resource_root"], record["relative_path"], self.__roots)
            except PathResolutionError as exc:
                raise RepositoryError("PATH_RESOLUTION_FAILED", "resolve", exc.location, str(exc),
                                      dict(code=exc.code, location=exc.location, message=str(exc))) from exc

        result["file"] = resolve()
        if not verify_sha:
            return result
        expected = record["sha256"]
        location = result["file"]["resolved_path"]

        def unavailable(code, message, upstream=None):
            result["status"] = "BLOCKED"
            result["integrity"] = dict(status="UNAVAILABLE", expected=expected, actual=None)
            result["errors"].append(RepositoryError(code, "integrity", location, message, upstream).to_dict())
            return result

        if result["file"]["target_status"] != "FILE":
            state = result["file"]["target_status"]
            return unavailable("FILE_UNAVAILABLE" if state == "MISSING" else "FILE_TYPE_UNSUPPORTED",
                               "Cannot hash target state " + state, result["file"].get("target_error"))
        # Reuse the approved resolver, not a new link/boundary implementation.
        repeated = resolve()
        if repeated != result["file"]:
            return unavailable("FILE_CHANGED_DURING_READ", "Resolution changed before opening")

        def fingerprint(info):
            # Windows Python 3.12 stat/fstat expose different ctime semantics.
            # Compare common fields across interfaces; compare ctime only
            # between the two observations of the same open handle below.
            return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
                    info.st_mtime_ns)

        descriptor = None
        try:
            initial = os.stat(location)
            descriptor = os.open(location, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0))
            stream = os.fdopen(descriptor, "rb")
            descriptor = None  # The stream now owns it, including error paths.
            with stream:
                opened = os.fstat(stream.fileno())
                if not stat.S_ISREG(opened.st_mode):
                    return unavailable("FILE_TYPE_UNSUPPORTED", "Opened object is not a regular file")
                if fingerprint(initial) != fingerprint(opened):
                    return unavailable("FILE_CHANGED_DURING_READ", "Object replaced before reading")
                digest = hashlib.sha256()
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
                final = os.fstat(stream.fileno())
                current = os.stat(location)
                if (fingerprint(opened) != fingerprint(final)
                        or opened.st_ctime_ns != final.st_ctime_ns
                        or fingerprint(final) != fingerprint(current)):
                    return unavailable("FILE_CHANGED_DURING_READ", "Object changed during reading")
            if resolve() != result["file"]:
                return unavailable("FILE_CHANGED_DURING_READ", "Resolution changed after reading")
        except OSError as exc:
            return unavailable("FILE_READ_FAILED", str(exc),
                               dict(type=type(exc).__name__, message=str(exc), repr=repr(exc),
                                    errno=exc.errno, winerror=getattr(exc, "winerror", None)))
        finally:
            if descriptor is not None:
                os.close(descriptor)
        actual = digest.hexdigest()
        matches = actual == expected
        result["integrity"] = dict(status="MATCH" if matches else "MISMATCH", expected=expected, actual=actual)
        if not matches:
            result["status"] = "BLOCKED"
            result["errors"].append(RepositoryError("SHA_MISMATCH", "integrity", location,
                                                    "Asset bytes differ from Registry SHA256").to_dict())
        return result
