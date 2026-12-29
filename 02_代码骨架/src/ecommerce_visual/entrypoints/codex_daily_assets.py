"""Codex daily selection start and reload, before native execution preparation."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from math import gcd
import os
import re
from tempfile import NamedTemporaryFile

from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical
from ecommerce_visual.services.asset_dispatcher import AssetDispatcher, AssetSelection


def _require(ok, code, detail):
    if not ok:
        raise TaskError(code, detail)


def _read_host(path, pin):
    path = Path(path).resolve()
    raw = path.read_bytes()
    _require(sha256(raw).hexdigest() == pin, "CODEX_DAILY_HOST_CHANGED", "Pinned host bytes differ")
    host = strict_json(raw)
    _require(type(host) is dict and type(host.get("work_order")) is dict,
             "CODEX_DAILY_HOST_INVALID", "Expected a pinned PC03 task configuration")
    return path, host


def _publish(path, payload):
    """Publish immutable evidence without replacing an existing file."""
    with NamedTemporaryFile(dir=path.parent,suffix=".tmp",delete=False) as stream:
        temp = Path(stream.name)
    try:
        with temp.open("wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            if os.name == "nt":
                os.rename(temp,path)
            else:
                os.link(temp,path)
        except FileExistsError:
            _require(path.read_bytes()==payload,"CODEX_DAILY_EVIDENCE_CONFLICT","Existing evidence differs")
    finally:
        temp.unlink(missing_ok=True)


def _sku_visual_plan(order, visual, requirements):
    """Bind an offline SKU plan using the selected template and style evidence."""
    if order["production_line"] != "SKU" or set(requirements) != {"PHOTO", "STYLE", "TEMPLATE"}:
        return None
    roles = visual["roles"]
    if visual["role_blockers"] or visual["pending_use"] or set(roles) != set(requirements):
        return None
    template = roles["TEMPLATE"]["evidence"]
    style = roles["STYLE"]["evidence"]
    canvas = template["canvas_ratio"]
    width, height = canvas["width"], canvas["height"]
    scale = gcd(width, height)
    # The SKU layout is a specification panel, not a lifestyle scene.
    # Actual product silhouette occupancy is unknown before the layout is made.
    return dict(work_order=deepcopy(order), scene_mode="PARAMETERS", proposed={},
        scene_binding=dict(applicable=False, scene_kind="PARAMETERS",
            non_applicable_reason="SKU specification panel with registered photo and template"),
        parameter_plan=dict(work_order=deepcopy(order), canvas=dict(width=width, height=height),
            target_kinds={"frame": "FRAME", order["product_id"]: "PRODUCT"},
            light_roles={}, measurement_bases={}, entries=[
                dict(path="composition.aspect_ratio", target="frame", light_id=None, basis_ref=None,
                     value=f"{width//scale}:{height//scale}", unit=None, evidence_status="DECLARED",
                     applicable=True, source_ref=None)]),
        style_plan=dict(work_order=deepcopy(order), primary_index=0,
            candidates=[dict(name=None, origin="AI_SUGGESTION_FROM_REFERENCE",
                             reference=deepcopy(style["reference"]), uses=list(style["uses"]))]))


def prepare_daily_assets(*, pc03_host_path, pc03_host_sha256, work_root):
    """Select once using the host's pinned plan, save a new host and immutable selection."""
    from ecommerce_visual.entrypoints import main_imagegen_pc03, daily_pc03

    path, host = _read_host(pc03_host_path,pc03_host_sha256)
    line = host["work_order"]["production_line"]
    if line == "MAIN":
        host,catalogs = main_imagegen_pc03._host(path,pc03_host_sha256)
        _require(host["version"] in (main_imagegen_pc03.CONTENT_VERSION,main_imagegen_pc03.COMPAT_VERSION),
                 "CODEX_DAILY_BASE_HOST_REQUIRED","Use an independently pinned content host before selection")
        version = main_imagegen_pc03.DISPATCHER_VERSION
    else:
        _require(line in ("CAROUSEL","SKU","DETAIL") and host.get("version")==daily_pc03.VERSION
                 and daily_pc03._FIELDS <= set(host) and set(host)<=daily_pc03._FIELDS|{"legacy_review_sources","variations","visual_rule_plan"},
                 "CODEX_DAILY_BASE_HOST_REQUIRED","Use an independently pinned daily host before selection")
        catalogs={}
        for name,ref in host["catalogs"].items():
            _require(type(ref) is dict and set(ref)=={"path","sha256"},"DAILY_PC03_CATALOG_INVALID",name)
            catalogs[name]=((path.parent/ref["path"]).resolve(),ref["sha256"])
        version=daily_pc03.DISPATCHER_VERSION
    dispatcher=AssetDispatcher(work_order=host["work_order"],content_binding=host["expected_content_binding"])
    visual_plan=host["visual_plan"]
    _require(bool(visual_plan["requirements"]),"CODEX_DAILY_PLAN_REQUIRED","Explicit work-order role plan required")
    root=Path(work_root)
    _require(root.is_absolute() and root.is_dir(),"CODEX_DAILY_WORK_ROOT_INVALID","An existing absolute work directory is required")
    selected=dispatcher.select(catalogs=catalogs,requirements=visual_plan["requirements"],image_set_id=visual_plan["image_set_id"])
    selection=dispatcher.bind(selected)
    folder=root/"dispatcher-evidence"
    folder.mkdir(exist_ok=True)
    selection_path=folder/("selection-"+selection.sha256+".json")
    _publish(selection_path,selection.payload)
    derived=deepcopy(host)
    derived["version"]=version
    if derived.get("visual_rule_plan") is None:
        plan = _sku_visual_plan(dispatcher.work_order, selected["visual"], visual_plan["requirements"])
        if plan is not None:
            derived["visual_rule_plan"] = plan
    derived["expected_dispatcher_selection_sha256"]=selection.sha256
    # The runtime host is relocated, so retain each catalog's resolved location and original pin.
    derived["catalogs"]={key:dict(path=str(value[0]),sha256=value[1]) for key,value in catalogs.items()}
    encoded=canonical(derived)
    host_pin=sha256(encoded).hexdigest()
    derived_path=folder/("pc03-host-"+host_pin+".json")
    _publish(derived_path,encoded)
    status = selected["status"]
    if line == "MAIN" and status == "REFERENCES_MATCHED" and selected["visual"]["pending_use"].get("STYLE"):
        status = "WAITING_CURRENT_REVIEW"
    return dict(status=status, work_order=dispatcher.work_order,
                selection_path=str(selection_path),selection_sha256=selection.sha256,
                pc03_host_path=str(derived_path),pc03_host_sha256=host_pin,
                roles=list(selected["visual"]["roles"]), role_blockers=selected["visual"]["role_blockers"],
                pending_use=selected["visual"]["pending_use"],generation_authorized=False,production_authorized=False)


def load_daily_dispatcher(*,pc03_host_path,pc03_host_sha256):
    """Reload exactly the immutable selection pinned by the daily host, not a new query."""
    from ecommerce_visual.entrypoints import main_imagegen_pc03,daily_pc03

    path,host=_read_host(pc03_host_path,pc03_host_sha256)
    version=main_imagegen_pc03.DISPATCHER_VERSION if host["work_order"]["production_line"]=="MAIN" else daily_pc03.DISPATCHER_VERSION
    pin=host.get("expected_dispatcher_selection_sha256")
    _require(host["version"]==version and type(pin) is str and re.fullmatch("[0-9a-f]{64}",pin),
             "CODEX_DAILY_SELECTION_REQUIRED","Pinned dispatcher host required")
    selection_path=path.parent/("selection-"+pin+".json")
    _require(selection_path.is_file(),"CODEX_DAILY_SELECTION_MISSING","Original selection evidence missing")
    selection=AssetSelection(selection_path.read_bytes(),pin)
    record=selection.read()
    dispatcher=AssetDispatcher(work_order=host["work_order"],content_binding=host["expected_content_binding"])
    dispatcher.verify(work_order=record["work_order"],content_binding=record["content_binding"])
    _require(record["binding_sha256"]==dispatcher.binding_sha256 and
             record["requirements"]==host["visual_plan"]["requirements"] and
             record["image_set_id"]==host["visual_plan"]["image_set_id"],
             "CODEX_DAILY_SELECTION_MISMATCH","Selection differs from the pinned order plan")
    return dispatcher,selection


def bind_daily_main_preview(*,pc03_host_path,pc03_host_sha256,**preview):
    """The host compiles MAIN from the saved daily selection."""
    from ecommerce_visual.production.main.prompt_r01.upstream import bind_preview
    from ecommerce_visual.entrypoints.main_imagegen_pc03 import _host
    from ecommerce_visual.entrypoints.visual_constraint_review_r02 import main_template_layout
    dispatcher,selection=load_daily_dispatcher(pc03_host_path=pc03_host_path,pc03_host_sha256=pc03_host_sha256)
    _,catalogs=_host(pc03_host_path,pc03_host_sha256)
    record=selection.read()
    layout=main_template_layout(catalogs,record["visual"])
    if layout is not None:
        preview=bind_main_preview_layout(preview,dispatcher.work_order,layout)
    return bind_preview(**preview,dispatcher=dispatcher,selection=selection)


def bind_main_preview_layout(preview,order,layout):
    """Feed the original MAIN visual validator actual template geometry without mutating its caller."""
    from ecommerce_visual.entrypoints.visual_constraint_review_r02 import template_parameter_values
    _require(layout["work_order"]==order and order["production_line"]=="MAIN"
             and all(preview["task"].get(k)==layout["canvas"][k] for k in ("width","height"))
             and preview["task"].get("ratio")==layout["aspect_ratio"],
             "VISUAL_PARAMETER_TEMPLATE_CANVAS_MISMATCH","MAIN task differs from its registered template")
    request=deepcopy(preview["visual_request"])
    _require(all(request.get(key)==value for key,value in order.items() if key!="sku_id"),
             "VISUAL_PARAMETER_ORDER_MISMATCH","Visual input belongs to another MAIN order")
    initial=request["initial"]
    for key,value in template_parameter_values(layout).items():
        _require(key not in initial or initial[key]==[value,None],
                 "VISUAL_PARAMETER_TEMPLATE_LAYOUT_MISMATCH","Explicit visual value differs: "+key)
        initial[key]=[value,None]
    return dict(preview,visual_request=request)
REPLACEMENT_VERSION = "codex-daily-replacement/1-candidate"


def prepare_daily_replacement_assets(*, replacement_host_path, replacement_host_sha256, work_root):
    """Route a pinned legacy regeneration intent into the existing preflight."""
    from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
    from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
    from ecommerce_visual.entrypoints.legacy_work_order_prepare import prepare_replacement_work_order
    from ecommerce_visual.entrypoints.legacy_work_order_preflight import prepare_replacement_preflight

    path,host = _read_host(replacement_host_path,replacement_host_sha256)
    required = {"version","purpose","work_order","request_pin","conversion_id","product_catalog","catalogs","visual_plan"}
    optional = {"carousel_order_pin","historical_fact_roots","visual_rule_plan"}
    _require(required <= set(host) <= required | optional and host["version"] == REPLACEMENT_VERSION
             and host["purpose"] == "REGENERATE" and type(host["conversion_id"]) is str and bool(host["conversion_id"].strip())
             and type(host["catalogs"]) is dict and type(host["visual_plan"]) is dict,
             "CODEX_REPLACEMENT_HOST_INVALID","Pinned legacy order and stable new conversion intent required")
    original_identity = TaskIdentity(**host["work_order"])
    for record in (host["request_pin"],host["product_catalog"],*host["catalogs"].values()):
        _require(type(record) is dict and set(record)=={"path","sha256"},"CODEX_REPLACEMENT_PIN_INVALID","Explicit file and digest required")
    carousel = host.get("carousel_order_pin")
    _require(carousel is None or type(carousel) is dict and set(carousel)=={"path","sha256"},
             "CODEX_REPLACEMENT_PIN_INVALID","Explicit historical carousel source required")
    request = EvidencePin((path.parent/host["request_pin"]["path"]).resolve(),host["request_pin"]["sha256"])
    carousel_pin=EvidencePin((path.parent/carousel["path"]).resolve(),carousel["sha256"]) if carousel is not None else None
    draft=prepare_replacement_work_order(expected_identity=original_identity,request_pin=request,
        carousel_order_pin=carousel_pin,conversion_id=host["conversion_id"])
    root=Path(work_root)
    _require(root.is_absolute() and root.is_dir(),"CODEX_DAILY_WORK_ROOT_INVALID","An existing absolute work directory is required")
    folder=root/("replacement-"+draft["identity"]["run_id"])
    folder.mkdir(exist_ok=True)
    payload=canonical(draft)
    draft_path=folder/("draft-"+draft["draft_sha256"]+".json")
    _publish(draft_path,payload)
    catalog=host["product_catalog"]
    catalogs={key:dict(path=str((path.parent/ref["path"]).resolve()),sha256=ref["sha256"])
              for key,ref in host["catalogs"].items()}
    roots=host.get("historical_fact_roots")
    _require(roots is None or type(roots) is dict and all(type(value) is str and value.strip() for value in roots.values()),
             "CODEX_REPLACEMENT_HISTORY_INVALID","Historical root paths must be explicit")
    if roots is not None:
        roots={key:str((path.parent/value).resolve()) for key,value in roots.items()}
    result=prepare_replacement_preflight(draft_pin=EvidencePin(draft_path,sha256(payload).hexdigest()),
        original_request_pin=request,carousel_order_pin=carousel_pin,
        config_path=(path.parent/catalog["path"]).resolve(),config_sha256=catalog["sha256"],
        catalogs=catalogs,visual_plan=host["visual_plan"],visual_rule_plan=host.get("visual_rule_plan"),
        work_root=folder,historical_fact_roots=roots)
    return dict(result,draft_path=str(draft_path),conversion_id=draft["conversion_id"],
                replacement_host_sha256=replacement_host_sha256)


