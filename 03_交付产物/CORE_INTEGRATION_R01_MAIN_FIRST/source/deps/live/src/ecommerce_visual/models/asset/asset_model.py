"""Registry 1.0.0 value objects; conversion is NOT Schema validation.

No IO, path resolution, permissions, facts, or runtime identity checks. Only
field presence, Python container/scalar types, unknown keys and the fixed
registry version are checked. Strings (including timestamps) stay untouched.
"""
from dataclasses import MISSING, dataclass, fields
from enum import Enum


SCHEMA_VERSION = "v2.asset-registry/1.0.0"


class _Absent(Enum):
    VALUE = 0


_UNSET = _Absent.VALUE


def _shape(cls, data):
    if type(data) is not dict:
        raise TypeError(f"{cls.__name__}: expected dict")
    definition = {f.name: f for f in fields(cls)}
    unknown = set(data) - definition.keys()
    if unknown:
        raise ValueError(f"{cls.__name__}: unknown fields {list(unknown)!r}")
    missing = [k for k, f in definition.items() if f.default is MISSING and k not in data]
    if missing:
        raise ValueError(f"{cls.__name__}: missing fields {missing!r}")
    # The omission marker is internal, not an accepted explicit JSON value.
    if any(value is _UNSET for value in data.values()):
        raise TypeError(f"{cls.__name__}: explicit omission marker is not Registry data")
    return dict(data)


def _text(obj, names, *, nullable=False, optional=False):
    for name in names:
        value = getattr(obj, name)
        if optional and value is _UNSET:
            continue
        if nullable and value is None:
            continue
        if type(value) is not str:
            raise TypeError(f"{type(obj).__name__}.{name}: expected str" + (" or null" if nullable else ""))


def _list(obj, name, item_type, *, optional=False):
    value = getattr(obj, name)
    if optional and value is _UNSET:
        return
    if type(value) is not list or any(type(item) is not item_type for item in value):
        raise TypeError(f"{type(obj).__name__}.{name}: expected list[{item_type.__name__}]")
    # Own list containers; never retain a caller's mutable input list.
    setattr(obj, name, list(value))


def _serialize(obj):
    result = {}
    for f in fields(obj):
        value = getattr(obj, f.name)
        if value is _UNSET:
            continue
        if type(value) is list:
            value = [item.to_dict() if isinstance(item, (AssetSourceRef, Asset)) else item for item in value]
        result[f.name] = value
    return result


@dataclass(slots=True)
class AssetSourceRef:
    root: str
    relative_path: str
    sha256: str
    field: str | _Absent = _UNSET

    def __post_init__(self):
        _text(self, ("root", "relative_path", "sha256"))
        _text(self, ("field",), optional=True)

    @classmethod
    def from_dict(cls, data):
        return cls(**_shape(cls, data))

    def to_dict(self):
        return _serialize(self)


@dataclass(slots=True)
class Asset:
    asset_id: str
    asset_name: str
    asset_type: str
    category: str
    relative_path: str
    resource_root: str
    sha256: str
    product_id: str | None
    sku_id: str | None
    version: str
    source: str
    provenance: str
    status: str
    evidence_level: str
    usage_permission: str
    usage_scope: list[str]
    usage_restrictions: list[str]
    created_at: str
    source_refs: list[AssetSourceRef]
    approval_source: str | _Absent = _UNSET
    source_asset_ids: list[str] | _Absent = _UNSET
    source_asset_sha256: str | _Absent = _UNSET

    def __post_init__(self):
        _text(self, ("asset_id", "asset_name", "asset_type", "category", "relative_path",
                     "resource_root", "sha256", "version", "source", "provenance", "status",
                     "evidence_level", "usage_permission", "created_at"))
        _text(self, ("product_id", "sku_id"), nullable=True)
        _text(self, ("approval_source", "source_asset_sha256"), optional=True)
        _list(self, "usage_scope", str)
        _list(self, "usage_restrictions", str)
        _list(self, "source_asset_ids", str, optional=True)
        _list(self, "source_refs", AssetSourceRef)

    @classmethod
    def from_dict(cls, data):
        values = _shape(cls, data)
        if type(values["source_refs"]) is not list:
            raise TypeError("Asset.source_refs: expected list")
        values["source_refs"] = [AssetSourceRef.from_dict(ref) for ref in values["source_refs"]]
        return cls(**values)

    def to_dict(self):
        return _serialize(self)


@dataclass(slots=True)
class AssetRegistry:
    schema_version: str
    registry_id: str
    created_at: str
    assets: list[Asset]
    updated_at: str | _Absent = _UNSET

    def __post_init__(self):
        _text(self, ("schema_version", "registry_id", "created_at"))
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"AssetRegistry.schema_version: expected {SCHEMA_VERSION}")
        _text(self, ("updated_at",), optional=True)
        _list(self, "assets", Asset)

    @classmethod
    def from_dict(cls, data):
        values = _shape(cls, data)
        if type(values["assets"]) is not list:
            raise TypeError("AssetRegistry.assets: expected list")
        values["assets"] = [Asset.from_dict(asset) for asset in values["assets"]]
        return cls(**values)

    def to_dict(self):
        return _serialize(self)
