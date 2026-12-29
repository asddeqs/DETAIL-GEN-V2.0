"""Local eight-slot proposals. Never issue a review, release or image request."""
import json
from hashlib import sha256
from math import gcd
from pathlib import Path
import subprocess
import sys

from ecommerce_visual.entrypoints.checked_prompt_handoff import _verify_compiler
from ecommerce_visual.entrypoints.local_asset_lookup import _read, ERRORS
from ecommerce_visual.entrypoints.local_product_catalog import _write
from ecommerce_visual.entrypoints.main_slot_autofill import _wrap, prepare_eight_slots
from ecommerce_visual.entrypoints.sku_prompt_contract import (
    bind_sku_quantity, is_product_only_sku, prompt_contract, compile_profile_request,
)
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.production.main.prompt_r01.mapping import (
    STYLE, VISUAL, PRODUCT, PERSON, COPY, IMAGE, TEXT, FINAL, FROZEN,
)
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef
from ecommerce_visual.repositories.product.sku_source import canonical, digest


# Creative proposals only. No category, physical attribute or selling claim is inferred.
PLAN = {
    "MAIN-01": ("展示商品全貌", "正面平视", "主体完整居中，底部留出文字区"),
    "CAR-01": ("展示外轮廓", "沿实拍正面视角", "竖向居中，四边均留空，突出外轮廓"),
    "CAR-02": ("展示表面细节", "沿可见表面近摄", "实拍可辨的表面纹理置于视觉中心，不补画隐藏细节"),
    "CAR-03": ("展示结构关系", "对准实拍中可见的结构边界", "主体靠右，保留相邻结构作对照，左侧留白"),
    "CAR-04": ("展示整体比例", "沿实拍视角拉远", "主体靠左，保留完整边缘和自然接触阴影，右侧留白"),
    "SKU": ("核对颜色、规格和包装件数", "正面平视", "按每份件数分开平铺，不重叠，规格文字区留空"),
}


def _save(folder, prefix, doc):
    path = folder / (prefix + "-" + digest(doc) + ".json")
    return dict(path=str(path), sha256=_write(path, canonical(doc)))


def _sources(record, row):
    identity = row["identity"]
    order = dict(product_id=identity["product_id"], task_id=identity["task_id"], run_id=identity["run_id"],
                 production_line=identity["module"], image_slot_id=identity["slot"], sku_id=identity["sku_id"])
    roles = {}
    if row["selection"]:
        selection = _read(row["selection"])
        if selection["work_order"] != order or selection["requirements"] != row["visual_plan"]["requirements"]:
            raise TaskError("PROMPT_SELECTION_CHANGED", identity["slot"])
        roles = selection["visual"]["roles"]
        for role, value in roles.items():
            selected = row["roles"][role]["selected"]
            evidence = value["evidence"][0] if role == "PHOTO" else value["reference"]
            if any(evidence[key] != selected[key] for key in ("asset_id", "sha256")):
                raise TaskError("PROMPT_ASSET_CHANGED", role)
    photos = roles.get("PHOTO", {}).get("evidence", [])
    if not photos:
        # User submissions may be listed in a proposal, never promoted to a SKU grant.
        if identity["module"] == "SKU":
            # Exact sample for a text proposal only. This does not change library grants.
            samples = [p for p in record["photos"] if p["sha256"] == record.get("sku_sample_sha256")]
            if len(samples) != 1 or row["roles"]["PHOTO"]["status"] != "SKU_PHOTO_REQUIRED":
                raise TaskError("SKU_PHOTO_REQUIRED", "缺少该规格的实拍或共用授权")
            photos = samples
        elif row["roles"]["PHOTO"]["status"] != "REVIEW_REQUIRED":
            raise TaskError("PROMPT_PHOTO_REQUIRED", "请核对实拍候选及使用范围")
        else:
            photos = record["photos"]
    if not photos:
        raise TaskError("PROMPT_PHOTO_REQUIRED", "缺少可核对的商品实拍")
    for photo in photos:
        if photo["product_id"] != order["product_id"] or sha256(Path(photo["file_path"]).read_bytes()).hexdigest() != photo["sha256"]:
            raise TaskError("PROMPT_PHOTO_CHANGED", photo["asset_id"])
    return order, roles, photos


def _proposal(record, order, roles, photos):
    slot = order["image_slot_id"]
    sku, name = record["sku_input"], record["product_name"]
    panel = order["production_line"] == "SKU"
    purpose, angle, composition = PLAN["SKU" if panel else slot]
    worn = record["presentation"] == "worn" and not panel and slot in ("MAIN-01", "CAR-01", "CAR-04")
    style = roles.get("STYLE")
    template = roles.get("TEMPLATE", {}).get("evidence")
    ratio = "1:1"
    if template:
        canvas = template["canvas_ratio"]
        w, h = int(canvas["width"]), int(canvas["height"])
        scale = gcd(w,h)
        ratio = f"{w//scale}:{h//scale}"
        composition += "。遵守模板 " + template["template_id"] + " 的主体安全区和留白"
        if panel and template["product_slot_count"] != sku["piece_count"]:
            raise TaskError("SKU_TEMPLATE_COUNT_MISMATCH", slot)
    tags = style["evidence"]["tags"] if style else ["中性背景", "实拍还原"]
    style_ref = style["reference"] if style else dict(asset_id="LOCAL-NEUTRAL-PROPOSAL", version="1")
    style_fields = dict(style_name="、".join(tags), style_keywords=tags, style_source=style_ref["asset_id"],
                        style_version=style_ref["version"], confirmation_status="PENDING")
    tone = "只参考所选风格的色调，保留商品原色" if style else "中性背景，商品颜色按实拍"
    lighting = ("参考所选风格的光线" if style and "lighting" in style["evidence"]["uses"] else "柔和漫射光")
    visual = dict(lighting_system=lighting, light_direction="侧前方", light_intensity="均匀，保留暗部细节",
                  shadow_character="自然柔边阴影", color_system=tone, primary_colors=[sku["color"]],
                  secondary_colors=["中性背景色"], exposure="高光不过曝", contrast="适中", camera_angle=angle,
                  lens_language="自然透视，不使用广角拉伸", depth_of_field="商品清晰，背景简洁",
                  composition=composition, material_rendering="保持实拍可见质感，不添加纹理",
                  environment_mood="干净的商品摄影背景")
    product = dict(appearance=name + "，以本商品实拍为准", structure="只保留实拍可见的结构和连接关系",
                   color=sku["color"], proportion="保持实拍的长宽比例，不拉伸或缩短",
                   logo_position="保留实拍已有标识及位置，不新增标识", key_structures=["实拍可辨的轮廓和边缘"],
                   product_evidence_asset_ids=[p["asset_id"] for p in photos],
                   immutable_attributes=["颜色","轮廓","结构比例","原有标识"])
    if panel:
        product["sku_specific_constraints"] = dict(product_id=order["product_id"], sku_id=order["sku_id"],
            color=sku["color"], specification=sku["size"], packaging_quantity=sku["piece_count"])
    person = (dict(audience="穿戴效果展示", pose="自然站立", limb_action="四肢自然，避开商品",
                   hand_structure="手部结构自然完整", wearing_method="仅依据已核对的穿戴参考",
                   person_product_relation="保持穿戴部位的实拍覆盖范围",
                   anatomy_limits="人体关节和肢体连续完整且不被背景接缝切断") if worn else
              {key:"不出现人物" for key in
               ("audience","pose","limb_action","hand_structure","wearing_method","person_product_relation","anatomy_limits")})
    caption = f'{sku["color"]} {sku["size"]} {sku["piece_count"]}件装' if panel else purpose
    copy = dict(copy_content="底图不绘制文字，后期排版内容为" + caption, headline=name, subheadline=caption,
                font="按模板",font_size="按模板",color="按模板",position="模板文字区",alignment="按模板",
                line_spacing="按模板",layer_requirements="单独文字层，不覆盖商品；保留实拍原生标识")
    return {STYLE:style_fields,VISUAL:visual,PRODUCT:product,PERSON:person,COPY:copy}, dict(image_ratio=ratio,purpose=purpose)


def _request(record, row, folder, contracts):
    order, roles, photos = _sources(record, row)
    visual = dict(task_context=order, roles=roles)
    key = (order["production_line"], is_product_only_sku(order,visual))
    if key not in contracts:
        contracts[key] = prompt_contract(order,visual)
    profile, registry = contracts[key]
    fields, plan = _proposal(record, order, roles, photos)
    version = registry["slot_interface_version"]
    active = profile["required_slots"]
    values = {sid:{k:v for k,v in data.items() if k in profile["field_types"][sid]}
              for sid,data in fields.items() if sid in active}
    source = dict(work_order=order, mode="PROPOSAL_ONLY", plan=plan, fields=values,
                  selection=row["selection"], sku=record["sku_input"], presentation=record["presentation"],
                  evidence=[dict(asset_id=p["asset_id"],sha256=p["sha256"]) for p in photos],
                  rule_ids=row["roles"]["RULES"].get("rule_ids",[]), catalogs=row["catalogs"])
    proposal = _save(folder,"proposal",source)
    ref = SourceRef("PROJECT_ROOT",Path(proposal["path"]).name,proposal["sha256"],"local-proposal/1")
    context = {k:v for k,v in order.items() if k!="run_id"}
    context.update(task_type="IMAGE_PROMPT", language="zh", image_ratio=plan["image_ratio"])
    bind_sku_quantity(context, profile, visual)
    ids = [p["asset_id"] for p in photos]
    if "STYLE" in roles:
        ids.append(roles["STYLE"]["reference"]["asset_id"])
    values[IMAGE] = dict(task_id=order["task_id"],product_id=order["product_id"],image_slot_id=order["image_slot_id"],
        prompt_profile_id=profile["template_id"],slot_interface_version=version,source_asset_ids=sorted(ids),
        input_snapshot_ref="snapshot-sha256="+proposal["sha256"]+"; "+plan["purpose"])
    for key, binding in profile["context_bindings"].items():
        context[key] = values[binding["slot_id"]][binding["field"]]
    slots = {}
    for spec in registry["slots"]:
        sid = spec["slot_id"]
        slots[sid] = (_wrap(spec,version,profile,context,values[sid],(ref,),status="PENDING") if sid in values
            else dict(exchange=None,input_version=spec["version"],input_sha256=None,source_refs=[],variables={},source_sha256={}))
    if len(slots)!=8 or slots[TEXT]["exchange"] or slots[FINAL]["exchange"]:
        raise TaskError("SLOT_PROFILE_CHANGED",order["image_slot_id"])
    return dict(task_context=context,slot_inputs=slots), proposal


_BATCH = """
import json,sys
sys.path.insert(0,sys.argv[1])
import compiler,contracts
requests=json.load(sys.stdin)
profile=contracts.load_profile("CAROUSEL","zh")
print(json.dumps(compiler.compile_carousel([dict(r,prompt_profile=profile) for r in requests])))
"""


def _compile(requests, carousel):
    if not carousel:
        return [compile_profile_request(requests[0])]
    _verify_compiler()
    result = subprocess.run([sys.executable,"-I","-B","-S","-X","utf8","-c",_BATCH,str(FROZEN)],
                            input=canonical(requests),capture_output=True,check=True,timeout=60)
    return json.loads(result.stdout)


def draft_order(record, folder):
    """Run after lookup. The frozen compiler checks formatting, not visual approval."""
    lookup = record["asset_lookup"]
    rows, batches = [], {}
    contracts = {}
    errors = ERRORS + (subprocess.SubprocessError,)
    try:
        _verify_compiler()
        if _read(lookup["receipt"]) != {k:v for k,v in lookup.items() if k!="receipt"} or lookup["order"]!=record["order"]:
            raise TaskError("LOOKUP_CHANGED","查库回执与当前工单不一致")
        if lookup["sku"] != record["sku_input"] or any(t["product_id"] != record["product_id"] for t in record["tasks"]):
            raise TaskError("LOOKUP_PRODUCT_CHANGED","货号或规格与查库回执不一致")
        if [r["identity"] for r in lookup["slots"]] != record["tasks"]:
            raise TaskError("LOOKUP_TASKS_CHANGED","图位或 Run 不一致")
    except errors as exc:
        return dict(status="BLOCKED",slots=[dict(slot=t["slot"],status="BLOCKED",
            code=getattr(exc,"code","COMPILER_OR_LOOKUP_INVALID"),detail=str(exc)) for t in record["tasks"]])
    for item in lookup["slots"]:
        identity = item["identity"]
        row = dict(slot=identity["slot"],run_id=identity["run_id"],status="BLOCKED", missing=item.get("missing",[]))
        rows.append(row)
        try:
            if "code" in item:
                raise TaskError(item["code"],item["detail"])
            request, proposal = _request(record,item,folder,contracts)
            batches.setdefault(identity["module"],[]).append((row,request,proposal))
        except errors as exc:
            row.update(code=getattr(exc,"code","PROMPT_INPUT_INVALID"),detail=str(exc))
    for line, batch in batches.items():
        try:
            results = _compile([data[1] for data in batch],line=="CAROUSEL")
            if len(results)!=len(batch):
                raise TaskError("PROMPT_BATCH_MISMATCH",line)
            for (row,request,proposal), result in zip(batch,results):
                if result["compile_status"]!="PASS" or not result["compiled_prompt"]:
                    row.update(code="PROMPT_COMPILER_REVIEW",detail=result["validation_errors"]+result["warnings"])
                    continue
                raw = result["compiled_prompt"].encode()
                pin = sha256(raw).hexdigest()
                if pin!=result["compiled_prompt_sha256"] or result["task_id"]!=request["task_context"]["task_id"]:
                    raise TaskError("PROMPT_RESULT_CHANGED",row["slot"])
                path = folder/("draft-"+pin+".txt")
                receipt = _save(folder,"draft",dict(mode="PROPOSAL_ONLY",proposal=proposal,request=request,
                    compiler_result=result,generation_authorized=False,production_authorized=False))
                row.update(status="DRAFT",proposal=proposal,receipt=receipt,prompt=dict(path=str(path),sha256=_write(path,raw)),
                           slots={k:("PENDING" if v["exchange"] else "DEFERRED" if k in (TEXT,FINAL)
                                     else "NOT_APPLICABLE") for k,v in request["slot_inputs"].items()})
        except errors as exc:
            for row,_,_ in batch:
                if row["status"]=="BLOCKED":
                    row.update(code=getattr(exc,"code","PROMPT_COMPILE_FAILED"),detail=str(exc))
    return dict(status="DRAFTS_ONLY",slots=rows,compiled=sum(r["status"]=="DRAFT" for r in rows),
                generation_authorized=False,production_authorized=False)


def review_packet(*, proposal_ref, visual):
    """Bind the proposed sections to live, checked visual fields before independent review."""
    from ecommerce_visual.product_constraints.visual_prompt_bridge import build_visual_prompt_handoff

    proposal = _read(proposal_ref)
    order = proposal["work_order"]
    if (order != visual["task_context"] or not visual.get("visual_constraints_ready")
            or visual.get("pending_use") or not visual.get("all_requested_references_matched")
            or not proposal["selection"]):
        raise TaskError("PROMPT_REVIEW_NOT_READY", order["run_id"])
    selected = _read(proposal["selection"])
    roles = visual["roles"]
    if selected["work_order"] != order or not {"STYLE","PHOTO","TEMPLATE"} <= roles.keys():
        raise TaskError("PROMPT_REVIEW_SCOPE",order["run_id"])
    prior = selected["visual"]["roles"]
    if any(role not in prior or roles[role]["reference"] != prior[role]["reference"]
           for role in ("STYLE","TEMPLATE")) or prior.get("PHOTO") != roles["PHOTO"]:
        raise TaskError("PROMPT_REVIEW_ASSETS_CHANGED",order["run_id"])
    handoff = build_visual_prompt_handoff(visual)
    if handoff["status"] != "CANDIDATE_FIELDS_MAPPED" or handoff.get("missing_fields"):
        raise TaskError("PROMPT_VISUAL_FIELDS_REQUIRED",str(handoff.get("missing_fields") or handoff["block_reasons"]))
    sections = proposal["fields"]
    sections[VISUAL].update(handoff["fields"])
    if "main_product_only_scope" in handoff:
        if proposal["presentation"] != "product_only":
            raise TaskError("PROMPT_PRESENTATION_CONFLICT",order["run_id"])
        sections[COPY].update(handoff["main_product_only_scope"]["copy"])
    sections[IMAGE] = proposal["plan"]
    return dict(version="local-prompt-review/1",work_order=order,proposal_sha256=proposal_ref["sha256"],
                visual_sha256=digest(visual),sections=sections,commercial_release=False)


def reviewed_prompt_inputs(*, proposal_ref, visual, approval_ref, work_root):
    """Build prompt_inputs for prepare_specification_daily_assets from a separate pinned review."""
    packet = review_packet(proposal_ref=proposal_ref, visual=visual)
    if _read(approval_ref) != dict(packet, decision="APPROVED", revoked=False):
        raise TaskError("PROMPT_REVIEW_MISMATCH",packet["work_order"]["run_id"])
    order = packet["work_order"]
    root = Path(work_root).resolve()
    reader = ProductSourceReader(roots={"PROJECT_ROOT":str(root)})
    refs = {}
    for sid, fields in packet["sections"].items():
        if sid == STYLE:
            fields = dict(fields,confirmation_status="CONFIRMED")
        doc = dict(work_order=order,section=sid,fields=fields,status="CONFIRMED",mode="REVIEW_ONLY")
        ref = _save(root,"section",doc)
        refs[sid] = SourceRef("PROJECT_ROOT",Path(ref["path"]).name,ref["sha256"],packet["version"])
    args = dict(reader=reader,section_refs=refs,plan_ref=refs.pop(IMAGE))
    filled = prepare_eight_slots(**args,work_order=order,visual_report=visual,
                                 conflict_report=visual["visual_rule_report"])
    if filled["status"] != "READY_FOR_LOCAL_CHECK":
        raise TaskError("PROMPT_SLOTS_BLOCKED",str(filled["block_reasons"]))
    return dict(args,reviewed_request=filled["request"],expected_reviewed_request_digest=filled["request_sha256"])
