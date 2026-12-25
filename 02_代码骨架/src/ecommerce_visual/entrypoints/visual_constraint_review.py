"""Live catalog-to-visual-constraint evidence intake; offline review candidate."""
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.product_query import query_product
from ecommerce_visual.product_facts.content_binding import make_content_binding
from ecommerce_visual.entrypoints.product_asset_query import query_product_assets
from ecommerce_visual.entrypoints.scene_reference_query import query_scene_reference, SceneReferenceError
from ecommerce_visual.entrypoints.character_query import CharacterQueryError
from ecommerce_visual.entrypoints.style_query import query_style, StyleQueryError
from ecommerce_visual.entrypoints.template_query import query_template, TemplateQueryError
from ecommerce_visual.entrypoints.product_asset_query import ProductAssetQueryError
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "visual-constraint-review/1-candidate"
_CONTEXT = {"product_id", "sku_id", "production_line", "image_slot_id", "task_id", "run_id"}
_ROLES = {"CHARACTER", "ACTION", "SCENE", "STYLE", "TEMPLATE", "PHOTO"}
_QUERY_ERRORS = (SceneReferenceError, CharacterQueryError, StyleQueryError, TemplateQueryError, ProductAssetQueryError)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _options(catalogs, key):
    path, pin = catalogs[key]
    return dict(catalog_path=path, catalog_sha256=pin)


def _reference_row(result, context, role):
    _require(result["status"] == "OK" and result["task_context"] == context, "VISUAL_TASK_BINDING_MISMATCH")
    item = result["selected"]
    _require(item["asset_product_id"] in (None, context["product_id"]), "VISUAL_ASSET_PRODUCT_MISMATCH")
    ref = item["reference"]
    _require(sha256(Path(item["file_path"]).read_bytes()).hexdigest() == ref["sha256"], "VISUAL_ASSET_SHA_MISMATCH")
    return dict(role=role, reference=ref, asset_product_id=item["asset_product_id"],
                requested_context=context, use_status=item["use_status"],
                evidence=item, production_authorized=False)


def review_visual_constraints(*, catalogs, task_context, requirements, image_set_id=None):
    """Read only explicitly requested roles and retain original evidence and restrictions.

    The role selection is supplied by the task plan. It is not a released visual
    profile or a permission grant. Historical plans remain review evidence only.
    """
    ctx = strict_json(canonical(task_context))
    requirements = strict_json(canonical(requirements))
    _require(set(ctx) == _CONTEXT, "VISUAL_TASK_CONTEXT_INVALID")
    _require(bool(requirements) and set(requirements) <= _ROLES, "VISUAL_REQUIREMENTS_INVALID")
    # Keep request schemas explicit; callers cannot override catalog selection or task identity.
    allowed = {"CHARACTER": {"tags", "expected_reference"}, "ACTION": {"tags", "expected_reference"},
               "SCENE": {"tags", "expected_reference"}, "STYLE": {"tags", "uses", "expected_reference"},
               "TEMPLATE": {"canvas_ratio", "template_id", "template_version", "expected_sha256"},
               "PHOTO": {"asset_id"}}
    for role, rule in requirements.items():
        _require(type(rule) is dict and set(rule) <= allowed[role], "VISUAL_ROLE_FIELDS_INVALID:" + role)
    if "CHARACTER" in requirements:
        _require(type(image_set_id) is str and bool(image_set_id.strip()), "VISUAL_IMAGE_SET_REQUIRED")
    path, pin = catalogs["product"]
    product_context = {key: ctx[key] for key in _CONTEXT - {"image_slot_id"}}
    product = query_product(config_path=path, config_sha256=pin, product_id=ctx["product_id"],
                            sku_id=ctx["sku_id"], task_context=product_context)
    quantity = product["sku"]["packaging"]["pieces_per_sales_unit"] if product["sku"] else None
    rows, blockers, pending = {}, {}, {}
    for role, rule in requirements.items():
        try:
            if role in ("CHARACTER", "ACTION", "SCENE"):
                current = dict(ctx, image_set_id=image_set_id) if role == "CHARACTER" else ctx
                result = query_scene_reference(**_options(catalogs, "scene"), task_context=current,
                    kind=role, required_tags=rule.get("tags"), expected_reference=rule.get("expected_reference"))
                _require(result["kind"] == role, "VISUAL_ROLE_MISMATCH")
                row = _reference_row(result, current, role)
            elif role == "STYLE":
                result = query_style(**_options(catalogs, "style"), task_context=ctx,
                    required_tags=rule.get("tags"), required_uses=rule.get("uses"), expected_style=rule.get("expected_reference"))
                row = _reference_row(result, ctx, role)
            elif role == "TEMPLATE":
                result = query_template(**_options(catalogs, "template"), task_context=ctx,
                    canvas_ratio=rule.get("canvas_ratio"), pieces_per_sales_unit=quantity if ctx["production_line"] == "SKU" else None,
                    template_id=rule.get("template_id"), template_version=rule.get("template_version"),
                    expected_sha256=rule.get("expected_sha256"))
                item = result["selected"]
                _require(result["task_context"] == ctx and item["production_line"] == ctx["production_line"]
                         and item["module_scope"] == ctx["image_slot_id"], "VISUAL_TEMPLATE_SCOPE_MISMATCH")
                row = dict(role=role, reference=dict(asset_id=item["template_id"], version=item["version"],
                           sha256=item["source_ref"]["sha256"]), requested_context=ctx, use_status=item["use_status"],
                           evidence=item, production_authorized=False)
                if item["inspection_status"] != "DESCRIPTOR_INSPECTED":
                    pending.setdefault(role, []).append("TEMPLATE_DESCRIPTOR_REQUIRED")
            else:
                result = query_product_assets(**_options(catalogs, "photo"), product_id=ctx["product_id"],
                    sku_id=ctx["sku_id"], task_context=ctx, asset_id=rule.get("asset_id"))
                _require(result["task_context"] == ctx, "VISUAL_PHOTO_SCOPE_MISMATCH")
                for item in result["candidates"]:
                    _require(item["product_id"] == ctx["product_id"] and (ctx["sku_id"] is None or item["sku_id"] == ctx["sku_id"])
                             and sha256(Path(item["file_path"]).read_bytes()).hexdigest() == item["sha256"],
                             "VISUAL_PHOTO_BINDING_MISMATCH")
                row = dict(role=role, requested_context=ctx, evidence=result["candidates"],
                           use_status="MATERIAL_SCOPE_MATCH" if all(item["material_authorized"] for item in result["candidates"])
                           else "REVIEW_REQUIRED", production_authorized=False)
            rows[role] = row
            if row["use_status"] not in {"TECHNICAL_PREVIEW_MATCH", "OFFLINE_SCOPE_MATCH", "MATERIAL_SCOPE_MATCH"}:
                pending.setdefault(role, []).append(row["use_status"])
        except _QUERY_ERRORS as error:
            blockers[role] = error.code
    return dict(version=VERSION, task_context=ctx, requirements_digest=digest(requirements),
                product_evidence=product["evidence"], content_binding=make_content_binding(product_context, product["fingerprints"]), roles=rows, role_blockers=blockers, pending_use=pending,
                all_requested_references_matched=not blockers and set(rows) == set(requirements),
                visual_rule_status="CANDIDATE_REVIEW_REQUIRED", visual_constraints_ready=False,
                generation_authorized=False, production_ready=False)

