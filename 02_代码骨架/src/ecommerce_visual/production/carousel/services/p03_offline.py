"""P03 R02 offline composition boundary. No render grant, browser or production state.

Run only in a clean interpreter bound to the pinned C03 composer modules.
Source: G0.2 TaskIdentity + G1-03-R01 CAR templates + R11.6 runtime.
"""
from base64 import b64encode
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from hashlib import sha256
from io import BytesIO
import importlib.util
import json
import os
from pathlib import Path
from threading import local
from types import CodeType, FunctionType
import xml.etree.ElementTree as ET

from PIL import Image

from ecommerce_visual.adapters.legacy.main.source_pins import SOURCE_PINS
from ecommerce_visual.production.candidates.mcs_identity import (
    FrozenTask, TaskError, TaskIdentity, freeze_candidate, validate_batch,
)

SLOTS = ("CAR-01", "CAR-02", "CAR-03", "CAR-04")
SVG = "{http://www.w3.org/2000/svg}"


def require(condition, code, detail):
    if not condition:
        raise TaskError(code, detail)


def digest(data):
    return sha256(data).hexdigest()


def template_pin(slot):
    require(slot in SLOTS, "SLOT_INVALID", "CAR-01 through CAR-04 only")
    return next(p for p in SOURCE_PINS if p.asset_id == "svg:" + slot)


@dataclass(frozen=True, slots=True)
class TextBinding:
    node_id: str
    text: str
    weight: int
    font_sha256: str


@dataclass(frozen=True, slots=True)
class RenderInput:
    """Immutable per-call envelope. Identity supplies module, product, task and run."""
    identity: TaskIdentity
    template_id: str
    template_sha256: str
    asset_id: str
    asset_sha256: str
    asset_mime: str
    asset_role: str
    node_id: str
    original_href: str = field(repr=False)
    text_binding: tuple[TextBinding, ...]
    output_path: Path
    output_width: int = 800
    output_height: int = 800
    output_format: str = "PNG"

    @property
    def module_id(self):
        return self.identity.module

    @property
    def task_id(self):
        return self.identity.task_id

    @property
    def run_id(self):
        return self.identity.run_id

    def freeze(self):
        # Keep the exact URI in memory. Only its UTF-8 digest enters the snapshot.
        fields = asdict(self)
        fields.pop("identity")
        fields["output_path"] = str(self.output_path)
        fields["href_sha256"] = digest(fields.pop("original_href").encode())
        fields["scope"] = "OFFLINE_ONLY"
        return freeze_candidate(self.identity, fields)


@dataclass(frozen=True, slots=True)
class OfflineResult:
    identity: TaskIdentity
    output_path: Path
    svg_sha256: str | None
    failure: Exception | None
    cleanup_error: Exception | None
    render_status: str = field(default="NOT_RUN", init=False)


def output_for(root, identity):
    require(type(identity) is TaskIdentity and identity.module == "CAROUSEL"
            and identity.slot in SLOTS, "TASK_SLOT_INVALID", "CAROUSEL required")
    require(root.is_absolute() and root.is_dir(), "OUTPUT_ROOT_INVALID", "absolute offline root")
    # Task and Run strings never become filesystem components.
    return (root / "CAROUSEL" / digest(identity.run_id.encode())
            / (identity.slot + "_" + digest(identity.task_id.encode()) + ".png"))


def _check_plan(item, expected, root, asset):
    ident = item.identity
    target = output_for(root, ident)
    require(type(expected) is FrozenTask and expected.read()["identity"] == ident.to_dict(),
            "TASK_BINDING_INVALID", "independent frozen identity")
    pin = template_pin(ident.slot)
    require(item.template_id == ident.slot and item.template_sha256 == pin.expected_sha256,
            "TEMPLATE_MISMATCH", ident.slot)
    require(str(item.output_path) == str(target) and type(item.output_width) is int
            and type(item.output_height) is int
            and (item.output_width, item.output_height, item.output_format) == (800, 800, "PNG"),
            "OUTPUT_MISMATCH", ident.slot)
    require(not os.path.lexists(target), "OUTPUT_EXISTS", ident.slot)
    prefix = "mg-" + ident.slot.lower()
    require(item.node_id == prefix + "-photo" and item.asset_role == "photography",
            "PHOTO_BINDING_INVALID", ident.slot)
    require(type(item.asset_id) is str and item.asset_id.strip()
            and type(asset) is bytes and digest(asset) == item.asset_sha256,
            "ASSET_MISMATCH", ident.slot)
    with Image.open(BytesIO(asset)) as image:
        require(item.asset_mime in ("image/png", "image/jpeg")
                and Image.MIME.get(image.format) == item.asset_mime, "MIME_MISMATCH", ident.slot)
        require(image.width == image.height, "PHOTO_ASPECT_INVALID", ident.slot)
    require(item.original_href == "data:" + item.asset_mime + ";base64," + b64encode(asset).decode("ascii"),
            "PHOTO_HREF_MISMATCH", ident.slot)
    require(type(item.text_binding) is tuple and len(item.text_binding) == 2,
            "TEXT_BINDING_INVALID", ident.slot)
    for row, suffix, weight, font in zip(item.text_binding, ("-headline", "-subline"),
                                         (700, 400), ("font:bold", "font:regular"), strict=True):
        require(type(row) is TextBinding and row.node_id == prefix + suffix
                and row.weight == weight and type(row.text) is str and row.text.strip()
                and row.font_sha256 == next(p.expected_sha256 for p in SOURCE_PINS if p.asset_id == font),
                "TEXT_BINDING_INVALID", ident.slot)
    require(item.freeze() == expected, "PLAN_MISMATCH", "input differs from independent plan")


def _node(tree, name, tag):
    nodes = [e for e in tree.iter() if e.get("id") == name]
    require(len(nodes) == 1 and nodes[0].tag == SVG + tag, "NODE_MISMATCH", name)
    return nodes[0]


def _verify_composer():
    """Pin both the files and the live functions used by the synchronous composer."""
    entries = (("api", None), ("functions", "create_composer"),
               ("modules.template_io", "load_template"), ("modules.image_fill", "fill_image"),
               ("modules.text_fill", "fill_text"), ("modules.composition", "merge_branches"))
    base = None
    sources = {}
    for name, entry in entries:
        rel = name.replace(".", "/") + ".py"
        spec = importlib.util.find_spec(name)
        require(spec is not None and spec.origin, "COMPOSER_MISSING", rel)
        path = Path(spec.origin).resolve(strict=True)
        if base is None:
            base = path.parent
        pin = next(row for row in SOURCE_PINS if row.asset_id == "source:" + rel)
        data = path.read_bytes()
        require(path == base / rel and digest(data) == pin.expected_sha256,
                "COMPOSER_PIN_MISMATCH", rel)
        if entry:
            sources[name] = compile(data, str(path), "exec", dont_inherit=True)

    for name, entry in entries[1:]:
        module = importlib.import_module(name)
        actual = getattr(module, entry, None)
        code = next(c for c in sources[name].co_consts
                    if type(c) is CodeType and c.co_name == entry)
        require(type(actual) is FunctionType and actual.__globals__ is vars(module)
                and actual.__code__ == code and actual.__closure__ is None
                and actual.__defaults__ is None and actual.__kwdefaults__ is None,
                "COMPOSER_CALLABLE_MISMATCH", name + "." + entry)
        if name == "functions":
            factory = actual
            compose_code = next(c for c in code.co_consts
                                if type(c) is CodeType and c.co_name == "compose")
    return factory, compose_code


def _plan_fonts(plan, metadata):
    """Derive both font sources from the checked template and frozen P03 plan."""
    from api import FontBinding, FontBindingSource, FontSourceRef, TemplateIdentity
    from modules.text_fill import FONT_FILES

    snapshot = plan.read()
    task = TaskIdentity(**snapshot["identity"])
    inputs = snapshot["inputs"]
    pin = template_pin(task.slot)
    rows = inputs["text_binding"]
    require(task.module == "CAROUSEL" and inputs["scope"] == "OFFLINE_ONLY"
            and inputs["template_id"] == task.slot == metadata["slot"]
            and inputs["template_sha256"] == pin.expected_sha256
            and type(rows) is list and len(rows) == 2, "FONT_PLAN_INVALID", task.slot)
    bindings = {}
    for row, role, weight, asset_id in zip(rows, ("headline", "subline"), (700, 400),
                                            ("font:bold", "font:regular"), strict=True):
        node = "mg-" + task.slot.lower() + "-" + role
        filename, face, name, font_sha = FONT_FILES[weight]
        asset = next(p for p in SOURCE_PINS if p.asset_id == asset_id)
        require(row["node_id"] == node and type(row["weight"]) is int and row["weight"] == weight
                and type(row["text"]) is str and row["text"].strip()
                and asset.relative_path == filename
                and row["font_sha256"] == font_sha == asset.expected_sha256,
                "FONT_PLAN_INVALID", node)
        key = TemplateIdentity(metadata["logical_root"], pin.relative_path,
                               metadata["template_version"], pin.expected_sha256, node)
        # Canonical bytes, no literal copy or machine path. The plan SHA identifies
        # the entire frozen snapshot, including the product and output identity.
        claim = dict(module_id=task.module, task_id=task.task_id, run_id=task.run_id,
                     plan_id=plan.sha256, template_id=task.slot, template_sha256=pin.expected_sha256,
                     font_asset_id=asset_id, font_asset_sha256=font_sha, font_mime="font/ttf",
                     font_role=role, font_weight=weight, text_node_id=node,
                     text_binding_identity=digest(json.dumps(
                         [plan.sha256, node, row["text"]], separators=(",", ":")).encode("utf-8")))
        source = FontBindingSource("offline:" + asset_id + ":" + font_sha,
                                   "offline:p03-font:v1:" + json.dumps(
                                       claim, sort_keys=True, ensure_ascii=True, separators=(",", ":")))
        bindings[key] = FontBinding(
            name, FontSourceRef("DETAIL_FONT_ROOT", filename), font_sha,
            "HarmonyOS Sans SC", weight, face, 0, "Version 1.0", source)
    return bindings


def _carousel_binding(item, expected, asset, *, result=None):
    from ecommerce_visual.adapters.legacy.main.c03_browser_render import RenderBinding, _photo_alpha

    # The independent input bytes, never the composed SVG or a screenshot.
    with Image.open(BytesIO(asset)) as image:
        depth = asset[24] if image.format == "PNG" else 8
        alpha = _photo_alpha(image, (item.output_width, item.output_height), depth)
    return RenderBinding(item.module_id, item.template_id, item.template_sha256,
                         item.node_id, SVG[1:-1], alpha, item.asset_sha256, item.asset_mime,
                         item.asset_role, item.task_id, item.run_id, expected.sha256, bound_result=result)


def _prepare_inputs(item, expected, template_root, font_root):
    pin = template_pin(item.template_id)
    raw = (template_root / pin.relative_path).read_bytes()
    require(digest(raw) == pin.expected_sha256, "TEMPLATE_SHA_MISMATCH", item.template_id)
    tree = ET.fromstring(raw)
    meta = json.loads(tree.find(SVG + "metadata").text)
    require(tree.tag == SVG + "svg" and tree.get("viewBox") == "0 0 800 800"
            and meta["slot"] == item.template_id and meta["template_version"] == "G1-03-R01"
            and meta["status"] == "READY_FOR_REVIEW"
            and meta["content_status"] == "UNFILLED_NOT_FOR_PRODUCTION",
            "TEMPLATE_CONTEXT_INVALID", item.template_id)
    photo = _node(tree, item.node_id, "image")
    require(photo.get("data-role") == item.asset_role and
            tuple(photo.get(k) for k in ("x", "y", "width", "height", "preserveAspectRatio"))
            == ("0", "0", "800", "800", "xMidYMid meet"), "PHOTO_LAYOUT_INVALID", item.node_id)

    # The original top-level imports belong to the isolated composer interpreter.
    from api import TemplateIdentity

    def key(node):
        return TemplateIdentity(meta["logical_root"], pin.relative_path,
                                meta["template_version"], pin.expected_sha256, node)

    fonts = _plan_fonts(expected, meta)
    texts = {}
    for row in item.text_binding:
        _node(tree, row.node_id, "text")
        texts[key(row.node_id)] = row.text

    photo_id = key(item.node_id)
    return raw, photo_id, texts, dict(
        root_bindings={meta["logical_root"]: template_root, "DETAIL_FONT_ROOT": font_root},
        registered_identities=(photo_id, *texts), font_bindings=fonts,
        approved_text_by_identity=texts)


def _verify_output(item, expected, asset, raw, photo_id, result):
    require(result.photo_identity == photo_id and result.image_sha256 == item.asset_sha256
            and digest(result.svg_bytes) == result.svg_sha256, "COMPOSITION_MISMATCH", item.template_id)
    live = ET.fromstring(result.svg_bytes)
    bound = _node(live, item.node_id, "image")
    require(bound.get("href") == item.original_href and bound.get("data-role") == item.asset_role,
            "PHOTO_HREF_MISMATCH", item.template_id)
    for row in item.text_binding:
        require(_node(live, row.node_id, "text").text == row.text,
                "TEXT_MISMATCH", row.node_id)
    from api import RenderProfile
    from ecommerce_visual.adapters.legacy.main import c03_browser_render as render
    render.verify_render_input(result, RenderProfile(**render._PROFILE),
                               binding=_carousel_binding(item, expected, asset),
                               task=item.identity, plan=expected, template_bytes=raw)


def _snapshot(value):
    """Detach record fields, sharing only immutable primitives (including SVG bytes)."""
    if type(value) in (bytes, str, float, int, bool, type(None)):
        return type(value), value
    if type(value) is tuple:
        return tuple(_snapshot(v) for v in value)
    require(is_dataclass(value) and value.__dataclass_params__.frozen,
            "RESULT_NOT_IMMUTABLE", "unsupported record")
    return type(value), tuple(_snapshot(getattr(value, f.name)) for f in fields(value))


def _offline_boundary():
    # No caller-supplied registrar. Only the synchronous entry can establish this
    # thread's private, non-nestable scope. No receipt survives the return.
    current = local()
    pinned_factory = _verify_composer

    def check_result(result, task, plan):
        registration = getattr(current, "active", None)
        require(registration is not None, "SYNTHESIS_NOT_ACTIVE", "outside composition")
        original, identity, frozen, content = registration
        require(_snapshot(task) == identity and _snapshot(plan) == frozen,
                "SYNTHESIS_PLAN_MISMATCH", "wrong task or frozen plan")
        require(result is original, "FONT_RESULT_MISMATCH", "unregistered object")
        require(_snapshot(result) == content, "SYNTHESIS_RESULT_CHANGED", "changed after return")

    def compose_offline(item, expected, asset, *, template_root, font_root, output_root):
        """Compose and validate inside one call. Returned data carries no authority."""
        require(not hasattr(current, "active"), "SYNTHESIS_ALREADY_ACTIVE", "nested check")
        require(type(item) is RenderInput, "TASK_BINDING_INVALID", "expected RenderInput")
        _check_plan(item, expected, output_root, asset)
        identity, frozen = _snapshot(item.identity), _snapshot(expected)
        factory, code = pinned_factory()
        from api import CompositionResult
        raw, photo_id, texts, factory_args = _prepare_inputs(item, expected, template_root, font_root)
        compose = factory(**factory_args)
        require(type(compose) is FunctionType and compose.__code__ == code
                and compose.__globals__ is factory.__globals__,
                "COMPOSER_CALLABLE_MISMATCH", "compose")
        result = compose(photo_id, image_bytes=asset, image_sha256=item.asset_sha256,
                         text_by_identity=texts)
        require(type(result) is CompositionResult, "COMPOSITION_MISMATCH", item.template_id)
        current.active = result, identity, frozen, _snapshot(result)
        try:
            _verify_output(item, expected, asset, raw, photo_id, result)
            check_result(result, item.identity, expected)
            return result
        finally:
            if hasattr(current, "active"):
                del current.active

    return compose_offline, check_result


compose_offline, _check_registered_result = _offline_boundary()


def prepare_offline_batch(items, plans, assets, *, product_id, output_root,
                          template_root, font_root, probe=None):
    """One slot or an ordered four-slot group. Optional offline probe cannot certify output."""
    batch = tuple(items)
    ids = tuple(x.identity for x in batch)
    validate_batch(ids)
    require(len(ids) in (1, 4) and all(x.product_id == product_id and x.module == "CAROUSEL"
                                       for x in ids), "BATCH_INVALID", "module/product/count")
    require(len(ids) == 1 or tuple(x.slot for x in ids) == SLOTS,
            "ORDER_INVALID", "CAR-01 through CAR-04 in order")
    namespace = output_root / "CAROUSEL"
    require(output_root.is_absolute() and output_root.resolve(strict=True) == output_root
            and not namespace.is_symlink() and not os.path.isjunction(namespace),
            "OUTPUT_ROOT_INVALID", "dedicated local offline root")
    namespace.mkdir(exist_ok=True)
    results = []
    for item in batch:
        identity = item.identity
        target = output_for(output_root, identity)
        failure = cleanup_error = svg_sha = None
        lease = result = None
        try:
            expected = plans[identity.slot]
            require(expected.read()["identity"] == identity.to_dict(),
                    "TASK_BINDING_INVALID", identity.slot)
            # Exclusive run directory also rejects replay across process restarts.
            target.parent.mkdir()
            asset = assets[identity.slot]
            result = compose_offline(item, expected, asset, template_root=template_root,
                                     font_root=font_root, output_root=output_root)
            svg_sha = result.svg_sha256
            if probe is not None:
                lease = probe(identity)
                lease.check(result)
        except Exception as exc:
            failure = exc
        finally:
            if lease is not None:
                try:
                    lease.close()
                except Exception as exc:
                    cleanup_error = exc
            del lease, result
        results.append(OfflineResult(identity, target, svg_sha, failure, cleanup_error))
    return tuple(results)
