"""Check declared carousel instructions before image generation."""

from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import digest


RULE_FIELDS = {"V1-PERSON": "person", "V1-SKIN": "skin", "V1-COPY": "copy", "V1-NEGATIVE": "negative"}
COPY_STATES = {"USER_CONFIRMED", "USER_CANDIDATE", "AI_SUGGESTION"}


def _text(value):
    return type(value) is str and bool(value.strip()) and value == value.strip()


def _person(person, scene, roles, proposed):
    fields = {"count", "pose", "wear_location", "wear_reference"}
    if (type(person) is not dict or not fields <= set(person) <= fields | {"not_applicable_reason"}
            or type(person["count"]) is not int or person["count"] < 0):
        return "CAROUSEL_PERSON_PLAN_INVALID"
    if not person["count"]:
        if (not _text(person.get("not_applicable_reason"))
                or any(person[key] is not None for key in ("pose", "wear_location", "wear_reference"))
                or {"CHARACTER", "ACTION"} & roles.keys() or "character.pose" in proposed):
            return "CAROUSEL_PERSON_ABSENCE_CONFLICT"
        return None
    if "not_applicable_reason" in person:
        return "CAROUSEL_PERSON_ABSENCE_CONFLICT"
    if not _text(person["pose"]) or not scene or scene["status"] == "BLOCKED":
        return "CAROUSEL_PERSON_POSE_REQUIRED"
    if "character.pose" in proposed and proposed["character.pose"] != person["pose"]:
        return "CAROUSEL_PERSON_POSE_CONFLICT"
    reference = person["wear_reference"]
    if person["wear_location"] is None and reference is None:
        return None
    selected = [{key: row[key] for key in ("asset_id", "version", "sha256")}
                for row in roles.get("PHOTO", {}).get("evidence", [])]
    if not _text(person["wear_location"]) or reference not in selected:
        return "CAROUSEL_WEAR_REFERENCE_MISMATCH"
    return None


def _skin(skin, *, has_person, distance_rules):
    if (type(skin) is not dict or set(skin) != {"visible", "distance", "visible_joint", "product_contact"}
            or any(type(skin[key]) is not bool for key in ("visible", "visible_joint", "product_contact"))):
        return "CAROUSEL_SKIN_PLAN_INVALID"
    if skin["visible"]:
        if not has_person or not _text(skin["distance"]) or skin["distance"] not in distance_rules:
            return "CAROUSEL_SKIN_SCOPE_CONFLICT"
    elif skin["distance"] is not None or skin["visible_joint"] or skin["product_contact"]:
        return "CAROUSEL_SKIN_SCOPE_CONFLICT"
    return None


def _copy(copy, template_slots, proposed):
    if (type(copy) is not dict or set(copy) != {"base_text", "slots"}
            or copy["base_text"] is not False or proposed.get("copy.base_text", False) is not False
            or type(copy["slots"]) is not list):
        return "CAROUSEL_COPY_LAYER_CONFLICT"
    if template_slots is None:
        return "CAROUSEL_COPY_TEMPLATE_REQUIRED"
    rows = copy["slots"]
    if any(type(row) is not dict or set(row) != {"slot_id", "text", "status"}
           or not all(_text(value) for value in row.values()) or row["status"] not in COPY_STATES for row in rows):
        return "CAROUSEL_COPY_INVALID"
    if [row["slot_id"] for row in rows] != template_slots:
        return "CAROUSEL_COPY_TEMPLATE_SLOTS_MISMATCH"
    return None


def check_carousel_rules(*, scope, sources, scene, roles, proposed, template_slots):
    """Return a distinct result per rule. Image and semantic checks remain pending."""
    scope = scope or {}
    person, skin, copy, negative = (scope.get(field) for field in RULE_FIELDS.values())
    person_error = _person(person, scene, roles, proposed)
    has_person = not person_error and person["count"] > 0
    skin_source = sources.get("V1-SKIN")
    skin_rules = strict_json(skin_source.raw)["rules"] if skin_source is not None else {}
    skin_error = _skin(skin, has_person=has_person, distance_rules=skin_rules.get("distance_rules", {}))
    if not skin_error and skin["product_contact"] and not person.get("wear_location"):
        skin_error = "CAROUSEL_SKIN_CONTACT_WITHOUT_WEARING"
    copy_error = _copy(copy, template_slots, proposed)
    negative_error = None
    if (type(negative) is not dict or set(negative) != {"preserve_native_marks", "no_product_crop"}
            or any(value is not True for value in negative.values())):
        negative_error = "CAROUSEL_NEGATIVE_PLAN_INVALID"
    elif person_error or copy_error:
        negative_error = "CAROUSEL_NEGATIVE_DEPENDENCY_BLOCKED"

    negatives = ["NO_SUBJECT_BLUR", "NO_KEY_PRODUCT_OCCLUSION", "NO_PRODUCT_CROP",
                 "NO_EXTRA_TEXT_OR_WATERMARK", "PRESERVE_NATIVE_MARKS"]
    if has_person:
        negatives.extend(("NO_ANATOMY_ERRORS", "NO_UNNATURAL_POSE"))
        if person["wear_location"] is not None:
            negatives.append("NO_WRONG_WEARING")
    skin_topics = []
    if not skin_error and skin["visible"]:
        applicability = {"VISIBLE_SKIN": True, "VISIBLE_JOINT": skin["visible_joint"],
                         "PRODUCT_CONTACT": skin["product_contact"]}
        skin_topics = [row["id"] for row in skin_rules["rules"] if applicability.get(row["applies_when"])]
    checks = {
        "V1-PERSON": (person_error, ["PERSON_SCOPE", "POSE_AND_WEAR_REFERENCE"],
                      "CAROUSEL_PERSON_SEMANTIC_REVIEW", ["PERSON_FINAL_IMAGE_QA"] if has_person else []),
        "V1-SKIN": (skin_error, ["SKIN_APPLICABILITY", "SKIN_DISTANCE", *skin_topics],
                    "CAROUSEL_SKIN_SEMANTIC_REVIEW", ["SKIN_FINAL_IMAGE_QA"] if skin_topics else []),
        "V1-COPY": (copy_error, ["BASE_TEXT_DISABLED", "TEMPLATE_TEXT_SLOTS", "COPY_SOURCE_STATUS"],
                    "CAROUSEL_COPY_FACT_AND_TEXT_REVIEW", ["COPY_FINAL_IMAGE_QA"]),
        "V1-NEGATIVE": (negative_error, negatives,
                        "CAROUSEL_NEGATIVE_SEMANTIC_REVIEW", ["NEGATIVE_FINAL_IMAGE_QA"]),
    }
    return {
        rule_id: dict(status="BLOCKED", checks=[], pending=[error]) if error else
        dict(status="PARTIAL", checks=passed, pending=[review] + (
                 ["CAROUSEL_COPY_CONFIRMATION_REQUIRED"]
                 if rule_id == "V1-COPY" and any(row["status"] != "USER_CONFIRMED" for row in copy["slots"]) else []
             ), post_image_checks=post,
             check_sha256=digest({"source_sha256": sources[rule_id].sha256,
                                  "declaration": scope[RULE_FIELDS[rule_id]], "checks": passed}))
        for rule_id, (error, passed, review, post) in checks.items() if rule_id in sources
    }
