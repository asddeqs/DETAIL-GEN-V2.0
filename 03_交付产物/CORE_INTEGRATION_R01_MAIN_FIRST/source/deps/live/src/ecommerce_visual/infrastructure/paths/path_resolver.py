"""Local metadata-only path resolution; never read assets or grant use rights."""
from collections.abc import Mapping
import errno
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat


_SCHEMA = Path(__file__).resolve().parents[2] / "schemas/asset/registry.v2.schema.json"
_SHA = "d0f64ec17e4e910eebcd4207b2ce2343f559ddba3d0037b04f357c7c2d240bc7"


class PathResolutionError(ValueError):
    def __init__(self, code, location, message):
        self.code = code
        self.location = str(location)
        super().__init__(f"{code}: {self.location}: {message}")


def _rules():
    try:
        raw = _SCHEMA.read_bytes()
        if hashlib.sha256(raw).hexdigest() != _SHA:
            raise ValueError("Frozen Schema SHA mismatch")
        schema = json.loads(raw)
        return (schema["$defs"]["sourceRef"]["properties"]["root"]["enum"],
                schema["$defs"]["relativePath"]["pattern"])
    except (OSError, ValueError, KeyError) as exc:
        raise PathResolutionError("SCHEMA_INVALID", _SCHEMA, str(exc)) from exc


def _remote_drive(anchor):
    if os.name != "nt":
        return False
    # Query local Windows drive metadata only, before resolving the path.
    # No network directory probing, credentials or material IO.
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(str(anchor)) == 4


def _local_directory(value, code, location):
    if type(value) is not str or not value.strip() or "\x00" in value:
        raise PathResolutionError(code, location, "Expected nonempty absolute local directory string")
    path = Path(value)
    windows = PureWindowsPath(value)
    invalid_segment = os.name == "nt" and any(
        re.search(r'[<>:"|?*\x00-\x1f]', part) for part in windows.parts[1:])
    if (not path.is_absolute() or invalid_segment or windows.anchor.startswith("\\\\")
            or value.startswith("//") or _remote_drive(path.anchor)):
        raise PathResolutionError(code, location, "Local absolute directory required; network roots unsupported")
    return path


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise PathResolutionError("CONFIG_DUPLICATE_KEY", key, "Duplicate JSON key")
        result[key] = value
    return result


def load_device_config(config_path):
    """Read only an explicit absolute config; directory existence is deferred."""
    if not isinstance(config_path, (str, Path)):
        raise PathResolutionError("CONFIG_INVALID", "config_path", "Explicit absolute path required")
    path = _local_directory(str(config_path), "CONFIG_INVALID", "config_path")
    roots_allowed, _ = _rules()
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_pairs,
                            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        if isinstance(exc, PathResolutionError):
            raise
        raise PathResolutionError("CONFIG_INVALID", path, str(exc)) from exc
    if type(config) is not dict:
        raise PathResolutionError("CONFIG_INVALID", path, "Expected object")
    if set(config) - {"device_id", "roots"}:
        raise PathResolutionError("CONFIG_UNKNOWN_KEY", path, "Unknown top-level key")
    if (type(config.get("device_id")) is not str or not config["device_id"].strip()
            or type(config.get("roots")) is not dict):
        raise PathResolutionError("CONFIG_INVALID", path, "device_id and roots required")
    roots = config["roots"]
    if set(roots) - set(roots_allowed):
        raise PathResolutionError("CONFIG_UNKNOWN_KEY", "roots", "Unknown logical root")
    if set(roots_allowed) - set(roots):
        raise PathResolutionError("CONFIG_INCOMPLETE", "roots", "All nine logical roots required")
    for name, value in roots.items():
        if type(value) is str and re.search(r"<[^>]*>|\$\{[^}]*\}|%[^%]+%", value):
            raise PathResolutionError("CONFIG_PLACEHOLDER", name, "Replace template placeholder explicitly")
        _local_directory(value, "CONFIG_ROOT_INVALID", name)
    return config


def _io_error(exc, location, *, root=False):
    if isinstance(exc, PermissionError):
        code = "ROOT_UNREACHABLE" if root else "PATH_UNREACHABLE"
    elif (isinstance(exc, RuntimeError) or getattr(exc, "errno", None) == errno.ELOOP
          or getattr(exc, "winerror", None) == 1921):
        code = "PATH_LOOP"
    else:
        code = "ROOT_IO_ERROR" if root else "PATH_IO_ERROR"
    return PathResolutionError(code, location, str(exc))


def _check_links(root, relative_path):
    current = root
    for part in relative_path.split("/"):
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            break
        except OSError as exc:
            raise _io_error(exc, current) from exc
        is_link = stat.S_ISLNK(info.st_mode) or (
            os.name == "nt" and getattr(info, "st_reparse_tag", 0) == 0xA0000003)
        if is_link:
            try:
                target = current.resolve(strict=True)
            except FileNotFoundError as exc:
                raise PathResolutionError("BROKEN_SYMLINK", current, str(exc)) from exc
            except (OSError, RuntimeError) as exc:
                raise _io_error(exc, current) from exc
            if not target.is_relative_to(root):
                raise PathResolutionError("PATH_ESCAPE", current, "Link leaves the selected root")


def resolve_path(logical_root, relative_path, roots):
    """Resolve within one selected root; FILE/MISSING is never SHA verification.

    A partial roots mapping is allowed here, unlike load_device_config.
    Errors before boundary validation raise PathResolutionError. Stat errors
    after boundary validation yield UNREACHABLE with a separate target_error.
    This is not an OS sandbox or a guarantee against later filesystem changes.
    """
    allowed, pattern = _rules()
    if type(logical_root) is not str or logical_root not in allowed:
        raise PathResolutionError("UNKNOWN_LOGICAL_ROOT", logical_root, "Unknown frozen logical root")
    if not isinstance(roots, Mapping):
        raise PathResolutionError("ROOTS_INVALID", "roots", "Expected mapping")
    if logical_root not in roots:
        raise PathResolutionError("ROOT_NOT_CONFIGURED", logical_root, "Requested root not configured")
    if (type(relative_path) is not str or not relative_path
            or PureWindowsPath(relative_path).anchor or Path(relative_path).is_absolute()
            or re.search(pattern, relative_path) is None):
        raise PathResolutionError("RELATIVE_PATH_INVALID", "relative_path", "Frozen relativePath required")
    base = _local_directory(roots[logical_root], "ROOT_INVALID", logical_root)
    try:
        root = base.resolve(strict=True)
        if root.anchor.startswith("\\\\") or _remote_drive(root.anchor):
            raise PathResolutionError("ROOT_NOT_LOCAL", root, "Resolved root is remote")
        if not stat.S_ISDIR(root.stat().st_mode):
            raise PathResolutionError("ROOT_NOT_DIRECTORY", root, "Root is not a directory")
    except FileNotFoundError as exc:
        raise PathResolutionError("ROOT_NOT_FOUND", base, str(exc)) from exc
    except (OSError, RuntimeError) as exc:
        raise _io_error(exc, base, root=True) from exc
    _check_links(root, relative_path)
    try:
        target = (root / relative_path).resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise _io_error(exc, relative_path) from exc
    if not target.is_relative_to(root):
        raise PathResolutionError("PATH_ESCAPE", target, "Target leaves the selected root")
    result = {"logical_root": logical_root, "relative_path": relative_path,
              "resolved_path": str(target), "resolution_status": "RESOLVED",
              "sha_status": "NOT_CHECKED"}
    try:
        mode = target.stat().st_mode
        result["target_status"] = "FILE" if stat.S_ISREG(mode) else "DIRECTORY" if stat.S_ISDIR(mode) else "UNREACHABLE"
    except FileNotFoundError:
        result["target_status"] = "MISSING"
    except OSError as exc:
        result["target_status"] = "UNREACHABLE"
        result["target_error"] = {"code": _io_error(exc, target).code, "message": str(exc)}
    return result
