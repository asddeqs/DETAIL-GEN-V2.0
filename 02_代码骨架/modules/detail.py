"""DETAIL只读模块注册；不承载生产实现或第二套流程。"""
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from ecommerce_visual.adapters.legacy.detail.adapter import DetailAdapter, DetailInspectionError


# 仅注册已审核的Adapter类，不注册迁入原生模块、执行入口或其他生产线。
DETAIL_REGISTRY = MappingProxyType({"DETAIL": DetailAdapter})


def get_detail_adapter(*, production_line: str, roots: Mapping[str, str | Path]) -> DetailAdapter:
    """创建现有只读Adapter，原逻辑根校验仍由Adapter承担。"""
    if not isinstance(production_line, str) or production_line != "DETAIL":
        raise DetailInspectionError("DETAIL_READ_ONLY_LINE_REQUIRED")
    return DETAIL_REGISTRY[production_line](roots)
