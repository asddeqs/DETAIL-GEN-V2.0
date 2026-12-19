"""现有DetailAdapter任务只读结果的纯数据映射，不是TaskEnvelope。

不访问文件、不解析JSON、不计算SHA、不展开引用、不判断审批。
公开视图返回防御性副本；调用者和返回值的修改均不影响原始输入。
不承诺V1原生严格JSON读取等价能力。
"""
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any


class DetailReadModelError(ValueError):
    """输入不是现有Adapter的任务只读检查结果。"""


@dataclass(frozen=True)
class DetailReadModel:
    """内部映射快照；不是正式合同，只有无IO的副本访问接口。"""
    _snapshot: dict[str, Any] = field(repr=False)

    def to_dict(self) -> dict[str, Any]:
        return deepcopy(self._snapshot)

    @property
    def originals(self) -> dict[str, Any]:
        return deepcopy(self._snapshot["original_inspection"])

    @property
    def conflicts(self) -> list[dict[str, Any]]:
        return deepcopy(self._snapshot["conflicts"])

    @property
    def mapping_status(self) -> str:
        return self._snapshot["mapping_status"]


_IDENTITY_FIELDS = ("product_id", "sku_id", "module_id", "photo_object_id", "object_id",
                    "task_id", "group_id", "run_id", "attempt_id")


def _pointer(*parts: str) -> str:
    return "/" + "/".join(part.replace("~", "~0").replace("/", "~1") for part in parts)


def _observation(owner: dict, key: str, pointer: str, scope: str) -> dict:
    result = {"field": key, "pointer": pointer, "scope": scope,
              "presence": "MISSING" if key not in owner else "NULL" if owner[key] is None else "VALUE"}
    if key in owner:
        result["value"] = deepcopy(owner[key])
    return result


def map_detail_inspection(inspection: dict[str, Any]) -> DetailReadModel:
    """消费Adapter.inspect_task原结果；保留原件，冲突只报告、不选主值。

只关联已读取原字段；task_refs/request_refs/photo_uses记录为未展开引用。
不同Module/Object的Task/Run/Attempt不互相合并。缺失ID没有value键。
"""
    if not isinstance(inspection, dict) or inspection.get("inspection_status") != "READ_ONLY_NOT_PREFLIGHT":
        raise DetailReadModelError("ADAPTER_TASK_INSPECTION_REQUIRED")
    if inspection.get("native_execution") is not False:
        raise DetailReadModelError("READ_ONLY_INSPECTION_REQUIRED")
    for name in ("job", "manifest", "binding", "observed_sources"):
        if not isinstance(inspection.get(name), dict):
            raise DetailReadModelError("INSPECTION_OBJECT_REQUIRED: " + name)
    if not isinstance(inspection["job"].get("task"), dict):
        raise DetailReadModelError("ORIGINAL_TASK_OBJECT_REQUIRED")
    if not isinstance(inspection.get("authority_status"), str):
        raise DetailReadModelError("ORIGINAL_AUTHORITY_STATUS_REQUIRED")

    original = deepcopy(inspection)
    job, manifest, binding = original["job"], original["manifest"], original["binding"]
    task = job["task"]
    identities = []
    # 各来源单独定位；不把Manifest或Binding冒充Task，不推断未读引用内容。
    for parts, owner in ((["job", "task"], task), (["job"], job),
                         (["manifest"], manifest), (["binding"], binding)):
        for key in _IDENTITY_FIELDS:
            identities.append(_observation(owner, key, _pointer(*parts, key), _pointer(*parts)))

    relations = []
    relation_fields = []
    for name in ("task_refs", "request_refs", "photo_uses"):
        relation_fields.append(_observation(binding, name, _pointer("binding", name), "/binding"))
        modules = binding.get(name)
        if not isinstance(modules, dict):
            continue  # null/缺失/非索引对象的原值已保留，不强制转换成空映射。
        for module_key, objects in modules.items():
            if not isinstance(module_key, str):
                raise DetailReadModelError("REFERENCE_INDEX_STRING_KEY_REQUIRED")
            if not isinstance(objects, dict):
                continue
            for object_key, value in objects.items():
                if not isinstance(object_key, str):
                    raise DetailReadModelError("REFERENCE_INDEX_STRING_KEY_REQUIRED")
                # 索引键只是来源位置，不补造成module_id/object_id或task_id。
                relations.append({"kind": name, "module_key": module_key, "object_key": object_key,
                                  "pointer": _pointer("binding", name, module_key, object_key),
                                  "original_value": deepcopy(value), "reference_status": "NOT_DEREFERENCED"})

    conflicts = []
    # 原task_context明确检查Task/主档/Binding商品和SKU；不跨不同任务作用域比较Run/Attempt。
    for key in ("product_id", "sku_id"):
        if key in task and key in binding:
            same = type(task[key]) is type(binding[key]) and task[key] == binding[key]
            if not same:
                conflicts.append({"field": key, "scope": "CURRENT_TASK_PRODUCT",
                                  "sources": [_observation(task, key, _pointer("job", "task", key), "/job/task"),
                                              _observation(binding, key, _pointer("binding", key), "/binding")],
                                  "resolution": "UNRESOLVED_NO_VALUE_SELECTED"})
    if "module_selection" in original and "module_id" in task:
        selected = original["module_selection"]
        if type(selected) is not type(task["module_id"]) or selected != task["module_id"]:
            conflicts.append({"field": "module_id", "scope": "SELECTED_TASK_MODULE",
                              "sources": [_observation(original, "module_selection", "/module_selection", "/"),
                                          _observation(task, "module_id", "/job/task/module_id", "/job/task")],
                              "resolution": "UNRESOLVED_NO_VALUE_SELECTED"})

    return DetailReadModel({
        "mapping_status": "MAPPING_CONFLICT_BLOCKED" if conflicts else "MAPPED_READ_ONLY_NOT_NATIVE_VALIDATION",
        "original_inspection": original,
        "identity_observations": identities,
        "reference_field_observations": relation_fields,
        "relations": relations,
        "source_locations": deepcopy(original["observed_sources"]),
        "conflicts": conflicts,
        "approval_assessment": "NOT_PERFORMED",
        "native_json_equivalence": "NOT_VERIFIED",
        "authority_status": original["authority_status"],
        "native_execution": False,
    })
