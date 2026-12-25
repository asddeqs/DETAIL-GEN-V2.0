"""Bounded process-local cache for version-pinned visual rule files."""
from collections import OrderedDict
from dataclasses import dataclass
import os
from threading import Lock
from time import monotonic

from ecommerce_visual.repositories.product.reader import SourceReadError


if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class _FileBasicInfo(ctypes.Structure):
        _fields_ = [(name, ctypes.c_longlong) for name in
                    ("creation", "access", "write", "change")] + [("attributes", wintypes.DWORD)]

    _basic_info = ctypes.WinDLL("kernel32", use_last_error=True).GetFileInformationByHandleEx
    _basic_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _basic_info.restype = wintypes.BOOL


def _stamp(path):
    """Metadata only. Include Windows ChangeTime, which differs from Python's creation time."""
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        stamp = (path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        if os.name == "nt":
            basic = _FileBasicInfo()
            if not _basic_info(msvcrt.get_osfhandle(stream.fileno()), 0, ctypes.byref(basic), ctypes.sizeof(basic)):
                raise OSError(ctypes.get_last_error(), "Cannot observe file change time")
            stamp += (basic.change, basic.write)
        return stamp


@dataclass(frozen=True)
class _Cached:
    stamp: tuple | None
    value: object
    size: int
    failure: tuple | None = None
    expires: float = 0


class VisualRuleCache:
    """Shared between threads of one repository. No query/product-specific negative keys."""

    def __init__(self, *, max_entries=128, max_bytes=16*1024*1024, negative_ttl=0.5):
        if (type(max_entries) is not int or max_entries < 1 or type(max_bytes) is not int or max_bytes < 1
                or not 0 <= negative_ttl <= 10):
            raise ValueError("Invalid cache limits")
        self._items = OrderedDict()
        self._bytes = 0
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._negative_ttl = negative_ttl
        self._lock = Lock()
        self._stripes = tuple(Lock() for _ in range(64))

    def _get(self, key):
        with self._lock:
            item = self._items.get(key)
            if item:
                self._items.move_to_end(key)
            return item

    def _discard(self, key):
        with self._lock:
            old = self._items.pop(key, None)
            if old:
                self._bytes -= old.size

    def _put(self, key, item):
        with self._lock:
            old = self._items.pop(key, None)
            if old:
                self._bytes -= old.size
            if item.size > self._max_bytes:
                return
            self._items[key] = item
            self._bytes += item.size
            while len(self._items) > self._max_entries or self._bytes > self._max_bytes:
                _, evicted = self._items.popitem(last=False)
                self._bytes -= evicted.size

    def _negative(self, key, error, stamp):
        message = str(error).removeprefix(f"{error.code}: {error.location}: ")
        self._put(key, _Cached(stamp, None, 0, (error.code, error.location, message),
                               monotonic()+self._negative_ttl))

    def read(self, key, *, locate, load):
        """Load once per pinned file and stamp. Missing-file retries have a short negative TTL."""
        with self._stripes[hash(key) % len(self._stripes)]:
            cached = self._get(key)
            if cached and cached.failure and cached.stamp is None and monotonic() < cached.expires:
                raise SourceReadError(*cached.failure)
            try:
                before = _stamp(locate())
            except SourceReadError as error:
                self._discard(key)
                if error.code == "SOURCE_UNAVAILABLE" and str(error).endswith(": MISSING"):
                    self._negative(key, error, None)
                raise
            except OSError:
                # If a reliable stamp is unavailable, use the original verified reader.
                self._discard(key)
                value, _ = load()
                return value
            if cached and cached.stamp == before:
                if cached.failure is None:
                    return cached.value
                if monotonic() < cached.expires:
                    raise SourceReadError(*cached.failure)
            self._discard(key)
            try:
                value, size = load()
            except SourceReadError as error:
                if error.code == "SOURCE_SHA_MISMATCH":
                    try:
                        if _stamp(locate()) == before:
                            self._negative(key, error, before)
                    except (SourceReadError, OSError):
                        pass
                raise
            try:
                after = _stamp(locate())
            except OSError as error:
                raise SourceReadError("SOURCE_IO_ERROR", str(key), str(error)) from error
            if after != before:
                raise SourceReadError("SOURCE_CHANGED_DURING_READ", str(key), "File changed while loading cache")
            self._put(key, _Cached(after, value, size))
            return value
