"""Render the reviewed copy on the locked carousel image and template."""

from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from xml.etree import ElementTree as ET

from PIL import Image, ImageChops, ImageDraw

from ecommerce_visual.execution.image_generation.result_receiver import load_received_tool_result
from ecommerce_visual.product_constraints.carousel_wearing_facts import PHOTO_TASKS
from ecommerce_visual.production.main.prompt_r01.mapping import COPY
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.repositories.product.reader import strict_json


WORKER = """
const fs = require('node:fs');
const {Resvg} = require(process.argv[1]);
const font = {loadSystemFonts:false,fontFiles:[process.argv[2]],defaultFontFamily:'HarmonyOS Sans SC'};
process.stdout.write(new Resvg(fs.readFileSync(0),{font}).render().asPng());
"""


def _copy_overlap(delta, regions):
    """Count changed text pixels inside independently annotated visual regions."""
    red, green, blue = delta.split()
    ink = ImageChops.lighter(ImageChops.lighter(red, green), blue).point([0] + [255] * 255)
    results = []
    for region in regions:
        polygon = region["polygon"]
        protection = Image.new("L", delta.size)
        ImageDraw.Draw(protection).polygon([tuple(point) for point in polygon], fill=255)
        intersection = ImageChops.multiply(ink, protection)
        bounds = intersection.getbbox()
        results.append(dict(label=region["label"], kind=region.get("kind", "unclassified"),
                            pixels=intersection.histogram()[255],
                            bounds=list(bounds) if bounds is not None else None))
    return results


def render_locked_carousel(*, locked, font_pin, template_review_pin, renderer, protected_regions=None):
    """Derive exact final bytes from a verified image, template and work order."""
    original = load_received_tool_result(locked)
    identity = original["identity"]
    manifest = locked.call.manifest.read()
    _require(identity["module"] == "CAROUSEL" and manifest["requirements"]["product_plan"]["task_type"] in PHOTO_TASKS,
             "CAROUSEL_COMPOSE_SCOPE", "Expected a reviewed carousel wearing frame")
    prefix = "mg-" + identity["slot"].lower()
    copy = manifest["requirements"]["reviewed_prompt_request"]["slot_inputs"][COPY]["exchange"]["slot_payload"]
    _require(copy["layer_requirements"] == "底图不绘制营销文字，使用独立文字层",
             "CAROUSEL_COMPOSE_COPY_SCOPE", "Expected separate reviewed copy")
    template = locked.read()["template"]
    path = locked.run_directory / ("snapshot-" + locked.call.sha256) / template["relative_path"]
    master = path.read_bytes()
    _require(sha256(master).hexdigest() == template["sha256"], "CAROUSEL_COMPOSE_MASTER_CHANGED", "Template changed")
    raw = Path(original["image_path"]).read_bytes()
    _require(sha256(raw).hexdigest() == original["output_sha256"], "CAROUSEL_COMPOSE_PHOTO_CHANGED", "Base image changed")
    grant = strict_json(_pinned_bytes(template_review_pin, 1024 * 1024, "carousel template approval"))
    selected = manifest["evidence"]["visual"]["roles"]["TEMPLATE"]["evidence"]
    _require(template_review_pin.sha256 == selected.get("carousel_review_sha256")
             and grant.get("binding", {}).get("work_order") == manifest["work_order"]
             and any(item["file_sha256"] == font_pin.sha256 for item in grant["reviewed_dependencies"]["fonts"]),
             "CAROUSEL_COMPOSE_FONT_SCOPE", "Font must belong to the template approval for this Run")
    font = _pinned_bytes(font_pin, 32 * 1024 * 1024, "carousel font")
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    svg = ET.fromstring(master)
    _require(svg.get("id") == prefix + "-root" and svg.get("viewBox") == "0 0 800 800",
             "CAROUSEL_COMPOSE_TEMPLATE_SLOT", "Template or canvas differs from the Run")
    nodes = {node.get("id"): node for node in svg.iter() if node.get("id")}
    with Image.open(BytesIO(raw)) as image, BytesIO() as plate:
        _require(image.width == image.height, "CAROUSEL_COMPOSE_GEOMETRY", "Expected a square base image")
        image.convert("RGB").resize((800, 800), Image.Resampling.LANCZOS).save(plate, format="PNG")
        nodes[prefix + "-photo"].set("href", "data:image/png;base64," + b64encode(plate.getvalue()).decode("ascii"))

    def render():
        return subprocess.run(["node", "-e", WORKER, str(Path(renderer).resolve()), str(font_pin.path)],
            input=ET.tostring(svg, encoding="utf-8"), capture_output=True, check=True, timeout=30).stdout

    blank = render()
    for node_name, field in (("headline", "headline"), ("subline", "subheadline")):
        node = nodes[prefix + "-" + node_name]
        node.set("font-family", "HarmonyOS Sans SC")
        node.text = copy[field]
    final = render()
    _require(font_pin.path.read_bytes() == font, "CAROUSEL_COMPOSE_FONT_CHANGED", "Font changed while rendering")
    overlap = None
    with Image.open(BytesIO(final)) as image, Image.open(BytesIO(blank)) as background:
        _require(image.size == (800, 800) and image.convert("RGBA").getchannel("A").getextrema() == (255, 255),
                 "CAROUSEL_COMPOSE_GEOMETRY", "Expected an opaque 800 by 800 PNG")
        delta = ImageChops.difference(image.convert("RGB"), background.convert("RGB"))
        _require(delta.crop((0, 0, 800, 665)).getbbox() is None
                 and all(delta.crop(box).getbbox() for box in ((24, 665, 776, 725), (24, 725, 776, 780))),
                 "CAROUSEL_COMPOSE_COPY_REGION", "Both text lines must render within the template area")
        if protected_regions is not None:
            overlap = _copy_overlap(delta, protected_regions)
    evidence = dict(identity=identity, input_sha256=original["output_sha256"], template_sha256=template["sha256"],
        output_sha256=sha256(final).hexdigest(), font_sha256=font_pin.sha256,
        copy=[copy["headline"], copy["subheadline"]], size=[800, 800])
    if overlap is not None:
        evidence["text_overlap"] = overlap
    return final, evidence
