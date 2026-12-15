"""Value validation for the pinned Registry 1.0.0 dialect, not a general engine.

Only the project Schema is read. No asset/approval IO, path resolution, ID
uniqueness, fact verification, or authorization is performed. Success means
data-contract conformance only. Error paths use JSON Pointer (empty = root).
"""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from ecommerce_visual.models.asset.asset_model import AssetRegistry


SCHEMA_SHA256 = "d0f64ec17e4e910eebcd4207b2ce2343f559ddba3d0037b04f357c7c2d240bc7"
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas/asset/registry.v2.schema.json"


def _child(path, key):
    return path + "/" + str(key).replace("~", "~0").replace("/", "~1")


def _error(path, keyword, message):
    return {"path": path, "keyword": keyword, "message": message}


def _same(a, b):
    # JSON booleans are not numbers; dict member order is irrelevant.
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if type(a) is dict and type(b) is dict:
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if type(a) is list and type(b) is list:
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _is_type(value, kind):
    return {"object": type(value) is dict, "array": type(value) is list,
            "string": type(value) is str, "null": value is None}[kind]


def _date_time(value):
    # The Schema's exact pattern already narrows spelling/timezone/leap seconds.
    # datetime has no year zero. Use leap-equivalent 2000 solely for validating
    # the RFC3339 four-digit 0000 year allowed by the frozen pattern; never
    # rewrite the input or output timestamp.
    candidate = "2000" + value[4:] if value.startswith("0000-") else value
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _evaluate(value, spec, root, path):
    if "$ref" in spec:
        ref = spec["$ref"]
        if not ref.startswith("#/"):
            raise ValueError("Only local references in the frozen Schema are supported")
        target = root
        for part in ref[2:].split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
        yield from _evaluate(value, target, root, path)

    if "type" in spec:
        kinds = spec["type"] if type(spec["type"]) is list else [spec["type"]]
        if not any(_is_type(value, kind) for kind in kinds):
            yield _error(path, "type", "Expected " + " or ".join(kinds))
            return
    if "enum" in spec and not any(_same(value, item) for item in spec["enum"]):
        yield _error(path, "enum", "Value is not in the frozen enumeration")
    if "const" in spec and not _same(value, spec["const"]):
        yield _error(path, "const", "Value differs from the frozen constant")

    if type(value) is dict:
        for name in spec.get("required", []):
            if name not in value:
                yield _error(_child(path, name), "required", "Required field is missing")
        properties = spec.get("properties", {})
        for name, item in value.items():
            if name in properties:
                yield from _evaluate(item, properties[name], root, _child(path, name))
            elif spec.get("additionalProperties") is False:
                yield _error(_child(path, name), "additionalProperties", "Unknown field")

    if type(value) is str:
        if "minLength" in spec and len(value) < spec["minLength"]:
            yield _error(path, "minLength", "String is too short")
        if "pattern" in spec and re.search(spec["pattern"], value) is None:
            yield _error(path, "pattern", "String does not match the frozen pattern")
        if "format" in spec:
            if spec["format"] != "date-time":
                raise ValueError("Unsupported format in frozen Schema: " + spec["format"])
            if not _date_time(value):
                yield _error(path, "format", "Expected real date-time with explicit timezone")

    if type(value) is list:
        if "minItems" in spec and len(value) < spec["minItems"]:
            yield _error(path, "minItems", "Array has fewer items than required")
        if spec.get("uniqueItems") is True:
            for index, item in enumerate(value):
                if any(_same(item, previous) for previous in value[:index]):
                    yield _error(_child(path, index), "uniqueItems", "Duplicate complete array element")
        if "items" in spec:
            for index, item in enumerate(value):
                yield from _evaluate(item, spec["items"], root, _child(path, index))
        if "contains" in spec and not any(
                not list(_evaluate(item, spec["contains"], root, _child(path, index)))
                for index, item in enumerate(value)):
            yield _error(path, "contains", "No array element matches the condition")

    for branch in spec.get("allOf", []):
        yield from _evaluate(value, branch, root, path)
    if "anyOf" in spec:
        alternatives = [list(_evaluate(value, branch, root, path)) for branch in spec["anyOf"]]
        if all(alternatives):
            yield _error(path, "anyOf", "No allowed alternative matches")
            # Include the closest failed branch so nullable strings still
            # report their actual pattern/type error at the same field.
            yield from min(alternatives, key=len)
    if "not" in spec and not list(_evaluate(value, spec["not"], root, path)):
        yield _error(path, "not", "Forbidden condition matched")
    if "if" in spec:
        matches = not list(_evaluate(value, spec["if"], root, path))
        branch = spec.get("then" if matches else "else")
        if branch is not None:
            yield from _evaluate(value, branch, root, path)


def validate_registry(data):
    """Return valid/errors/error_count; never repair or authorize the input.

    Accept a Registry dict or the existing AssetRegistry model. Schema loading
    failures are reported with keyword=schema and cannot produce valid=True.
    Only the exact pinned schema dialect is supported; not general JSON Schema.
    """
    try:
        raw = SCHEMA_PATH.read_bytes()
        if hashlib.sha256(raw).hexdigest() != SCHEMA_SHA256:
            raise ValueError("Frozen Schema SHA256 mismatch")
        schema = json.loads(raw)
    except (OSError, ValueError) as exc:
        errors = [_error("", "schema", str(exc))]
    else:
        value = data.to_dict() if isinstance(data, AssetRegistry) else data
        errors = list(_evaluate(value, schema, schema, ""))
    return {"valid": not errors, "errors": errors, "error_count": len(errors)}
