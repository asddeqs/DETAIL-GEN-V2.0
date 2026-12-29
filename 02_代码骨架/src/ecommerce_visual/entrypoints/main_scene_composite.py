"""Render a bound MAIN scene into its registered fixed-overlay SVG and check the PNG."""

from base64 import b64decode, b64encode
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

from ecommerce_visual.adapters.resources.template_refs import _svg_info
from ecommerce_visual.production.candidates.mcs_identity import TaskError


NS = "{http://www.w3.org/2000/svg}"
PHOTO = "mg-main-01-photo"
COPY_IDS = ("mg-main-01-category", "mg-main-01-headline", "mg-main-01-subline")
OVERLAY_IDS = (*COPY_IDS, "mg-main-01-logo")
# Candidate thresholds for the substantial opaque part of each existing raster copy layer.
CONTRAST_MIN = 3.0
OPAQUE_ALPHA_MIN = 230
MIN_LOW_CONTRAST_FRACTION = 0.20


def _require(ok, message):
    if not ok:
        raise TaskError("MAIN_COMPOSITE_INVALID", message)


def _png(raw, size):
    with Image.open(BytesIO(raw), formats=("PNG",)) as image:
        _require(getattr(image, "n_frames", 1) == 1 and list(image.size) == list(size),
                 "Expected the work order's single-frame PNG canvas")
        normalized = image.convert("RGBA")
    return normalized


def _luminance(rgb):
    return sum(weight * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
               for weight, v in zip((0.2126, 0.7152, 0.0722), (channel / 255 for channel in rgb[:3])))


def compose_and_check_fixed_overlays(*, svg, scene, receipt, scene_plan, rasterize, subject_box=None):
    """The renderer and this checker consume the same verified SVG and scene bytes."""
    _require(sha256(svg).hexdigest() == receipt["template_ref"]["sha256"], "SVG changed after template selection")
    _require(sha256(scene).hexdigest() == receipt["output_sha256"], "Scene changed after return")
    size = scene_plan["expected_size"]
    base = _png(scene, receipt["scene_size"])
    _require(base.getchannel("A").getextrema() == (255, 255), "Scene must cover the whole canvas")
    root, nodes, dependencies, _, canvas = _svg_info(svg)
    _require(canvas["view_box"] == [0, 0, *size] and [canvas["width"], canvas["height"]] == size,
             "SVG canvas differs from the work order")
    image_nodes = {name: node for name, node in nodes.items() if node["kind"] == "image"}
    _require(set(image_nodes) == {PHOTO, *OVERLAY_IDS} and len(list(root.iter(NS + "image"))) == len(image_nodes)
             and not list(root.iter(NS + "text"))
             and all(uri.startswith("data:image/png;base64,") for uri in dependencies),
             "This path requires a scene slot and the four registered fixed overlays")
    photo = image_nodes[PHOTO]["element"]
    _require([int(photo.get(key, "-1")) for key in ("x", "y", "width", "height")] == [0, 0, *size],
             "Scene slot must fill the SVG canvas")
    for node in image_nodes.values():
        _require(not node["transform_chain"] and not node["clip_path_chain"],
                 "Fixed overlays must be untransformed and unclipped")
    photo.set("href", "data:image/png;base64," + b64encode(scene).decode("ascii"))
    composed = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    png = rasterize(composed)
    final = _png(png, size)
    _require(final.getchannel("A").getextrema() == (255, 255), "Rendered final PNG has transparent pixels")
    background_svg = deepcopy(root)
    for parent in background_svg.iter():
        for child in list(parent):
            if child.get("id") in OVERLAY_IDS:
                parent.remove(child)
    background = _png(rasterize(ET.tostring(background_svg, encoding="utf-8")), size)
    rows = {}
    for name in OVERLAY_IDS:
        element = image_nodes[name]["element"]
        href = element.get("href", "")
        _require(href.startswith("data:image/png;base64,"), "Fixed overlay must be an embedded PNG")
        x, y, width, height = (int(element.get(attr)) for attr in ("x", "y", "width", "height"))
        overlay = _png(b64decode(href.split(",", 1)[1], validate=True), (width, height))
        alpha = overlay.getchannel("A")
        box = alpha.point(lambda opacity: 255 if opacity >= OPAQUE_ALPHA_MIN else 0).getbbox()
        _require(box is not None, "Overlay has no visible content")
        bounds = [x + box[0], y + box[1], x + box[2], y + box[3]]
        codes = []
        if not (0 <= bounds[0] < bounds[2] <= size[0] and 0 <= bounds[1] < bounds[3] <= size[1]):
            codes.append("OVERLAY_CROPPED")
        opaque, poor, changed, covered, outside = 0, 0, 0, 0, 0
        visible_bounds = None
        overlay_crop = alpha.crop(box)
        for i, opacity in enumerate(overlay_crop.getdata()):
            if opacity < OPAQUE_ALPHA_MIN:
                continue
            px, py = bounds[0] + i % overlay_crop.width, bounds[1] + i // overlay_crop.width
            if not (0 <= px < size[0] and 0 <= py < size[1]):
                outside += 1
                continue
            opaque += 1
            before, after = background.getpixel((px, py)), final.getpixel((px, py))
            changed += before != after
            if before != after:
                if visible_bounds is None:
                    visible_bounds = [px, py, px + 1, py + 1]
                else:
                    left, top, right, bottom = visible_bounds
                    visible_bounds = [min(left, px), min(top, py), max(right, px + 1), max(bottom, py + 1)]
            light, dark = sorted((_luminance(before), _luminance(after)), reverse=True)
            poor += (light + 0.05) / (dark + 0.05) < CONTRAST_MIN
            covered += (subject_box is not None and subject_box[0] <= px < subject_box[2]
                        and subject_box[1] <= py < subject_box[3])
        fraction = poor / opaque if opaque else None
        if not opaque or not changed:
            codes.append("OVERLAY_NOT_VISIBLE")
        if name in COPY_IDS and fraction is not None and fraction >= MIN_LOW_CONTRAST_FRACTION:
            codes.append("TEXT_LOW_CONTRAST")
        if covered:
            codes.append("OVERLAY_COVERS_PRODUCT")
        if (name not in COPY_IDS and codes == ["OVERLAY_CROPPED"] and visible_bounds is not None
                and 0 < visible_bounds[0] < visible_bounds[2] < size[0]
                and 0 < visible_bounds[1] < visible_bounds[3] < size[1]):
            codes = ["OVERLAY_OFF_CANVAS_CONTENT_REVIEW"]
            status = "BLOCKED"
        else:
            status = "FAIL" if codes else "PASS"
        rows[name] = dict(bounds=bounds, rendered_visible_bounds=visible_bounds, opaque_pixels_outside_canvas=outside,
                          status=status, codes=codes,
                          low_contrast_fraction=fraction, product_overlap_pixels=covered)
    failed = any(row["status"] == "FAIL" for row in rows.values())
    pending = subject_box is None or any(row["status"] == "BLOCKED" for row in rows.values())
    return composed, png, dict(status="FAIL" if failed else "BLOCKED" if pending else "PASS",
        checks=rows, product_overlap_checked=subject_box is not None, template_ref=receipt["template_ref"],
        scene_sha256=receipt["output_sha256"], output_sha256=sha256(png).hexdigest(),
        contrast_threshold=CONTRAST_MIN, low_contrast_fraction_limit=MIN_LOW_CONTRAST_FRACTION)


def render_checked_main_scene(scene, *, scene_plan, template_catalog, rasterize):
    """After scene admission, locate the same pinned SVG and run the composed-image checks."""
    from ecommerce_visual.entrypoints.template_query import query_template
    from ecommerce_visual.repositories.asset.reader import ReaderFactory
    from ecommerce_visual.repositories.product.reader import strict_json

    _require(scene["status"] == "SCENE_READY_FOR_C03_REVIEW" and scene["c03_input"] is not None,
             "Scene checks must finish before automatic composition")
    receipt = scene["scene_receipt"]
    ref = receipt["template_ref"]
    catalog_path = Path(template_catalog).resolve()
    catalog_raw = catalog_path.read_bytes()
    catalog_sha = scene_plan["template_catalog_sha256"]
    _require(sha256(catalog_raw).hexdigest() == catalog_sha, "Template catalog changed")
    catalog = strict_json(catalog_raw)
    identity = receipt["identity"]
    context = dict(product_id=identity["product_id"], sku_id=identity["sku_id"],
        production_line=identity["module"], image_slot_id=identity["slot"], task_id=identity["task_id"], run_id=identity["run_id"])
    width, height = scene_plan["expected_size"]
    selected = query_template(catalog_path=catalog_path,catalog_sha256=catalog_sha,task_context=context,
        canvas_ratio=dict(width=width,height=height,view_box=[0,0,width,height]),template_id=ref["asset_id"],
        template_version=ref["version"],expected_sha256=ref["sha256"],require_complete=True)["selected"]
    _require(selected["use_status"] == scene_plan["template_use_status"], "Template approval changed")
    reader = ReaderFactory.create(device_config=(catalog_path.parent / catalog["device_config"]).resolve(),
        registry_ref=catalog["registry_ref"], expected_config_sha256=catalog["device_sha256"],
        expected_device_id=catalog["device_id"])
    source = selected["source_ref"]
    svg = reader.read_template_bytes({key:source[key] for key in ("root", "relative_path")},
        expected_sha256=ref["sha256"], max_bytes=32*1024*1024)["bytes"]
    subject = scene["scene_quality"]["composition"]["evidence"]["observed"]["subject_box"]
    return compose_and_check_fixed_overlays(svg=svg, scene=Path(receipt["output_path"]).read_bytes(),
        receipt=receipt, scene_plan=scene_plan, rasterize=rasterize, subject_box=subject)
