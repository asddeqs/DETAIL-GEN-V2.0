"""R01 local Windows NTFS publication, for trusted in-process render handoff.

Not a producer authenticator, transaction log or power-loss durability promise.
The host must control the root and its ancestors against hostile replacement.
"""

import ctypes
from dataclasses import fields, is_dataclass
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re
import stat
import tempfile

from PIL import Image, ImageFile

from api import (RenderedPngResult, PngSaveResult, PngSaveError,
                 PngSaveFailureEvidence, PngPublicationState as State)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _immutable(value):
    if type(value) in (str, bytes, int, float, bool, type(None)):
        return
    if type(value) is tuple:
        for item in value:
            _immutable(item)
        return
    if is_dataclass(value) and value.__dataclass_params__.frozen:
        for f in fields(value):
            _immutable(getattr(value, f.name))
        return
    raise TypeError("Render evidence must be deeply immutable")


def _identity(info):
    # Windows CPython obtains st_dev/st_ino from volume and file identifiers.
    _require(info.st_ino != 0 and info.st_dev != 0, "File identity unavailable")
    return info.st_dev, info.st_ino


def _root(path):
    if not isinstance(path, Path):
        raise TypeError("output_root must be Path")
    _require(os.name == "nt" and path.is_absolute(), "Windows absolute root required")
    _require(not str(path).startswith("\\\\"), "UNC/device roots forbidden")
    for ancestor in (*reversed(path.parents), path):
        info = ancestor.lstat()
        _require(not (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT), "Reparse ancestor forbidden")
    canonical = path.resolve(strict=True)
    _require(canonical.is_dir(), "Root must be an existing directory")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    kernel.GetDriveTypeW.restype = ctypes.c_uint
    volume = ctypes.create_unicode_buffer(32768)
    kernel.GetVolumePathNameW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
    kernel.GetVolumePathNameW.restype = ctypes.c_int
    if not kernel.GetVolumePathNameW(str(canonical), volume, len(volume)):
        raise ctypes.WinError(ctypes.get_last_error())
    _require(kernel.GetDriveTypeW(volume.value) == 3, "Local fixed drive required")
    fs = ctypes.create_unicode_buffer(256)
    kernel.GetVolumeInformationW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
    kernel.GetVolumeInformationW.restype = ctypes.c_int
    if not kernel.GetVolumeInformationW(volume.value, None, 0, None, None, None, fs, len(fs)):
        raise ctypes.WinError(ctypes.get_last_error())
    _require(fs.value == "NTFS", "Verified NTFS required")
    return canonical, _identity(canonical.stat())


def _png(data, width, height):
    _require(not ImageFile.LOAD_TRUNCATED_IMAGES, "Strict PNG decoder required")
    _require(data.startswith(b"\x89PNG\r\n\x1a\n") and
             data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"), "Incomplete PNG")
    with Image.open(BytesIO(data)) as image:
        _require(image.format == "PNG", "PNG required")
        image.verify()
    with Image.open(BytesIO(data)) as image:
        _require(image.format == "PNG" and getattr(image, "n_frames", 1) == 1
                 and not getattr(image, "is_animated", False), "Single-frame PNG required")
        image.load()
        _require(image.size == (width, height), "PNG dimensions mismatch")


def _read(path, identity):
    with path.open("rb") as handle:
        _require(_identity(os.fstat(handle.fileno())) == identity, "Opened file identity mismatch")
        data = handle.read()
        _require(_identity(os.fstat(handle.fileno())) == identity, "Read file identity mismatch")
    _require(_identity(path.lstat()) == identity, "Path file identity mismatch")
    return data


def _write(fd, data, cleanup):
    try:
        handle = os.fdopen(fd, "wb")
    except Exception:
        try:
            os.close(fd)
        except Exception as secondary:
            cleanup.append(secondary)
        raise
    try:
        _require(handle.write(data) == len(data), "Short PNG write")
        handle.flush()
        os.fsync(handle.fileno())
    except Exception:
        try:
            handle.close()
        except Exception as secondary:
            cleanup.append(secondary)
        raise
    else:
        handle.close()


def save_rendered_png(rendered: RenderedPngResult, *, output_root: Path,
                      filename: str) -> PngSaveResult:
    """Save only trusted direct renderer results; wrap every failure with evidence."""
    stage, state = "INPUT", State.NOT_PUBLISHED
    target = temporary = owned = expected = actual = None
    cleanup = []
    try:
        if type(rendered) is not RenderedPngResult:
            raise TypeError("Expected direct RenderedPngResult")
        _immutable(rendered)
        if type(rendered.png_bytes) is not bytes:
            raise TypeError("PNG payload must be bytes")
        expected = _sha(rendered.png_bytes)
        _require(rendered.render_checks_verified is True and
                 rendered.composition.render_verified is False, "Render checks not verified")
        _require(expected == rendered.png_sha256, "Memory PNG SHA mismatch")
        _require(type(rendered.width) is int and type(rendered.height) is int
                 and rendered.width > 0 and rendered.height > 0, "Invalid PNG dimensions")
        stage = "PATH"
        if type(filename) is not str:
            raise TypeError("filename must be str")
        _require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}\.png", filename) is not None,
                 "Invalid PNG leaf name")
        _require(re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", filename[:-4], re.I) is None,
                 "Device name forbidden")
        root, root_id = _root(output_root)
        target = root / filename
        _require(target.parent == root, "Output escaped root")
        if os.path.lexists(target):
            raise FileExistsError(str(target))
        stage = "VALIDATE"
        _png(rendered.png_bytes, rendered.width, rendered.height)
        stage = "STAGE_WRITE"
        fd, name = tempfile.mkstemp(prefix=".main-gen-", suffix=".tmp", dir=root)
        temporary = Path(name)
        try:
            owned = _identity(os.fstat(fd))
        except Exception:
            try:
                os.close(fd)
            except Exception as secondary:
                cleanup.append(secondary)
            raise
        _write(fd, rendered.png_bytes, cleanup)
        stage = "STAGE_VERIFY"
        data = _read(temporary, owned)
        _require(len(data) == len(rendered.png_bytes) and _sha(data) == expected, "Staged PNG mismatch")
        _png(data, rendered.width, rendered.height)
        _require(_root(output_root) == (root, root_id), "Root identity changed")
        _require(_identity(temporary.lstat()) == owned, "Temporary identity changed")
        stage = "PUBLISH"
        state = State.PUBLICATION_UNKNOWN
        try:
            os.rename(temporary, target)  # Windows-only no-replace; never POSIX fallback.
        except FileExistsError:
            state = State.NOT_PUBLISHED
            raise
        state = State.PUBLISHED_UNVERIFIED
        stage = "READBACK"
        data = _read(target, owned)
        actual = _sha(data)
        _require(actual == expected and len(data) == len(rendered.png_bytes), "Disk PNG mismatch")
        _png(data, rendered.width, rendered.height)
        return PngSaveResult(str(target), len(data), expected, actual, "PNG",
                             rendered.width, rendered.height, rendered)
    except Exception as error:
        if state == State.NOT_PUBLISHED and temporary is not None and owned is not None:
            try:
                if os.path.lexists(temporary):
                    _require(_identity(temporary.lstat()) == owned, "Refusing foreign temporary cleanup")
                    temporary.unlink()
            except Exception as secondary:
                cleanup.append(secondary)

        def observe(path):
            if path is None:
                return None
            try:
                path.lstat()
                return True
            except FileNotFoundError:
                return False
            except Exception as secondary:
                cleanup.append(secondary)
                return None

        target_exists, temp_exists = observe(target), observe(temporary)
        evidence = PngSaveFailureEvidence(str(output_root), str(filename),
            str(target) if target is not None else None, expected, actual, state, stage,
            target_exists, str(temporary) if temporary is not None else None, temp_exists,
            type(error).__name__, str(error), tuple(f"{type(e).__name__}: {e}" for e in cleanup))
        raise PngSaveError(evidence, error, tuple(cleanup)) from error
