"""Fill one registered photography href in memory, without image re-encoding."""

import base64
import copy
from fractions import Fraction
import hashlib
from io import BytesIO
import re
import warnings
import xml.etree.ElementTree as ET

from PIL import Image, ImageFile, UnidentifiedImageError

from api import ImageFillResult
from modules.template_io import load_template


SVG = "http://www.w3.org/2000/svg"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"


def _parse(payload):
    return ET.fromstring(payload, parser=ET.XMLParser(
        target=ET.TreeBuilder(insert_comments=True, insert_pis=True)))


def _image_details(payload):
    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise ValueError("Strict image decoding requires LOAD_TRUNCATED_IMAGES=False")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(payload)) as image:
                fmt = image.format
                if fmt not in {"PNG", "JPEG"}:
                    raise ValueError("Only PNG/JPEG images are supported")
                image.verify()
            # verify() alone does not fully decode JPEG pixel data.
            with Image.open(BytesIO(payload)) as image:
                if (getattr(image, "n_frames", 1) != 1
                        or getattr(image, "is_animated", False)
                        or image.get_format_mimetype() == "image/apng"):
                    raise ValueError("Animated or multi-frame images are not supported")
                if image.getexif().get(274, 1) != 1:
                    raise ValueError("EXIF orientation must be absent or 1")
                image.load()
                size = image.size
    except (OSError, SyntaxError, UnidentifiedImageError,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("Image is damaged, truncated or cannot be decoded") from exc
    if fmt == "JPEG" and not payload.endswith(b"\xff\xd9"):
        raise ValueError("JPEG is truncated or has an invalid end marker")
    if fmt == "PNG" and not payload.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"):
        raise ValueError("PNG is truncated or has an invalid end marker")
    return size, "image/png" if fmt == "PNG" else "image/jpeg"


def _photography_target(root, object_id):
    matches = [n for n in root.iter() if n.get("id") == object_id]
    if len(matches) != 1:
        raise ValueError("Photography object must be unique")
    target = matches[0]
    parents = {child: parent for parent in root.iter() for child in parent}
    node = target
    while node is not None:
        if "logo" in node.get("id", "").lower() or node.get("data-role") == "logo":
            raise ValueError("Logo objects cannot be filled as photography")
        node = parents.get(node)
    if target.tag != f"{{{SVG}}}image" or target.get("data-role") != "photography":
        raise ValueError("Target must be a registered photography image")
    hrefs = [key for key in target.attrib if key.rsplit("}", 1)[-1] == "href"]
    if len(hrefs) != 1 or hrefs[0] not in {"href", XLINK_HREF} or not target.get(hrefs[0]):
        raise ValueError("Photography href is missing or ambiguous")
    return target, hrefs[0]


def _check_changes(original, saved, object_id, href):
    old_nodes, new_nodes = list(original.iter()), list(saved.iter())
    if len(old_nodes) != len(new_nodes):
        raise ValueError("SVG structure changed during filling")
    for old, new in zip(old_nodes, new_nodes):
        if (old.tag != new.tag or old.text != new.text or old.tail != new.tail
                or len(old) != len(new)):
            raise ValueError("SVG content changed outside photography href")
        old_attrs, new_attrs = dict(old.attrib), dict(new.attrib)
        if old.get("id") == object_id:
            old_attrs.pop(href)
            new_attrs.pop(href, None)
        if old_attrs != new_attrs:
            raise ValueError("SVG attributes changed outside photography href")


def fill_image(identity, *, image_bytes, image_sha256,
               root_bindings, registered_identities) -> ImageFillResult:
    """Transfer PNG/JPEG bytes into the existing href, without writing files.

    The caller supplies trusted registration/root configuration and is
    responsible for existing source permissions. This result is not approval.
    """
    if not isinstance(image_bytes, bytes):
        raise TypeError("image_bytes must be bytes")
    if not isinstance(image_sha256, str):
        raise TypeError("image_sha256 must be a string")
    if re.fullmatch(r"[0-9a-fA-F]{64}", image_sha256) is None:
        raise ValueError("image_sha256 must be 64 hexadecimal digits")
    digest = hashlib.sha256(image_bytes).hexdigest()
    if digest != image_sha256.lower():
        raise ValueError("Input image SHA-256 mismatch")
    baseline = load_template(identity, root_bindings=root_bindings,
                             registered_identities=registered_identities, expected_tag="image")
    original = _parse(baseline)
    working = copy.deepcopy(original)
    target, href = _photography_target(working, identity.object_id)
    (width, height), mime = _image_details(image_bytes)
    try:
        frame_width = Fraction(target.get("width", ""))
        frame_height = Fraction(target.get("height", ""))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("Photography frame dimensions must be numeric") from exc
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError("Photography frame dimensions must be positive")
    if width * frame_height != height * frame_width:
        raise ValueError("Image and photography frame must have exactly the same aspect ratio")
    uri = "data:" + mime + ";base64," + base64.b64encode(image_bytes).decode("ascii")
    target.set(href, uri)
    svg_bytes = ET.tostring(working, encoding="utf-8", xml_declaration=True)
    saved = _parse(svg_bytes)
    _check_changes(original, saved, identity.object_id, href)
    saved_target, saved_href = _photography_target(saved, identity.object_id)
    if saved_href != href or saved_target.get(href) != uri:
        raise ValueError("Output photography reference changed unexpectedly")
    embedded = base64.b64decode(saved_target.get(href).split(",", 1)[1], validate=True)
    if embedded != image_bytes or hashlib.sha256(embedded).hexdigest() != digest:
        raise ValueError("Output image payload SHA-256 mismatch")
    return ImageFillResult(svg_bytes, identity, digest, hashlib.sha256(svg_bytes).hexdigest())
