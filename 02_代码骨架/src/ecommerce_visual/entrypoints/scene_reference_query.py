"""Read-only common query for the six person/scene reference categories."""

from hashlib import sha256
from pathlib import Path

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref
from ecommerce_visual.entrypoints.character_query import query_character
from ecommerce_visual.entrypoints.style_query import query_style
from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.services.asset_registry_intake import open_asset_registry


KINDS = frozenset({"CHARACTER", "ACTION", "SCENE", "ENVIRONMENT", "COMPOSITION", "LIGHTING"})
LINES = frozenset({"MAIN", "CAROUSEL", "SKU", "DETAIL"})


class SceneReferenceError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(f"{code}: {detail}")


def _need(ok, code, detail):
    if not ok:
        raise SceneReferenceError(code, detail)


def _text(value):
    return type(value) is str and bool(value.strip()) and value.strip() == value


def _read(path, pin, code):
    raw = Path(path).read_bytes()
    _need(sha256(raw).hexdigest() == pin, code, str(path))
    return raw


def _resolve_ref(ref, roots):
    found = resolve_path(ref["root"], ref["relative_path"], roots)
    _need(found["target_status"] == "FILE", "SCENE_REFERENCE_FILE_MISSING", ref["relative_path"])
    raw = _read(found["resolved_path"], ref["sha256"], "SCENE_REFERENCE_SHA_MISMATCH")
    return found["resolved_path"], raw


def query_scene_reference(*, catalog_path, catalog_sha256, task_context, kind, required_tags,
                          expected_reference=None, require_current_scope=False):
    """Select one reference of the requested role. Historical plans are never execution inputs."""
    _need(kind in KINDS, "SCENE_REFERENCE_KIND_INVALID", str(kind))
    keys = {"product_id", "sku_id", "production_line", "image_slot_id", "task_id", "run_id"}
    _need(type(task_context) is dict and keys <= set(task_context) <= keys | {"image_set_id"}
          and all(_text(task_context[key]) for key in keys - {"sku_id"})
          and (task_context["sku_id"] is None or _text(task_context["sku_id"])), "SCENE_REFERENCE_CONTEXT_INVALID", "Explicit work order required")
    ctx = dict(task_context)
    _need(ctx["production_line"] in LINES, "SCENE_REFERENCE_LINE_INVALID", ctx["production_line"])
    _need(ctx["production_line"] != "SKU" or _text(ctx["sku_id"]), "SCENE_REFERENCE_SKU_REQUIRED", "SKU context required")
    _need(type(required_tags) is list and bool(required_tags) and all(_text(tag) for tag in required_tags)
          and len(set(required_tags)) == len(required_tags) and type(require_current_scope) is bool,
          "SCENE_REFERENCE_TAGS_INVALID", "Explicit unique tags required")
    _need(expected_reference is None or (type(expected_reference) is dict and set(expected_reference) == {"asset_id","version","sha256"}
          and all(_text(value) for value in expected_reference.values())), "SCENE_REFERENCE_PIN_INVALID", "Exact reference pin required")
    path=Path(catalog_path).resolve()
    catalog=strict_json(_read(path,catalog_sha256,"SCENE_REFERENCE_CATALOG_CHANGED"))
    _need(catalog.get("version")=="scene-reference-catalog/1-candidate","SCENE_REFERENCE_CATALOG_INVALID","Unsupported catalog")
    pointer=catalog["indexes"][kind]
    index_path=(path.parent/pointer["relative_path"]).resolve()
    index=strict_json(_read(index_path,pointer["sha256"],"SCENE_REFERENCE_INDEX_CHANGED"))
    if kind == "CHARACTER":
        _need(_text(ctx.get("image_set_id")),"SCENE_REFERENCE_CONTEXT_INVALID","Character requires image set ID")
        result=query_character(catalog_path=(index_path.parent/index["catalog_path"]).resolve(),
            catalog_sha256=index["catalog_sha256"],task_context=ctx,required_tags=required_tags,
            expected_character=expected_reference,require_preview_scope=require_current_scope)
        chosen=result["selected"]
    else:
        _need(index["kind"]==kind,"SCENE_REFERENCE_KIND_INVALID",kind)
        candidates=[entry for entry in index["entries"] if entry["product_id"] in (ctx["product_id"],None)
                    and set(required_tags)<=set(entry["tags"])
                    and (expected_reference is None or entry["reference"]==expected_reference)]
        _need(candidates,"SCENE_REFERENCE_NO_MATCH",f'{kind}/{ctx["product_id"]}')
        _need(len(candidates)==1,"SCENE_REFERENCE_AMBIGUOUS",kind)
        entry=candidates[0];reference=entry["reference"]
        backend=entry["backend"]
        if backend=="STYLE":
            style=index["style_catalog"]
            result=query_style(catalog_path=(index_path.parent/style["relative_path"]).resolve(),catalog_sha256=style["sha256"],
                task_context={key:ctx[key] for key in keys},required_tags=entry["style_tags"],required_uses=entry["uses"],
                expected_style=reference,require_offline_scope=require_current_scope)
            chosen=dict(result["selected"], reference_kind=kind)
        else:
            _need(not require_current_scope,"SCENE_REFERENCE_SCOPE_REQUIRED",kind)
            config_path=(path.parent/catalog["device_config"]).resolve()
            roots=strict_json(_read(config_path,catalog["device_sha256"],"SCENE_REFERENCE_CONFIG_CHANGED"))["roots"]
            if backend=="ACTION":
                reg=index["registry"]
                reg_path=(index_path.parent/reg["relative_path"]).resolve()
                intake=open_asset_registry(source_path=reg_path,registry_ref=reg["registry_ref"],device_config=config_path,
                    expected_config_sha256=catalog["device_sha256"],expected_device_id=catalog["device_id"],expected_source_sha256=reg["sha256"])
                result=inspect_asset_ref(repository=intake.repository,library_id="ACTION",asset_id=reference["asset_id"],
                    expected_product_id=ctx["product_id"],expected_sku_id=None,expected_version=reference["version"],
                    expected_sha256=reference["sha256"],verify_sha=True)
                _need(result["status"]=="OK" and len(result["items"])==1 and result["items"][0]["integrity"]["status"]=="MATCH",
                      "SCENE_REFERENCE_FILE_UNVERIFIED",reference["asset_id"])
                item=result["items"][0];row=item["record"]
                _need(row["asset_type"]=="ACTION_REFERENCE" and row["usage_permission"]!="DENY","SCENE_REFERENCE_SCOPE_REQUIRED",kind)
                for source in row["source_refs"]:_resolve_ref(source,roots)
                chosen=dict(reference=reference,asset_product_id=row["product_id"],file_path=item["file"]["resolved_path"],
                            use_status="REVIEW_REQUIRED",usage_restrictions=row["usage_restrictions"])
                _read(reg_path,reg["sha256"],"SCENE_REFERENCE_REGISTRY_CHANGED")
            else:
                _need(backend=="SCENE_DOCUMENT","SCENE_REFERENCE_BACKEND_INVALID",backend)
                file_path,raw=_resolve_ref(entry["source_ref"],roots)
                _need(entry["source_ref"]["sha256"]==reference["sha256"],"SCENE_REFERENCE_PIN_INVALID",kind)
                doc=strict_json(raw);binding=doc["scene_binding"]
                _need(doc["product_id"]==ctx["product_id"] and binding["scene_id"]==reference["asset_id"],
                      "SCENE_REFERENCE_IDENTITY_MISMATCH",kind)
                if kind=="SCENE":
                    values={key:binding[key] for key in ("scene_id","scene_kind","place","activity")}
                elif kind=="ENVIRONMENT":
                    values={key:binding[key] for key in ("place","objects")}
                else:
                    _need(kind=="COMPOSITION" and _text(entry["excerpt"]) and entry["excerpt"] in doc["base_prompt"],
                          "SCENE_REFERENCE_COMPOSITION_UNVERIFIED",kind)
                    values=dict(composition_excerpt=entry["excerpt"])
                chosen=dict(reference=reference,asset_product_id=doc["product_id"],file_path=file_path,
                            values=values,use_status="HISTORICAL_PLAN_ONLY")
            _read(config_path,catalog["device_sha256"],"SCENE_REFERENCE_CONFIG_CHANGED")
        chosen=dict(chosen,tags=entry["tags"])
    _read(index_path,pointer["sha256"],"SCENE_REFERENCE_INDEX_CHANGED")
    _read(path,catalog_sha256,"SCENE_REFERENCE_CATALOG_CHANGED")
    return dict(status="OK",contract_version="scene-reference-query/1-candidate",task_context=ctx,kind=kind,
                selected=chosen,production_authorized=False,generation_authorized=False)
