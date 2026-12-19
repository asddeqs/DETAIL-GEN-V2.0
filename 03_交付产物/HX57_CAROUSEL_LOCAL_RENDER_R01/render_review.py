"""Render the four selected HX57 CAROUSEL candidates and verify their Run receipts."""

from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from shutil import which
import subprocess
import sys
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
DELIVERIES = HERE.parent
PROJECT = DELIVERIES.parent
sys.path.insert(0, str(PROJECT / "02_代码骨架/src"))

from ecommerce_visual.production.candidates.mcs_identity import (
    FrozenTask, TaskError, TaskIdentity, freeze_candidate, verify_return_identity,
)


SVG = "http://www.w3.org/2000/svg"
COPY = {
    "CAR-01": ("冷天护膝保暖", "针织护膝包裹膝部"),
    "CAR-02": ("内里防滑设计", "近看内里防滑点位"),
    "CAR-03": ("高弹不勒", "上腿看佩戴与贴合"),
    "CAR-04": ("针织纹理细节", "浅粉双条纹与深色包边"),
}
NODE_SCRIPT = """
const fs = require('fs');
const {Resvg} = require(process.argv[1]);
const svg = fs.readFileSync(0);
const font = {loadSystemFonts: false, fontFiles: [process.argv[2]], defaultFontFamily: 'HarmonyOS Sans SC'};
process.stdout.write(new Resvg(svg, {font}).render().asPng());
"""


def read(path):
    return json.loads(path.read_bytes())


def digest(raw):
    return sha256(raw).hexdigest()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def save_json(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def fill_svg(raw, photo, slot, text_objects):
    ET.register_namespace("", SVG)
    root = ET.fromstring(raw)
    prefix = f"mg-{slot.lower()}"
    objects = {item.get("id"): item for item in root.iter() if item.get("id")}
    metadata = json.loads(objects[f"{prefix}-metadata"].text)
    require(root.get("id") == f"{prefix}-root" and metadata["slot"] == slot, "Wrong carousel template")
    x, y, width, height = metadata["subject_safe_box"]
    with Image.open(BytesIO(photo)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    crop = None
    if slot == "CAR-04":
        crop = tuple(round(value * dimension) for value, dimension in
                     zip((0.09, 0.27, 0.47, 0.61), (image.width, image.height) * 2, strict=True))
        image = image.crop(crop)
    image.thumbnail((width, height), Image.Resampling.LANCZOS)
    plate = Image.new("RGB", (800, 800), "#F2F2F2")
    plate.paste(image, (x + (width - image.width) // 2, y + (height - image.height) // 2))
    buffer = BytesIO()
    plate.save(buffer, format="PNG")
    objects[f"{prefix}-photo"].set("href", "data:image/png;base64," + b64encode(buffer.getvalue()).decode())
    for key, copy in zip(text_objects, COPY[slot], strict=True):
        objects[key].set("font-family", "HarmonyOS Sans SC")
        objects[key].text = copy
    return ET.tostring(root, encoding="utf-8"), crop


def render_slot(choice, selection, archive, node, package, font):
    identity = TaskIdentity(**choice["identity"])
    slot = identity.slot
    work = DELIVERIES / "HX57_CAROUSEL_WORK_ORDERS_R02" / f"{slot}.json"
    prior = FrozenTask(work.read_bytes(), choice["work_order_sha256"])
    work_order = prior.read()
    require(work_order["identity"] == identity.to_dict() and
            work_order["inputs"]["color_style"] == selection["main_color_style"], "Work order or palette mismatch")
    photo = (DELIVERIES / choice["photo"]["path_from_delivery_root"]).read_bytes()
    template = archive.read(choice["template"]["member"])
    require(digest(photo) == choice["photo"]["sha256"], "Photo SHA mismatch")
    require(digest(template) == choice["template"]["sha256"] and
            digest(template) != selection["main_template_sha256_excluded"], "Template SHA mismatch")
    filled, crop = fill_svg(template, photo, slot, choice["template"]["text_objects"])
    frozen = freeze_candidate(identity, {
        "scope": "LOCAL_REVIEW_ONLY", "work_order_sha256": prior.sha256,
        "photo_sha256": digest(photo), "template_sha256": digest(template), "filled_svg_sha256": digest(filled),
        "palette": selection["main_color_style"]["palette"], "copy": COPY[slot], "source_crop": crop,
        "font_sha256": digest(font.read_bytes()),
    })
    process = subprocess.run([node, "-e", NODE_SCRIPT, str(package), str(font)], input=filled,
                             capture_output=True, timeout=30, check=True)
    png = process.stdout
    with Image.open(BytesIO(png), formats=("PNG",)) as output:
        require(output.size == (800, 800), "Rendered canvas differs")
        output.load()
        gray = output.convert("L")
        require(gray.crop((90, 679, 710, 721)).getextrema()[0] < 64, "Headline did not render")
        require(gray.crop((90, 728, 710, 764)).getextrema()[0] < 64, "Subline did not render")
    receipt = {
        "identity": identity.to_dict(), "frozen_sha256": frozen.sha256, "png_sha256": digest(png),
        "previous_work_order_sha256": prior.sha256, "render_status": "SUCCEEDED",
        "scope": "LOCAL_REVIEW_ONLY", "image": f"{slot}.png",
    }
    verify_return_identity(frozen, receipt)
    folder = HERE / slot
    folder.mkdir()
    (folder / receipt["image"]).write_bytes(png)
    (folder / "render-request.json").write_bytes(frozen.payload)
    save_json(folder / "render-receipt.json", receipt)
    saved = FrozenTask((folder / "render-request.json").read_bytes(), receipt["frozen_sha256"])
    verify_return_identity(saved, read(folder / "render-receipt.json"))
    require(digest((folder / receipt["image"]).read_bytes()) == receipt["png_sha256"], "Saved PNG differs")
    return saved, receipt


def main():
    selection = read(DELIVERIES / "HX57_CAROUSEL_INPUT_SELECTION_R01/HX57-selection.json")
    archive_path = PROJECT.parent / "08_迁移包_R01.zip"
    package = DELIVERIES / "B02_3_M02/local/render_deps_R01/node_modules/@resvg/resvg-js"
    font = DELIVERIES / "MAIN_HX57_R0221_PLAN_REGISTRATION_R01/template_root/HarmonyOS_Sans_SC_Bold.ttf"
    require(which("node") and package.is_dir() and font.is_file(), "Local render dependency unavailable")
    require(selection["main_color_style"]["palette"] ==
            {"color_system": "中性", "primary_colors": ["浅灰"], "secondary_colors": ["白色"]},
            "Local review renderer is configured for the selected HX57 neutral palette")
    results, failures = [], []
    with ZipFile(archive_path) as archive:
        for choice in selection["slots"]:
            try:
                results.append(render_slot(choice, selection, archive, which("node"), package, font))
            except Exception as error:
                failures.append({"slot": choice["identity"]["slot"], "reason": str(error)})
    cross_check = None
    if len(results) >= 2:
        try:
            verify_return_identity(results[1][0], results[0][1])
        except TaskError as error:
            require(error.code == "RETURN_IDENTITY_MISMATCH", "Unexpected cross-slot failure")
            cross_check = error.code
        else:
            raise RuntimeError("A different slot's receipt was accepted")
    save_json(HERE / "batch-render-result.json", {
        "batch_id": selection["batch_id"], "scope": "LOCAL_REVIEW_ONLY", "receipts": [row[1] for row in results],
        "failures": failures, "cross_slot_receipt_check": cross_check, "visual_qa_completed": False,
    })
    print(f"Rendered and verified {len(results)} slots. Cross-slot receipt: {cross_check}.")
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
