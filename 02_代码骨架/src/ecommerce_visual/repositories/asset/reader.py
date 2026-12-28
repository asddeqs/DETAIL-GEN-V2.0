"""One local Registry reader, issued only after the existing device validator.

The external digest/device pin is a trusted assembly input, not an approval or
an OS security boundary. No caller-supplied callable/validation flag is trusted.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
from threading import RLock
from weakref import WeakKeyDictionary

from ecommerce_visual.infrastructure.paths.path_resolver import (
    PathResolutionError, load_device_config, resolve_path,
)

CONFIG_VERSION = "device-id-nine-roots/1.0.0"
BINDING_VERSION = "v2.asset-reader-binding/1.0.0"
MAX_REGISTRY_BYTES = 16 * 1024 * 1024
_ISSUED = WeakKeyDictionary()
_LOCK = RLock()


def _error(code, stage, location, message, cause=None):
    # Lazy import avoids a second Repository exception and a module cycle.
    from .registry import RepositoryError
    if cause is None:
        cause = ValueError(message)
    upstream = dict(type=type(cause).__name__, message=str(cause))
    for name in ("code", "location", "errno", "winerror"):
        if hasattr(cause, name):
            upstream[name] = getattr(cause, name)
    raise RepositoryError(code, stage, str(location), message, upstream) from cause


def _path_error(exc):
    _error("PATH_RESOLUTION_FAILED", "resolve", exc.location, str(exc), exc)


def _reference(ref, roots):
    """Translate syntax only; all actual link/boundary checks use resolve_path."""
    if type(ref) is dict and set(ref) == {"root", "relative_path"}:
        root, relative = ref["root"], ref["relative_path"]
        if type(root) is not str or type(relative) is not str:
            _error("REGISTRY_REF_INVALID", "bind", "registry_ref", "Text root and relative_path required")
        if root not in roots:
            # Preserve the frozen Resolver's UNKNOWN_LOGICAL_ROOT diagnostic.
            try:
                resolve_path(root, relative, roots)
            except PathResolutionError as exc:
                _path_error(exc)
        if root != "PROJECT_ROOT":
            _error("REGISTRY_REF_INVALID", "bind", "registry_ref.root", "Registry must use PROJECT_ROOT")
        return root, relative
    if isinstance(ref, (str, Path)) and Path(ref).is_absolute():
        try:
            relative = Path(ref).relative_to(Path(roots["PROJECT_ROOT"])).as_posix()
        except ValueError as exc:
            original = PathResolutionError("PATH_ESCAPE", ref, "Absolute Registry is outside PROJECT_ROOT")
            original.__cause__ = exc
            _path_error(original)
        return "PROJECT_ROOT", relative
    _error("REGISTRY_REF_INVALID", "bind", "registry_ref", "Explicit logical reference or allowed absolute path required")


def _strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON key: " + key)
            result[key] = value
        return result

    def constant(value):
        raise ValueError("Nonfinite JSON constant: " + value)

    def number(value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("Nonfinite JSON number: " + value)
        return result
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs,
                      parse_constant=constant, parse_float=number)


@dataclass(frozen=True, slots=True, eq=False)
class _ConfigSnapshot(Mapping):
    device_id: str
    config_version: str
    config_sha256: str
    config_source: str
    _roots: tuple
    _registry_ref: tuple
    validated_at: str
    validation_status: str = "VALIDATED"

    def __getitem__(self, key):
        if key == "device_id":
            return self.device_id
        if key == "roots":
            return dict(self._roots)  # A detached view, never internal storage.
        raise KeyError(key)

    def __iter__(self):
        return iter(("device_id", "roots"))

    def __len__(self):
        return 2

    def describe(self):
        return dict(binding_version=BINDING_VERSION, device_id=self.device_id,
                    config_version=self.config_version, config_sha256=self.config_sha256,
                    config_source=self.config_source, project_root=dict(self._roots)["PROJECT_ROOT"],
                    resource_roots=dict(self._roots),
                    registry_ref=dict(zip(("root", "relative_path"), self._registry_ref)),
                    validated_at=self.validated_at, validation_status=self.validation_status)


@dataclass
class _State:
    snapshot: _ConfigSnapshot
    identity: tuple
    invalidated: bool = False
    read_count: int = 0


def _identity(snapshot):
    return (snapshot.device_id, snapshot.config_version, snapshot.config_sha256,
            snapshot.config_source, snapshot._roots, snapshot._registry_ref,
            snapshot.validated_at, snapshot.validation_status)


def _state(reader):
    if type(reader) is not RegistryReader:
        _error("READER_NOT_VALIDATED", "bind", "reader", "Factory-issued RegistryReader required")
    with _LOCK:
        state = _ISSUED.get(reader)
    if state is None:
        _error("READER_NOT_VALIDATED", "bind", "reader", "Reader was not issued by ReaderFactory")
    return state


def _current(state):
    if state.invalidated:
        _error("CONFIG_CHANGED", "config", state.snapshot.config_source, "Recreate Reader after configuration invalidation")
    if _identity(state.snapshot) != state.identity:
        state.invalidated = True
        _error("CONFIG_CHANGED", "config", "device_config", "Configuration identity was altered")
    try:
        raw = Path(state.snapshot.config_source).read_bytes()
    except OSError as exc:
        state.invalidated = True
        _error("CONFIG_CHANGED", "config", state.snapshot.config_source, str(exc), exc)
    if hashlib.sha256(raw).hexdigest() != state.snapshot.config_sha256:
        state.invalidated = True
        _error("CONFIG_CHANGED", "config", state.snapshot.config_source, "Pinned configuration bytes changed")


def validate_binding(reader, device_config, registry_ref):
    """Called by Repository.open; not a public way to issue credentials."""
    state = _state(reader)
    if type(device_config) is not _ConfigSnapshot:
        _error("CONFIG_NOT_VALIDATED", "bind", "device_config", "Factory-issued configuration snapshot required")
    if device_config is not state.snapshot:
        _error("CONFIG_IDENTITY_MISMATCH", "bind", "device_config", "Reader and configuration have different identities")
    _current(state)
    if _reference(registry_ref, device_config["roots"]) != device_config._registry_ref:
        _error("REGISTRY_REF_MISMATCH", "bind", "registry_ref", "Reference differs from the factory binding")
    return device_config


def check_current(reader):
    """Invalidate old Repository results too, without replacing their snapshots."""
    _current(_state(reader))


class RegistryReader:
    __slots__ = ("__weakref__",)

    def __new__(cls):
        raise TypeError("Use ReaderFactory.create")

    @property
    def device_config(self):
        return _state(self).snapshot

    @property
    def calls(self):
        state = _state(self)
        return tuple(dict(zip(("root", "relative_path"), state.snapshot._registry_ref))
                     for _ in range(state.read_count))

    def read_template_bytes(self, template_ref, *, expected_sha256, max_bytes):
        """Bounded TEMPLATE_ROOT snapshot, including explicitly pinned dependencies.

        Reading/hash agreement is not a template/font/material use approval.
        Registry __call__ and its separate 16 MiB limit remain unchanged.
        """
        state = _state(self)
        _current(state)
        if (type(template_ref) is not dict or set(template_ref) != {"root", "relative_path"}
                or template_ref["root"] != "TEMPLATE_ROOT"
                or type(template_ref["relative_path"]) is not str):
            _error("TEMPLATE_REF_INVALID", "template_bind", "template_ref", "Explicit TEMPLATE_ROOT logical reference required")
        if type(expected_sha256) is not str or re.fullmatch(r"[0-9a-f]{64}", expected_sha256) is None:
            _error("TEMPLATE_SHA_INVALID", "template_bind", "expected_sha256", "Explicit lowercase SHA256 pin required")
        if type(max_bytes) is not int or not 1 <= max_bytes <= 128 * 1024 * 1024:
            _error("TEMPLATE_LIMIT_INVALID", "template_bind", "max_bytes", "Explicit 1..128 MiB byte budget required")

        def locate():
            try:
                return resolve_path("TEMPLATE_ROOT", template_ref["relative_path"], state.snapshot["roots"])
            except PathResolutionError as exc:
                _path_error(exc)

        located = locate()
        path = Path(located["resolved_path"])
        if located["target_status"] == "MISSING":
            _error("TEMPLATE_MISSING", "template_read", path, "Pinned template/dependency missing", FileNotFoundError(str(path)))
        if located["target_status"] != "FILE":
            _error("TEMPLATE_TYPE_UNSUPPORTED", "template_read", path, "Template/dependency must be a regular file")

        def fingerprint(info):
            return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns

        try:
            initial = path.stat()
            with path.open("rb") as stream:
                opened = os.fstat(stream.fileno())
                if not stat.S_ISREG(opened.st_mode):
                    _error("TEMPLATE_TYPE_UNSUPPORTED", "template_read", path, "Opened object is not regular")
                if fingerprint(initial) != fingerprint(opened):
                    _error("TEMPLATE_CHANGED", "template_read", path, "Template changed before reading")
                raw = stream.read(max_bytes + 1)
                final = os.fstat(stream.fileno())
            if len(raw) > max_bytes:
                _error("TEMPLATE_TOO_LARGE", "template_read", path, "Explicit byte budget exceeded")
            _current(state)
            repeated = locate()
            if (repeated != located or fingerprint(opened) != fingerprint(final)
                    or opened.st_ctime_ns != final.st_ctime_ns
                    or fingerprint(final) != fingerprint(path.stat())):
                _error("TEMPLATE_CHANGED", "template_read", path, "Template changed during reading")
        except OSError as exc:
            _error("TEMPLATE_READ_FAILED", "template_read", path, str(exc), exc)
        actual = hashlib.sha256(raw).hexdigest()
        if actual != expected_sha256:
            _error("TEMPLATE_SHA_MISMATCH", "template_integrity", path,
                   "Expected " + expected_sha256 + "; actual " + actual)
        _current(state)
        return dict(bytes=raw, sha256=actual, expected_sha256=expected_sha256,
                    byte_count=len(raw), integrity_status="MATCH", source_ref=dict(template_ref),
                    resolution=located, device_id=state.snapshot.device_id,
                    config_sha256=state.snapshot.config_sha256, authorization="NOT_EVALUATED")

    def __call__(self, registry_ref):
        state = _state(self)
        config = validate_binding(self, state.snapshot, registry_ref)
        root, relative = config._registry_ref
        try:
            located = resolve_path(root, relative, config["roots"])
        except PathResolutionError as exc:
            _path_error(exc)
        path = Path(located["resolved_path"])
        if located["target_status"] == "MISSING":
            _error("REGISTRY_MISSING", "read", path, "Registry file missing", FileNotFoundError(str(path)))
        if located["target_status"] != "FILE":
            _error("REGISTRY_READ_FAILED", "read", path, "Registry must be a readable regular file")
        try:
            with path.open("rb") as stream:
                before = os.fstat(stream.fileno())
                if not stat.S_ISREG(before.st_mode):
                    _error("REGISTRY_READ_FAILED", "read", path, "Opened Registry is not a regular file")
                first = stream.read(MAX_REGISTRY_BYTES + 1)
                after = os.fstat(stream.fileno())
            if len(first) > MAX_REGISTRY_BYTES:
                _error("REGISTRY_READ_FAILED", "read", path, "Registry exceeds the 16 MiB read limit")
            def fingerprint(info):
                return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
            if fingerprint(before) != fingerprint(after) or before.st_ctime_ns != after.st_ctime_ns:
                _error("REGISTRY_CHANGED", "read", path, "Registry changed during read")
            _current(state)
            repeated = resolve_path(root, relative, config["roots"])
            if repeated != located or fingerprint(after) != fingerprint(path.stat()):
                _error("REGISTRY_CHANGED", "read", path, "Registry resolution changed during read")
            result = _strict_json(first)
        except PathResolutionError as exc:
            _path_error(exc)
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            _error("REGISTRY_READ_FAILED", "read", path, str(exc), exc)
        _current(state)
        state.read_count += 1
        return result


class ReaderFactory:
    @staticmethod
    def create(*, device_config, registry_ref, expected_config_sha256,
               expected_device_id, config_version=CONFIG_VERSION):
        if config_version != CONFIG_VERSION:
            _error("CONFIG_VERSION_INVALID", "config", "config_version", "Unsupported external configuration format version")
        if type(expected_config_sha256) is not str or re.fullmatch(r"[0-9a-f]{64}", expected_config_sha256) is None:
            _error("CONFIG_SHA_INVALID", "config", "expected_config_sha256", "Explicit lowercase SHA256 pin required")
        if type(expected_device_id) is not str or not expected_device_id.strip():
            _error("DEVICE_ID_INVALID", "config", "expected_device_id", "Explicit trusted device identity required")
        try:
            config = load_device_config(device_config)
            source = Path(device_config)
            raw = source.read_bytes()
            again = load_device_config(device_config)
            after = source.read_bytes()
        except PathResolutionError as exc:
            _error("CONFIG_INVALID", "config", exc.location, str(exc), exc)
        except OSError as exc:
            _error("CONFIG_INVALID", "config", device_config, str(exc), exc)
        try:
            same_content = config == _strict_json(raw)
        except (ValueError, UnicodeError, RecursionError) as exc:
            _error("CONFIG_CHANGED", "config", source, "Configuration changed during validation", exc)
        if raw != after or config != again or not same_content:
            _error("CONFIG_CHANGED", "config", source, "Configuration changed during validation")
        if hashlib.sha256(raw).hexdigest() != expected_config_sha256:
            _error("CONFIG_SHA_MISMATCH", "config", source, "Configuration differs from external SHA256 pin")
        if config["device_id"] != expected_device_id:
            _error("DEVICE_ID_MISMATCH", "config", source, "Configuration is for a different device")
        ref = _reference(registry_ref, config["roots"])
        try:
            resolve_path(*ref, config["roots"])
            # Resource root admission uses the same Resolver; no asset bytes read.
            resolve_path("RESOURCE_ROOT", "__reader_root_check__", config["roots"])
        except PathResolutionError as exc:
            _path_error(exc)
        snapshot = _ConfigSnapshot(config["device_id"], config_version, expected_config_sha256,
                                   str(source), tuple(sorted(config["roots"].items())), ref,
                                   datetime.now(timezone.utc).isoformat())
        instance = object.__new__(RegistryReader)
        state = _State(snapshot, _identity(snapshot))
        _current(state)
        with _LOCK:
            _ISSUED[instance] = state
        return instance
