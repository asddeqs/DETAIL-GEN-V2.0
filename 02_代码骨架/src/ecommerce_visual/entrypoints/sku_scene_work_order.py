"""Bind a checked SKU order to a locally approved scene render and repair."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from base64 import b64encode
from xml.sax.saxutils import escape

from PIL import Image

from ecommerce_visual.entrypoints.daily_manifest_order import bind_daily_frozen_order
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.quality.engine_r01.badcase_repair import verify_badcase_repair_plan
from ecommerce_visual.production.candidates.sku_svg_renderer import SkuSvgRenderer
from ecommerce_visual.repositories.product.reader import strict_json


SCENE_SCOPE = "SKU_SCENE_LOCAL_REVIEW"


def prepare_sku_scene(*, identity, checked, roles, facts, scene_pin, repair_plan_pin=None, repair_id=None):
    scene = strict_json(_pinned_bytes(scene_pin, 1024 * 1024, "SKU scene approval"))
    _require(identity.module == "SKU" and scene.get("scope") == "SKU_SCENE_TEST"
             and scene.get("decision") == "APPROVED" and scene.get("identity") == identity.to_dict()
             and scene.get("commercial_release") is False,
             "SKU_SCENE_APPROVAL_REQUIRED", "Approved scene reference for this SKU Run required")
    photo, = roles["PHOTO"]["evidence"]
    template = roles["TEMPLATE"]["reference"]
    repair = None
    if repair_plan_pin is not None:
        archive_root = repair_plan_pin.path.parent.parent
        plan = verify_badcase_repair_plan(plan_pin=repair_plan_pin, archive_root=archive_root)
        draft = next((row for row in plan["drafts"] if row["repair_id"] == repair_id), None)
        _require(draft is not None and draft["new_run_required"] and scene.get("repair_id") == repair_id
                 and scene.get("repair_plan_sha256") == plan["plan"]["plan_sha256"],
                 "SKU_SCENE_REPAIR_REQUIRED", "Scene approval must cover the selected archived repair")
        previous = draft["original_identity"]
        _require(previous["run_id"] != identity.run_id
                 and all(previous[key] == value for key, value in identity.to_dict().items() if key != "run_id"),
                 "SKU_SCENE_REPAIR_RUN_MISMATCH", "Repair needs a new Run for the original SKU")
        case = next(item["archive_case"] for item in plan["plan"]["slots"] if item["repair_id"] == repair_id)
        archived = strict_json((repair_plan_pin.path.parent / case / "original-request.json").read_bytes())["inputs"]
        _require(archived["photo_sha256"] == photo["sha256"] and archived["facts"] == facts,
                 "SKU_SCENE_REPAIR_FACTS_CHANGED", "Original approved photo, size and quantity must match")
        repair = dict(repair_id=repair_id, plan_sha256=plan["plan"]["plan_sha256"],
                      previous_run_id=previous["run_id"], failed_checks=draft["failed_checks"])
    _require((scene.get("repair_id") is None) == (repair is None), "SKU_SCENE_REPAIR_REQUIRED",
             "A scene approved for repair requires its original BadCase")
    quantity = facts["pieces_per_sales_unit"]
    _require(type(quantity) is int and quantity in (1, 2), "SKU_SCENE_QUANTITY_INVALID", "Expected one or two products")
    direction = scene.get("direction")
    _require(type(direction) is str and direction.strip(), "SKU_SCENE_DIRECTION_REQUIRED", "Scene direction required")
    prompt = (
        f"Square full-bleed product photograph for {identity.product_id}. Show exactly {quantity} "
        "complete products from reference 1, all individually visible. Use reference 2 only for the approved "
        f"scene direction. {direction} Preserve the original shape, colors, stripes and both hems. "
        "When there are two, keep visible sand between the silhouettes. Leave a clean upper-left area for "
        "the later label. No type, logos, packaging, human figures or graphics. Product and scene form one photograph."
    )
    if repair is not None:
        prompt += " The previous output omitted the second sleeve. Verify both products are present in the new photograph."
    return bind_daily_frozen_order(identity=identity, checked=checked, inputs=dict(scope=SCENE_SCOPE, facts=facts,
        photo_sha256=photo["sha256"], style_reference=roles["STYLE"]["reference"], template_id=template["asset_id"],
        template_version=template["version"], template_sha256=template["sha256"], scene=dict(
            reference_sha256=scene["reference_sha256"], approval_sha256=scene_pin.sha256,
            font_sha256=scene["font_sha256"], prompt=prompt, repair=repair)))


def sku_scene_plate_bytes(*, frozen, scene_path, response):
    """Verify the scene host response belongs to the exact local approved call."""
    raw = Path(scene_path).read_bytes()
    _require(response.get("frozen_sha256") == frozen.sha256 and response.get("status") == "SUCCEEDED"
             and response.get("output_sha256") == sha256(raw).hexdigest(),
             "SKU_SCENE_RESULT_MISMATCH", "Expected the PNG returned for this exact SKU call")
    with Image.open(BytesIO(raw), formats=("PNG",)) as plate:
        _require(plate.width == plate.height and plate.width >= 800, "SKU_SCENE_DIMENSIONS_INVALID", "Square plate required")
        plate.verify()
    return raw


def compose_sku_scene(*, frozen, plate, renderer):
    inputs = frozen.read()["inputs"]
    _require(inputs["scope"] == SCENE_SCOPE and type(renderer) is SkuSvgRenderer
             and renderer.font is not None and sha256(renderer.font.read_bytes()).hexdigest() == inputs["scene"]["font_sha256"],
             "SKU_SCENE_FONT_MISMATCH", "Approved label font required")
    facts = inputs["facts"]
    label = f"{facts['size_or_spec']}码｜" + {1: "单只装", 2: "两只装"}[facts["pieces_per_sales_unit"]]
    with Image.open(BytesIO(plate)) as image:
        size = image.width
    href = "data:image/png;base64," + b64encode(plate).decode("ascii")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}">'
           f'<image width="{size}" height="{size}" href="{href}"/>'
           f'<text x="{size*.067}" y="{size*.12}" font-size="{size*.047}" fill="#39271F" '
           f'font-family="HarmonyOS Sans SC" font-weight="700">{escape(label)}</text></svg>')
    return renderer._rasterize(svg.encode("utf8"), renderer.font, "HarmonyOS Sans SC"), label
