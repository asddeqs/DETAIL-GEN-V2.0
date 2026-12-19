"""DETAIL只读接入边界。不得导入、执行迁入的原生生产模块。

返回值是本批技术检查结果，不是READY、TaskEnvelope或生产验收合同。
调用方传入的SHA只能证明引用字节，不能授予素材/审批用途权限。
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Mapping


class DetailInspectionError(ValueError):
    """只读检查失败；原生业务验证从未执行。"""


class DetailAdapter:
    """核对迁入文件及原始嵌套引用；没有生产执行方法。"""

    NATIVE_SHA256 = "b7c3d3aed62c088c393b985679df6f6027a4c70b8fe69d0e538d4f87d9a24cc0"
    MODULES = frozenset({"M01-A", "M01-B", "M02_T01", "M03_T01", "M04_T01", "M04_T02"})

    def __init__(self, roots: Mapping[str, str | Path]):
        if not roots:
            raise DetailInspectionError("LOGICAL_ROOTS_REQUIRED")
        self._roots: dict[str, Path] = {}
        for name, value in roots.items():
            if not isinstance(name, str) or not name or not isinstance(value, (str, Path)) or not str(value):
                raise DetailInspectionError("INVALID_LOGICAL_ROOT")
            root = Path(value).resolve(strict=True)
            if not root.is_dir():
                raise DetailInspectionError("LOGICAL_ROOT_NOT_DIRECTORY")
            self._roots[name] = root

    @staticmethod
    def _digest(value: str) -> str:
        if not isinstance(value, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", value):
            raise DetailInspectionError("SHA256_REQUIRED")
        return value.lower()

    def _read(self, path: Path, digest: str) -> tuple[dict, dict]:
        expected = self._digest(digest)
        resolved = path.resolve(strict=True)
        if not any(resolved.is_relative_to(root) for root in self._roots.values()):
            raise DetailInspectionError("REFERENCE_OUTSIDE_LOGICAL_ROOTS")
        if not resolved.is_file():
            raise DetailInspectionError("REFERENCE_NOT_FILE")
        raw = resolved.read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        if actual != expected:
            raise DetailInspectionError("REFERENCE_SHA_MISMATCH")
        value = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(value, dict):
            raise DetailInspectionError("JSON_OBJECT_REQUIRED")
        # 原件不改写；该定位只出现在技术检查旁置记录中。
        return value, {"resolved_path": str(resolved), "sha256": actual}

    def _read_ref(self, ref: dict) -> tuple[dict, dict]:
        if not isinstance(ref, dict) or not isinstance(ref.get("path"), str) or not ref["path"]:
            raise DetailInspectionError("NATIVE_FILE_REFERENCE_REQUIRED")
        path = Path(ref["path"])
        if not path.is_absolute():
            raise DetailInspectionError("AMBIGUOUS_NATIVE_RELATIVE_PATH")
        return self._read(path, ref.get("sha256"))

    def read_document(self, *, logical_root: str, relative_path: str, sha256: str) -> tuple[dict, dict]:
        """只读定位一个JSON原件；不会重写原件内部的旧绝对路径。"""
        if logical_root not in self._roots:
            raise DetailInspectionError("UNKNOWN_LOGICAL_ROOT")
        if not isinstance(relative_path, str) or not relative_path or Path(relative_path).is_absolute():
            raise DetailInspectionError("RELATIVE_PATH_REQUIRED")
        target = (self._roots[logical_root] / relative_path).resolve(strict=True)
        if not target.is_relative_to(self._roots[logical_root]):
            raise DetailInspectionError("LOGICAL_ROOT_ESCAPE")
        return self._read(target, sha256)

    @staticmethod
    def verify_migrated_source() -> dict:
        """仅校验字节与AST签名，不import，不执行默认参数/装饰器。"""
        source = Path(__file__).parent / "native" / "m02_m04_prepare.py"
        raw = source.read_bytes()
        if hashlib.sha256(raw).hexdigest() != DetailAdapter.NATIVE_SHA256:
            raise DetailInspectionError("MIGRATED_SOURCE_SHA_MISMATCH")
        tree = ast.parse(raw.decode("utf-8-sig"), filename=source.name)
        functions = {
            node.name: ast.unparse(node.args)
            for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        return {
            "status": "SOURCE_BYTES_AND_AST_ONLY",
            "sha256": DetailAdapter.NATIVE_SHA256,
            "functions": functions,
            "native_execution": False,
            "authority_status": "BLOCKED_AUTHORITY_UNVERIFIED",
        }

    def inspect_task(self, *, module: str, logical_root: str, relative_path: str, sha256: str) -> dict:
        """读取job→Manifest→Binding原件；不模拟或替代原生PRE检查。"""
        if isinstance(module, str) and module.upper().startswith("M09"):
            raise DetailInspectionError("M09_R17_PROTECTED_NO_EXECUTION")
        if not isinstance(module, str) or module not in self.MODULES:
            raise DetailInspectionError("DETAIL_MODULE_NOT_ADMITTED")
        job, job_ref = self.read_document(
            logical_root=logical_root, relative_path=relative_path, sha256=sha256
        )
        task = job.get("task")
        if not isinstance(task, dict):
            raise DetailInspectionError("NATIVE_TASK_OBJECT_REQUIRED")
        if task.get("module_id") != module:
            raise DetailInspectionError("DETAIL_MODULE_IDENTITY_MISMATCH")
        # 有写审批指令时拒绝继续，不删除、不应用、不伪装成已有批准。
        if "approval_instructions" in job:
            instructions = job["approval_instructions"]
            if not isinstance(instructions, list):
                raise DetailInspectionError("APPROVAL_INSTRUCTIONS_LIST_REQUIRED")
            if instructions:
                raise DetailInspectionError("APPROVAL_WRITE_NOT_AUTHORIZED")
        manifest_path = job.get("manifest_path")
        if not isinstance(manifest_path, str) or not Path(manifest_path).is_absolute():
            raise DetailInspectionError("NATIVE_MANIFEST_ABSOLUTE_PATH_REQUIRED")
        # 旧job仅保存manifest_path，不能给该边虚构原先不存在的SHA。
        # 取得的当前字节SHA只记观测值，不标为已绑定/已授权。
        manifest_file = Path(manifest_path).resolve(strict=True)
        if not any(manifest_file.is_relative_to(root) for root in self._roots.values()):
            raise DetailInspectionError("REFERENCE_OUTSIDE_LOGICAL_ROOTS")
        raw = manifest_file.read_bytes()
        manifest = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(manifest, dict):
            raise DetailInspectionError("JSON_OBJECT_REQUIRED")
        binding, binding_ref = self._read_ref(manifest.get("binding_ref"))
        return {
            "inspection_status": "READ_ONLY_NOT_PREFLIGHT",
            "module_selection": module,
            "job": job,
            "manifest": manifest,
            "binding": binding,
            "observed_sources": {
                "job": job_ref,
                "manifest": {"resolved_path": str(manifest_file), "sha256": hashlib.sha256(raw).hexdigest(),
                             "pin_status": "OBSERVED_ONLY_NOT_PINNED_BY_JOB"},
                "binding": binding_ref,
            },
            "native_execution": False,
            "authority_status": "BLOCKED_AUTHORITY_UNVERIFIED",
        }

    def inspect_configuration(self, *, logical_root: str, relative_path: str, sha256: str) -> dict:
        """分别记录三类原配置引用，不生成替代文件，不把检查当Schema验证。"""
        config, source = self.read_document(
            logical_root=logical_root, relative_path=relative_path, sha256=sha256
        )
        results = []
        for section, name in (("asset_source", "registry_ref"), ("asset_source", "schema_ref"),
                              ("field_authorization", "original_common")):
            section_value = config.get(section, {})
            if not isinstance(section_value, dict):
                raise DetailInspectionError("CONFIG_SECTION_OBJECT_REQUIRED")
            ref = section_value.get(name)
            result = {"pointer": f"/{section}/{name}", "original_ref": ref}
            try:
                if not isinstance(ref, dict) or not isinstance(ref.get("path"), str) or not ref["path"]:
                    raise DetailInspectionError("NATIVE_FILE_REFERENCE_REQUIRED")
                expected = self._digest(ref.get("sha256"))
                if not Path(ref["path"]).is_absolute():
                    raise DetailInspectionError("AMBIGUOUS_NATIVE_RELATIVE_PATH")
                target = Path(ref["path"]).resolve(strict=True)
                if not any(target.is_relative_to(root) for root in self._roots.values()):
                    raise DetailInspectionError("REFERENCE_OUTSIDE_LOGICAL_ROOTS")
                actual = hashlib.sha256(target.read_bytes()).hexdigest()
                result.update(status="MATCH_DECLARED_SHA" if actual == expected else "SHA_MISMATCH", observed_sha256=actual)
            except FileNotFoundError:
                result["status"] = "MISSING_CONFIG_REFERENCE"
            except (DetailInspectionError, OSError) as error:
                result.update(status="REFERENCE_UNVERIFIED", reason=str(error))
            results.append(result)
        return {"inspection_status": "CONFIG_REFERENCES_ONLY_NOT_NATIVE_VALIDATION", "source": source,
                "references": results, "native_execution": False}

    def read_native_json(
        self, *, native_source_root: str | Path, logical_root: str,
        relative_path: str, sha256: str | None = None,
    ) -> object:
        """在逻辑根内委托原生读取；返回原对象，不捕获或包装读取异常。"""
        if not isinstance(logical_root, str) or logical_root not in self._roots:
            raise DetailInspectionError("UNKNOWN_LOGICAL_ROOT")
        if not isinstance(relative_path, str) or not relative_path.strip() or Path(relative_path).anchor:
            raise DetailInspectionError("RELATIVE_PATH_REQUIRED")
        root = self._roots[logical_root]
        resolved = (root / relative_path).resolve(strict=True)
        if not resolved.is_relative_to(root):
            raise DetailInspectionError("LOGICAL_ROOT_ESCAPE")
        if not resolved.is_file():
            raise DetailInspectionError("REFERENCE_NOT_FILE")
        if not isinstance(native_source_root, (str, Path)) or not str(native_source_root).strip():
            raise DetailInspectionError("NATIVE_SOURCE_ROOT_REQUIRED")
        if not Path(native_source_root).is_dir():
            raise DetailInspectionError("NATIVE_SOURCE_ROOT_NOT_DIRECTORY")
        if sha256 is not None:
            expected = self._digest(sha256)
            if hashlib.sha256(resolved.read_bytes()).hexdigest() != expected:
                raise DetailInspectionError("REFERENCE_SHA_MISMATCH")
        # 仅此新增方法使用桥；不改变原inspection的读取或source_check。
        from .native_read_bridge import NativeReadBridge

        bridge = NativeReadBridge(candidate_root=native_source_root)
        return bridge.read_native(resolved)
