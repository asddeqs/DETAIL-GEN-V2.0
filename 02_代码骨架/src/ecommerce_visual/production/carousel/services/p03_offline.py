"""P03 offline composition and separately authorized CAROUSEL technical batches.

Run only in a clean interpreter bound to the pinned C03 composer modules.
Source: G0.2 TaskIdentity + G1-03-R01 CAR templates + R11.6 runtime.
"""
from base64 import b64decode, b64encode
from datetime import datetime, timezone
from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from hashlib import sha256
from io import BytesIO
import importlib.util
import json
import os
import sys
import time
from pathlib import Path
from types import CodeType, FunctionType
import xml.etree.ElementTree as ET

from PIL import Image

from ecommerce_visual.adapters.legacy.main.source_pins import SOURCE_PINS
from ecommerce_visual.production.candidates import main_c03 as c03
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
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


def _carousel_binding(item, expected, asset, *, renderer=None):
    if renderer is None:
        from ecommerce_visual.adapters.legacy.main import c03_browser_render as renderer

    # The independent input bytes, never the composed SVG or a screenshot.
    with Image.open(BytesIO(asset)) as image:
        depth = asset[24] if image.format == "PNG" else 8
        alpha = renderer._photo_alpha(image, (item.output_width, item.output_height), depth)
    return renderer.RenderBinding(item.module_id, item.template_id, item.template_sha256,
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
    return _compose_checked(item, expected, asset, template_root, font_root, output_root)


def _compose_checked(item, expected, asset, template_root, font_root, output_root, *, worker=False):
    require(type(item) is RenderInput and type(expected) is FrozenTask
            and type(expected.payload) is bytes and type(expected.sha256) is str,
            "TASK_BINDING_INVALID", "expected frozen request")
    # Re-read a detached copy of the host plan, not a caller-provided read method.
    plan = FrozenTask(expected.payload, expected.sha256)
    _check_plan(item, plan, output_root, asset)
    task = TaskIdentity(**plan.read()["identity"])
    factory, code = _verify_composer()
    from api import CompositionResult, RenderProfile
    if worker:
        from modules import browser_render as render
    else:
        from ecommerce_visual.adapters.legacy.main import c03_browser_render as render

    raw, photo_id, texts, factory_args = _prepare_inputs(item, plan, template_root, font_root)
    binding = _carousel_binding(item, plan, asset, renderer=render)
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
    if worker:
        dom, prepared = render._bound_dom_resources(result, profile, binding, task, plan, raw,
                                                     for_worker=True)
        resources = prepared[1]
    else:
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
    if worker:
        return result, binding, prepared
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


# R04. The offline plan is an input snapshot, never permission to execute.
# Only the controlled host supplies the externally approved grant pin.
_APP_ROOT = Path(__file__).resolve().parents[4]
_APP_FILES = (
    "production/carousel/services/p03_offline.py",
    "production/candidates/mcs_identity.py",
    "production/candidates/main_c03.py",
    "production/candidates/main_edge61_state.py",
    "production/candidates/main_edge61_contract.py",
    "production/candidates/main_edge61_bridge.py",
    "production/candidates/main_edge61_supervisor.py",
    "adapters/legacy/main/runtime_binding.py",
    "adapters/legacy/main/source_pins.py",
)


class CarouselRunStateStore(RunStateStore):
    """Independent enrollment. Reuse the existing journal, transactions and reconciliation."""
    _schema = "carousel-p03-run-state/1"

    @staticmethod
    def _task_identity(identity):
        require(type(identity) is TaskIdentity and identity.module == "CAROUSEL"
                and identity.slot in SLOTS, "STATE_IDENTITY_INVALID", "CAROUSEL only")
        return identity.to_dict()

    def _gate(self, connection, identity):
        ident = super()._gate(connection, identity)
        # A one-shot carousel grant never starts a prior Task or Run again.
        require(not connection.execute("SELECT 1 FROM runs WHERE task_id=? OR run_id=?",
                                       (identity.task_id, identity.run_id)).fetchone(),
                "CAROUSEL_REPLAY", identity.slot)
        return ident


def _app_pins():
    return {"ecommerce_visual/" + name: c03.sha(_APP_ROOT / "ecommerce_visual" / name)
            for name in _APP_FILES}


def _request_item(plan, asset):
    data = plan.read()
    args = dict(data["inputs"])
    require(args.pop("scope") == "OFFLINE_ONLY" and type(asset) is bytes
            and digest(asset) == args["asset_sha256"], "ASSET_MISMATCH", "frozen photo")
    href = "data:" + args["asset_mime"] + ";base64," + b64encode(asset).decode("ascii")
    require(args.pop("href_sha256") == digest(href.encode()), "PHOTO_HREF_MISMATCH", "URI")
    args["output_path"] = Path(args["output_path"])
    args["text_binding"] = tuple(TextBinding(**row) for row in args["text_binding"])
    item = RenderInput(TaskIdentity(**data["identity"]), original_href=href, **args)
    require(item.freeze() == plan, "PLAN_MISMATCH", "canonical P03 snapshot")
    return item


def _ownership(item, plan, order):
    require(type(order) is int and 1 <= order <= len(SLOTS), "ORDER_INVALID", "P03")
    return dict(module_id=item.module_id, product_id=item.identity.product_id,
                task_id=item.task_id, run_id=item.run_id, plan_id=plan.sha256,
                template_id=item.template_id, template_sha256=item.template_sha256,
                asset_id=item.asset_id, asset_sha256=item.asset_sha256,
                asset_mime=item.asset_mime, asset_role=item.asset_role,
                photo_node_id=item.node_id, photo_node_namespace=SVG[1:-1],
                output_path=str(item.output_path), output_filename=item.output_path.name,
                output_order=order)


def _authorize_carousel(request):
    # The same pins are checked at admission, inside the isolated worker and on return.
    grant = c03.pinned_json(request["grant_path"], request["grant_sha256"])
    context = request["context"]
    profile = c03.profile_values()
    pins = c03.source_pins(c03.sha(c03.RENDERER))
    app = _app_pins()
    require(request["application_pins"] == app and request["pins"] == pins
            and c03.canonical(request["profile"]) == c03.canonical(profile),
            "SOURCE_SHA_MISMATCH", "application, runtime or profile")
    expected = dict(schema="carousel-p03-technical/1", scope="ONE_CAROUSEL_TECHNICAL_OUTPUT",
                    approved=True, allow_browser=True, allow_png=True, allow_production=False,
                    max_runs=1, max_retries=0, identity=request["identity"],
                    ownership=request["ownership"], context=context, source_pins=pins,
                    application_pins=app, profile_sha256=digest(c03.canonical(profile)))
    require(c03.canonical({k: grant.get(k) for k in expected}) == c03.canonical(expected)
            and grant["identity"]["module"] == "CAROUSEL", "CAROUSEL_NOT_AUTHORIZED", "scope")
    start, end = (datetime.fromisoformat(grant[k]) for k in ("not_before", "expires_at"))
    require(start.tzinfo is not None and end.tzinfo is not None
            and start <= datetime.now(timezone.utc) < end and 0 < (end-start).total_seconds() <= 1800,
            "CAROUSEL_NOT_AUTHORIZED", "single run window")
    review = grant["independent_review"]
    decision = c03.pinned_json(review["path"], review["sha256"])
    commit = grant["code_commit"]
    require(type(commit) is str and len(commit) == 40 and all(c in "0123456789abcdef" for c in commit)
            and decision.get("decision") == "REVIEW_PASS" and decision.get("module_id") == "CAROUSEL"
            and decision.get("code_commit") == commit and decision.get("application_pins") == app
            and decision.get("source_pins") == pins, "INDEPENDENT_REVIEW_REQUIRED", "R04")
    ref = grant["technical_asset_approval"]
    approval = c03.pinned_json(ref["path"], ref["sha256"])
    require(approval.get("technical_only") is True and approval.get("approved") is True
            and approval.get("ownership") == request["ownership"]
            and approval.get("plan") == request["plan"]
            and approval.get("font_pins") == context["font_pins"],
            "CAROUSEL_ASSETS_UNAPPROVED", "exact plan, fonts, texts and photo")
    require(grant["state_store_id"] == context["state_store_id"]
            and grant["state_anchor_sha256"] == context["state_anchor_sha256"]
            and c03.sha(context["python"]) == context["interpreter_sha256"]
            and c03.sha(context["lock"]) == context["lock_sha256"],
            "CAROUSEL_RUNTIME_CHANGED", "state or environment")
    return grant


def _check_carousel_disk(render, target, expected_sha, alpha, temp, deadline):
    # Reapply the existing decoder, RGB/RGBA, exact alpha and bounded IDAT tests
    # to the saved bytes. The supervisor's original worker deadline still applies.
    def check():
        if time.monotonic() >= deadline:
            raise TimeoutError("carousel.disk")

    check()
    data = c03.read_file(target)
    require(digest(data) == expected_sha, "OUTPUT_SHA_MISMATCH", target.name)
    render._check_screenshot(data, render._DocumentTrace(), temp, expected_alpha=alpha,
                             capture_sha256=expected_sha, check=check)
    check()


def _worker_carousel(request):
    """Invoked only by the C03 worker. No supplied composition or result handle."""
    import asyncio
    from api import RenderProfile, RenderedPngResult
    from modules import browser_render as render
    from modules.png_output import save_rendered_png

    context = request["context"]
    owner = request["ownership"]
    grant = _authorize_carousel(request)
    require(Path(render.__file__).resolve() == Path(context["runtime_root"]) / "modules/browser_render.py"
            and Path(sys.executable).resolve() == Path(context["python"]).resolve()
            and Path(request["temp_root"]) == Path(os.environ["MAIN_C03_TEMP_ROOT"]),
            "APPLICATION_ORIGIN_MISMATCH", "worker runtime")
    plan = FrozenTask(c03.canonical(request["plan"]), owner["plan_id"])
    asset = b64decode(request["image"], validate=True)
    item = _request_item(plan, asset)
    require(request["identity"] == item.identity.to_dict()
            and _ownership(item, plan, owner["output_order"]) == owner
            and request["temp_root"] == context["temp_root"]
            and request["state_attempt_id"], "TASK_BINDING_INVALID", "worker")
    store = CarouselRunStateStore(context["state_path"], anchor_path=context["anchor_path"],
                                  expected_anchor_sha256=context["state_anchor_sha256"])
    store.bind_runtime_grant(grant)
    running = store.read(item.identity)
    payload = {k: v for k, v in request.items()
               if k not in ("state_attempt_id", "worker_deadline", "request_sha256")}
    require(running and running["state"] == "RUNNING" and running["attempt"] == request["state_attempt_id"]
            and running["target"] == str(item.output_path)
            and running["request_sha"] == digest(c03.canonical(payload)),
            "STATE_IDENTITY_INVALID", "unreserved carousel request")
    profile = RenderProfile(**request["profile"])
    target = item.output_path
    c03._local(target)
    result, binding, prepared = _compose_checked(
        item, plan, asset, Path(context["template_root"]), Path(context["font_root"]),
        Path(context["output_root"]), worker=True)
    require(result.svg_sha256 == context["svg_sha256"], "SVG_SHA_MISMATCH", item.template_id)
    _authorize_carousel(request)
    rendered = asyncio.run(render._render(result, profile, *prepared, carousel_binding=binding))
    require(type(rendered) is RenderedPngResult and rendered.composition is result
            and rendered.profile == profile and rendered.render_checks_verified is True
            and rendered.visual_approved is False and result.render_verified is False
            and type(rendered.png_bytes) is bytes and digest(rendered.png_bytes) == rendered.png_sha256
            and (rendered.width, rendered.height) == (800, 800),
            "RENDER_HANDOFF_MISMATCH", item.template_id)
    _authorize_carousel(request)
    c03._local(target)
    require(not os.path.lexists(target), "OUTPUT_EXISTS", target.name)
    saved = save_rendered_png(rendered, output_root=target.parent, filename=target.name)
    require(saved.target_path == str(target) and saved.render_result is rendered
            and saved.disk_sha256 == saved.memory_sha256 == rendered.png_sha256,
            "OUTPUT_SHA_MISMATCH", target.name)
    _check_carousel_disk(render, target, rendered.png_sha256, binding.expected_alpha,
                         Path(request["temp_root"]), request["worker_deadline"])
    return saved, owner


def _dispatch(request, store):
    """One identity, one existing Job and one durable transaction. No retries."""
    ctx = request["context"]
    task = TaskIdentity(**request["identity"])
    owner = request["ownership"]
    target = c03._local(owner["output_path"])
    root, temp = Path(ctx["runtime_root"]), Path(ctx["temp_root"])
    grant = _authorize_carousel(request)
    store.bind_runtime_grant(grant)
    store.check_available(task)
    c03.prepare_runtime(ctx["original_root"], root, renderer_sha256=request["pins"]["modules/browser_render.py"])
    profile = request["profile"]
    binding = c03.RuntimeBinding(str(root), ctx["python"], tuple(request["pins"].items()),
                                 ctx["interpreter_sha256"], profile["browser_executable"],
                                 profile["browser_sha256"], json.dumps(profile),
                                 request["grant_path"], "P03-C03")
    request["environment"] = binding.verify()["environment"]
    request_hash = digest(c03.canonical(request))

    def operation(ticket):
        _authorize_carousel(request)
        c03.verify_runtime(root, request["pins"])
        c03._local(target)
        # Never use a directory previously reserved by an offline batch.
        target.parent.mkdir()
        temp.mkdir(mode=0o700)
        info = temp.stat()
        owned = (info.st_dev, info.st_ino)
        require(all(owned), "C03_TEMP_ID_UNAVAILABLE", task.slot)
        request["state_attempt_id"] = ticket["attempt"]
        command = [ctx["python"], "-I", "-B", "-c", c03.WORKER, str(root), str(_APP_ROOT),
                   digest(c03.canonical(request["application_pins"]))]
        request["worker_deadline"] = time.monotonic() + 90
        request["request_sha256"] = digest(c03.canonical(request))
        execution = c03.run_worker(command, request, cwd=root, timeout=90, cleanup_timeout=5,
                                   observation=None, audit_sink=lambda a: store.record_job_audit(ticket, a))

        def validate(audit):
            reply = c03.read_worker_reply(execution.stdout, identity=task,
                                          request_sha256=request["request_sha256"])
            require(audit.get("cleanup_result") == "VERIFIED_EMPTY"
                    and audit.get("job_empty_verified") is True and audit.get("job_members") == []
                    and audit.get("worker_exit_verified") is True and audit.get("cleanup_errors") == []
                    and audit.get("cleanup_timed_out") is False
                    and audit.get("worker_budget_seconds") == 90
                    and audit.get("cleanup_budget_seconds") == 5
                    and 0 <= audit.get("cleanup_elapsed_seconds", 5) < 5
                    and audit.get("manual_reconciliation_required") is False,
                    "JOB_CLEANUP_UNVERIFIED", task.slot)
            require(c03.canonical(reply.get("carousel")) == c03.canonical(owner)
                    and reply.get("target_path") == str(target)
                    and reply.get("source_pins") == request["pins"]
                    and reply.get("environment") == request["environment"],
                    "RETURN_IDENTITY_MISMATCH", task.slot)
            evidence = c03.check_render_evidence(reply, profile)
            require(evidence["composition_svg_sha256"] == ctx["svg_sha256"]
                    and evidence["post_frame"].get("photo_sha256") == owner["asset_sha256"]
                    and set(evidence["font_resource_sha256s"]) ==
                    {ctx["font_pins"]["font:bold"], ctx["font_pins"]["font:regular"]}
                    and evidence["font_license_sha256"] == ctx["font_pins"]["font:license"],
                    "RESOURCE_IDENTITY_MISMATCH", task.slot)
            c03._local(target)
            png_sha = c03.verify_png(target, reply, profile)
            c03.verify_runtime(root, request["pins"])
            _authorize_carousel(request)
            require(c03.sha(profile["browser_executable"]) == profile["browser_sha256"],
                    "C03_ENVIRONMENT_CHANGED", task.slot)
            c03._remove_owned_temp(temp, owned)
            return dict(owner, svg_sha256=ctx["svg_sha256"], png_sha256=png_sha,
                        width=reply["width"], height=reply["height"], byte_count=reply["byte_count"],
                        integrity_status="VERIFIED", cleanup_status=audit["cleanup_result"],
                        supervision=audit, render_evidence=evidence, code_commit=grant["code_commit"],
                        grant_sha256=request["grant_sha256"], production_authorized=False)

        return c03._with_job_evidence(execution, target, validate)

    return c03._with_run_gate(store, task, request_hash, target, operation)


def run_carousel_batch(plans, assets, *, product_id, svg_sha256s, grants, state_store,
                       original_root, runtime_root, python, dependency_lock_path, template_root,
                       font_root, output_root, temp_root):
    """Owner-authorized technical batch. Supply a tuple of one or four frozen requests.

    Grants map each slot to an externally pinned (path, sha256). A fresh CAR-01
    repeat is a separate one-slot batch. Stop at the first failure.
    """
    require(type(state_store) is CarouselRunStateStore, "STATE_STORE_REQUIRED", "P03 enrollment")
    require(type(plans) is tuple and len(plans) in (1, 4) and all(
        type(x) is FrozenTask and type(x.payload) is bytes and type(x.sha256) is str for x in plans),
        "BATCH_INVALID", "one or four frozen plans")
    frozen = tuple(FrozenTask(x.payload, x.sha256) for x in plans)
    ids = tuple(TaskIdentity(**x.read()["identity"]) for x in frozen)
    validate_batch(ids)
    require(all(t.module == "CAROUSEL" and t.product_id == product_id and t.slot in SLOTS for t in ids)
            and (len(ids) == 1 or tuple(t.slot for t in ids) == SLOTS), "ORDER_INVALID", "P03")
    root, runtime, templates, fonts, temporary, original, interpreter, lock = map(c03._local, (
        output_root, runtime_root, template_root, font_root, temp_root, original_root, python,
        dependency_lock_path))
    require(root.is_dir() and temporary.is_dir() and root.resolve() == root,
            "OUTPUT_ROOT_INVALID", "dedicated local roots")
    protected = (state_store.path.parent, state_store.anchor_path.parent, original,
                 templates, fonts, c03.CODE_ROOT, interpreter.parent, lock)
    c03._separate(root, temporary, runtime, *protected)
    c03._separate(runtime, temporary, *protected)
    c03._separate(temporary, *protected)
    pins = c03.source_pins(c03.sha(c03.RENDERER))
    app = _app_pins()
    font_pins = {p.asset_id: p.expected_sha256 for p in SOURCE_PINS if p.root_kind == "font"}
    for pin in SOURCE_PINS:
        if pin.root_kind == "font":
            require(c03.sha(fonts / pin.relative_path) == pin.expected_sha256,
                    "FONT_SOURCE_MISMATCH", pin.asset_id)
    requests = []
    for order, (plan, task) in enumerate(zip(frozen, ids, strict=True), 1):
        slot = task.slot
        asset = assets[slot]
        item = _request_item(plan, asset)
        _check_plan(item, plan, root, asset)
        require(c03.sha(templates / template_pin(slot).relative_path) == item.template_sha256,
                "TEMPLATE_MISMATCH", slot)
        grant_path, grant_sha = grants[slot]
        owner = _ownership(item, plan, order)
        temp = c03._local(temporary / ("carousel-" + digest(task.run_id.encode())))
        require(not temp.exists() and not c03._local(item.output_path).parent.exists(),
                "RUN_DIRECTORY_EXISTS", slot)
        svg = svg_sha256s[slot]
        require(type(svg) is str and len(svg) == 64 and all(c in "0123456789abcdef" for c in svg),
                "SVG_SHA_MISMATCH", slot)
        context = dict(template_root=str(templates), font_root=str(fonts), output_root=str(root),
                       original_root=str(original), runtime_root=str(runtime), temp_root=str(temp),
                       python=str(interpreter), interpreter_sha256=c03.sha(interpreter),
                       lock=str(lock), lock_sha256=c03.sha(lock), font_pins=font_pins,
                       svg_sha256=svg, state_store_id=state_store.store_id,
                       state_path=str(state_store.path), anchor_path=str(state_store.anchor_path),
                       state_anchor_sha256=state_store.expected_anchor_sha256)
        request = dict(identity=task.to_dict(), ownership=owner, context=context,
                       grant_path=str(c03._local(grant_path)), grant_sha256=grant_sha,
                       plan=plan.read(), profile=c03.profile_values(), temp_root=str(temp),
                       application_pins=app, pins=pins, image=b64encode(asset).decode("ascii"))
        state_store.bind_runtime_grant(_authorize_carousel(request))
        state_store.check_available(task)
        requests.append(request)

    namespace = c03._local(root / "CAROUSEL")
    namespace.mkdir(exist_ok=True)
    receipts = []
    for request in requests:
        receipts.append(_dispatch(request, state_store))
    for request, receipt in zip(requests, receipts, strict=True):
        owner = request["ownership"]
        target = c03._local(owner["output_path"])
        require(all(receipt[k] == v for k, v in owner.items())
                and receipt["execution_state"] == "COMPLETED"
                and receipt["svg_sha256"] == request["context"]["svg_sha256"]
                and receipt["png_sha256"] == c03.sha(target),
                "BATCH_RECEIPT_MISMATCH", owner["template_id"])
    return tuple(receipts)
