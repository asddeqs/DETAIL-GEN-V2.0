"""P1 candidate: bounded read-only product source parsing; no repository or approvals."""
from dataclasses import dataclass
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re

from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path, PathResolutionError

DESCRIPTOR_VERSION = "product-source-descriptor/1.0.0"
INDEX_PROFILE = "product-index-csv/1.0.0"
MASTER_PROFILES = frozenset({"product-master-id/1.0.0", "product-master-product-id/1.0.0"})
COLUMNS = ("relative_path", "product_id", "name", "status", "sha256", "authority_note", "package_relative_path")


class SourceReadError(ValueError):
    def __init__(self, code, location, message):
        self.code, self.location = code, str(location)
        super().__init__(f"{code}: {location}: {message}")


def _require(ok, code, where, message):
    if not ok:
        raise SourceReadError(code, where, message)


def _text(value):
    return type(value) is str and bool(value.strip())


@dataclass(frozen=True)
class SourceRef:
    root: str
    relative_path: str
    sha256: str
    version: str

    def __post_init__(self):
        _require(all(_text(v) for v in (self.root, self.relative_path, self.version)),
                 "SOURCE_REF_INVALID", "source_ref", "Nonempty text required")
        _require(type(self.sha256) is str and re.fullmatch(r"[0-9a-f]{64}", self.sha256),
                 "SOURCE_REF_INVALID", "sha256", "Lowercase SHA256 required")


@dataclass(frozen=True)
class ReadEvidence:
    source: SourceRef
    raw: bytes
    actual_sha256: str


@dataclass(frozen=True)
class SourceDescriptor:
    evidence: ReadEvidence
    index: SourceRef
    index_profile: str
    master_profile: str
    masters: tuple  # (CSV relative_path, SourceRef); explicit original source, never package fallback


@dataclass(frozen=True)
class IndexReadResult:
    evidence: ReadEvidence
    rows: tuple  # original seven strings, including empty values
    unresolved_rows: tuple  # 1-based data row numbers; not CSV physical line numbers


@dataclass(frozen=True)
class IdentityReadResult:
    evidence: ReadEvidence
    product_id: str
    source_fields: tuple
    profile: str
    # No product facts, approval state, TaskPlan input or runtime readiness is produced.


def strict_json(raw, location="json"):
    """Reject all duplicate keys, constants, overflow floats and non-object roots."""
    def pairs(items):
        result = {}
        for key, value in items:
            _require(key not in result, "JSON_DUPLICATE_KEY", location, key)
            result[key] = value
        return result

    def constant(value):
        raise SourceReadError("JSON_NONFINITE", location, value)

    def number(value):
        result = float(value)
        _require(math.isfinite(result), "JSON_NONFINITE", location, value)
        return result

    _require(type(raw) is bytes, "JSON_INPUT_INVALID", location, "Expected original bytes")
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs,
                           parse_constant=constant, parse_float=number)
    except UnicodeError as exc:
        raise SourceReadError("ENCODING_INVALID", location, str(exc)) from exc
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, SourceReadError):
            raise
        raise SourceReadError("JSON_INVALID", location, str(exc)) from exc
    _require(type(value) is dict, "JSON_ROOT_INVALID", location, "Expected object")
    return value


class ProductSourceReader:
    """Explicit dependency injection. Reads local sources only; writes nothing."""
    def __init__(self, *, roots, max_bytes=16 * 1024 * 1024):
        _require(type(max_bytes) is int and max_bytes > 0, "LIMIT_INVALID", "max_bytes", "Positive integer required")
        self._roots = dict(roots)
        self._max_bytes = max_bytes

    @staticmethod
    def _stamp(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def _locate(self, ref):
        try:
            result = resolve_path(ref.root, ref.relative_path, self._roots)
        except PathResolutionError as exc:
            raise SourceReadError("SOURCE_PATH_INVALID", ref.relative_path, str(exc)) from exc
        _require(result["target_status"] == "FILE", "SOURCE_UNAVAILABLE", ref.relative_path, result["target_status"])
        return Path(result["resolved_path"])

    def _read_once(self, path):
        with path.open("rb") as stream:
            before = self._stamp(os.fstat(stream.fileno()))
            data = stream.read(self._max_bytes + 1)
            after = self._stamp(os.fstat(stream.fileno()))
        _require(len(data) <= self._max_bytes, "SOURCE_TOO_LARGE", path, "Read size limit exceeded")
        _require(before == after, "SOURCE_CHANGED_DURING_READ", path, "File changed during read")
        return data, after

    def read_verified(self, ref, *, expected_version):
        _require(type(ref) is SourceRef, "SOURCE_REF_INVALID", "source_ref", "Expected SourceRef")
        _require(_text(expected_version) and ref.version == expected_version,
                 "SOURCE_VERSION_MISMATCH", ref.relative_path, "Pinned source version differs")
        try:
            path = self._locate(ref)
            first, stamp = self._read_once(path)
            again = self._locate(ref)
            _require(path == again, "SOURCE_CHANGED_DURING_READ", path, "Resolved target changed")
            second, final = self._read_once(again)
            # Windows handle/path stat disagree on creation-time interpretation.
            # Compare ctime only between handle observations; path identity/size/mtime remain checked.
            _require(first == second and stamp == final and self._stamp(again.stat())[:4] == final[:4],
                     "SOURCE_CHANGED_DURING_READ", path, "Source changed between observations")
            _require(self._locate(ref) == path, "SOURCE_CHANGED_DURING_READ", path, "Source target changed")
        except OSError as exc:
            raise SourceReadError("SOURCE_IO_ERROR", ref.relative_path, str(exc)) from exc
        actual = hashlib.sha256(first).hexdigest()
        _require(actual == ref.sha256, "SOURCE_SHA_MISMATCH", ref.relative_path, "Pinned bytes differ")
        return ReadEvidence(ref, first, actual)

    def load_descriptor(self, ref):
        evidence = self.read_verified(ref, expected_version=DESCRIPTOR_VERSION)
        obj = strict_json(evidence.raw, ref.relative_path)
        _require(set(obj) == {"version", "index_profile", "master_profile", "index", "masters"},
                 "DESCRIPTOR_INVALID", ref.relative_path, "Exact descriptor fields required")
        _require(obj["version"] == DESCRIPTOR_VERSION, "SOURCE_VERSION_MISMATCH", "version", "Descriptor version differs")
        _require(obj["index_profile"] == INDEX_PROFILE and type(obj["master_profile"]) is str
                 and obj["master_profile"] in MASTER_PROFILES,
                 "PROFILE_UNSUPPORTED", "profile", "Explicit supported profiles required")
        def reference(value):
            _require(type(value) is dict and set(value) == {"root", "relative_path", "sha256", "version"},
                     "DESCRIPTOR_INVALID", "reference", "Exact source fields required")
            return SourceRef(**value)
        index = reference(obj["index"])
        _require(type(obj["masters"]) is list, "DESCRIPTOR_INVALID", "masters", "Expected list")
        masters, keys = [], set()
        for item in obj["masters"]:
            _require(type(item) is dict and set(item) == {"index_relative_path", "source"}
                     and _text(item["index_relative_path"]), "DESCRIPTOR_INVALID", "masters", "Explicit mapping required")
            key = item["index_relative_path"]
            _require(key not in keys, "DUPLICATE_SOURCE_MAPPING", key, "Repeated index source key")
            keys.add(key)
            masters.append((key, reference(item["source"])))
        return SourceDescriptor(evidence, index, obj["index_profile"], obj["master_profile"], tuple(masters))

    def inspect_index(self, descriptor):
        _require(type(descriptor) is SourceDescriptor and descriptor.index_profile == INDEX_PROFILE,
                 "PROFILE_UNSUPPORTED", "index", "Supported descriptor required")
        # Frozen dataclasses are replaceable: validate the complete value against pinned bytes.
        _require(type(descriptor.evidence) is ReadEvidence
                 and type(descriptor.evidence.source) is SourceRef,
                 "DESCRIPTOR_INVALID", "descriptor.evidence", "Pinned source evidence required")
        current = self.load_descriptor(descriptor.evidence.source)
        _require(current == descriptor, "DESCRIPTOR_INVALID", "descriptor",
                 "Descriptor differs from pinned source")
        descriptor = current
        evidence = self.read_verified(descriptor.index, expected_version=descriptor.index.version)
        try:
            text = evidence.raw.decode("utf-8-sig")
            _require("\x00" not in text, "INDEX_INVALID", "index", "NUL not allowed")
            parser = csv.reader(io.StringIO(text, newline=""), strict=True)
            header = next(parser, None)
            _require(header == list(COLUMNS), "INDEX_COLUMNS_INVALID", "header", "Exact ordered seven columns required")
            rows, unresolved, seen = [], [], set()
            for number, row in enumerate(parser, 1):
                _require(len(row) == len(COLUMNS), "INDEX_ROW_INVALID", number, "Expected seven values")
                values = tuple(row)
                _require(values not in seen, "INDEX_DUPLICATE_ROW", number, "Repeated full source row")
                _require(_text(row[0]), "INDEX_ROW_INVALID", number, "Source relative_path required")
                _require(row[4] == "" or re.fullmatch(r"[0-9a-f]{64}", row[4]), "INDEX_ROW_INVALID", number, "Invalid SHA")
                seen.add(values); rows.append(values)
                if row[1] == "":
                    unresolved.append(number)
            # A valid CSV cannot hide descriptor drift while it was being read.
            self.read_verified(descriptor.evidence.source, expected_version=DESCRIPTOR_VERSION)
            return IndexReadResult(evidence, tuple(rows), tuple(unresolved))
        except UnicodeError as exc:
            raise SourceReadError("ENCODING_INVALID", "index", str(exc)) from exc
        except csv.Error as exc:
            raise SourceReadError("INDEX_INVALID", "index", str(exc)) from exc

    def read_master(self, descriptor, index_row):
        _require(type(descriptor) is SourceDescriptor and type(index_row) is tuple and len(index_row) == 7
                 and all(type(v) is str for v in index_row), "REQUEST_INVALID", "index_row", "Original tuple row required")
        # Reverify descriptor and index; callers cannot substitute rows or stale snapshots.
        current = self.load_descriptor(descriptor.evidence.source)
        _require(current == descriptor, "DESCRIPTOR_INVALID", "descriptor", "Descriptor differs from pinned source")
        index = self.inspect_index(current)
        _require(index_row in index.rows, "INDEX_ROW_INVALID", "index_row", "Row absent from pinned index")
        _require(_text(index_row[1]), "PRODUCT_ID_UNRESOLVED", "product_id", "Empty identity is review-only")
        matches = [r for key, r in descriptor.masters if key == index_row[0]]
        _require(len(matches) == 1, "MASTER_SOURCE_UNRESOLVED", index_row[0], "Explicit unique source mapping required")
        ref = matches[0]
        _require(index_row[4] == ref.sha256, "SOURCE_SHA_MISMATCH", index_row[0], "Index and original source digest differ")
        evidence = self.read_verified(ref, expected_version=ref.version)
        value = strict_json(evidence.raw, ref.relative_path)
        _require(type(value.get("version")) is str and value["version"] == ref.version,
                 "SOURCE_VERSION_MISMATCH", "master.version", "Declared master version required")
        _require(descriptor.master_profile in MASTER_PROFILES, "PROFILE_UNSUPPORTED", "master_profile", "Unknown identity profile")
        fields = tuple(k for k in ("product_id", "id") if k in value)
        _require(all(_text(value[k]) for k in fields), "IDENTITY_TYPE_INVALID", "identity", "Nonempty text required")
        if len(fields) == 2:
            _require(value["id"] == value["product_id"], "PRODUCT_ID_CONFLICT", "identity", "Root identities differ")
        primary = "id" if descriptor.master_profile == "product-master-id/1.0.0" else "product_id"
        _require(primary in value, "IDENTITY_MISSING", primary, "Profile identity missing")
        _require(value[primary] == index_row[1], "PRODUCT_ID_CONFLICT", "index/master", "Exact identity mismatch")
        # Recheck both other sources after the master read: no mixed-version aggregate.
        self.read_verified(descriptor.index, expected_version=descriptor.index.version)
        self.read_verified(descriptor.evidence.source, expected_version=DESCRIPTOR_VERSION)
        return IdentityReadResult(evidence, value[primary], fields, descriptor.master_profile)
