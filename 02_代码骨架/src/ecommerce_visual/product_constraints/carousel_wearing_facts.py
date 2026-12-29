"""Product claims for a photo-led carousel wearing frame."""

from uuid import uuid4

from ecommerce_visual.product_constraints.evidence import compare, decision, finish, get, label
from ecommerce_visual.production.main.prompt_r01.mapping import COPY, PERSON, PRODUCT
from ecommerce_visual.repositories.product.reader import strict_json


TASK = "CAROUSEL_WEARING"
DETAIL_TASK = "CAROUSEL_PHOTO_DETAIL"
PHOTO_TASKS = (TASK, DETAIL_TASK)


def evaluate_wearing_facts(view, receipt, *, proposal, review_ref, variations, task_type=TASK):
    context = receipt["task_context"]
    source = view.source.to_dict()["context"]["master_ref"]
    identity = finish(decision(context, task_type, "LOCK-01", source), "VERIFIED")
    claims = decision(context, task_type, "SELLING_POINTS", source)
    points = proposal.get("selling_points") if type(proposal) is dict else None
    if (context["production_line"] != "CAROUSEL" or context["sku_id"] is not None
            or review_ref is not None or variations is not None):
        claims["block_reasons"].append("CAROUSEL_WEARING_TASK_SCOPE_INVALID")
    elif (type(points) is not list or not all(label(point) for point in points)
          or len(set(points)) != len(points) or set(proposal) != {"selling_points"}):
        claims["block_reasons"].append("CAROUSEL_WEARING_CLAIMS_INVALID")
    else:
        master = strict_json(view.source.original_bytes())
        for point in points:
            compare(claims, point, get(master, "selling_points", point), "USER_CONFIRMED",
                    "USER_CONFIRMED", source)
    finish(claims, "VERIFIED" if points == [] and not claims["block_reasons"] else "UNVERIFIED")
    view.verify_current()
    reasons = claims["block_reasons"]
    locks = [identity, claims]
    return dict(version="carousel-wearing-facts/1-candidate", mode=receipt["source_mode"],
                evaluator_version="carousel-wearing-facts/1-candidate",
                line=context["production_line"], product_id=context["product_id"], sku_id=context["sku_id"],
                evaluation_id=str(uuid4()), task_type=task_type,
                task_scope={key: context[key] for key in ("task_id", "run_id")},
                repository_snapshot_id=receipt["pc01_repository_snapshot"], source_digest=receipt["source_digest"],
                required_lock_ids=[row["lock_id"] for row in locks], locks_without_result=[],
                lock_results=locks, fact_states={row["lock_id"]: dict(fact_status=row["fact_status"],
                    items=[{key: item[key] for key in ("attribute", "fact_status", "required")} for item in row["facts"]])
                    for row in locks},
                evidence_references=[dict(lock_id="SELLING_POINTS", role="source", attribute=item["attribute"],
                    reference=source, version=source["version"], sha256=source["sha256"]) for item in claims["facts"]],
                block_reasons=reasons, evaluator_fact_status=claims["fact_status"], error=None,
                overall_decision="BLOCKED" if reasons else "CONSTRAINT_REQUIREMENTS_MET",
                production_ready=False, generation_authorized=False, numeric_thresholds="DISABLED")


def wearing_photo_reasons(task_type, visual, visual_rule_plan):
    """The narrow claim profile also requires the exact checked wearing photo."""
    if task_type == DETAIL_TASK:
        ref = get(visual_rule_plan, "detail_reference")
        photos = visual.get("roles", {}).get("PHOTO", {}).get("evidence", [])
        if (get(visual_rule_plan, "carousel_scope", "person", "count") != 0
                or ref not in [{key: row[key] for key in ("asset_id", "version", "sha256")} for row in photos]):
            return ["CAROUSEL_DETAIL_PHOTO_NOT_VERIFIED"]
        return []
    if task_type != TASK:
        return []
    ref = get(visual_rule_plan, "carousel_scope", "person", "wear_reference")
    rules = (visual.get("visual_rule_report") or {}).get("rule_coverage") or {}
    person_rule = next((row for row in rules.get("rules", []) if row["rule_id"] == "V1-PERSON"), {})
    if (type(ref) is not dict or person_rule.get("status") not in ("PARTIAL", "COMPLETE_WITH_REVIEW")
            or "POSE_AND_WEAR_REFERENCE" not in person_rule.get("checks", [])):
        return ["CAROUSEL_WEARING_PHOTO_NOT_VERIFIED"]
    return []


def wearing_prompt_reasons(task_type, request, plan):
    """Prevent the narrow product check from admitting broader prompt claims."""
    if task_type not in PHOTO_TASKS or request is None:
        return []
    rows = get(plan, "carousel_scope", "copy", "slots")
    person = get(plan, "carousel_scope", "person")
    asset_id = (get(person, "wear_reference", "asset_id") if task_type == TASK else
                get(plan, "detail_reference", "asset_id"))
    wear_location = get(person, "wear_location")
    if (type(rows) is not list or len(rows) not in (2, 5)
            or any(get(row, "status") != "USER_CONFIRMED" or not label(get(row, "text"))
                   or (len(rows) == 5 and "／" in row["text"]) for row in rows)
            or not label(asset_id)
            or (task_type == TASK and (not label(wear_location) or not label(get(person, "pose"))))):
        return ["CAROUSEL_WEARING_PROMPT_EVIDENCE_REQUIRED"]

    def payload(slot):
        fields = get(request, "slot_inputs", slot, "exchange", "slot_payload")
        return fields if type(fields) is dict else {}

    exact = {"headline": rows[0]["text"], "subheadline": rows[1]["text"],
             "copy_content": "／".join(row["text"] for row in rows),
             "layer_requirements": "底图不绘制营销文字，使用独立文字层"}
    reasons = []
    if payload(PRODUCT) != wearing_product_fields(asset_id):
        reasons.append("CAROUSEL_WEARING_PROMPT_PRODUCT_MISMATCH")
    if any(payload(COPY).get(key) != value for key, value in exact.items()):
        reasons.append("CAROUSEL_WEARING_PROMPT_COPY_MISMATCH")
    if task_type == DETAIL_TASK:
        if not payload(PERSON) or any(value != "不出现人物" for value in payload(PERSON).values()):
            reasons.append("CAROUSEL_DETAIL_PROMPT_PERSON_MISMATCH")
    elif (payload(PERSON).get("pose") != person["pose"]
          or payload(PERSON).get("wearing_method") != "按实拍佩戴于" + wear_location):
        reasons.append("CAROUSEL_WEARING_PROMPT_POSE_MISMATCH")
    return reasons


def wearing_product_fields(asset_id):
    return dict(appearance="严格沿用实拍商品外观", structure="严格沿用实拍商品结构",
                color="沿用实拍颜色与条纹", proportion="保持实拍商品比例",
                logo_position="保留实拍原有标识及位置",
                key_structures=["保留实拍可见的商品边缘和结构"],
                product_evidence_asset_ids=[asset_id],
                immutable_attributes=["实拍外观", "实拍商品结构", "实拍颜色和比例"])
