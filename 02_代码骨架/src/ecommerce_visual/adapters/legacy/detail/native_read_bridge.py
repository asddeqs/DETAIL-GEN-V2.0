"""按显式来源及SHA委托V1原生read；不接入生产流程或重写解析算法。"""
from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.metadata
import importlib.util
import sys
import sysconfig
from pathlib import Path
from types import MappingProxyType
from threading import RLock


SOURCE_PINS = MappingProxyType({
    "m01_data_R02.py": "9a8b111ff7f2d45f975e7d376cc15f6e35020849628e927218b2ca49da222296",
    "m01_photography_R02.py": "f1ca218beaa7598133c7d0977a24d1491c1a92065ec4cf843d83d3b36a760d6e",
    "m01_photography.py": "95212a12b1d1c063c1a622b4d237b34b6abed66907d3d5f22828383aac5b5a03",
})

# 仅协调本桥的导入和缓存使用，不是进程沙箱。其他代码预载的同名模块不予接管。
_LOCK = RLock()
_OWNED_MODULES = {}
_IMPORT_ORDER = ("m01_photography", "m01_photography_R02", "m01_data_R02")


class NativeReadBlocked(RuntimeError):
    """来源/依赖/导入阻断，区别于委托后直接透传的原生DataError。"""
    def __init__(self, report: dict):
        super().__init__("BLOCKED: " + "; ".join(report["blockers"]))
        self.report = report


class NativeReadBridge:
    """显式目录的薄读取桥；不同来源或非本桥拥有的同名缓存均拒绝。"""

    def __init__(self, candidate_root: str | Path):
        if not isinstance(candidate_root, (str, Path)) or not str(candidate_root).strip():
            raise ValueError("CANDIDATE_ROOT_REQUIRED")
        self._candidate_root = Path(candidate_root).resolve(strict=True)
        if not self._candidate_root.is_dir():
            raise ValueError("CANDIDATE_ROOT_NOT_DIRECTORY")
        self._read_calls = 0

    def _cache_conflicts(self):
        conflicts = []
        for name in _IMPORT_ORDER:
            if name not in sys.modules:
                continue
            module = sys.modules[name]
            try:
                expected = self._candidate_root / (name + ".py")
                valid = (module is not None and _OWNED_MODULES.get(name) is module
                         and Path(module.__file__).resolve(strict=True) == expected
                         and Path(module.__spec__.origin).resolve(strict=True) == expected)
            except (AttributeError, TypeError, ValueError, OSError):
                valid = False
            if not valid:
                conflicts.append("MODULE_CACHE_CONFLICT: " + name)
        return conflicts

    def preflight(self) -> dict:
        """静态核验；READY_FOR_IMPORT不代表已经导入或通过生产验收。"""
        sources = []
        blockers = []
        for name, expected in SOURCE_PINS.items():
            file = self._candidate_root / name
            row = {"name": name, "expected_sha256": expected}
            try:
                resolved = file.resolve(strict=True)
                if resolved != file:
                    raise ValueError("SOURCE_OUTSIDE_CANDIDATE_ROOT")
                raw = resolved.read_bytes()
                actual = hashlib.sha256(raw).hexdigest()
                row.update(path=str(resolved), observed_sha256=actual)
                if actual != expected:
                    blockers.append("SOURCE_SHA_MISMATCH: " + name)
                    row["status"] = "SHA_MISMATCH_NOT_PARSED"
                else:
                    tree = ast.parse(raw.decode("utf-8-sig"), filename=name)
                    row.update(status="MATCH_RECORDED_SHA_STATIC_ONLY", top_level_imports=[
                        ast.unparse(node) for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))
                    ])
                    # 常规导入不得使用未核验的旧字节码代替已核验源码。
                    for level in ("", "1", "2"):
                        cache = Path(importlib.util.cache_from_source(str(file), optimization=level))
                        if cache.exists():
                            blockers.append("UNVERIFIED_BYTECODE_CACHE: " + name)
                            break
            except (OSError, UnicodeError, SyntaxError, ValueError) as error:
                blockers.append("SOURCE_UNVERIFIED: " + name)
                row.update(status="UNVERIFIED", reason=str(error))
            sources.append(row)
        # 正常使用当前解释器已有的Pillow，不强加旧设备版本或完整DLL闭包。
        try:
            pillow = importlib.metadata.distribution("Pillow")
            pillow_info = {"version": pillow.version, "location": str(pillow.locate_file("PIL")),
                           "status": "METADATA_ONLY_NOT_IMPORTED"}
        except importlib.metadata.PackageNotFoundError:
            pillow_info = {"status": "MISSING"}
            blockers.append("PILLOW_DEPENDENCY_MISSING")
        blockers.extend(self._cache_conflicts())
        imported = all(name in sys.modules and _OWNED_MODULES.get(name) is sys.modules[name]
                       for name in _IMPORT_ORDER) and not self._cache_conflicts()
        return {
            "status": "BLOCKED" if blockers else "READY_FOR_IMPORT",
            "eligible_for_native_execution": not blockers,
            "scope": "PINNED_NATIVE_READER_ONLY_NOT_PRODUCTION_AUTHORIZATION",
            "authority_status": "BLOCKED_AUTHORITY_UNVERIFIED",
            "sources": sources, "pillow": pillow_info,
            "runtime": {"executable": sys.executable, "version": sys.version,
                        "stdlib": sysconfig.get_path("stdlib"), "bytecode_disabled": sys.dont_write_bytecode},
            "blockers": blockers, "native_imported": imported, "native_read_calls": self._read_calls,
            "strict_json_equivalence": "NOT_TESTED",
        }

    def read_native(self, path: str | Path):
        """来源及导入失败用桥异常；read返回值、异常对象和cause均直接透传。"""
        with _LOCK:
            report = self.preflight()
            if report["blockers"]:
                raise NativeReadBlocked(report)
            previous_path = sys.path[:]
            previous_bytecode = sys.dont_write_bytecode
            created = {}
            try:
                # -B等效的临时设置只防止新pyc；不声称强制文件只读。
                sys.dont_write_bytecode = True
                sys.path.insert(0, str(self._candidate_root))
                importlib.invalidate_caches()
                image = importlib.import_module("PIL.Image")
                report["pillow"].update(status="IMPORTED", image_path=image.__file__)
                for name in _IMPORT_ORDER:
                    if name not in sys.modules:
                        module = importlib.import_module(name)
                        created[name] = module
                        _OWNED_MODULES[name] = module
                    if self._cache_conflicts():
                        raise ImportError("MODULE_CACHE_CONFLICT: " + name)
                    module = sys.modules[name]
                    expected = self._candidate_root / (name + ".py")
                    if (Path(module.__file__).resolve(strict=True) != expected
                            or Path(module.__spec__.origin).resolve(strict=True) != expected):
                        raise ImportError("IMPORT_ORIGIN_MISMATCH: " + name)
                # 导入后再核源字节，且检查摄影依赖确为本次核验对象。
                checked = self.preflight()
                if checked["blockers"]:
                    raise NativeReadBlocked(checked)
                reader = sys.modules["m01_data_R02"]
                if (reader.photo is not sys.modules["m01_photography_R02"]
                        or reader.photo.legacy is not sys.modules["m01_photography"]):
                    raise ImportError("NATIVE_DEPENDENCY_IDENTITY_MISMATCH")
            except Exception as error:
                # 仅撤去本次成功创建且仍由本桥拥有的模块，不替换/删除外来缓存。
                for name, module in created.items():
                    if sys.modules.get(name) is module:
                        del sys.modules[name]
                    if _OWNED_MODULES.get(name) is module:
                        del _OWNED_MODULES[name]
                if isinstance(error, NativeReadBlocked):
                    raise
                report.update(status="BLOCKED", eligible_for_native_execution=False)
                report["blockers"].append("NATIVE_IMPORT_FAILED: " + type(error).__name__ + ": " + str(error))
                raise NativeReadBlocked(report) from error
            finally:
                sys.path[:] = previous_path
                sys.dont_write_bytecode = previous_bytecode
            self._read_calls += 1
            # 故意置于导入异常处理之外，绝不包装或重造原生异常。
            return reader.read(path)
