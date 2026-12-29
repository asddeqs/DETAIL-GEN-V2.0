"""Offline checks of R01.1 design fixtures. No authorization or rendering."""
import json
import math
import re
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

_DATA = json.loads(Path(__file__).with_name("VISUAL_PARAMETER_SCHEMA_R01_1.json").read_text("utf8"))
RULES = {row["parameter_path"]: row for row in _DATA["parameters"]}
_DECIMAL = r"[+-]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?"
_ABSENT = {"", "N/A", "UNSPECIFIED", "NULL", "NONE", "PENDING", "TRUE", "FALSE",
           "NAN", "INF", "INFINITY", "未指定", "待确认", "不适用"}


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _rule(path):
    _require(type(path) is str and path in RULES, "UNKNOWN_PARAMETER")
    return RULES[path]


def sample(path):
    """Returns an isolated valid synthetic example. Never used as a default."""
    pair = deepcopy(_rule(path)["synthetic_example"])
    return pair["value"], pair["unit"]


def _token(s):
    return (type(s) is str and s.isprintable() and s.strip().upper() not in _ABSENT
            and any(c.isalpha() for c in s))


def _identifier(s):
    return _token(s) and re.fullmatch(r"[\w:./#-]+", s) is not None


def _number(value):
    if type(value) is str:
        _require(re.fullmatch(_DECIMAL, value), "DECIMAL_SYNTAX")
    else:
        _require(type(value) is int or (type(value) is float and math.isfinite(value)), "NUMBER")
    return Decimal(str(value))


def _keys(item, names):
    _require(type(item) is dict and item.keys() == set(names), "STRUCTURE")


def _bounds(n, limits):
    limits = limits or {}
    if "minimum" in limits:
        _require(n >= limits["minimum"], "MIN")
    if "exclusive_minimum" in limits:
        _require(n > limits["exclusive_minimum"], "POSITIVE")
    if "maximum" in limits:
        _require(n <= limits["maximum"], "MAX")


def validate(path, value, unit):
    """Check one supplied effective value. Scope and cross-field checks follow separately."""
    row = _rule(path)
    rule = row["value_schema"]["rule"]
    _require((unit is None or type(unit) is str) and unit in row["unit"], "UNSUPPORTED_UNIT")
    _require(value is not None, "NULL")
    if rule in {"angle", "intensity", "level"} and unit is None:
        _require(_token(value) and not re.search(r"[0-9%°]", value), "QUALITATIVE_ONLY")
    elif rule in {"angle", "decimal", "intensity", "level", "signed"}:
        _bounds(_number(value), row["allowed_range"])
    elif rule == "integer":
        _require(type(value) is int, "INTEGER")
        _bounds(value, row["allowed_range"])
    elif rule == "f_stop":
        _require(type(value) is str and re.fullmatch(r"f/[0-9]+(?:\.[0-9]+)?", value), "APERTURE")
        _bounds(_number(value[2:]), row["allowed_range"])
    elif rule == "shutter":
        _require(type(value) is str, "SHUTTER_TEXT")
        if "/" in value:
            _require(re.fullmatch(r"[1-9][0-9]*/[1-9][0-9]*", value), "SHUTTER_FRACTION")
        else:
            _bounds(_number(value), row["allowed_range"])
    elif rule == "boolean":
        _require(type(value) is bool, "BOOLEAN")
    elif rule == "quality":
        _require(type(value) is str and value in row["allowed_values"], "QUALITY")
    elif rule == "ratio":
        _require(type(value) is str and re.fullmatch(row["value_schema"]["syntax"], value), "RATIO")
    elif rule == "order":
        _require(type(value) is list and value and all(map(_identifier, value)), "ORDER")
        _require(len(set(value)) == len(value), "DUPLICATE_TARGET")
    elif rule == "rectangle":
        _keys(value, row["value_schema"]["required"])
        _require(all(type(x) is int and x >= 0 for x in value.values()), "RECT_COORDINATES")
        _require(value["width"] and value["height"], "RECT_SIZE")
    elif rule == "reference":
        _require(_identifier(value), "REFERENCE")
    elif rule == "description":
        _require(_token(value), "DESCRIPTION")
    else:
        raise ValueError("UNKNOWN_RULE")


def canonical(path, value, unit):
    """Lexical effective instruction. No unit conversion, synonym folding or EVC hash."""
    validate(path, value, unit)
    if type(value) is dict:
        value = tuple(sorted(value.items()))
    elif type(value) is list:
        value = tuple(value)
    elif type(value) is not bool:
        value = str(value)
    return path, value, unit


def convert(path, value, unit, destination):
    validate(path, value, unit)
    _require(destination == unit, "UNSUPPORTED_CONVERSION")
    return deepcopy(value)


def check_input(record, *, required, rim_enabled=None):
    """A field-level design probe. Presence and applicability are independent of evidence."""
    if record is None:
        _require(not required, "MISSING")
        return False
    _keys(record, ("path", "value", "unit", "evidence_status", "applicable", "confirmed"))
    row = _rule(record["path"])
    state = record["evidence_status"]
    _require(type(record["confirmed"]) is bool and type(record["applicable"]) is bool, "FLAG")
    _require(state in _DATA_EVIDENCE, "EVIDENCE")
    if not record["applicable"]:
        _require(not required and row["parameter_id"] == "rim_light_direction" and rim_enabled is False,
                 "NOT_APPLICABLE")
        _require(state == "UNSPECIFIED", "NA_VALUE")
    if state == "UNSPECIFIED":
        _require(not required and not record["confirmed"] and record["value"] is None and record["unit"] is None,
                 "UNSPECIFIED")
        return False
    _require(state in row["evidence_status"], "SOURCE")
    if state == "OBSERVED":
        _require(record["path"] in _OBSERVABLE and record["unit"] not in
                 ("K", "lx", "mm", "cm", "m", "s", "EV", "°", "deg"), "NOT_FROM_APPEARANCE")
    validate(record["path"], record["value"], record["unit"])
    if row["parameter_id"] == "rim_light_direction":
        _require(rim_enabled is True, "RIM_DISABLED")
    if state == "INFERRED" or not record["confirmed"]:
        _require(not record["confirmed"] and not required, "PENDING")
        return False
    return True  # local shape only; authority must be verified independently


_DATA_EVIDENCE = ("DECLARED", "OBSERVED", "INFERRED", "UNSPECIFIED")
_OBSERVABLE = {entry["parameter_path"] for entry in json.loads(
    Path(__file__).with_name("REFERENCE_INHERITANCE_MATRIX.json").read_text("utf8")
)["parameters"] if entry["reobserve"]}


def _inside(box, outer):
    return all(outer[start] <= box[start] and box[start] + box[size] <= outer[start] + outer[size]
               for start, size in (("x", "width"), ("y", "height")))


def validate_scope(entries, *, target_kinds, light_roles, canvas, references=None):
    """One task/slot only. Parent context and target/source tables come from the fixture plan."""
    _require(type(entries) is list and entries, "ENTRIES")
    _require(type(target_kinds) is dict and target_kinds and all(
        _identifier(k) and v in ("PERSON", "PRODUCT", "PART", "FRAME", "SCENE")
        for k, v in target_kinds.items()), "TARGETS")
    _require(type(light_roles) is dict and all(_identifier(k) and v in ("KEY", "FILL", "RIM", "AMBIENT")
                                               for k, v in light_roles.items()), "LIGHTS")
    _keys(canvas, ("width", "height"))
    _require(all(type(i) is int and i > 0 for i in canvas.values()), "CANVAS")
    values = {}
    frame = dict(canvas, x=0, y=0)
    crop, safe, ratio = frame, None, None
    for entry in entries:
        _keys(entry, ("path", "target", "light_id", "basis_ref", "value", "unit"))
        p, target, light = entry["path"], entry["target"], entry["light_id"]
        v, unit, basis = entry["value"], entry["unit"], entry["basis_ref"]
        validate(p, v, unit)
        _require(_identifier(target) and target in target_kinds, "TARGET")
        kind = target_kinds[target]
        pid = _rule(p)["parameter_id"]
        if p.startswith("lighting."):
            _require(_identifier(light) and light in light_roles, "LIGHT")
            role = light_roles[light]
            for prefix, expected in (("key_light", "KEY"), ("fill_light", "FILL"),
                                     ("rim_light", "RIM"), ("ambient_light", "AMBIENT")):
                if pid.startswith(prefix):
                    _require(role == expected, "LIGHT_ROLE")
        else:
            _require(light is None, "EXTRA_LIGHT")
        if (unit in ("%", "lx") and not pid.endswith("_occupancy")) or pid == "camera_height":
            _require(_identifier(basis) and type(references) is dict and
                     references.get(basis) == [target, light, p, unit], "MEASUREMENT_BASIS")
        else:
            _require(basis is None, "UNUSED_BASIS")
        k = p, target, light
        _require(k not in values, "DUPLICATE_OR_CONFLICT")
        values[k] = v
        if pid in ("aspect_ratio", "crop_boundary", "text_safe_area", "visual_hierarchy"):
            _require(kind == "FRAME" and list(target_kinds.values()).count("FRAME") == 1, "FRAME")
            if pid == "crop_boundary":
                crop = v
            elif pid == "text_safe_area":
                safe = v
            elif pid == "aspect_ratio":
                ratio = v
            else:
                _require(set(v) <= target_kinds.keys(), "HIERARCHY")
        if pid.startswith("subject_"):
            _require(kind in ("PERSON", "PRODUCT", "PART"), "SUBJECT")
        if pid == "product_occupancy":
            _require(kind == "PRODUCT", "PRODUCT")
        if p.startswith("material_presentation."):
            _require(kind in ("PRODUCT", "PART"), "MATERIAL_TARGET")
    # The same visible object can be named by either occupancy path.
    # Compare numeric percentages only in this one validated frame.
    for (path, target, light), value in values.items():
        if path == "composition.product_occupancy":
            other = ("composition.subject_occupancy", target, light)
            if other in values:
                _require(_number(value) == _number(values[other]),
                         f"OCCUPANCY_CONFLICT {target} {path}={value}% {other[0]}={values[other]}%")
    for p, target, light in values:
        if light is not None and light_roles[light] == "RIM" and p != "lighting.rim_light_enabled":
            _require(values.get(("lighting.rim_light_enabled", target, light)) is True, "RIM_DISABLED")
    _require(_inside(crop, frame), "CROP")
    if safe is not None or crop is not frame:
        _require(ratio is not None, "ASPECT_REQUIRED")
    if ratio is not None:
        a, b = map(int, ratio.split(":"))
        _require(crop["width"] * b == crop["height"] * a, "ASPECT_CROP")
    if safe is not None:
        _require(_inside(safe, crop), "SAFE_AREA")


def _effective(record):
    """Only an already resolved ordered list enters this conditional expectation."""
    _keys(record, ("instructions", "task_id", "record_id", "audit_note", "memo", "unused_defaults"))
    instructions = record["instructions"]
    _require(type(instructions) is list and instructions, "NO_VISUAL_EVIDENCE")
    out = []
    for entry in instructions:
        _keys(entry, ("path", "target", "light_id", "basis_ref", "value", "unit"))
        path, target, light, basis = entry["path"], entry["target"], entry["light_id"], entry["basis_ref"]
        _require(_identifier(target), "TARGET")
        if path == "external.action":
            _require(_token(entry["value"]) and entry["unit"] is None and light is None and basis is None,
                     "ACTION")
            value = (path, entry["value"], None)
        else:
            value = canonical(path, entry["value"], entry["unit"])
            _require(_identifier(light) if path.startswith("lighting.") else light is None, "LIGHT")
            _require(basis is None or _identifier(basis), "BASIS")
        out.append((target, light, basis, value))
    return out


def visually_changed(before, after):
    """Compare synthetic already effective directives. No pixel or natural language inference."""
    return _effective(before) != _effective(after)


def check_equivalence_pairs(pairs):
    _require(type(pairs) is list and len(pairs) == 2, "PAIR_COUNT")
    actual = []
    for pair in pairs:
        _keys(pair, ("explicit", "expanded_default", "expected"))
        values = []
        for key in ("explicit", "expanded_default"):
            literal = pair[key]
            _require(type(literal) is str and re.fullmatch("ISO [1-9][0-9]*", literal), "ISO_LITERAL")
            values.append(canonical("camera.iso", int(literal[4:]), None))
        result = "SAME" if values[0] == values[1] else "DIFFERENT"
        _require(pair["expected"] == result, "EQUIVALENCE_MISMATCH")
        actual.append(result)
    _require(actual == ["SAME", "DIFFERENT"], "PAIR_COVERAGE")
