"""Candidate eight-slot assembly from host-pinned, reviewed structured contributions."""
from dataclasses import asdict
import re

from ecommerce_visual.entrypoints.checked_prompt_handoff import (
    _compile_native, _verify_compiler, _request_reasons,
)
from ecommerce_visual.entrypoints.checked_prompt_handoff_r02 import compile_checked_prompt
from ecommerce_visual.entrypoints.sku_prompt_contract import prompt_contract, bind_sku_quantity, compile_profile_request
from ecommerce_visual.entrypoints.product_pc03_r02 import _validated_context
from ecommerce_visual.production.main.prompt_r01.mapping import FROZEN, STYLE, VISUAL, PRODUCT, PERSON, COPY, IMAGE, load_profile
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


SECTIONS = (STYLE, VISUAL, PRODUCT, PERSON, COPY)


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _open(reader, ref, order, section, mode):
    _require(type(ref) is SourceRef, "SLOT_SOURCE_REQUIRED")
    raw = reader.read_verified(ref, expected_version=ref.version)
    doc = strict_json(raw.raw)
    _require(set(doc) == {"work_order", "section", "status", "mode", "fields"}
             and doc["work_order"] == order and doc["section"] == section
             and doc["mode"] == mode, "SLOT_SOURCE_IDENTITY_MISMATCH")
    _require(type(doc["fields"]) is dict, "SLOT_FIELDS_INVALID")
    return doc


def _wrap(spec, version, profile, ctx, fields, refs, status="CONFIRMED"):
    sources = [dict(source_object_id=ref.relative_path, source_version=ref.version,
                    source_asset_id=None, inheritance_scope=ctx["image_slot_id"],
                    inheritance_status=status) for ref in refs]
    exchange = dict(contract_version=version, slot_id=spec["slot_id"], slot_version=spec["version"],
        task_id=ctx["task_id"], product_id=ctx["product_id"], image_slot_id=ctx["image_slot_id"],
        sku_ids=[ctx["sku_id"]] if ctx["sku_id"] else [],source_refs=sources,inherited_data=sources,
        slot_payload=fields,prompt_profile_ref=profile["template_id"],status=status)
    return dict(exchange=exchange,input_version=spec["version"],input_sha256=digest(exchange),
                source_refs=sources,variables={},source_sha256={ref.relative_path:ref.sha256 for ref in refs})


def prepare_eight_slots(*, reader, work_order, section_refs, plan_ref, visual_report=None,
                        conflict_report=None, mode="REVIEW_ONLY"):
    """Assemble reviewed facts into the pinned compiler contract without inventing missing values.

    Section references are supplied by the host independently of individual field values.
    A prepared request is local evidence; the live PC03 handoff must still check it.
    """
    order = _validated_context(work_order)
    _require(mode in ("REVIEW_ONLY","SYNTHETIC_ONLY"), "SLOT_MODE_INVALID")
    if mode == "SYNTHETIC_ONLY":
        _require(all(order[k].startswith("SIM-") for k in ("product_id","task_id","run_id")),
                 "SYNTHETIC_IDENTITY_REQUIRED")
    _require(type(section_refs) is dict and set(section_refs)<=set(SECTIONS), "SLOT_SOURCE_INVALID")
    _verify_compiler()
    profile, registry = prompt_contract(order, visual_report)
    specs = {row["slot_id"]:row for row in registry["slots"]}
    version = registry["slot_interface_version"]
    reasons, values, refs = [], {}, {}
    active_sections = tuple(sid for sid in SECTIONS if sid in profile["required_slots"])
    _require(set(section_refs) <= set(active_sections), "SLOT_SECTION_SCOPE_MISMATCH")
    for sid in active_sections:
        ref = section_refs.get(sid)
        if ref is None:
            reasons.append("SLOT_SOURCE_MISSING:"+sid)
            continue
        doc = _open(reader,ref,order,sid,mode)
        fields = doc["fields"]
        allowed = set(specs[sid]["required_fields"]+specs[sid]["optional_fields"])
        _require(set(fields)<=allowed, "SLOT_UNKNOWN_FIELD:"+sid)
        if doc["status"] != "CONFIRMED":
            reasons.append("SLOT_SOURCE_PENDING:"+sid)
            continue
        if any(key not in fields or fields[key] is None or fields[key]=="" or fields[key]==[]
               for key in specs[sid]["required_fields"]):
            reasons.append("SLOT_REQUIRED_FIELD_MISSING:"+sid)
            continue
        values[sid],refs[sid]=fields,ref
    plan = None
    if plan_ref is None:
        reasons.append("SLOT_PLAN_MISSING")
    else:
        doc = _open(reader,plan_ref,order,IMAGE,mode)
        if doc["status"] != "CONFIRMED":
            reasons.append("SLOT_PLAN_PENDING")
        else:
            plan=doc["fields"]
            _require({"image_ratio","purpose"}<=set(plan)<={"image_ratio","purpose","module_id","screen_id"}
                     and all(type(plan[k]) is str and plan[k].strip() for k in plan.keys()-{"image_ratio","purpose"})
                     and type(plan["image_ratio"]) is str
                     and re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*",plan["image_ratio"])
                     and type(plan["purpose"]) is str and plan["purpose"].strip(),"SLOT_PLAN_INVALID")
            if order["production_line"]=="DETAIL" and not {"module_id","screen_id"}<=plan.keys():
                reasons.append("SLOT_DETAIL_SCREEN_IDENTITY_REQUIRED")
    if visual_report is None:
        reasons.append("SLOT_VISUAL_EVIDENCE_REQUIRED")
    else:
        _require(visual_report.get("task_context")==order,"SLOT_VISUAL_ORDER_MISMATCH")
        if not visual_report.get("all_requested_references_matched"):
            reasons.append("SLOT_VISUAL_REFERENCES_MISSING")
        if visual_report.get("pending_use") or not visual_report.get("visual_constraints_ready"):
            reasons.append("SLOT_VISUAL_RULES_NOT_READY")
    if conflict_report is None:
        reasons.append("SLOT_CONFLICT_CHECK_REQUIRED")
    else:
        _require(conflict_report.get("work_order")==order,"SLOT_CONFLICT_ORDER_MISMATCH")
        if conflict_report.get("comparison_status")!="NO_CONFLICT_IN_COMPARED_FIELDS":
            reasons.append("SLOT_RULE_CONFLICT")
        reasons.extend(conflict_report.get("blockers",[]))
    if reasons:
        return dict(status="BLOCKED",work_order=order,filled_slots=sorted(values),
                    block_reasons=list(dict.fromkeys(reasons)),request=None,generation_authorized=False)

    roles=visual_report["roles"]
    _require("PHOTO" in roles and "STYLE" in roles,"SLOT_PRODUCT_STYLE_REFERENCE_REQUIRED")
    photos={row["asset_id"] for row in roles["PHOTO"]["evidence"]}
    _require(photos and set(values[PRODUCT]["product_evidence_asset_ids"])==photos,
             "SLOT_PRODUCT_EVIDENCE_MISMATCH")
    style=roles["STYLE"]["reference"]
    _require(values[STYLE]["style_source"]==style["asset_id"] and
             values[STYLE]["style_version"]==style["version"],"SLOT_STYLE_REFERENCE_MISMATCH")
    assets=set(photos)
    assets.update(row["reference"]["asset_id"] for role,row in roles.items()
                  if role in ("STYLE","CHARACTER","ACTION"))
    ctx={key:order[key] for key in ("task_id","product_id","production_line","image_slot_id","sku_id")}
    ctx.update(task_type="IMAGE_PROMPT",language="zh",image_ratio=plan["image_ratio"])
    bind_sku_quantity(ctx, profile, visual_report)
    ctx.update({key:plan[key] for key in ("module_id","screen_id") if key in plan})
    snapshot=dict(work_order=order,plan=plan,source_refs={sid:asdict(ref) for sid,ref in refs.items()},
                  plan_ref=asdict(plan_ref),visual_evidence_sha256=digest(visual_report),
                  conflict_evidence_sha256=digest(conflict_report))
    purpose = plan["purpose"]
    if order["production_line"] == "MAIN":
        light = roles["STYLE"]["reference"]
        references = [dict(asset_id=light["asset_id"], sha256=light["sha256"], role="light",
                           inherit=roles["STYLE"]["evidence"]["uses"])]
        purpose = canonical(dict(purpose=purpose, references=references)).decode("utf-8")
    values[IMAGE]=dict(task_id=order["task_id"],product_id=order["product_id"],
        image_slot_id=order["image_slot_id"],prompt_profile_id=profile["template_id"],
        slot_interface_version=version,input_snapshot_ref="snapshot-sha256="+digest(snapshot)+"; "+purpose,
        source_asset_ids=sorted(assets))
    refs[IMAGE]=plan_ref
    for key,binding in profile["context_bindings"].items():
        ctx[key]=values[binding["slot_id"]][binding["field"]]
    inputs={}
    for sid,spec in specs.items():
        inputs[sid]=(_wrap(spec,version,profile,ctx,values[sid],(refs[sid],)) if sid in values else
            dict(exchange=None,input_version=spec["version"],input_sha256=None,source_refs=[],variables={},source_sha256={}))
    request=dict(task_context=ctx,slot_inputs=inputs)
    pin=digest(request)
    _require(not _request_reasons(request,order,visual_report,pin),"SLOT_ASSET_BINDING_MISMATCH")
    return dict(status="READY_FOR_LOCAL_CHECK",work_order=order,filled_slots=sorted(values),
                request=request,request_sha256=pin,input_snapshot=snapshot,block_reasons=[],generation_authorized=False)


def compile_autofilled_preview(**kwargs):
    """Only the frozen synthetic profiles are exercised here. No ImageGen invocation."""
    _require(kwargs.get("mode")=="SYNTHETIC_ONLY","SLOT_SYNTHETIC_PREVIEW_ONLY")
    result=prepare_eight_slots(**kwargs)
    if result["status"]=="BLOCKED":
        return result | dict(compiler_called=False,compiler_result=None)
    compiled=compile_profile_request(result["request"])
    return result | dict(compiler_called=True,compiler_result=compiled,
        status="COMPILED_LOCAL_PREVIEW" if compiled["compile_status"]=="PASS" else "BLOCKED")


def compile_autofilled_checked(*, live_handoff, **kwargs):
    """Use the existing live constraint/asset gate; never turn a preview into approval."""
    _require(kwargs.get("mode","REVIEW_ONLY")=="REVIEW_ONLY","SLOT_LIVE_REVIEW_ONLY")
    prepared=prepare_eight_slots(**kwargs)
    if prepared["status"]=="BLOCKED":
        return prepared | dict(compiler_called=False,compiler_result=None)
    return compile_checked_prompt(task_context=prepared["work_order"],compiler_request=prepared["request"],
                                   expected_request_digest=prepared["request_sha256"],**live_handoff)
