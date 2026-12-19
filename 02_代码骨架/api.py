"""DETAIL只读API门面；不是HTTP服务或正式生产接口。

调用链：api → functions → modules.detail → 已审核DetailAdapter。
缺少必填关键字由Python抛TypeError；参数值/类型违反门面约定抛
DetailApiValidationError；返回形态违反约定抛DetailApiResultError。
下游DetailInspectionError、文件/JSON异常原样透传，不包装为成功。
不读写文件、不计算SHA、不调用原生流程，不定义新TaskEnvelope字段。
"""
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TypedDict

import functions as _functions
from ecommerce_visual.adapters.legacy.detail.read_model import DetailReadModel

__all__ = ["DetailApiValidationError", "DetailApiResultError", "DetailReadOnlyResult", "DetailTaskReadOnlyResult",
           "inspect_detail_source", "inspect_detail_task", "inspect_detail_configuration"]


class DetailApiValidationError(ValueError):
    """API输入不符合只读门面的参数约定。"""


class DetailApiResultError(ValueError):
    """下游返回不符合只读结果形态；不得声称生产通过。"""


class DetailReadOnlyResult(TypedDict):
    """已有02A结果的类型说明；不是新增业务合同或TaskEnvelope。"""
    source_check: dict[str, Any]
    inspection: dict[str, Any]


class DetailTaskReadOnlyResult(DetailReadOnlyResult):
    """任务接口的三个原返回字段；模型是内部Python对象，不是TaskEnvelope/READY。

    保留functions返回对象的引用；API不重建或JSON序列化模型。
    source/config接口仍沿用原有返回类型，不强求任务映射模型。
    """
    read_model: DetailReadModel


def _text(name: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise DetailApiValidationError(f"NONEMPTY_STRING_REQUIRED: {name}")


def _context(production_line: str, roots: Mapping[str, str | Path]) -> None:
    _text("production_line", production_line)
    if production_line != "DETAIL":
        raise DetailApiValidationError("DETAIL_READ_ONLY_LINE_REQUIRED")
    if not isinstance(roots, Mapping) or not roots:
        raise DetailApiValidationError("LOGICAL_ROOTS_MAPPING_REQUIRED")
    for name, value in roots.items():
        _text("logical_root_name", name)
        if not isinstance(value, (str, Path)) or not str(value).strip():
            raise DetailApiValidationError("ROOT_PATH_STRING_OR_PATH_REQUIRED")


def _reference(logical_root: str, relative_path: str, sha256: str) -> None:
    # 仅参数类型/非空校验；路径边界、SHA格式和字节核对由既有Adapter承担。
    for name, value in (("logical_root", logical_root), ("relative_path", relative_path), ("sha256", sha256)):
        _text(name, value)


def _source_result(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DetailApiResultError("SOURCE_RESULT_OBJECT_REQUIRED")
    for name, kind in (("status", str), ("sha256", str), ("functions", dict), ("authority_status", str)):
        if not isinstance(value.get(name), kind):
            raise DetailApiResultError(f"SOURCE_RESULT_FIELD_TYPE: {name}")
    if value.get("native_execution") is not False:
        raise DetailApiResultError("READ_ONLY_RESULT_REQUIRED")
    return value


def _wrapped_result(value: object) -> DetailReadOnlyResult:
    if not isinstance(value, dict):
        raise DetailApiResultError("READ_ONLY_RESULT_OBJECT_REQUIRED")
    _source_result(value.get("source_check"))
    inspection = value.get("inspection")
    if not isinstance(inspection, dict) or not isinstance(inspection.get("inspection_status"), str):
        raise DetailApiResultError("INSPECTION_RESULT_OBJECT_REQUIRED")
    if inspection.get("native_execution") is not False:
        raise DetailApiResultError("READ_ONLY_RESULT_REQUIRED")
    return value


def _task_result(value: object) -> DetailTaskReadOnlyResult:
    result = _wrapped_result(value)
    if not isinstance(result.get("read_model"), DetailReadModel):
        raise DetailApiResultError("DETAIL_READ_MODEL_OBJECT_REQUIRED")
    return result


def inspect_detail_source(*, production_line: str, roots: Mapping[str, str | Path]) -> dict[str, Any]:
    """返回02A原source结果：SHA/AST/权威状态；不导入原生模块。"""
    _context(production_line, roots)
    return _source_result(_functions.inspect_detail_source(roots=roots))


def inspect_detail_task(*, production_line: str, roots: Mapping[str, str | Path], module: str,
                        logical_root: str, relative_path: str, sha256: str) -> DetailTaskReadOnlyResult:
    """保留原source_check/inspection/read_model；类型校验不改变冲突或阻断状态。

    read_model必须是functions提供的DetailReadModel对象；缺失或伪装成dict等
    形态时抛DetailApiResultError，原下游异常仍原样透传。
    """
    _context(production_line, roots)
    _text("module", module)
    if module.upper().startswith("M09"):
        raise DetailApiValidationError("M09_R17_PROTECTED_NO_EXECUTION")
    _reference(logical_root, relative_path, sha256)
    return _task_result(_functions.inspect_detail_task(
        roots=roots, module=module, logical_root=logical_root, relative_path=relative_path, sha256=sha256
    ))


def inspect_detail_configuration(*, production_line: str, roots: Mapping[str, str | Path],
                                 logical_root: str, relative_path: str, sha256: str) -> DetailReadOnlyResult:
    """返回三个原配置引用的只读状态，不修复、不替换，不改变阻断。"""
    _context(production_line, roots)
    _reference(logical_root, relative_path, sha256)
    return _wrapped_result(_functions.inspect_detail_configuration(
        roots=roots, logical_root=logical_root, relative_path=relative_path, sha256=sha256
    ))


class DetailNativeReadResult(TypedDict):
    """独立原生读取信封；保留原始value，不授予生产权限。"""
    native_read: dict[str, Any]
    authority_status: str
    production_authorized: bool


def _native_result(value: object, *, logical_root: str, relative_path: str) -> DetailNativeReadResult:
    """只校验原生根值类型并构建信封；不遍历、复制或序列化value。"""
    if type(value) not in (dict, list, str, int, float, bool, type(None)):
        raise DetailApiResultError("NATIVE_READ_VALUE_TYPE_REQUIRED")
    return {
        "native_read": {
            "status": "NATIVE_READ_EXECUTED",
            "logical_root": logical_root,
            "relative_path": relative_path,
            "value": value,
            "value_type": type(value).__name__,
            "native_execution": True,
        },
        "authority_status": "BLOCKED_AUTHORITY_UNVERIFIED",
        "production_authorized": False,
    }


def read_detail_native(
    *, production_line: str, roots: Mapping[str, str | Path],
    native_source_root: str | Path, logical_root: str, relative_path: str,
    sha256: str | None = None,
) -> DetailNativeReadResult:
    """独立委托Functions原生读取；不执行inspection，下游异常直接透传。"""
    _context(production_line, roots)
    _text("native_source_root", str(native_source_root) if isinstance(native_source_root, Path) else native_source_root)
    if sha256 is None:
        _text("logical_root", logical_root)
        _text("relative_path", relative_path)
    else:
        _reference(logical_root, relative_path, sha256)
    value = _functions.read_detail_native(
        roots=roots, native_source_root=native_source_root, logical_root=logical_root,
        relative_path=relative_path, sha256=sha256,
    )
    return _native_result(value, logical_root=logical_root, relative_path=relative_path)


__all__ += ["DetailNativeReadResult", "read_detail_native"]
