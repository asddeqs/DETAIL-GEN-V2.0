"""Verbatim generic V1 file utilities. No business approval or locks imported."""
from pathlib import Path, PurePosixPath
import hashlib


class BaselineError(ValueError):
    pass


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def relative_name(value):
    if not isinstance(value, str) or "\\" in value or ":" in value:
        raise BaselineError("UNSAFE_BASELINE_PATH")
    p = PurePosixPath(value)
    if p.is_absolute() or not p.parts or any(x in (".", "..") for x in p.parts) or p.as_posix() != value:
        raise BaselineError("UNSAFE_BASELINE_PATH")
    return value


def verify_tree(tree, baseline, *, allowed_changes=()):
    root = Path(tree).resolve()
    allowed = set(allowed_changes)
    missing, changed = [], []
    for record in baseline["files"]:
        relative = relative_name(record["path"])
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise BaselineError("TREE_PATH_ESCAPE")
        if relative in allowed:
            continue
        if not path.is_file():
            missing.append(relative)
        elif digest(path) != record["sha256"]:
            changed.append(relative)
    return {"status": "VERIFIED" if not missing and not changed else "FAIL",
            "files_checked": baseline["file_count"] - len(allowed),
            "allowed_changes": sorted(allowed), "missing": missing, "changed": changed}
