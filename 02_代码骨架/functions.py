"""DETAIL只读用例的唯一编排位置；无PRE/POST或审批业务实现。

结果只代表源字节/引用检查，不是生产通过或新TaskEnvelope合同。
运行时将代码根与src均作为Python搜索路径；本模块不改sys.path。
"""
from pathlib import Path
from typing import Mapping

from modules.detail import get_detail_adapter
from ecommerce_visual.adapters.legacy.detail.read_model import map_detail_inspection


def inspect_detail_source(*, roots: Mapping[str, str | Path]) -> dict:
    """注册模块委托既有Adapter读取迁入源码的SHA和AST。"""
    adapter = get_detail_adapter(production_line="DETAIL", roots=roots)
    return adapter.verify_migrated_source()


def inspect_detail_task(*, roots: Mapping[str, str | Path], module: str,
                        logical_root: str, relative_path: str, sha256: str) -> dict:
    """源检查→原只读检查→纯映射；保留原结果及模型，不吞掉异常。"""
    adapter = get_detail_adapter(production_line="DETAIL", roots=roots)
    source_check = adapter.verify_migrated_source()
    inspection = adapter.inspect_task(module=module, logical_root=logical_root,
                                      relative_path=relative_path, sha256=sha256)
    read_model = map_detail_inspection(inspection)
    return {"source_check": source_check, "inspection": inspection, "read_model": read_model}


def inspect_detail_configuration(*, roots: Mapping[str, str | Path], logical_root: str,
                                 relative_path: str, sha256: str) -> dict:
    """按既有Adapter逐项报告配置引用；不修复缺失、不降格批准。"""
    adapter = get_detail_adapter(production_line="DETAIL", roots=roots)
    source_check = adapter.verify_migrated_source()
    inspection = adapter.inspect_configuration(logical_root=logical_root,
                                               relative_path=relative_path, sha256=sha256)
    return {"source_check": source_check, "inspection": inspection}


def read_detail_native(*, roots: Mapping[str, str | Path], native_source_root: str | Path,
                       logical_root: str, relative_path: str, sha256: str | None = None) -> object:
    """在逻辑根内委托已审核Adapter读取原生JSON；返回Reader原对象。"""
    adapter = get_detail_adapter(production_line="DETAIL", roots=roots)
    return adapter.read_native_json(
        native_source_root=native_source_root,
        logical_root=logical_root,
        relative_path=relative_path,
        sha256=sha256,
    )
