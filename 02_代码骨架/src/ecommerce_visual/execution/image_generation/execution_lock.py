"""Candidate per-Run input snapshots for the image tool contract.

The lock preserves the original native call and copies only verified input
bytes. It does not launch a tool or grant a new production authorization.
"""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re

from ecommerce_visual.entrypoints.codex_work_orders import _publish_once
from ecommerce_visual.execution.image_generation.tool_contract import ImageToolCall
from ecommerce_visual.production.candidates.mcs_identity import FrozenTask, TaskError, TaskIdentity
from ecommerce_visual.product_constraints.work_order_manifest import WorkOrderConstraintManifest
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "codex-image-execution-lock/1-candidate"
MAX_INPUT_BYTES = 32 * 1024 * 1024
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def _need(ok, code, reason):
    if not ok:
        raise TaskError(code, reason)


def _read_bytes(path, expected_sha256, label):
    path = Path(path)
    _need(path.is_absolute() and path.is_file(), "IMAGE_LOCK_SOURCE_UNAVAILABLE", label)
    with path.open("rb") as stream:
        raw = stream.read(MAX_INPUT_BYTES + 1)
    _need(0 < len(raw) <= MAX_INPUT_BYTES and sha256(raw).hexdigest() == expected_sha256,
          "IMAGE_LOCK_SOURCE_CHANGED", label)
    return raw


def _publish(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    _publish_once(path, raw)
    _need(path.read_bytes() == raw, "IMAGE_LOCK_CONFLICT", path.name)


def _run_root(work_root, identity):
    root = Path(work_root)
    _need(root.is_absolute() and root.is_dir(), "IMAGE_LOCK_ROOT_INVALID", "Existing absolute execution directory required")
    return root.resolve() / "image-runs" / digest(dict(run_id=identity.run_id))


def _identity(call):
    return TaskIdentity(**call.read()["receipt_identity"]["identity"])


def _reference_pins(call):
    """Use the exact reference order already established by the native handoff."""
    identity = _identity(call)
    inputs = call.frozen.read()["inputs"]
    if identity.module == "MAIN":
        return [dict(asset_id=ref["asset_id"], sha256=ref["sha256"]) for ref in inputs["binding"]["references"]], None
    if identity.module == "CAROUSEL":
        refs = [dict(asset_id=ref["file_id"], sha256=ref["sha256"]) for ref in inputs["references"]]
        character = inputs.get("character")
        extra = None if character is None else {key: character["reference"][key] for key in ("asset_id", "sha256")}
        return refs, extra
    return [], None


def _expected_references(call, count):
    refs, character = _reference_pins(call)
    # Native CAROUSEL omits a duplicate character path already present in its
    # references. Confirm the character's original digest is covered either way.
    if character is not None:
        if count == len(refs) + 1:
            refs.append(character)
        else:
            _need(any(ref["sha256"] == character["sha256"] for ref in refs),
                  "IMAGE_LOCK_CHARACTER_MISSING", "Pinned character is absent")
    _need(count == len(refs), "IMAGE_LOCK_REFERENCE_COVERAGE", "Reference path count differs from the native order")
    return refs


def _selected_template(call):
    identity = _identity(call)
    body = call.manifest.read()
    visual = body["evidence"].get("visual") or {}
    template = visual.get("roles", {}).get("TEMPLATE")
    inputs = call.frozen.read()["inputs"]
    if identity.module == "SKU":
        reference = dict(asset_id=inputs.get("template_id"), version=inputs.get("template_version"),
                         sha256=inputs["template_sha256"])
        # Older synthetic fixtures have no commercial template ID. Their byte
        # pin is still verified, but real native orders must identify a master.
        if inputs.get("scope") != "SYNTHETIC_TEST_ONLY":
            _need(all(type(reference[key]) is str and reference[key] for key in ("asset_id", "version")),
                  "IMAGE_LOCK_TEMPLATE_REQUIRED", "SKU master identity missing")
            _need(template is not None, "IMAGE_LOCK_TEMPLATE_REQUIRED", "Original PC03 SKU template missing")
        if template is not None:
            _need(template["reference"] == reference and template["requested_context"] == body["work_order"],
                  "IMAGE_LOCK_TEMPLATE_MISMATCH", "SKU template differs from the original selection")
        return reference, None
    if template is None:
        _need("scene_plan" not in inputs.get("binding", {}), "IMAGE_LOCK_TEMPLATE_REQUIRED", "MAIN scene master missing")
        return None, None
    reference, source = template["reference"], template["evidence"]["source_ref"]
    _need(template["requested_context"] == body["work_order"] and reference["sha256"] == source["sha256"],
          "IMAGE_LOCK_TEMPLATE_MISMATCH", "Template differs from the original selection")
    scene_plan = inputs.get("binding", {}).get("scene_plan")
    if scene_plan is not None:
        _need(scene_plan["identity"] == identity.to_dict() and scene_plan["template_ref"] == reference,
              "IMAGE_LOCK_TEMPLATE_MISMATCH", "MAIN scene master differs from the original selection")
    return reference, source


def _selected_sku_style(call):
    if _identity(call).module != "SKU":
        return None, None
    body = call.manifest.read()
    style = (body["evidence"].get("visual") or {}).get("roles", {}).get("STYLE")
    inputs = call.frozen.read()["inputs"]
    if style is None:
        _need(inputs.get("scope") == "SYNTHETIC_TEST_ONLY", "IMAGE_LOCK_STYLE_REQUIRED", "Original SKU style reference missing")
        return None, None
    _need(style["reference"] == inputs.get("style_reference") and style["requested_context"] == body["work_order"],
          "IMAGE_LOCK_STYLE_MISMATCH", "SKU style differs from the original selection")
    return style["reference"], style["evidence"]["file_path"]


def _resource(snapshot, prefix, raw, pin, suffix):
    _need(type(raw) is bytes and 0 < len(raw) <= MAX_INPUT_BYTES and sha256(raw).hexdigest() == pin["sha256"],
          "IMAGE_LOCK_SOURCE_CHANGED", prefix)
    # Snapshot directory already carries the immutable call fingerprint.
    relative = prefix + suffix
    _publish(snapshot / relative, raw)
    return dict(pin, relative_path=relative)


def _resource_path(snapshot, item):
    relative = item["relative_path"]
    _need(type(relative) is str and Path(relative).name == relative and relative not in (".", ".."),
          "IMAGE_LOCK_PATH_INVALID", "Expected a relative snapshot filename")
    path = (snapshot / relative).resolve()
    _need(path.is_relative_to(snapshot.resolve()), "IMAGE_LOCK_PATH_INVALID", relative)
    return path


@dataclass(frozen=True, slots=True)
class LockedImageExecution:
    """The persisted execution record and original verified tool call."""

    run_directory: Path
    record_bytes: bytes
    call: ImageToolCall

    def read(self):
        record = strict_json(self.record_bytes)
        _need(record.get("record_sha256") == digest({key: value for key, value in record.items() if key != "record_sha256"}),
              "IMAGE_LOCK_RECORD_CHANGED", "Execution record digest differs")
        return record

    def invocation_arguments(self):
        """Recheck locked input bytes before providing the tool its local paths."""
        record = self.read()
        _need((self.run_directory / "execution.json").read_bytes() == self.record_bytes,
              "IMAGE_LOCK_RECORD_CHANGED", "On-disk execution record changed")
        return _checked_invocation(self.call, self.run_directory / ("snapshot-" + self.call.sha256), record)


def _checked_invocation(call, snapshot, record):
    value = call.read()
    identity = _identity(call)
    call.receipt_pins()
    _need(record["version"] == VERSION and record["status"] == "INPUTS_LOCKED"
          and record["identity"] == identity.to_dict() and record["call_sha256"] == call.sha256
          and record["receipt_identity"] == value["receipt_identity"]
          and record["content_binding_sha256"] == sha256(call.content_binding).hexdigest()
          and record["compiled_prompt_sha256"] == call.manifest.read()["requirements"]["compiled_prompt"]["sha256"]
          and record["production_authorized"] is False,
          "IMAGE_LOCK_RECORD_MISMATCH", "Execution record belongs to another Run or call")
    for name, raw in (("call.json", call.payload), ("native-request.json", call.frozen.payload),
                      ("constraint-manifest.json", call.manifest.payload), ("content-binding.json", call.content_binding)):
        _need((snapshot / name).read_bytes() == raw, "IMAGE_LOCK_SOURCE_CHANGED", name)
    refs = record["references"]
    expected = _expected_references(call, len(refs))
    _need([{key: ref[key] for key in ("asset_id", "sha256")} for ref in refs] == expected,
          "IMAGE_LOCK_REFERENCE_MISMATCH", "Locked reference identities or order differ")
    paths = []
    for ref in refs:
        path = _resource_path(snapshot, ref)
        _read_bytes(path, ref["sha256"], ref["asset_id"])
        paths.append(str(path))
    template_ref, _ = _selected_template(call)
    template = record["template"]
    _need((template is None and template_ref is None) or
          (template is not None and {key: template[key] for key in ("asset_id", "version", "sha256")} == template_ref),
          "IMAGE_LOCK_TEMPLATE_MISMATCH", "Locked master differs from native template")
    template_raw = None if template is None else _read_bytes(_resource_path(snapshot, template), template["sha256"], "template")
    style_ref, _ = _selected_sku_style(call)
    style = record["sku_style"]
    _need((style is None and style_ref is None) or
          (style is not None and {key: style[key] for key in ("asset_id", "version", "sha256")} == style_ref),
          "IMAGE_LOCK_STYLE_MISMATCH", "Locked style differs from original SKU reference")
    if style is not None:
        _read_bytes(_resource_path(snapshot, style), style["sha256"], "SKU style reference")
    if identity.module == "SKU":
        photo = record["sku_photo"]
        _need(photo["sha256"] == value["arguments"]["photo_sha256"], "IMAGE_LOCK_SOURCE_CHANGED", "SKU photo differs")
        raw_photo = _read_bytes(_resource_path(snapshot, photo), photo["sha256"], "SKU photo")
        return dict(template_bytes=template_raw, photo_bytes=raw_photo)
    _need(record["sku_photo"] is None, "IMAGE_LOCK_RECORD_MISMATCH", "Unexpected SKU input")
    return dict(value["arguments"], referenced_image_paths=paths)


def load_locked_image_execution(*, work_root, identity, call_sha256):
    """Reopen a previously locked Run from exact, independently supplied call identity."""
    _need(type(identity) is TaskIdentity and type(call_sha256) is str and re.fullmatch(r"[0-9a-f]{64}", call_sha256),
          "IMAGE_LOCK_IDENTITY_REQUIRED", "Expected TaskIdentity and exact call SHA256")
    root = _run_root(work_root, identity)
    raw = (root / "execution.json").read_bytes()
    record = strict_json(raw)
    _need(record.get("record_sha256") == digest({key: value for key, value in record.items() if key != "record_sha256"})
          and record.get("identity") == identity.to_dict() and record.get("call_sha256") == call_sha256,
          "IMAGE_LOCK_CONFLICT", "Run is already locked to another call or record changed")
    snapshot = root / ("snapshot-" + call_sha256)
    payload = (snapshot / "call.json").read_bytes()
    receipt = record["receipt_identity"]
    native = FrozenTask((snapshot / "native-request.json").read_bytes(), receipt["frozen_sha256"])
    manifest = WorkOrderConstraintManifest((snapshot / "constraint-manifest.json").read_bytes(), receipt["constraint_manifest"]["sha256"])
    template, photo = None, None
    if identity.module == "SKU":
        template = _read_bytes(_resource_path(snapshot, record["template"]), record["template"]["sha256"], "SKU template")
        photo = _read_bytes(_resource_path(snapshot, record["sku_photo"]), record["sku_photo"]["sha256"], "SKU photo")
    call = ImageToolCall(payload, call_sha256, native, manifest, (snapshot / "content-binding.json").read_bytes(), template, photo)
    locked = LockedImageExecution(root, raw, call)
    locked.invocation_arguments()
    return locked


def lock_image_tool_execution(call, *, work_root, template_reader=None):
    """Publish one immutable input record per Run, safe to retry concurrently.

    For MAIN/CAROUSEL masters, pass the existing configured asset reader when
    a template was selected by PC03. Its logical source and SHA are already
    pinned in the manifest; the reader does not choose a new template.
    """
    _need(type(call) is ImageToolCall, "IMAGE_LOCK_CALL_REQUIRED", "Expected an original tool call")
    identity = _identity(call)
    call.receipt_pins()
    root = _run_root(work_root, identity)
    if (root / "execution.json").exists():
        return load_locked_image_execution(work_root=work_root, identity=identity, call_sha256=call.sha256)
    snapshot = root / ("snapshot-" + call.sha256)
    snapshot.mkdir(parents=True, exist_ok=True)
    value = call.read()
    refs, template, sku_photo, sku_style = [], None, None, None
    paths = value["arguments"].get("referenced_image_paths", [])
    expected = _expected_references(call, len(paths))
    for index, (path, pin) in enumerate(zip(paths, expected, strict=True)):
        suffix = Path(path).suffix.lower()
        _need(suffix in _IMAGE_EXTENSIONS, "IMAGE_LOCK_SOURCE_INVALID", "Unsupported image reference")
        refs.append(_resource(snapshot, f"reference-{index + 1}", _read_bytes(path, pin["sha256"], pin["asset_id"]), pin, suffix))
    template_ref, source = _selected_template(call)
    if template_ref is not None:
        if identity.module == "SKU":
            raw_template = call.template_bytes
        else:
            _need(template_reader is not None and callable(getattr(template_reader, "read_template_bytes", None)),
                  "IMAGE_LOCK_TEMPLATE_READER_REQUIRED", "Use the configured template library reader")
            raw_template = template_reader.read_template_bytes(dict(root=source["root"], relative_path=source["relative_path"]),
                expected_sha256=template_ref["sha256"], max_bytes=MAX_INPUT_BYTES)["bytes"]
        template = _resource(snapshot, "template", raw_template, template_ref, ".svg")
    if identity.module == "SKU":
        sku_photo = _resource(snapshot, "sku-photo", call.photo_bytes, dict(sha256=value["arguments"]["photo_sha256"]), ".bin")
        style_ref, style_path = _selected_sku_style(call)
        if style_ref is not None:
            suffix = Path(style_path).suffix.lower()
            _need(suffix in _IMAGE_EXTENSIONS, "IMAGE_LOCK_SOURCE_INVALID", "Unsupported SKU style reference")
            sku_style = _resource(snapshot, "sku-style", _read_bytes(style_path, style_ref["sha256"], "SKU style"), style_ref, suffix)
    compiled = call.manifest.read()["requirements"]["compiled_prompt"]
    record = dict(version=VERSION, status="INPUTS_LOCKED", identity=identity.to_dict(), call_sha256=call.sha256,
                  receipt_identity=value["receipt_identity"], content_binding_sha256=sha256(call.content_binding).hexdigest(),
                  compiled_prompt_sha256=compiled["sha256"], references=refs, template=template, sku_photo=sku_photo, sku_style=sku_style,
                  production_authorized=False)
    for name, raw in (("call.json", call.payload), ("native-request.json", call.frozen.payload),
                      ("constraint-manifest.json", call.manifest.payload), ("content-binding.json", call.content_binding)):
        _publish(snapshot / name, raw)
    _publish(root / "execution.json", canonical(dict(record, record_sha256=digest(record))))
    return load_locked_image_execution(work_root=work_root, identity=identity, call_sha256=call.sha256)
