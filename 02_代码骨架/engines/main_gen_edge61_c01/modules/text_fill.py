"""HarmonyOS Sans SC text preflight/filling, never browser or production approval.

Uses unmodified HarmonyOS Sans Fonts (Copyright 2021 Huawei Device Co., Ltd.).
The original license and copyright notice accompany each embedded font resource
in the output's controlled font declaration. No fonts or templates are written.
"""

import base64
from collections.abc import Mapping
import copy
import hashlib
from io import BytesIO
from pathlib import Path
import struct
import sys
import unicodedata
import warnings
import xml.etree.ElementTree as ET

import PIL
from PIL import ImageFont, features

from api import (FontBinding, FontBindingSource, FontSourceRef, TemplateIdentity,
                 TextFillResult, TextMeasurement)
from modules.template_io import load_template


SVG = "http://www.w3.org/2000/svg"
FONT_FILES = {
    400: ("HarmonyOS_Sans_SC_Regular.ttf", "Regular", "HarmonyOS_Sans_SC",
          "297b088424be212207df2ce8b98e335468b782aa6b96832af0b8b773d711e2b1"),
    700: ("HarmonyOS_Sans_SC_Bold.ttf", "Bold", "HarmonyOS_Sans_SC_Bold",
          "43a424b85e47fb53a17b3b32026a71801f86f8e022ca6798d186b47d39fa5f01"),
}
LICENSE_SHA = "b2ffec0e6269ee41c3b5fc0345ab37600b46d66ebea6c9c58ff37f517bdfa164"


def _fail(reason, detail=""):
    raise ValueError(reason + (": " + detail if detail else ""))


def _environment():
    if (sys.version_info[:3] != (3, 14, 7) or PIL.__version__ != "12.3.0"
            or features.version_module("freetype2") != "2.14.3"
            or features.check_feature("raqm")):
        _fail("LAYOUT_ENVIRONMENT_MISMATCH")
    if not hasattr(ImageFont.Layout, "BASIC"):
        _fail("LAYOUT_ENGINE_UNAVAILABLE")


def _profile(identity):
    if not isinstance(identity, TemplateIdentity):
        raise TypeError("Text keys must be TemplateIdentity")
    if identity.logical_root != "MAIN_PROJECT_ROOT" or identity.template_version != "G1-03-R01":
        _fail("REGISTRATION_MISMATCH", identity.object_id)
    if identity.relative_path == "templates/main/MAIN-01.svg":
        prefix = "mg-main-01"
        rows = (("category", 400, 26, 548), ("headline", 700, 64, 650), ("subline", 400, 38, 740))
        box, subject = (24, 518, 776, 780), (24, 132, 776, 500)
    else:
        number = next((n for n in range(1, 5)
                       if identity.relative_path == f"templates/carousel/CAR-0{n}.svg"), None)
        if number is None:
            _fail("REGISTRATION_MISMATCH", identity.relative_path)
        prefix = f"mg-car-0{number}"
        rows = (("headline", 700, 42, 714), ("subline", 400, 24, 755))
        box, subject = (24, 665, 776, 780), (24, 132, 776, 640)
    return prefix, tuple((f"{prefix}-{name}", weight, size, y) for name, weight, size, y in rows), box, subject


def _validate_text(text, identity):
    if not isinstance(text, str):
        raise TypeError("Text content must be str")
    if not text or text.isspace():
        _fail("INVALID_TEXT_CHARACTER", identity.object_id + " empty content")
    for char in text:
        code, category = ord(char), unicodedata.category(char)
        if (category in {"Cc", "Cf", "Cs", "Cn", "Co", "Zl", "Zp"}
                or 0xFDD0 <= code <= 0xFDEF or code & 0xFFFF in {0xFFFE, 0xFFFF}):
            _fail("INVALID_TEXT_CHARACTER", f"{identity.object_id} U+{code:04X}")
        name = unicodedata.name(char, "")
        simple_letter = category.startswith("L") and ("LATIN" in name or name.startswith("CJK "))
        if (category.startswith("M") or unicodedata.bidirectional(char) in {"R", "AL", "AN"}
                or not (simple_letter or category.startswith("P") or category in {"Nd", "Zs"}
                        or 0x20 <= code <= 0x7E)):
            _fail("UNSUPPORTED_TEXT_LAYOUT", f"{identity.object_id} U+{code:04X}")


def _font_metadata(data):
    """Read the bound static TTF's names, weight and Unicode cmap (4/12)."""
    try:
        def u16(offset):
            return struct.unpack_from(">H", data, offset)[0]

        def u32(offset):
            return struct.unpack_from(">I", data, offset)[0]

        tables = {}
        for i in range(u16(4)):
            tag, _, offset, length = struct.unpack_from(">4sIII", data, 12 + 16 * i)
            if offset + length > len(data):
                _fail("FONT_METADATA_MISMATCH", "Invalid table bounds")
            tables[tag] = offset
        names, name = {}, tables[b"name"]
        for i in range(u16(name + 2)):
            platform, _, _, key, length, offset = struct.unpack_from(">6H", data, name + 6 + 12 * i)
            if platform in {0, 3} and key in {1, 2, 5, 6}:
                start = name + u16(name + 4) + offset
                names.setdefault(key, set()).add(data[start:start + length].decode("utf-16-be"))
        coverage, cmap = set(), tables[b"cmap"]
        for i in range(u16(cmap + 2)):
            platform, encoding, offset = struct.unpack_from(">HHI", data, cmap + 4 + 8 * i)
            if platform not in {0, 3} or (platform == 3 and encoding not in {1, 10}):
                continue
            start = cmap + offset
            if u16(start) == 12:
                for j in range(u32(start + 12)):
                    first, last, glyph = struct.unpack_from(">III", data, start + 16 + 12 * j)
                    coverage.update(range(first + (glyph == 0), last + 1))
            elif u16(start) == 4:
                count = u16(start + 6) // 2
                ends = start + 14
                starts = ends + 2 * count + 2
                deltas, ranges = starts + 2 * count, starts + 4 * count
                for j in range(count):
                    for code in range(u16(starts + 2 * j), u16(ends + 2 * j) + 1):
                        if code == 0xFFFF:
                            continue
                        distance = u16(ranges + 2 * j)
                        glyph = (u16(ranges + 2 * j + distance + 2 * (code - u16(starts + 2 * j)))
                                 if distance else code)
                        glyph = ((glyph + u16(deltas + 2 * j)) & 0xFFFF) if not distance or glyph else 0
                        if glyph:
                            coverage.add(code)
        return names, u16(tables[b"OS/2"] + 4), frozenset(coverage)
    except (struct.error, KeyError, UnicodeError, IndexError) as exc:
        raise ValueError("FONT_METADATA_MISMATCH") from exc


def _font_asset(binding, weight, root_bindings):
    if type(binding) is not FontBinding:
        raise TypeError("font_bindings values must be FontBinding")
    if type(binding.font_source_ref) is not FontSourceRef or type(binding.trusted_source) is not FontBindingSource:
        raise TypeError("Font sources must use immutable source records")
    for field in ("font_object_id", "font_sha256", "family", "face", "version"):
        if not isinstance(getattr(binding, field), str):
            raise TypeError("Font " + field + " must be str")
    if type(binding.weight) is not int or type(binding.face_index) is not int:
        raise TypeError("Font weight and face_index must be integers")
    for value in (binding.font_source_ref.logical_root, binding.font_source_ref.relative_path,
                  binding.trusted_source.asset_basis_ref, binding.trusted_source.object_binding_basis_ref):
        if not isinstance(value, str):
            raise TypeError("Font source fields must be strings")
        if not value.strip():
            _fail("FONT_BINDING_MISMATCH", "Missing trusted source")
    filename, face, ps_name, expected_sha = FONT_FILES[weight]
    if binding.font_sha256 != expected_sha:
        _fail("FONT_SHA_MISMATCH", filename)
    if (binding.font_object_id != ps_name or binding.family != "HarmonyOS Sans SC"
            or binding.weight != weight or binding.face != face or binding.face_index != 0
            or binding.version != "Version 1.0"
            or binding.font_source_ref != FontSourceRef("DETAIL_FONT_ROOT", filename)):
        _fail("FONT_BINDING_MISMATCH", filename)
    if "DETAIL_FONT_ROOT" not in root_bindings:
        _fail("FONT_BINDING_MISMATCH", "Unknown font root")
    base = Path(root_bindings["DETAIL_FONT_ROOT"])
    if not base.is_absolute():
        _fail("FONT_BINDING_MISMATCH", "Font root must be absolute")
    base = base.resolve(strict=True)
    path = (base / filename).resolve(strict=True)
    license_path = (base / "LICENSE.txt").resolve(strict=True)
    if not path.is_relative_to(base) or not license_path.is_relative_to(base):
        _fail("FONT_BINDING_MISMATCH", "Font source escapes root")
    data, license_bytes = path.read_bytes(), license_path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha:
        _fail("FONT_SHA_MISMATCH", filename)
    if hashlib.sha256(license_bytes).hexdigest() != LICENSE_SHA:
        _fail("FONT_LICENSE_MISMATCH")
    names, actual_weight, coverage = _font_metadata(data)
    for key, expected in ((1, binding.family), (2, face), (5, binding.version), (6, ps_name)):
        if names.get(key) != {expected}:
            _fail("FONT_METADATA_MISMATCH", filename)
    if actual_weight != weight:
        _fail("FONT_METADATA_MISMATCH", filename)
    # XML parsers normalize literal line endings. Preserve the agreement text
    # with canonical newlines so the exact declaration comparison is stable.
    license_text = license_bytes.decode("utf-8-sig").rstrip("\0").replace("\r\n", "\n").replace("\r", "\n")
    if "*/" in license_text:
        _fail("FONT_LICENSE_MISMATCH")
    return data, coverage, license_text


def _measure(data, text, size, x, y):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            font = ImageFont.truetype(BytesIO(data), size, index=0, layout_engine=ImageFont.Layout.BASIC)
            if font.layout_engine != ImageFont.Layout.BASIC:
                _fail("LAYOUT_ENGINE_UNAVAILABLE")
            advance = font.getlength(text)
            left, top, right, bottom = font.getbbox(text, anchor="ls")
    except (OSError, Warning) as exc:
        raise ValueError("LAYOUT_ENGINE_UNAVAILABLE") from exc
    origin = x - advance / 2
    return float(advance), (origin + left, y + top, origin + right, y + bottom)


def _overlap(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _parse(payload):
    return ET.fromstring(payload, parser=ET.XMLParser(
        target=ET.TreeBuilder(insert_comments=True, insert_pis=True)))


def _signature(node):
    return (node.tag, tuple(sorted(node.attrib.items())), node.text, node.tail,
            tuple(_signature(child) for child in node))


def _verify_output(original, saved, texts, attrs, declaration):
    styles = [n for n in saved if n.get("id") == declaration.get("id")]
    if len(styles) != 1 or _signature(styles[0]) != _signature(declaration):
        _fail("UNEXPECTED_SVG_CHANGE", "Font declaration")
    saved.remove(styles[0])
    old_nodes, new_nodes = list(original.iter()), list(saved.iter())
    if len(old_nodes) != len(new_nodes):
        _fail("UNEXPECTED_SVG_CHANGE", "Node count")
    for old, new in zip(old_nodes, new_nodes):
        object_id = old.get("id")
        expected_attrs = dict(old.attrib)
        expected_text = old.text
        if object_id in texts:
            expected_attrs.update(attrs[object_id])
            expected_text = texts[object_id]
        if (old.tag != new.tag or old.tail != new.tail or len(old) != len(new)
                or expected_attrs != new.attrib or expected_text != new.text):
            _fail("UNEXPECTED_SVG_CHANGE", object_id or str(old.tag))


def fill_text(text_by_identity, *, font_bindings, root_bindings, registered_identities) -> TextFillResult:
    """Fill a complete registered text group atomically in memory.

    Registration, font bindings and approved copy come from trusted configuration;
    this technical function never grants permission or verifies browser rendering.
    """
    if not all(isinstance(value, Mapping) for value in (text_by_identity, font_bindings, root_bindings)):
        raise TypeError("Text, font bindings and root bindings must be mappings")
    texts, bindings = dict(text_by_identity), dict(font_bindings)
    if not texts:
        _fail("REGISTRATION_MISMATCH", "Empty text group")
    identities = tuple(texts)
    prefix, rows, allowed, subject = _profile(identities[0])
    baseline_key = lambda i: (i.logical_root, i.relative_path, i.template_version, i.template_sha256)
    for identity in identities:
        _profile(identity)
        if baseline_key(identity) != baseline_key(identities[0]):
            _fail("REGISTRATION_MISMATCH", "Mixed template group")
        _validate_text(texts[identity], identity)
    by_id = {i.object_id: i for i in identities}
    if len(by_id) != len(identities) or set(by_id) != {row[0] for row in rows} or set(bindings) != set(texts):
        _fail("REGISTRATION_MISMATCH", "Complete text/font group required")
    _environment()
    snapshots = [load_template(i, root_bindings=root_bindings,
                               registered_identities=registered_identities, expected_tag="text") for i in identities]
    if any(payload != snapshots[0] for payload in snapshots[1:]):
        _fail("REGISTRATION_MISMATCH", "Template changed during group read")
    original = _parse(snapshots[0])
    nodes = {n.get("id"): n for n in original.iter() if n.get("id")}
    parents = {child: parent for parent in original.iter() for child in parent}
    if (original.get("viewBox") != "0 0 800 800" or original.get("width") != "800"
            or original.get("height") != "800"
            or any(n.tag == f"{{{SVG}}}style" or any(k in n.attrib for k in
                   ("transform", "style", "direction", "writing-mode", "unicode-bidi", "dominant-baseline",
                    "alignment-baseline", "baseline-shift", "dx", "dy", "rotate", "textLength", "lengthAdjust",
                    "letter-spacing", "word-spacing")) for n in original.iter())):
        _fail("UNSUPPORTED_TEXT_LAYOUT", "Unsupported SVG layout override")
    assets, measurements, target_attrs = {}, [], {}
    for object_id, weight, size, y in rows:
        identity = by_id[object_id]
        node, parent = nodes[object_id], parents.get(nodes[object_id])
        if (parent is None or parent.get("id") != prefix + "-title"
                or parent.get("data-role") != "approved-copy" or len(node)
                or any(node.get(k) != value for k, value in
                       {"x": "400", "y": str(y), "font-size": str(size), "text-anchor": "middle",
                        "font-family": "sans-serif", "data-max-width": "752"}.items())):
            _fail("REGISTRATION_MISMATCH", object_id)
        binding = bindings[identity]
        # Validate every binding; retain only one copy of each font in the output.
        data, coverage, license_text = _font_asset(binding, weight, root_bindings)
        assets.setdefault(binding.font_sha256, (data, license_text, weight))
        for char in texts[identity]:
            if ord(char) not in coverage:
                _fail("MISSING_GLYPH", f"{object_id} U+{ord(char):04X}")
        advance, bbox = _measure(data, texts[identity], size, 400, y)
        if (advance > 752 or bbox[2] - bbox[0] > 752 or bbox[0] < allowed[0]
                or bbox[1] < allowed[1] or bbox[2] > allowed[2] or bbox[3] > allowed[3]):
            _fail("TEXT_OVERFLOW", object_id)
        if _overlap(bbox, subject) or _overlap(bbox, (18, 21, 225, 114)):
            _fail("PROTECTED_REGION_OVERLAP", object_id)
        if any(_overlap(bbox, previous.bbox_preflight) for previous in measurements):
            _fail("TEXT_COLLISION", object_id)
        measurements.append(TextMeasurement(identity, advance, bbox, allowed, binding.font_sha256,
                                             "BASIC", PIL.__version__, features.version_module("freetype2")))
        target_attrs[object_id] = {"font-family": "MGFont_" + binding.font_sha256,
                                   "font-weight": str(weight), "style": "font-synthesis:none"}
    working = copy.deepcopy(original)
    work_nodes = {n.get("id"): n for n in working.iter() if n.get("id")}
    declaration_id = prefix + "-bound-fonts"
    if declaration_id in work_nodes:
        _fail("UNEXPECTED_SVG_CHANGE", "Font declaration ID already exists")
    declaration = ET.Element(f"{{{SVG}}}style", {"id": declaration_id, "type": "text/css"})
    css = []
    for digest, (data, license_text, weight) in assets.items():
        encoded = base64.b64encode(data).decode("ascii")
        if hashlib.sha256(base64.b64decode(encoded, validate=True)).hexdigest() != digest:
            _fail("FONT_SHA_MISMATCH", "Embedded resource")
        css.append("/* HarmonyOS Sans Fonts used.\n" + license_text + "\n*/\n"
                   + "@font-face{font-family:MGFont_" + digest
                   + ";font-weight:" + str(weight) + ";font-style:normal;src:url(data:font/ttf;base64,"
                   + encoded + ") format('truetype');}")
    declaration.text = "\n".join(css)
    working.append(copy.deepcopy(declaration))
    target_texts = {i.object_id: text for i, text in texts.items()}
    for object_id, attrs in target_attrs.items():
        work_nodes[object_id].text = target_texts[object_id]
        work_nodes[object_id].attrib.update(attrs)
    svg_bytes = ET.tostring(working, encoding="utf-8", xml_declaration=True)
    try:
        saved = _parse(svg_bytes)
    except ET.ParseError as exc:
        raise ValueError("UNEXPECTED_SVG_CHANGE: Invalid output XML") from exc
    _verify_output(original, saved, target_texts, target_attrs, declaration)
    ordered = tuple(by_id[row[0]] for row in rows)
    return TextFillResult(svg_bytes, ordered, hashlib.sha256(svg_bytes).hexdigest(),
                          tuple((i, hashlib.sha256(texts[i].encode("utf-8")).hexdigest()) for i in ordered),
                          tuple((i, bindings[i]) for i in ordered), tuple(measurements))
