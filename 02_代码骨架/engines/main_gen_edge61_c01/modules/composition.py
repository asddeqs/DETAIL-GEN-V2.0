"""Internal branch verification/merge only; public orchestration belongs to B.

All registration, copy and font bindings must come from trusted configuration.
Branch result records are claims, not approval or evidence until checked here.
No input is mutated and no file is written.
"""

import base64
from collections.abc import Mapping
import copy
from dataclasses import fields, is_dataclass
import hashlib
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import PIL
from PIL import features

from api import (CompositionResult, FontBinding, FontBindingSource, FontSourceRef, ImageFillResult,
                 TemplateIdentity, TextFillResult)
from modules.image_fill import fill_image
from modules.template_io import load_template
from modules.text_fill import FONT_FILES, LICENSE_SHA, fill_text


SVG = "http://www.w3.org/2000/svg"
XLINK = "{http://www.w3.org/1999/xlink}href"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _immutable(value):
    """Reject mutable fields hidden inside frozen input records."""
    if type(value) in (str, bytes, int, float, bool, type(None)):
        return
    if type(value) is tuple:
        for item in value:
            _immutable(item)
        return
    if is_dataclass(value) and value.__dataclass_params__.frozen:
        for field in fields(value):
            _immutable(getattr(value, field.name))
        return
    raise TypeError("Composition records must be deeply immutable")


class _TreeBuilder(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("COMPOSITION_XML: DOCTYPE forbidden")


def _parse(data):
    if type(data) is not bytes:
        raise TypeError("SVG payload must be bytes")
    try:
        root = ET.fromstring(data, parser=ET.XMLParser(
            target=_TreeBuilder(insert_comments=True, insert_pis=True)))
    except ET.ParseError as exc:
        raise ValueError("OUTPUT_REPARSE_FAILED") from exc
    _require(root.tag == f"{{{SVG}}}svg", "SVG_NAMESPACE_MISMATCH")
    ids = [n.get("id") for n in root.iter() if "id" in n.attrib]
    _require(all(ids) and len(ids) == len(set(ids)), "DUPLICATE_OR_EMPTY_ID")
    return root


def _signature(node):
    return (node.tag, tuple(sorted(node.attrib.items())), node.text, node.tail,
            tuple(_signature(child) for child in node))


def _nodes(root):
    return {n.get("id"): n for n in root.iter() if n.get("id")}


def _key(identity):
    if type(identity) is not TemplateIdentity:
        raise TypeError("Expected TemplateIdentity")
    _immutable(identity)
    return (identity.logical_root, identity.relative_path,
            identity.template_version, identity.template_sha256)


def _font_bytes(binding, roots):
    if type(binding) is not FontBinding:
        raise TypeError("Expected FontBinding")
    _immutable(binding)
    if type(binding.font_source_ref) is not FontSourceRef or type(binding.trusted_source) is not FontBindingSource:
        raise TypeError("Expected immutable font source records")
    _require(type(binding.weight) is int and binding.weight in FONT_FILES,
             "FONT_BINDING_MISMATCH")
    filename, face, ps_name, digest = FONT_FILES[binding.weight]
    _require((binding.font_object_id, binding.font_sha256, binding.family,
              binding.face, binding.face_index, binding.version) ==
             (ps_name, digest, "HarmonyOS Sans SC", face, 0, "Version 1.0"),
             "FONT_BINDING_MISMATCH")
    _require((binding.font_source_ref.logical_root, binding.font_source_ref.relative_path)
             == ("DETAIL_FONT_ROOT", filename), "FONT_BINDING_MISMATCH")
    _require(all(type(v) is str and v.strip() for v in
                 (binding.trusted_source.asset_basis_ref,
                  binding.trusted_source.object_binding_basis_ref)), "FONT_BINDING_MISMATCH")
    _require("DETAIL_FONT_ROOT" in roots, "FONT_ROOT_MISSING")
    base = Path(roots["DETAIL_FONT_ROOT"])
    _require(base.is_absolute(), "FONT_ROOT_MISMATCH")
    base = base.resolve(strict=True)
    path, license_path = ((base / name).resolve(strict=True)
                          for name in (filename, "LICENSE.txt"))
    _require(path.is_relative_to(base) and license_path.is_relative_to(base), "FONT_ROOT_ESCAPE")
    data, license_bytes = path.read_bytes(), license_path.read_bytes()
    _require(_sha(data) == digest, "FONT_SHA_MISMATCH")
    _require(_sha(license_bytes) == LICENSE_SHA, "FONT_LICENSE_MISMATCH")
    license_text = license_bytes.decode("utf-8-sig").rstrip("\0").replace("\r\n", "\n").replace("\r", "\n")
    _require("*/" not in license_text, "FONT_LICENSE_MISMATCH")
    return data, license_text


def _text_expectation(baseline, result, texts, bindings, roots, registry):
    """Construct an exact positive whitelist, including the entire font CSS."""
    ids = result.template_identities
    _require(type(ids) is tuple and len(ids) == len(set(ids))
             and set(ids) == set(texts) == set(bindings), "TEXT_IDENTITY_MISMATCH")
    _require(result.font_bindings == tuple((i, bindings[i]) for i in ids),
             "FONT_BINDING_MISMATCH")
    # Recompute measurements and input admissibility using the approved public
    # implementation, not copied layout rules or branch-provided measurements.
    reference = fill_text(texts, font_bindings=bindings, root_bindings=roots,
                          registered_identities=registry)
    _require(ids == reference.template_identities, "TEXT_IDENTITY_MISMATCH")
    prefix = ids[0].object_id.rsplit("-", 1)[0]
    expected_names = (("category", "headline", "subline") if prefix == "mg-main-01"
                      else ("headline", "subline"))
    _require(tuple(i.object_id for i in ids) == tuple(prefix + "-" + n for n in expected_names),
             "TEXT_IDENTITY_MISMATCH")
    expected = copy.deepcopy(baseline)
    nodes = _nodes(expected)
    text_hashes, assets = [], {}
    for identity in ids:
        binding, text = bindings[identity], texts[identity]
        if type(text) is not str:
            raise TypeError("Text must be str")
        weight = 700 if identity.object_id.endswith("-headline") else 400
        _require(binding.weight == weight, "FONT_BINDING_MISMATCH")
        data, license_text = _font_bytes(binding, roots)
        assets.setdefault(binding.font_sha256, (data, license_text, weight))
        node = nodes.get(identity.object_id)
        _require(node is not None and node.tag == f"{{{SVG}}}text" and len(node) == 0,
                 "TEXT_IDENTITY_MISMATCH")
        text_hashes.append((identity, _sha(text.encode("utf-8"))))
        node.text = text
        node.attrib.update({"font-family": "MGFont_" + binding.font_sha256,
                            "font-weight": str(weight), "style": "font-synthesis:none"})
    _require(result.text_sha256_by_identity == tuple(text_hashes), "TEXT_SHA_MISMATCH")
    _require(result.font_bindings == tuple((i, bindings[i]) for i in ids), "FONT_BINDING_MISMATCH")
    _require(result.measurements == reference.measurements, "MEASUREMENT_MISMATCH")
    css = []
    for digest, (data, license_text, weight) in assets.items():
        css.append("/* HarmonyOS Sans Fonts used.\n" + license_text + "\n*/\n"
                   + "@font-face{font-family:MGFont_" + digest
                   + ";font-weight:" + str(weight) + ";font-style:normal;src:url(data:font/ttf;base64,"
                   + base64.b64encode(data).decode("ascii") + ") format('truetype');}")
    declaration = ET.SubElement(expected, f"{{{SVG}}}style",
                                {"id": prefix + "-bound-fonts", "type": "text/css"})
    declaration.text = "\n".join(css)
    return expected


def _serialize(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def merge_branches(photo_identity, *, baseline_bytes, image_result, text_result,
                   image_bytes, text_by_identity, font_bindings,
                   root_bindings, registered_identities) -> CompositionResult:
    """Internal A-stage merge; callers obtain I/T through existing fill functions.

    Does not implement B's public orchestration. Trusted registrations and exact
    raw inputs are required; neither branch SHA nor its nested records are trusted.
    """
    if type(image_result) is not ImageFillResult or type(text_result) is not TextFillResult:
        raise TypeError("Expected image and text branch records")
    if type(image_bytes) is not bytes or type(baseline_bytes) is not bytes:
        raise TypeError("Image and baseline must be bytes")
    if not all(isinstance(m, Mapping) for m in (text_by_identity, font_bindings, root_bindings)):
        raise TypeError("Text, font and root bindings must be mappings")
    texts, bindings, roots = dict(text_by_identity), dict(font_bindings), dict(root_bindings)
    if not all(type(b) is FontBinding for b in bindings.values()):
        raise TypeError("Expected FontBinding")
    _require(sys.version_info[:3] == (3, 14, 7) and PIL.__version__ == "12.3.0"
             and features.version_module("freetype2") == "2.14.3"
             and not features.check_feature("raqm"), "LAYOUT_ENVIRONMENT_MISMATCH")
    registry = tuple(registered_identities)
    _immutable(image_result)
    _immutable(text_result)
    key = _key(photo_identity)
    _require(bool(texts) and all(_key(i) == key for i in texts), "TEMPLATE_IDENTITY_MISMATCH")
    _require(image_result.template_identity == photo_identity, "TEMPLATE_IDENTITY_MISMATCH")
    _require(text_result.render_verified is False, "RENDER_FLAG_MISMATCH")
    for result in (image_result, text_result):
        _require(type(result.svg_bytes) is bytes and _sha(result.svg_bytes) == result.svg_sha256,
                 "BRANCH_SHA_MISMATCH")
    _require(_sha(image_bytes) == image_result.image_sha256, "IMAGE_SHA_MISMATCH")

    def check_baseline():
        for identity, tag in ((photo_identity, "image"), *((i, "text") for i in texts)):
            loaded = load_template(identity, root_bindings=roots,
                                   registered_identities=registry, expected_tag=tag)
            _require(loaded == baseline_bytes and _sha(loaded) == photo_identity.template_sha256.lower(),
                     "BASELINE_MISMATCH")

    check_baseline()
    baseline = _parse(baseline_bytes)
    nodes = _nodes(baseline)
    photo = nodes[photo_identity.object_id]
    prefix = photo_identity.object_id.removesuffix("-photo")
    _require(photo_identity.object_id == prefix + "-photo"
             and photo.get("data-role") == "photography"
             and all(i.object_id.startswith(prefix + "-") for i in texts), "PHOTO_SCOPE_MISMATCH")
    parents = {c: p for p in baseline.iter() for c in p}
    ancestor = photo
    while ancestor is not None:
        _require("logo" not in ancestor.get("id", "").lower(), "PHOTO_SCOPE_MISMATCH")
        ancestor = parents.get(ancestor)
    hrefs = [k for k in photo.attrib if k.rsplit("}", 1)[-1] == "href"]
    _require(len(hrefs) == 1 and hrefs[0] in ("href", XLINK), "PHOTO_HREF_AMBIGUOUS")
    href = hrefs[0]
    # Reuse the public raster validator rather than trusting branch provenance
    # or implementing a second PNG/JPEG, ratio, EXIF and animation policy.
    reference = fill_image(photo_identity, image_bytes=image_bytes, image_sha256=_sha(image_bytes),
                           root_bindings=roots, registered_identities=registry)
    uri = _nodes(_parse(reference.svg_bytes))[photo_identity.object_id].get(href)
    expected_image = copy.deepcopy(baseline)
    _nodes(expected_image)[photo_identity.object_id].set(href, uri)
    image_tree, text_tree = _parse(image_result.svg_bytes), _parse(text_result.svg_bytes)
    _require(_signature(image_tree) == _signature(expected_image), "UNEXPECTED_IMAGE_CHANGE")
    expected_text = _text_expectation(baseline, text_result, texts, bindings, roots, registry)
    _require(_signature(text_tree) == _signature(expected_text), "UNEXPECTED_TEXT_CHANGE")
    working = copy.deepcopy(text_tree)
    _nodes(working)[photo_identity.object_id].set(href, uri)
    output = _serialize(working)
    saved = _parse(output)
    _nodes(expected_text)[photo_identity.object_id].set(href, uri)
    _require(_signature(saved) == _signature(expected_text), "UNEXPECTED_COMPOSITION_CHANGE")
    embedded = _nodes(saved)[photo_identity.object_id].get(href)
    _require(embedded == uri, "PHOTO_MERGE_MISMATCH")
    payload = base64.b64decode(embedded.split(",", 1)[1], validate=True)
    _require(payload == image_bytes and _sha(payload) == image_result.image_sha256,
             "IMAGE_ROUNDTRIP_MISMATCH")
    check_baseline()
    result = CompositionResult(output, photo_identity, text_result.template_identities,
                               _sha(payload), text_result.text_sha256_by_identity,
                               text_result.font_bindings, text_result.measurements,
                               _sha(image_result.svg_bytes), _sha(text_result.svg_bytes), _sha(output))
    _immutable(result)
    return result
