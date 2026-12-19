"""Codex host exchange for rule-to-slot planning. Model output remains a review draft."""
from dataclasses import asdict
from math import gcd

from ecommerce_visual.entrypoints.checked_prompt_handoff import _verify_compiler, _compile_native
from ecommerce_visual.entrypoints.main_slot_autofill import SECTIONS, _open, _wrap
from ecommerce_visual.entrypoints.sku_prompt_contract import prompt_contract, bind_sku_quantity, compile_profile_request, is_product_only_sku
from ecommerce_visual.entrypoints.product_pc03_r02 import _validated_context
from ecommerce_visual.production.main.prompt_r01.mapping import FROZEN, IMAGE, STYLE, PRODUCT, VISUAL, load_profile
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest
from ecommerce_visual.product_constraints.visual_prompt_bridge import build_visual_prompt_handoff


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _source_fields(visual, order):
    """Populate directly recorded reference/geometry fields, never infer product facts."""
    roles = visual["roles"]
    result = {}
    style = roles.get("STYLE", {})
    evidence = style.get("evidence", {})
    reference = style.get("reference", {})
    if (style.get("requested_context") == order and evidence.get("reference") == reference
            and all(type(reference.get(key)) is str and reference[key] for key in ("asset_id", "version", "sha256"))):
        fields = dict(style_source=reference["asset_id"], style_version=reference["version"])
        if evidence.get("tags"):
            fields["style_keywords"] = evidence["tags"]
        result[STYLE] = fields
        palette = evidence.get("palette")
        if isinstance(palette, dict):
            result[VISUAL] = {key: palette[key] for key in ("color_system", "primary_colors", "secondary_colors")
                              if palette.get(key)}
    photo = roles.get("PHOTO", {})
    if photo.get("requested_context") == order and photo.get("evidence"):
        items = photo["evidence"]
        if all(item.get("product_id") == order["product_id"] and item.get("asset_id") and item.get("sha256")
               for item in items):
            result[PRODUCT] = {"product_evidence_asset_ids": sorted({item["asset_id"] for item in items})}
    template = roles.get("TEMPLATE", {})
    canvas = template.get("evidence", {}).get("canvas_ratio", {})
    if template.get("requested_context") == order and all(type(canvas.get(key)) is int and canvas[key] > 0
                                                            for key in ("width", "height")):
        width, height = canvas["width"], canvas["height"]
        scale = gcd(width, height)
        result[IMAGE] = {"image_ratio": f"{width//scale}:{height//scale}"}
    handoff = build_visual_prompt_handoff(visual)
    if handoff["status"] == "CANDIDATE_FIELDS_MAPPED":
        _require(handoff["work_order"] == order, "PROMPT_VISUAL_PARAMETER_ORDER_MISMATCH")
        result.setdefault(VISUAL, {}).update(handoff["fields"])
    return result


def prepare_codex_rule_packet(*, repository, catalog_ref, work_order, visual_report,
                              product_facts, conflict_report):
    """Provide the model with the real rules and evidence for one work order."""
    order = _validated_context(work_order)
    _require(visual_report.get("task_context")==order and product_facts.get("task")==order
             and conflict_report.get("work_order")==order
             and conflict_report.get("catalog_sha256")==catalog_ref.sha256,
             "CODEX_RULE_PACKET_IDENTITY_MISMATCH")
    _verify_compiler()
    profile, registry = prompt_contract(order, visual_report)
    rules = {}
    for row in repository.read(catalog_ref,line=order["production_line"],product_id=order["product_id"]):
        entry = row.reference
        evidence = dict(reference=asdict(entry),sha256=row.sha256)
        if entry.kind=="RULE_DOCUMENT_REFERENCE":
            evidence["document"]=strict_json(row.raw)
        rules["RULE:"+entry.rule_id]=evidence
    evidence = dict(rules, PRODUCT_FACTS=product_facts, CONFLICT_REPORT=conflict_report)
    evidence.update({"VISUAL:"+role:entry for role,entry in visual_report["roles"].items()})
    specs = {row["slot_id"]:row for row in registry["slots"]}
    fields = {sid:dict(required=specs[sid]["required_fields"],types=profile["field_types"][sid])
              for sid in SECTIONS if sid in profile["required_slots"]}
    fields[IMAGE]=dict(required=["image_ratio","purpose"],
        types={"image_ratio":{"type":"string"},"purpose":{"type":"string"},
               "module_id":{"type":"string"},"screen_id":{"type":"string"}})
    packet = dict(work_order=order,catalog_ref=asdict(catalog_ref),fields=fields,
        evidence=evidence,visual_report=visual_report,product_facts=product_facts,
        conflict_report=conflict_report,source_fields=_source_fields(visual_report, order),
        visual_prompt_handoff=build_visual_prompt_handoff(visual_report),
        instructions=["Only fill fields from this work order's evidence.",
            "Use OBSERVED or AI_SUGGESTION for draft values; UNKNOWN must have a null value.",
            "Keep product facts and asset permissions in existing authoritative checks.",
            "Return every field's evidence IDs; never approve a rule or an image."])
    return dict(packet=packet,packet_sha256=digest(packet),generation_authorized=False)


def accept_codex_slot_draft(packet, *, expected_packet_sha256, response):
    """Validate the host's model response and make pending section documents for the existing adapter."""
    _require(digest(packet)==expected_packet_sha256,"CODEX_RULE_PACKET_CHANGED")
    _require(type(response) is dict and set(response)=={"work_order","packet_sha256","sections"}
             and response["work_order"]==packet["work_order"]
             and response["packet_sha256"]==expected_packet_sha256
             and type(response["sections"]) is dict
             and set(response["sections"])==set(packet["fields"]),"CODEX_DRAFT_IDENTITY_MISMATCH")
    order,documents,missing=packet["work_order"],{},{}
    evidence_ids=set(packet["evidence"])
    source_fields = _source_fields(packet["visual_report"], order)
    checked_visual = build_visual_prompt_handoff(packet["visual_report"])["fields"]
    _require(packet.get("source_fields", source_fields) == source_fields, "CODEX_DRAFT_SOURCE_FIELDS_CHANGED")
    for sid,section in response["sections"].items():
        schema=packet["fields"][sid]
        _require(type(section) is dict and set(section)<=set(schema["types"]),"CODEX_DRAFT_UNKNOWN_FIELD")
        values={}
        for field,item in section.items():
            _require(type(item) is dict and set(item)=={"value","status","evidence_ids"}
                     and item["status"] in ("OBSERVED","AI_SUGGESTION","UNKNOWN")
                     and type(item["evidence_ids"]) is list
                     and all(type(key) is str and key in evidence_ids for key in item["evidence_ids"])
                     and len(set(item["evidence_ids"]))==len(item["evidence_ids"]),
                     "CODEX_DRAFT_EVIDENCE_INVALID")
            if item["status"]=="UNKNOWN":
                _require(item["value"] is None,"CODEX_DRAFT_UNKNOWN_HAS_VALUE")
            else:
                _require(item["value"] is not None and bool(item["evidence_ids"]),"CODEX_DRAFT_VALUE_UNBOUND")
                values[field]=item["value"]
        recorded = source_fields.get(sid, {})
        for field, value in recorded.items():
            if field not in schema["types"]:
                continue
            if field in values and (field in {"style_source", "style_version", "product_evidence_asset_ids", "image_ratio"}
                                    or (sid == VISUAL and field in checked_visual)):
                actual = values[field]
                if field == "product_evidence_asset_ids":
                    matches = type(actual) is list and all(type(item) is str for item in actual) and sorted(actual) == value
                else:
                    matches = actual == value
                _require(matches, "CODEX_DRAFT_SOURCE_FIELD_MISMATCH:"+field)
            values.setdefault(field, value)
        if sid == PRODUCT and is_product_only_sku(order, packet["visual_report"]):
            facts = packet["product_facts"].get("confirmed_facts", {})
            keys = ("sku_id", "color", "sales_spec", "pieces_per_sales_unit")
            if all(key in facts for key in keys):
                expected = dict(product_id=order["product_id"], sku_id=facts["sku_id"],
                    color=facts["color"], specification=facts["sales_spec"],
                    packaging_quantity=facts["pieces_per_sales_unit"])
                _require(expected["sku_id"] == order["sku_id"], "CODEX_SKU_FACT_SCOPE_MISMATCH")
                _require(values.get("sku_specific_constraints", expected) == expected,
                         "CODEX_SKU_FACT_BINDING_MISMATCH")
                values["sku_specific_constraints"] = expected
        missing[sid]=[key for key in schema["required"] if key not in values]
        # Never use a Codex suggestion as a signed fact or a source approval.
        documents[sid]=dict(work_order=order,section=sid,status="PENDING",mode="REVIEW_ONLY",fields=values)
    return dict(status="DRAFT_PENDING_REVIEW",work_order=order,packet_sha256=expected_packet_sha256,
        response_sha256=digest(response),documents=strict_json(canonical(documents)),
        missing_fields=missing,source_fields=source_fields,generation_authorized=False)


def diagnose_codex_draft(*, reader, packet, expected_packet_sha256, section_refs):
    """Exercise the existing compiler's validation on a real, explicitly pending draft.

    This result is never an executable request. The regular checked handoff still rejects
    pending sections and permissions. Unknown fields remain missing for native validation.
    """
    _require(digest(packet)==expected_packet_sha256,"CODEX_RULE_PACKET_CHANGED")
    order=_validated_context(packet["work_order"])
    _require(set(section_refs)==set(packet["fields"]),"CODEX_DRAFT_SECTIONS_REQUIRED")
    _verify_compiler()
    profile, registry = prompt_contract(order, packet["visual_report"])
    specs={row["slot_id"]:row for row in registry["slots"]}
    visual_contract = dict(required=specs[VISUAL]["required_fields"], types=profile["field_types"][VISUAL])
    _require(packet["fields"].get(VISUAL) == visual_contract, "CODEX_DRAFT_VISUAL_CONTRACT_MISMATCH")
    version=registry["slot_interface_version"]
    fields={}
    for sid,ref in section_refs.items():
        doc=_open(reader,ref,order,sid,"REVIEW_ONLY")
        _require(doc["status"]=="PENDING","CODEX_DRAFT_STATUS_REQUIRED")
        fields[sid]=doc["fields"]
    checked_visual = build_visual_prompt_handoff(packet["visual_report"])["fields"]
    _require(set(fields[VISUAL]) <= set(visual_contract["types"]), "CODEX_DRAFT_UNKNOWN_FIELD")
    _require(all(name in fields[VISUAL] and fields[VISUAL][name] == value for name, value in checked_visual.items()),
             "PROMPT_VISUAL_PARAMETER_DRAFT_CHANGED")
    plan=fields[IMAGE]
    ctx={key:order[key] for key in ("task_id","product_id","production_line","image_slot_id","sku_id")}
    ctx.update(task_type="IMAGE_PROMPT",language="zh")
    bind_sku_quantity(ctx, profile, packet["visual_report"])
    ctx.update({key:plan[key] for key in ("image_ratio","module_id","screen_id") if key in plan})
    roles=packet["visual_report"]["roles"]
    assets={row["asset_id"] for row in roles.get("PHOTO",{}).get("evidence",[])}
    assets.update(row["reference"]["asset_id"] for role,row in roles.items() if role in ("STYLE","CHARACTER","ACTION"))
    fields[IMAGE]=dict(task_id=order["task_id"],product_id=order["product_id"],image_slot_id=order["image_slot_id"],
        prompt_profile_id=profile["template_id"],slot_interface_version=version,
        input_snapshot_ref="pending-draft-sha256="+expected_packet_sha256,source_asset_ids=sorted(assets))
    for key,binding in profile["context_bindings"].items():
        payload=fields.get(binding["slot_id"],{})
        if binding["field"] in payload:
            ctx[key]=payload[binding["field"]]
    inputs={sid:(_wrap(spec,version,profile,ctx,fields[sid],(section_refs[sid],),status="PENDING")
                 if sid in fields else dict(exchange=None,input_version=spec["version"],input_sha256=None,
                    source_refs=[],variables={},source_sha256={})) for sid,spec in specs.items()}
    compiled=compile_profile_request(dict(task_context=ctx,slot_inputs=inputs))
    verified = []
    if compiled["compile_status"] == "PASS":
        for name, value in checked_visual.items():
            matches = [row for row in compiled.get("variable_bindings", [])
                       if row.get("slot_id") == VISUAL and row.get("field") == name
                       and row.get("source") != "task_context" and row.get("used_in_prompt") is True
                       and row.get("value_sha256") == digest(value)]
            _require(len(matches) == 1, "PROMPT_VISUAL_PARAMETER_NOT_RENDERED:" + name)
            verified.append(name)
    return dict(status="DRAFT_DIAGNOSTIC_ONLY",compiler_status=compiled["compile_status"],
        validation_errors=compiled.get("validation_errors",[]),missing_slots=compiled.get("missing_slots",[]),
        mapped_visual_fields=sorted(checked_visual), verified_visual_fields=sorted(verified),
        compiler_called=True,generation_authorized=False)
