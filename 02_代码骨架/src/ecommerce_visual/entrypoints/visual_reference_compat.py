"""Keep the original visual intake and adapt only the internal-specification photo role."""
from ecommerce_visual.entrypoints.visual_constraint_review import review_visual_constraints as original_review
from ecommerce_visual.entrypoints.specification_photo_query import query_specification_photos
from ecommerce_visual.entrypoints.style_query import StyleQueryError, query_style
from ecommerce_visual.entrypoints.template_query import query_template
from ecommerce_visual.entrypoints.visual_constraint_review import _reference_row
from ecommerce_visual.entrypoints.product_asset_query import query_product_assets
from ecommerce_visual.repositories.product.sku_source import digest


def review_visual_references(*, catalogs, task_context, requirements, image_set_id=None):
    photo = requirements.get("PHOTO") if type(requirements) is dict else None
    if type(photo) is dict and "shared_subject" in photo:
        if (set(photo) != {"asset_id", "shared_subject"} or photo["shared_subject"] is not True
                or task_context.get("production_line") != "SKU"
                or type(photo["asset_id"]) is not str or not photo["asset_id"].strip()):
            raise ValueError("VISUAL_ROLE_FIELDS_INVALID:PHOTO")
        # Preserve the pinned R01 intake. The shared role is explicitly requested,
        # so a failed shared grant must never fall back to a legacy SKU photo.
        legacy_requirements = {role: rule for role, rule in requirements.items() if role != "PHOTO"}
        if not legacy_requirements:
            legacy_requirements = dict(PHOTO=dict(asset_id=photo["asset_id"]))
        result = original_review(catalogs=catalogs,task_context=task_context,requirements=legacy_requirements,image_set_id=image_set_id)
        result["requirements_digest"] = digest(requirements)
        result["roles"].pop("PHOTO", None)
        result["role_blockers"].pop("PHOTO", None)
        result["pending_use"].pop("PHOTO", None)
        order = result["task_context"]
        try:
            path, pin = catalogs["photo"]
            photos = query_product_assets(catalog_path=path, catalog_sha256=pin, product_id=order["product_id"],
                sku_id=order["sku_id"], task_context=order, asset_id=photo["asset_id"],
                require_material=True, shared_sku_subject=True)
            if photos["task_context"] != order or len(photos["candidates"]) != 1:
                raise ValueError("VISUAL_PHOTO_SCOPE_MISMATCH")
            result["roles"]["PHOTO"] = dict(role="PHOTO", requested_context=order, evidence=photos["candidates"],
                shared_subject=True, use_status="MATERIAL_SCOPE_MATCH", production_authorized=False)
        except (ValueError, OSError, KeyError, TypeError) as error:
            result["role_blockers"]["PHOTO"] = getattr(error, "code", "PRODUCT_ASSET_USE_DENIED")
        result["all_requested_references_matched"] = not result["role_blockers"] and set(result["roles"]) == set(requirements)
        return result
    auto_photo = type(photo) is dict and "selection" in photo
    initial_requirements = requirements
    if auto_photo:
        if photo != {"selection": "single_material"}:
            raise ValueError("VISUAL_ROLE_FIELDS_INVALID:PHOTO")
        initial_requirements = dict(requirements, PHOTO={})
    result = original_review(catalogs=catalogs,task_context=task_context,requirements=initial_requirements,image_set_id=image_set_id)
    if auto_photo:
        result["requirements_digest"] = digest(requirements)
        photo_role = result["roles"].get("PHOTO")
        if photo_role is not None:
            photos = [item for item in photo_role["evidence"] if item["material_authorized"]]
            result["pending_use"].pop("PHOTO", None)
            if len(photos) == 1:
                photo_role.update(evidence=photos, use_status="MATERIAL_SCOPE_MATCH")
            else:
                result["roles"].pop("PHOTO")
                result["role_blockers"]["PHOTO"] = ("PHOTO_NO_APPROVED_MATCH" if not photos
                                                   else "PHOTO_MULTIPLE_APPROVED_MATCHES")
                result["all_requested_references_matched"] = False
    order = result["task_context"]
    if order["production_line"] == "CAROUSEL" and "carousel_photo_review" in catalogs and "PHOTO" in requirements:
        _apply_carousel_photo_review(catalogs, result, order, requirements)
    if order["production_line"] == "CAROUSEL":
        for role in ("STYLE", "TEMPLATE"):
            pin = catalogs.get("carousel_" + role.lower() + "_review")
            if pin is not None and role in result["roles"]:
                _apply_carousel_reference_review(catalogs, result, order, role, requirements[role], pin)
    if order["production_line"] == "MAIN" and "STYLE" in result["roles"] and "main_style_review" in catalogs:
        path, pin = catalogs["style"]
        rule = requirements["STYLE"]
        try:
            selected = query_style(catalog_path=path, catalog_sha256=pin, task_context=order,
                                   required_tags=rule["tags"], required_uses=rule["uses"],
                                   expected_style=rule.get("expected_reference"),
                                   main_review_pin=catalogs["main_style_review"])
            result["roles"]["STYLE"] = _reference_row(selected, order, "STYLE")
            if selected["selected"]["use_status"] == "OFFLINE_SCOPE_MATCH":
                result["pending_use"].pop("STYLE", None)
        except (StyleQueryError, OSError) as error:
            result["roles"].pop("STYLE")
            result["pending_use"].pop("STYLE", None)
            result["role_blockers"]["STYLE"] = getattr(error, "code", "STYLE_MAIN_REVIEW_UNAVAILABLE")
            result["all_requested_references_matched"] = False
    sku_id = order["sku_id"]
    if (not isinstance(sku_id,str) or not sku_id.startswith("SPEC-")
            or result["role_blockers"].get("PHOTO") != "PRODUCT_ASSET_NO_MATCH"):
        return result
    try:
        photos = query_specification_photos(catalogs=catalogs,task_context=order,asset_id=requirements["PHOTO"].get("asset_id"))
    except (ValueError, OSError, KeyError, TypeError) as error:
        result["role_blockers"]["PHOTO"] = getattr(error,"code","PRODUCT_ASSET_SPECIFICATION_SOURCE_INVALID")
        return result
    candidates = photos["candidates"]
    if requirements["PHOTO"].get("selection") == "single_material":
        candidates = [item for item in candidates if item["material_authorized"]]
        if len(candidates) != 1:
            result["role_blockers"]["PHOTO"] = ("PHOTO_NO_APPROVED_MATCH" if not candidates
                                                 else "PHOTO_MULTIPLE_APPROVED_MATCHES")
            return result
    use_status = ("MATERIAL_SCOPE_MATCH" if candidates and all(
        item["material_authorized"] for item in candidates) else "REVIEW_REQUIRED")
    result["roles"]["PHOTO"] = dict(role="PHOTO",requested_context=order,evidence=candidates,
        specification_binding=photos["specification_binding"],use_status=use_status,production_authorized=False)
    result["role_blockers"].pop("PHOTO")
    if use_status == "MATERIAL_SCOPE_MATCH":
        result["pending_use"].pop("PHOTO", None)
    else:
        result["pending_use"]["PHOTO"] = [use_status]
    result["all_requested_references_matched"] = not result["role_blockers"] and set(result["roles"]) == set(requirements)
    return result


def _apply_carousel_photo_review(catalogs, result, order, requirements):
    path, pin = catalogs["photo"]
    try:
        photos = query_product_assets(catalog_path=path, catalog_sha256=pin, product_id=order["product_id"],
            task_context=order, asset_id=requirements["PHOTO"].get("asset_id"), require_material=True,
            carousel_review_pin=catalogs["carousel_photo_review"])
    except (ValueError, OSError) as error:
        result["roles"].pop("PHOTO", None)
        result["pending_use"].pop("PHOTO", None)
        result["role_blockers"]["PHOTO"] = getattr(error, "code", "CAROUSEL_PHOTO_REVIEW_UNAVAILABLE")
        result["all_requested_references_matched"] = False
        return
    result["roles"]["PHOTO"] = dict(role="PHOTO", requested_context=order, evidence=photos["candidates"],
                                    use_status="MATERIAL_SCOPE_MATCH", production_authorized=False)
    result["pending_use"].pop("PHOTO", None)
    result["role_blockers"].pop("PHOTO", None)
    result["all_requested_references_matched"] = not result["role_blockers"] and set(result["roles"]) == set(requirements)


def _apply_carousel_reference_review(catalogs, result, order, role, requirement, review_pin):
    path, pin = catalogs[role.lower()]
    row = result["roles"][role]
    try:
        if role == "STYLE":
            reviewed = query_style(catalog_path=path, catalog_sha256=pin, task_context=order,
                required_tags=requirement["tags"], required_uses=requirement["uses"],
                expected_style=row["reference"], carousel_review_pin=review_pin)
            result["roles"][role] = _reference_row(reviewed, order, role)
        else:
            reference = row["reference"]
            reviewed = query_template(catalog_path=path, catalog_sha256=pin, task_context=order,
                canvas_ratio=row["evidence"]["canvas_ratio"], template_id=reference["asset_id"],
                template_version=reference["version"], expected_sha256=reference["sha256"],
                require_complete=True, carousel_review_pin=review_pin)
            result["roles"][role] = dict(row, evidence=reviewed["selected"], use_status=reviewed["selected"]["use_status"])
    except (ValueError, OSError) as error:
        result["roles"].pop(role, None)
        result["role_blockers"][role] = getattr(error, "code", "CAROUSEL_REFERENCE_REVIEW_UNAVAILABLE")
        result["all_requested_references_matched"] = False
    result["pending_use"].pop(role, None)
