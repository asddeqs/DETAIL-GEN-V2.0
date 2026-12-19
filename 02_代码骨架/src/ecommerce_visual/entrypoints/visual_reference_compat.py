"""Keep the original visual intake and adapt only the internal-specification photo role."""
from ecommerce_visual.entrypoints.visual_constraint_review import review_visual_constraints as original_review
from ecommerce_visual.entrypoints.specification_photo_query import query_specification_photos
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
    result = original_review(catalogs=catalogs,task_context=task_context,requirements=requirements,image_set_id=image_set_id)
    order = result["task_context"]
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
