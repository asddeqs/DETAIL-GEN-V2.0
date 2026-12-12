"""P03 R02 offline composition boundary. No render grant, browser or production state.

Run only in a clean interpreter bound to the pinned C03 composer modules.
Source: G0.2 TaskIdentity + G1-03-R01 CAR templates + R11.6 runtime.
"""
from base64 import b64encode
from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from hashlib import sha256
from io import BytesIO
import importlib.util
import json
import os
from pathlib import Path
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
class _BatchOwner:
    product_id: str
    module_id: str
    task_id: str
    run_id: str
    plan_id: str | None
    template_id: str
    template_sha256: str
    output_path: Path
    output_filename: str
    output_order: int

    @property
    def identity(self):
        # TaskIdentity has a writable instance dictionary. Never share it.
        return TaskIdentity(self.product_id, self.task_id, self.run_id,
                            self.module_id, self.template_id)


@dataclass(frozen=True, slots=True)
class OfflineResult(_BatchOwner):
    svg_sha256: str | None
    failure: Exception | None
    cleanup_error: Exception | None
    identity_error: Exception | None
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


def _carousel_binding(item, expected, asset):
    from ecommerce_visual.adapters.legacy.main.c03_browser_render import RenderBinding, _photo_alpha

    # The independent input bytes, never the composed SVG or a screenshot.
    with Image.open(BytesIO(asset)) as image:
        depth = asset[24] if image.format == "PNG" else 8
        alpha = _photo_alpha(image, (item.output_width, item.output_height), depth)
    return RenderBinding(item.module_id, item.template_id, item.template_sha256,
                         item.node_id, SVG[1:-1], alpha, item.asset_sha256, item.asset_mime,
                         item.asset_role, item.task_id, item.run_id, expected.sha256)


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


def _snapshot(value):
    """Detach record fields, sharing only immutable primitives (including SVG bytes)."""
    if type(value) in (bytes, str, float, int, bool, type(None)):
        return type(value), value
    if type(value) is tuple:
        return tuple(_snapshot(v) for v in value)
    require(is_dataclass(value) and value.__dataclass_params__.frozen,
            "RESULT_NOT_IMMUTABLE", "unsupported record")
    return type(value), tuple(_snapshot(getattr(value, f.name)) for f in fields(value))


def compose_offline(item, expected, asset, *, template_root, font_root, output_root):
    """Only requests enter. The returned offline data grants no right to render."""
    require(type(item) is RenderInput and type(expected) is FrozenTask
            and type(expected.payload) is bytes and type(expected.sha256) is str,
            "TASK_BINDING_INVALID", "expected frozen request")
    # Re-read a detached copy of the host plan, not a caller-provided read method.
    plan = FrozenTask(expected.payload, expected.sha256)
    _check_plan(item, plan, output_root, asset)
    task = TaskIdentity(**plan.read()["identity"])
    factory, code = _verify_composer()
    from api import CompositionResult, RenderProfile
    from ecommerce_visual.adapters.legacy.main import c03_browser_render as render

    raw, photo_id, texts, factory_args = _prepare_inputs(item, plan, template_root, font_root)
    binding = _carousel_binding(item, plan, asset)
    profile = RenderProfile(**render._PROFILE)
    compose = factory(**factory_args)
    require(type(compose) is FunctionType and compose.__code__ == code
            and compose.__globals__ is factory.__globals__,
            "COMPOSER_CALLABLE_MISMATCH", "compose")

    # No registry or callback in the decision path. Only the return value of
    # this invocation can reach the checks below. Snapshots detect mutation only.
    result = compose(photo_id, image_bytes=asset, image_sha256=item.asset_sha256,
                     text_by_identity=texts)
    require(type(result) is CompositionResult, "COMPOSITION_MISMATCH", item.template_id)
    before = _snapshot(result)
    dom, resources = render._bound_dom_resources(result, profile, binding, task, plan, raw)
    require(result.photo_identity == photo_id and result.image_sha256 == item.asset_sha256
            and digest(result.svg_bytes) == result.svg_sha256, "COMPOSITION_MISMATCH", item.template_id)
    live = ET.fromstring(result.svg_bytes)
    bound = _node(live, item.node_id, "image")
    require(bound.get("href") == item.original_href and bound.get("data-role") == item.asset_role,
            "PHOTO_HREF_MISMATCH", item.template_id)
    for row in item.text_binding:
        require(_node(live, row.node_id, "text").text == row.text,
                "TEXT_MISMATCH", row.node_id)
    render._expected_alpha(result, profile, dom, resources, binding=binding)
    require(_snapshot(result) == before, "SYNTHESIS_RESULT_CHANGED", "modified during validation")
    require(item.freeze() == plan == expected, "PLAN_MISMATCH", "request changed during composition")
    return result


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
    # Capture every slot before the first callback. No mutable plan or identity
    # from the caller is retained as the authority for composition or receipts.
    slots = []
    for order, item in enumerate(batch, 1):
        ident = TaskIdentity(**vars(item.identity))
        target = output_for(output_root, ident)
        pin = template_pin(ident.slot).expected_sha256
        plan = error = None
        try:
            source = plans[ident.slot]
            require(type(source) is FrozenTask and type(source.payload) is bytes
                    and type(source.sha256) is str, "TASK_BINDING_INVALID", ident.slot)
            frozen = FrozenTask(source.payload, source.sha256)
            data = frozen.read()
            require(data["identity"] == vars(ident), "TASK_BINDING_INVALID", ident.slot)
            inputs = data["inputs"]
            require(inputs["template_id"] == ident.slot and inputs["template_sha256"] == pin
                    and inputs["output_path"] == str(target) and item.freeze() == frozen,
                    "PLAN_MISMATCH", ident.slot)
            ident = TaskIdentity(**data["identity"])
            plan = frozen
        except Exception as exc:
            # Preserve per-slot failures, without claiming an unverified plan.
            error = exc
        owner = _BatchOwner(ident.product_id, ident.module, ident.task_id, ident.run_id,
                            plan.sha256 if plan else None, ident.slot, pin, target, target.name, order)
        slots.append((owner, plan, error))

    def verify(owner, plan, observer, observed=None, before=None, *, reserved=True):
        index = owner.output_order - 1
        item = batch[index]
        slot = owner.template_id
        identity = owner.identity
        if isinstance(items, (list, tuple)):
            require(len(items) == len(batch) and items[index] is item, "ORDER_INVALID", slot)
        current = plans[slot]
        require(type(current) is FrozenTask and current == plan
                and type(item.identity) is TaskIdentity and vars(item.identity) == vars(identity)
                and item.freeze() == plan, "BATCH_IDENTITY_CHANGED", slot)
        require(observer is None or vars(observer) == vars(identity),
                "OBSERVER_IDENTITY_CHANGED", slot)
        target = output_for(output_root, identity)
        require(str(target) == str(owner.output_path) == str(item.output_path)
                and target.name == owner.output_filename and not os.path.lexists(target)
                and target.parent.resolve() == target.parent
                and (not reserved or target.parent.is_dir()), "OUTPUT_MISMATCH", slot)
        if observed is not None:
            require(_snapshot(observed) == before, "SYNTHESIS_RESULT_CHANGED", slot)

    pending = []
    for owner, plan, failure in slots:
        item = batch[owner.output_order - 1]
        observer = lease = observed = before = None
        cleanup_error = identity_error = svg_sha = None
        if plan is not None:
            try:
                verify(owner, plan, None, reserved=False)
                # Exclusive run directory also rejects replay across process restarts.
                owner.output_path.parent.mkdir()
                asset = assets[owner.template_id]
                if probe is not None:
                    observer = owner.identity
                    lease = probe(observer)
                    require(lease is not None, "OBSERVER_INVALID", owner.template_id)
                    verify(owner, plan, observer)
                result = compose_offline(item, FrozenTask(plan.payload, plan.sha256), asset,
                                         template_root=template_root, font_root=font_root,
                                         output_root=output_root)
                # Only the verified composition supplies the digest. No callback
                # supplies a result, plan, output path or success flag.
                svg_sha = result.svg_sha256
                if lease is not None:
                    before = _snapshot(result)
                    observed = deepcopy(result)
                    lease.check(observed)
                del result
            except Exception as exc:
                failure = exc
            finally:
                # A later cleanup must not erase an earlier mismatch or exception.
                try:
                    verify(owner, plan, observer, observed, before)
                except Exception as exc:
                    identity_error = exc
                if lease is not None:
                    try:
                        lease.close()
                    except Exception as exc:
                        cleanup_error = exc
                try:
                    verify(owner, plan, observer, observed, before)
                except Exception as exc:
                    if identity_error is None:
                        identity_error = exc
                del lease, observed, before
        pending.append((observer, svg_sha, failure, cleanup_error, identity_error))

    # A later observer may still hold a reference to an earlier slot.
    results = []
    for (owner, plan, _), state in zip(slots, pending, strict=True):
        observer, svg_sha, failure, cleanup_error, identity_error = state
        if plan is not None:
            try:
                verify(owner, plan, observer)
            except Exception as exc:
                if identity_error is None:
                    identity_error = exc
        if failure is None:
            failure = identity_error
        if failure is not None or cleanup_error is not None:
            svg_sha = None
        results.append(OfflineResult(**asdict(owner), svg_sha256=svg_sha, failure=failure,
                                     cleanup_error=cleanup_error, identity_error=identity_error))
    return tuple(results)
