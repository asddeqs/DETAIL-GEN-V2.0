"""Read registered SVG baselines without changing files or granting approval."""

from collections.abc import Collection, Mapping
import hashlib
import json
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from api import TemplateIdentity
from functions import validate_template_identity


SVG = "http://www.w3.org/2000/svg"


class _SvgTreeBuilder(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("SVG must not contain a DOCTYPE")


def _metadata_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate metadata JSON key: " + key)
        result[key] = value
    return result


def _reject_metadata_constant(value):
    raise ValueError("Invalid metadata JSON constant: " + value)


def _validate_metadata(document, identity):
    # Existing MAIN templates use one direct SVG metadata child with JSON text.
    candidates = [node for node in document.iter()
                  if node.tag.rsplit("}", 1)[-1] == "metadata"]
    if not candidates:
        raise ValueError("SVG metadata missing")
    if len(candidates) != 1:
        raise ValueError("Ambiguous SVG metadata: multiple elements")
    node = candidates[0]
    if node.tag != f"{{{SVG}}}metadata" or node not in list(document) or len(node):
        raise ValueError("Ambiguous SVG metadata: expected direct JSON text element")
    try:
        metadata = json.loads(node.text or "", object_pairs_hook=_metadata_pairs,
                              parse_constant=_reject_metadata_constant)
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid metadata JSON") from exc
    if not isinstance(metadata, dict):
        raise ValueError("SVG metadata must be a JSON object")
    for field in ("logical_root", "relative_path", "template_version"):
        if field not in metadata or metadata[field] != getattr(identity, field):
            raise ValueError("SVG metadata identity mismatch: " + field)
    # template_sha256 may be null: baseline SHA is checked against payload bytes,
    # never against a digest embedded in those same bytes.


def load_template(identity, *, root_bindings, registered_identities, expected_tag) -> bytes:
    """Return the original verified bytes, or raise on invalid input.

    The trusted application supplies root_bindings and registered_identities
    from reviewed configuration, never from an untrusted request. Membership
    checks cannot establish the provenance of a caller-provided collection.
    Internal identity fields use the JSON metadata of existing MAIN templates.
    This function performs no writes or imports
    from the upstream production/approval implementation.
    """
    validate_template_identity(identity)
    if not isinstance(root_bindings, Mapping):
        raise TypeError("root_bindings must be a mapping")
    if (not isinstance(registered_identities, Collection)
            or isinstance(registered_identities, (str, bytes, Mapping))):
        raise TypeError("registered_identities must be a collection of TemplateIdentity")
    registered = tuple(registered_identities)
    for record in registered:
        validate_template_identity(record)
    if identity not in registered:
        raise ValueError("Identity does not match trusted registration")
    if not isinstance(expected_tag, str):
        raise TypeError("expected_tag must be a string")
    if expected_tag not in {"image", "text"}:
        raise ValueError("expected_tag must be image or text")
    if identity.logical_root not in root_bindings:
        raise ValueError("Unknown logical root")
    binding = root_bindings[identity.logical_root]
    if not isinstance(binding, (str, os.PathLike)):
        raise TypeError("Root binding must be a filesystem path")
    root = Path(binding)
    if not root.is_absolute():
        raise ValueError("Root binding must be absolute")
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Root binding must be a directory")

    # Reject Windows aliases (including ADS/device names) on every platform.
    parts = identity.relative_path.split("/")
    for part in parts:
        if (part in {"", ".", ".."} or part.endswith((" ", "."))
                or re.search(r'[<>:"|?*\x00-\x1f\x7f]', part)
                or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?",
                                part, re.IGNORECASE)):
            raise ValueError("Invalid relative path segment")
    path = root.joinpath(*parts).resolve(strict=True)
    if not path.is_relative_to(root):
        raise ValueError("Template path escapes authorized root")
    if not path.is_file():
        raise ValueError("Template path must identify a regular file")
    payload = path.read_bytes()  # The only content read; all checks use this snapshot.
    if hashlib.sha256(payload).hexdigest() != identity.template_sha256.lower():
        raise ValueError("Template SHA-256 mismatch")
    try:
        document = ET.fromstring(payload, parser=ET.XMLParser(target=_SvgTreeBuilder()))
    except ET.ParseError as exc:
        raise ValueError("Invalid SVG XML") from exc
    if document.tag != f"{{{SVG}}}svg":
        raise ValueError("Invalid SVG root or namespace")
    _validate_metadata(document, identity)
    nodes = {}
    for node in document.iter():
        object_id = node.get("id")
        if object_id is not None:
            if not object_id.strip():
                raise ValueError("Empty SVG object ID")
            if object_id in nodes:
                raise ValueError("Duplicate SVG object ID")
            nodes[object_id] = node
    if identity.object_id not in nodes:
        raise ValueError("Target object ID missing")
    target = nodes[identity.object_id]
    if target.tag != f"{{{SVG}}}{expected_tag}":
        raise ValueError("Target object type or namespace mismatch")
    if expected_tag == "text" and len(target):
        raise ValueError("Text target must be a leaf node")
    return payload
