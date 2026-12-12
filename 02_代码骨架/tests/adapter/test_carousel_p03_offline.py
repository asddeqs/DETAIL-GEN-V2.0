"""P03 R02 offline integration. Explicit local pinned inputs only, no browser."""
from dataclasses import replace
from unittest.mock import patch
from io import BytesIO
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from PIL import Image

from ecommerce_visual.production.carousel.services import p03_offline as p


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture(root, index, suffix="first"):
    slot = p.SLOTS[index]
    ident = p.TaskIdentity("SYNTHETIC", "task-" + slot + suffix, "run-" + slot + suffix,
                           "CAROUSEL", slot)
    buf = BytesIO()
    Image.new("RGB", (96, 96), (25 * index, 60, 100)).save(buf, "JPEG")
    data = buf.getvalue()
    prefix = "mg-" + slot.lower()
    lines = tuple(p.TextBinding(prefix + "-" + role, text + str(index + 1), weight,
                                next(k.expected_sha256 for k in p.SOURCE_PINS if k.asset_id == font))
                  for role, text, weight, font in (("headline", "TEST", 700, "font:bold"),
                                                   ("subline", "PROBE", 400, "font:regular")))
    item = p.RenderInput(ident, slot, p.template_pin(slot).expected_sha256, "fixture-" + slot,
                         sha(data), "image/jpeg", "photography", prefix + "-photo",
                         "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii"),
                         lines, p.output_for(root, ident))
    return item, data


def _fixture_composer(*, root_bindings, font_bindings, **unused):
    """Supply offline DTOs to the real input gate. No engine or browser execution."""
    from copy import deepcopy
    from api import CompositionResult, TextMeasurement

    # The pinned create_composer deep-copies its registrations at construction.
    font_bindings = deepcopy(font_bindings)

    def compose(photo, *, image_bytes, image_sha256, text_by_identity):
        if sha(image_bytes) != image_sha256:
            raise ValueError("SHA-256 mismatch")
        tree = p.ET.fromstring((root_bindings[photo.logical_root] / photo.relative_path).read_bytes())
        p._node(tree, photo.object_id, "image").set(
            "href", "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode())
        root = root_bindings["DETAIL_FONT_ROOT"]
        license_text = (root / "LICENSE.txt").read_text(encoding="utf-8-sig").rstrip("\0")
        style = p.ET.SubElement(tree, p.SVG + "style")
        style.text = "/* HarmonyOS Sans Fonts used.\n" + license_text + "\n*/\n"
        measurements = []
        for key, font in font_bindings.items():
            n = p._node(tree, key.object_id, "text")
            n.text = text_by_identity[key]
            n.set("font-family", "MGFont_" + font.font_sha256)
            n.set("font-weight", str(font.weight))
            blob = (root / font.font_source_ref.relative_path).read_bytes()
            style.text += ("@font-face{font-family:MGFont_" + font.font_sha256
                           + ";src:url(data:font/ttf;base64," + base64.b64encode(blob).decode() + ");}")
            measurements.append(TextMeasurement(key, 0.0, (0.,)*4, (0.,)*4, font.font_sha256,
                                                "fixture", "fixture", "fixture"))
        svg = p.ET.tostring(tree, encoding="utf-8")
        return CompositionResult(svg, photo, tuple(text_by_identity), image_sha256,
                                 tuple((i, sha(v.encode())) for i, v in text_by_identity.items()),
                                 tuple(font_bindings.items()), tuple(measurements),
                                 sha(image_bytes), sha(svg), sha(svg))

    return compose


@unittest.skipUnless(os.getenv("P03_RUNTIME"), "supply pinned offline composition roots")
class CarouselTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = Path(os.environ["P03_RUNTIME"]).resolve(strict=True)
        cls.templates = Path(os.environ["P03_TEMPLATE_ROOT"]).resolve(strict=True)
        cls.fonts = Path(os.environ["P03_FONT_ROOT"]).resolve(strict=True)
        for pin in p.SOURCE_PINS:
            if pin.root_kind == "source":
                path = cls.runtime / pin.relative_path
                expected = ("d78cbf282b97b5e29099b8f7006243da84789d8c4724b160ed086853567b1e1b"
                            if pin.relative_path == "modules/browser_render.py" else pin.expected_sha256)
            else:
                path = (cls.templates if pin.root_kind == "svg" else cls.fonts) / pin.relative_path
                expected = pin.expected_sha256
            if sha(path.read_bytes()) != expected:
                raise RuntimeError(pin.asset_id)
        if any(k in sys.modules for k in ("api", "modules", "functions")):
            raise RuntimeError("requires fresh isolated interpreter")
        sys.path.insert(0, str(cls.runtime))
        cls.addClassCleanup(sys.path.remove, str(cls.runtime))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.main = self.root / "MAIN"
        self.main.mkdir()
        self.control = self.main / "sentinel"
        self.control.write_bytes(b"MAIN isolated test only")
        cases = [fixture(self.root, n) for n in range(4)]
        self.items = [i for i, _ in cases]
        self.assets = {i.template_id: data for i, data in cases}
        self.plans = {i.template_id: i.freeze() for i in self.items}

    def tearDown(self):
        self.assertEqual(self.control.read_bytes(), b"MAIN isolated test only")
        self.assertEqual(list(self.main.iterdir()), [self.control])
        self.assertFalse(list(self.root.rglob("*.png")))

    def batch(self, items, probe=None):
        return p.prepare_offline_batch(items, self.plans, self.assets, product_id="SYNTHETIC",
                                       output_root=self.root, template_root=self.templates,
                                       font_root=self.fonts, probe=probe)

    def compose(self, item):
        return p.compose_offline(item, self.plans[item.identity.slot], self.assets[item.identity.slot],
                                 output_root=self.root, template_root=self.templates,
                                 font_root=self.fonts)

    def test_four_then_fresh_repeat(self):
        from ecommerce_visual.adapters.legacy.main import c03_browser_render as render
        from api import RenderProfile
        profile = RenderProfile(**render._PROFILE)
        observed = []

        class Probe:
            def __init__(self, identity):
                self.identity = identity

            def check(probe, result):
                slot = probe.identity.slot
                self.assertEqual(result.image_sha256, sha(self.assets[slot]))
                self.assertEqual(result.photo_identity.object_id, "mg-" + slot.lower() + "-photo")
                self.assertEqual(len(result.measurements), 2)
                self.assertFalse(result.render_verified)
                self.assertEqual([t for _, t in result.text_sha256_by_identity],
                                 [sha(t.text.encode()) for t in self.items[p.SLOTS.index(slot)].text_binding])
                # Exercise only the pre-launch C03 input and Alpha gates.
                _, verified, _, _ = render._inputs(result, profile)
                dom = render._svg_structure(result.svg_bytes)
                with self.assertRaisesRegex(ValueError, "ALPHA_UNVERIFIED"):
                    render._expected_alpha(result, profile, dom, verified)
                observed.append((slot, result.svg_sha256))

            def close(self):
                pass

        fifth, b = fixture(self.root, 0, "repeat")
        self.assertEqual(b, self.assets["CAR-01"])
        start = time.monotonic()
        first = self.batch(self.items, Probe)
        self.plans["CAR-01"] = fifth.freeze()
        group = first + self.batch([fifth], Probe)
        for item, record in zip(self.items + [fifth], group, strict=True):
            if record.failure:
                raise record.failure
            self.assertIsNone(record.cleanup_error)
            self.assertEqual(record.render_status, "NOT_RUN")
            self.assertEqual(record.identity, item.identity)
            self.assertEqual(record.output_path, item.output_path)
            print(json.dumps(dict(scope="OFFLINE_SVG", task=item.identity.task_id, run=item.identity.run_id,
                                  template=item.template_id, template_sha256=item.template_sha256,
                                  asset_sha256=item.asset_sha256, svg_sha256=record.svg_sha256,
                                  output=str(item.output_path.relative_to(self.root)), png_sha256=None,
                                  png_size=None, worker=None, job=None, alpha_gate="OFFLINE_PASS",
                                  legacy_main_gate="REJECTED")))
        self.assertEqual([slot for slot, _ in observed], [*p.SLOTS, "CAR-01"])
        self.assertEqual(len({x.svg_sha256 for x in first}), 4)
        self.assertEqual(len({x.output_path for x in group}), 5)
        self.assertEqual(len({x.identity.task_id for x in group}), 5)
        self.assertEqual(len({x.identity.run_id for x in group}), 5)
        self.assertEqual(group[0].svg_sha256, group[-1].svg_sha256)
        print("FIVE_OFFLINE_COMPOSITIONS_AND_GATE_PROBES_SECONDS", time.monotonic() - start)

    def test_bound_input_rejects_wrong_source_and_replay(self):
        self._during(self.items[0], self._check_bound_input)
        other, third = self.items[1:3]
        with self.assertRaisesRegex(p.TaskError, "TEMPLATE_MISMATCH"):
            self.compose(replace(other, template_sha256=third.template_sha256))

    def _check_bound_input(self, result, request, check):
        item, other, third = self.items[:3]
        plan = self.plans[item.template_id]
        asset = self.assets[item.template_id]
        raw = (self.templates / p.template_pin(item.template_id).relative_path).read_bytes()
        binding = request["binding"]

        def verify(b=binding, task=item.identity, frozen=plan, source=raw, comp=result):
            return check(comp, dict(binding=b, task=task, plan=frozen, template_bytes=source))

        with self.assertRaises(AttributeError):
            binding.template_id = other.template_id
        for field, wrong, reason in (
            ("module_id", "MAIN", "TASK_BINDING_INVALID"),
            ("template_id", "MAIN-01", "TASK_BINDING_INVALID"),
            ("template_sha256", other.template_sha256, "TEMPLATE_MISMATCH"),
            ("photo_node_id", other.node_id, "PHOTO_BINDING_INVALID"),
            ("photo_node_namespace", "urn:other", "PHOTO_BINDING_INVALID"),
            ("photo_asset_mime", "image/png", "PHOTO_ASSET_MISMATCH"),
            ("photo_asset_role", "logo", "PHOTO_ASSET_MISMATCH"),
            ("photo_asset_sha256", other.asset_sha256, "PHOTO_ASSET_MISMATCH"),
            ("expected_alpha", b"\xfe" + binding.expected_alpha[1:], "ALPHA_UNVERIFIED"),
            ("plan_sha256", self.plans[other.template_id].sha256, "TASK_BINDING_INVALID"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, reason):
                verify(replace(binding, **{field: wrong}))
            print("OFFLINE_BLOCK", item.template_id, field, reason)
        for field in ("task_id", "run_id", "product_id"):
            fresh = replace(item, identity=replace(item.identity, **{field: "new-" + field}))
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "TASK_BINDING_INVALID"):
                verify(task=fresh.identity, frozen=fresh.freeze())
            print("OFFLINE_BLOCK", item.template_id, "replay", field)
        with self.assertRaisesRegex(ValueError, "TEMPLATE_MISMATCH"):
            verify(source=raw + b" ")
        with self.assertRaisesRegex(ValueError, "TEMPLATE_IDENTITY_INVALID"):
            verify(comp=replace(result, photo_identity=replace(result.photo_identity,
                                                               object_id=other.node_id)))
        # A self-consistent forged plan still cannot change the registered pin or node.
        for field, value, error in (("node_id", other.node_id, "PHOTO_BINDING_INVALID"),
                                    ("template_sha256", third.template_sha256, "TEMPLATE_MISMATCH"),
                                    ("asset_role", "logo", "PHOTO_ASSET_MISMATCH")):
            fake = replace(item, **{field: value})
            frozen = fake.freeze()
            with self.subTest(forged=field), self.assertRaisesRegex(ValueError, error):
                verify(p._carousel_binding(fake, frozen, asset), frozen=frozen)
        self.assertEqual(plan, item.freeze())
        self.assertEqual(verify(), binding.expected_alpha)

    def _during(self, item, probe):
        """Observe an actual call. Always run the unmodified public input verifier."""
        from ecommerce_visual.adapters.legacy.main import c03_browser_render as render
        verify = render.verify_render_input
        seen = []

        def observe(result, profile, **request):
            def check(candidate, req):
                return verify(candidate, profile, **req)

            alpha = check(result, request)
            self.assertEqual(alpha, request["binding"].expected_alpha)
            probe(result, request, check)
            seen.append(result)
            return alpha

        with patch.object(render, "verify_render_input", observe):
            result = self.compose(item)
        self.assertEqual(len(seen), 1)
        self.assertIs(result, seen[0])
        return result

    def _font_pair(self, probe):
        pair = {}

        def observe(result, request, check):
            pair[label] = result, request
            print("OFFLINE_FONT", label, request["plan"].sha256, result.svg_sha256)
            print("OFFLINE_FONT_ACCEPT", label * 2)
            if label == "A":
                return
            (a, ra), (b, rb) = pair.values()
            self.assertEqual(a.svg_bytes, b.svg_bytes)
            self.assertNotEqual(ra["task"].task_id, rb["task"].task_id)
            self.assertNotEqual(ra["task"].run_id, rb["task"].run_id)
            self.assertNotEqual(ra["plan"].sha256, rb["plan"].sha256)
            for (_, left), (_, right) in zip(a.font_bindings, b.font_bindings, strict=True):
                self.assertEqual(replace(left, trusted_source=right.trusted_source), right)
                self.assertNotEqual(left.trusted_source, right.trusted_source)
            probe(a, ra, b, rb, check)

        for label in ("A", "B"):
            item, data = fixture(self.root, 0, label)
            self.assertEqual(data, self.assets[item.template_id])
            self.plans[item.template_id] = item.freeze()
            self._during(item, observe)

    def test_r032_cross_result_with_complete_request(self):
        self._font_pair(self._check_cross)

    def _check_cross(self, a, ra, b, rb, check):
        for label, result, request in (("AB", a, rb), ("BA", b, ra)):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "FONT_SOURCE_MISMATCH"):
                check(result, request)
            print("OFFLINE_FONT_BLOCK", label, "FONT_SOURCE_MISMATCH")
        for field in ("task_id", "run_id", "plan_sha256"):
            mixed = replace(rb["binding"], **{field: getattr(ra["binding"], field)})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "TASK_BINDING_INVALID"):
                check(a, dict(rb, binding=mixed))
            print("OFFLINE_FONT_BLOCK", "AB", field, "TASK_BINDING_INVALID")

    def test_r032_tampered_font_sources(self):
        self._font_pair(self._check_tampered)

    def _check_tampered(self, a, ra, b, rb, check):

        def blocked(label, result, request=rb, reason="FONT_SOURCE_MISMATCH"):
            with self.subTest(case=label), self.assertRaisesRegex(ValueError, reason):
                check(result, request)
            print("OFFLINE_FONT_BLOCK", label, reason)

        # Even copying every valid B declaration onto A cannot substitute a new result.
        blocked("copied_B_claims", replace(a, font_bindings=b.font_bindings),
                reason="FONT_RESULT_MISMATCH")
        blocked("missing_pair", replace(b, font_bindings=b.font_bindings[:1]),
                reason="FONT_BINDING_IDENTITY_INVALID")
        prefix = "offline:p03-font:v1:"
        for index, (key, font) in enumerate(b.font_bindings):
            def changed(new_font, new_key=key):
                entries = list(b.font_bindings)
                entries[index] = (new_key, new_font)
                return replace(b, font_bindings=tuple(entries))

            source = font.trusted_source
            claim = json.loads(source.object_binding_basis_ref.removeprefix(prefix))
            self.assertEqual(set(claim), set(
                "module_id task_id run_id plan_id template_id template_sha256 font_asset_id "
                "font_asset_sha256 font_mime font_role font_weight text_node_id text_binding_identity".split()))
            old = a.font_bindings[index][1].trusted_source
            previous = json.loads(old.object_binding_basis_ref.removeprefix(prefix))
            for field in claim:
                wrong = 400 if font.weight == 700 else 700
                value = wrong if field == "font_weight" else "forged"
                ref = prefix + json.dumps(dict(claim, **{field: value}),
                                          sort_keys=True, separators=(",", ":"))
                blocked(key.object_id + ":" + field,
                        changed(replace(font, trusted_source=replace(source, object_binding_basis_ref=ref))))
            for field in ("task_id", "run_id", "plan_id"):
                ref = prefix + json.dumps(dict(previous, **{field: claim[field]}),
                                          sort_keys=True, separators=(",", ":"))
                blocked("AB_only_" + field, changed(replace(font, trusted_source=replace(
                    source, object_binding_basis_ref=ref))))
            blocked("missing_source", changed(replace(font, trusted_source=None)))
            blocked("empty_source", changed(replace(font, trusted_source=replace(
                source, object_binding_basis_ref=""))))
            blocked("asset_basis", changed(replace(font, trusted_source=replace(
                source, asset_basis_ref="offline:untrusted"))))
            blocked("asset_id", changed(replace(font, font_object_id="other")))
            blocked("weight", changed(replace(font, weight=500)))
            blocked("source_path", changed(replace(font, font_source_ref=replace(
                font.font_source_ref, relative_path="other.ttf"))))
            for field in ("object_id", "template_sha256", "relative_path", "template_version"):
                blocked(field, changed(font, replace(key, **{field: "wrong"})),
                        reason="FONT_BINDING_IDENTITY_INVALID")
        self.assertEqual(check(b, rb), rb["binding"].expected_alpha)
        with self.assertRaisesRegex(p.TaskError, "SYNTHESIS_PLAN_MISMATCH"):
            check(a, ra)

    def test_r032_composer_cannot_return_a_different_invocations_fonts(self):
        a = self.compose(self.items[0])
        item, _ = fixture(self.root, 0, "B")
        plan = self.plans[item.template_id] = item.freeze()
        raw = (self.templates / p.template_pin(item.template_id).relative_path).read_bytes()
        meta = json.loads(p.ET.fromstring(raw).find(p.SVG + "metadata").text)
        forged = replace(a, font_bindings=tuple(p._plan_fonts(plan, meta).items()))
        for name, obj in (("functions.create_composer", lambda *args, **kw: a),
                          ("functions.create_composer", lambda *args, **kw: forged),
                          ("modules.composition.merge_branches", forged)):
            with self.subTest(name=name), patch(name, return_value=obj) as substitute:
                with self.assertRaisesRegex(p.TaskError, "COMPOSER_CALLABLE_MISMATCH"):
                    self.compose(item)
                substitute.assert_not_called()
            print("R034_BLOCK", name, "before dispatch")
        with patch("functions.create_composer", _fixture_composer):
            with self.assertRaisesRegex(p.TaskError, "COMPOSER_CALLABLE_MISMATCH"):
                self.compose(item)

    def test_r034_relabel_and_uncomposed_plan(self):
        from copy import deepcopy
        expired = []

        def probe(a, ra, b, rb, check):
            def reject(label, candidate, request, reason="FONT_RESULT_MISMATCH"):
                forged = dict(request, binding=replace(request["binding"], bound_result=candidate))
                with self.subTest(case=label):
                    with self.assertRaisesRegex(p.TaskError, reason) as caught:
                        check(candidate, forged)
                    self.assertEqual(caught.exception.code, reason)
                    print("R034_BLOCK", label, reason)

            reject("copy_B_claims_replaced_bound_result", replace(a, font_bindings=b.font_bindings), rb)
            reject("copy_A_claims_replaced_bound_result", replace(b, font_bindings=a.font_bindings),
                   ra, "SYNTHESIS_PLAN_MISMATCH")
            reject("deepcopy_result_and_request", *deepcopy((b, rb)))
            reject("copy_modified", replace(b, svg_bytes=b.svg_bytes + b" "), rb)
            reject("all_B_fields_and_object", replace(b), rb)
            item, data = fixture(self.root, 0, "C")
            plan = item.freeze()
            self.assertNotIn(plan.sha256, (ra["plan"].sha256, rb["plan"].sha256))
            raw = rb["template_bytes"]
            meta = json.loads(p.ET.fromstring(raw).find(p.SVG + "metadata").text)
            fake = replace(a, font_bindings=tuple(p._plan_fonts(plan, meta).items()))
            rc = dict(rb, task=item.identity, plan=plan, binding=p._carousel_binding(
                item, plan, data, result=fake))
            # An unmodified A result fails the renderer's own font check first.
            with self.assertRaises(ValueError) as caught:
                check(a, dict(rc, binding=replace(rc["binding"], bound_result=a)))
            self.assertIs(type(caught.exception), ValueError)
            self.assertEqual(str(caught.exception), "FONT_SOURCE_MISMATCH")
            print("R034_BLOCK A_to_C FONT_SOURCE_MISMATCH")
            reject("A_as_C_no_C_result", fake, rc, "SYNTHESIS_PLAN_MISMATCH")
            expired.extend(((b, rb, check), (fake, rc, check)))
            self.assertEqual(check(b, rb), rb["binding"].expected_alpha)
            print("R034_ACCEPT same_call_recheck")

        self._font_pair(probe)
        for result, req, check in expired:
            with self.assertRaisesRegex(p.TaskError, "SYNTHESIS_NOT_ACTIVE"):
                check(result, req)
        print("R034_BLOCK returned_B_and_uncomposed_C")

    def test_r034_snapshot_and_scope(self):
        from concurrent.futures import ThreadPoolExecutor

        def probe(result, request, check):
            with ThreadPoolExecutor(1) as other:
                with self.assertRaisesRegex(p.TaskError, "SYNTHESIS_NOT_ACTIVE"):
                    other.submit(check, result, request).result()
            with self.assertRaisesRegex(p.TaskError, "SYNTHESIS_ALREADY_ACTIVE"):
                self.compose(self.items[1])
            original = result.measurements[0]
            previous = original.font_sha256
            try:
                object.__setattr__(original, "font_sha256", "0" * 64)
                with self.assertRaisesRegex(p.TaskError, "SYNTHESIS_RESULT_CHANGED"):
                    check(result, request)
            finally:
                object.__setattr__(original, "font_sha256", previous)
            print("R034_BLOCK thread_replay nested_call nested_mutation")

        self._during(self.items[0], probe)

    def test_r034_error_and_cancellation_expire_registration(self):
        from asyncio import CancelledError

        def interrupt(result, request, check):
            captured.append((result, request, check))
            raise error

        for error in (RuntimeError("offline failure"), CancelledError("offline cancel")):
            captured = []
            with self.assertRaises(type(error)) as caught:
                self._during(self.items[0], interrupt)
            self.assertIs(caught.exception, error)
            ((result, request, check),) = captured
            with self.assertRaisesRegex(p.TaskError, "SYNTHESIS_NOT_ACTIVE"):
                check(result, request)
            print("R034_EXPIRED", type(error).__name__)

    def test_bad_bindings(self):
        first, other = self.items[:2]
        for field, value, code in (
            ("template_id", "CAR-02", "TEMPLATE_MISMATCH"),
            ("template_sha256", other.template_sha256, "TEMPLATE_MISMATCH"),
            ("node_id", other.node_id, "PHOTO_BINDING_INVALID"),
            ("asset_mime", "image/png", "MIME_MISMATCH"),
            ("asset_role", "logo", "PHOTO_BINDING_INVALID"),
            ("asset_id", other.asset_id, "PLAN_MISMATCH"),
            ("asset_sha256", other.asset_sha256, "ASSET_MISMATCH"),
            ("original_href", other.original_href, "PHOTO_HREF_MISMATCH"),
            ("output_width", 801, "OUTPUT_MISMATCH"),
            ("output_format", "JPEG", "OUTPUT_MISMATCH"),
            ("output_path", self.main / "image.png", "OUTPUT_MISMATCH"),
            ("text_binding", other.text_binding, "TEXT_BINDING_INVALID"),
            ("text_binding", (replace(first.text_binding[0], text="changed"),
                              first.text_binding[1]), "PLAN_MISMATCH"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(p.TaskError, code):
                self.compose(replace(first, **{field: value}))

    def test_main_identity_and_order_rejected(self):
        first = self.items[0]
        main = replace(first.identity, module="MAIN", slot="MAIN-01")
        with self.assertRaisesRegex(p.TaskError, "BATCH_INVALID"):
            self.batch([replace(first, identity=main)])
        with self.assertRaisesRegex(p.TaskError, "ORDER_INVALID"):
            self.batch(reversed(self.items))
        for field in ("task_id", "run_id"):
            altered = replace(first.identity, **{field: getattr(self.items[1].identity, field)})
            with self.assertRaisesRegex(p.TaskError, "IDENTITY_DUPLICATE"):
                self.batch([replace(first, identity=altered), *self.items[1:]])
        self.assertFalse((self.root / "CAROUSEL").exists())

    def test_replay_sentinel_and_main_failure(self):
        first = self.items[0]
        with self.assertRaises(FileExistsError):
            self.control.open("xb")
        result, = self.batch([first])
        self.assertIsNone(result.failure)
        marker = result.output_path.parent / "sentinel"
        marker.write_bytes(b"prior")
        repeated, = self.batch([first])
        self.assertIsInstance(repeated.failure, FileExistsError)
        self.assertEqual(marker.read_bytes(), b"prior")

    def test_one_bad_asset_others_compose(self):
        self.assets["CAR-02"] = self.assets["CAR-04"]
        group = self.batch(self.items)
        self.assertEqual([r.failure is None for r in group], [True, False, True, True])
        self.assertEqual(group[1].failure.code, "ASSET_MISMATCH")

    def test_template_byte_tamper(self):
        item = self.items[0]
        path = self.root / p.template_pin(item.template_id).relative_path
        path.parent.mkdir(parents=True)
        path.write_bytes((self.templates / p.template_pin(item.template_id).relative_path).read_bytes() + b" ")
        with self.assertRaisesRegex(p.TaskError, "TEMPLATE_SHA_MISMATCH"):
            p.compose_offline(item, self.plans["CAR-01"], self.assets["CAR-01"],
                              output_root=self.root, template_root=self.root, font_root=self.fonts)

    def test_missing_slot_asset_and_frozen_plan(self):
        del self.assets["CAR-02"]
        self.plans["CAR-03"] = self.plans["CAR-04"]
        group = self.batch(self.items)
        self.assertIsInstance(group[1].failure, KeyError)
        self.assertEqual(group[2].failure.code, "TASK_BINDING_INVALID")
        self.assertEqual([r.svg_sha256 is not None for r in group], [True, False, False, True])

    def test_independent_main_control(self):
        # Separate synthetic MAIN composition using only the shared low-level functions.
        from api import FontBinding, FontBindingSource, FontSourceRef, TemplateIdentity, RenderProfile
        from functions import create_composer
        from ecommerce_visual.adapters.legacy.main import c03_browser_render as render
        from modules.text_fill import FONT_FILES
        main = next(k for k in p.SOURCE_PINS if k.asset_id == "svg:MAIN-01")

        def key(name):
            return TemplateIdentity("MAIN_PROJECT_ROOT", main.relative_path, "G1-03-R01",
                                    main.expected_sha256, "mg-main-01-" + name)

        texts, fonts = {}, {}
        for name, weight in (("category", 400), ("headline", 700), ("subline", 400)):
            file, face, family, pin = FONT_FILES[weight]
            texts[key(name)] = "MAIN"
            fonts[key(name)] = FontBinding(family, FontSourceRef("DETAIL_FONT_ROOT", file),
                                           pin, "HarmonyOS Sans SC", weight, face, 0, "Version 1.0",
                                           FontBindingSource("offline:control", "offline:" + name))
        compose = create_composer(root_bindings={"MAIN_PROJECT_ROOT": self.templates,
                                                 "DETAIL_FONT_ROOT": self.fonts},
                                  registered_identities=(key("photo"), *texts),
                                  font_bindings=fonts, approved_text_by_identity=texts)
        buf = BytesIO()
        Image.new("RGB", (96, 96), (202, 230, 100)).save(buf, "JPEG")
        data = buf.getvalue()
        self.assertNotIn(data, self.assets.values())
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            compose(key("photo"), image_bytes=data, image_sha256="0" * 64, text_by_identity=texts)
        item = self.items[0]
        car = self.compose(item)
        self.assertEqual(car.image_sha256, item.asset_sha256)
        with self.assertRaisesRegex(p.TaskError, "PHOTO_BINDING_INVALID"):
            self.compose(replace(item, node_id="mg-main-01-photo"))
        control = compose(key("photo"), image_bytes=data, image_sha256=sha(data), text_by_identity=texts)
        profile = RenderProfile(**render._PROFILE)
        _, verified, _, _ = render._inputs(control, profile)
        alpha = render._expected_alpha(control, profile, render._svg_structure(control.svg_bytes), verified)
        self.assertEqual(alpha, bytes([255]) * 640000)
        task = p.TaskIdentity("SYNTHETIC", "task-MAIN", "run-MAIN", "MAIN", "MAIN-01")
        href = b"data:image/jpeg;base64," + base64.b64encode(data)
        frozen = p.freeze_candidate(task, dict(
            scope="OFFLINE_ONLY", template_id=task.slot, template_sha256=main.expected_sha256,
            output_width=800, output_height=800, output_format="PNG", asset_mime="image/jpeg",
            node_id=key("photo").object_id, asset_role="photography", asset_sha256=sha(data),
            href_sha256=sha(href), text_binding=[
                dict(node_id=k.object_id, text=texts[k], weight=f.weight, font_sha256=f.font_sha256)
                for k, f in fonts.items()]))
        binding = render.RenderBinding(
            "MAIN", task.slot, main.expected_sha256, key("photo").object_id, p.SVG[1:-1],
            b"\xff" * 640000, sha(data), "image/jpeg", "photography", task.task_id,
            task.run_id, frozen.sha256)
        raw = (self.templates / main.relative_path).read_bytes()
        def check(b=binding, comp=control):
            return render.verify_render_input(comp, profile, binding=b, task=task, plan=frozen,
                                              template_bytes=raw)

        self.assertEqual(check(), alpha)
        car_plan = self.plans[item.template_id]
        car_binding = p._carousel_binding(item, car_plan, self.assets[item.template_id])
        with self.assertRaisesRegex(ValueError, "TASK_BINDING_INVALID"):
            check(car_binding)
        with self.assertRaisesRegex(ValueError, "TASK_BINDING_INVALID"):
            render.verify_render_input(car, profile, binding=binding, task=item.identity,
                                       plan=car_plan, template_bytes=raw)
        with self.assertRaisesRegex(ValueError, "TEMPLATE_MISMATCH"):
            check(replace(binding, template_sha256="0" * 64))
        with self.assertRaisesRegex(ValueError, "PHOTO_BINDING_INVALID"):
            check(replace(binding, photo_node_id=item.node_id))
        with self.assertRaisesRegex(ValueError, "TEMPLATE_IDENTITY_INVALID"):
            check(comp=car)
        for change in (dict(template_sha256=item.template_sha256), dict(object_id=item.node_id)):
            invalid = replace(control, photo_identity=replace(control.photo_identity, **change))
            with self.assertRaisesRegex(ValueError, "ALPHA_UNVERIFIED"):
                render._expected_alpha(invalid, profile, render._svg_structure(control.svg_bytes), verified)
        self.assertEqual(car_plan, item.freeze())
        self.assertEqual(car.image_sha256, item.asset_sha256)
        print("OFFLINE_BLOCK MAIN<-CAR CAR<-MAIN MAIN_SHA MAIN_NODE; CAR_PLAN_UNCHANGED")
        self.assertNotEqual(car.svg_sha256, control.svg_sha256)
        print("MAIN_OFFLINE_CONTROL", control.svg_sha256, "opaque_alpha", sha(alpha))

    def test_injected_faults_and_cleanup(self):
        # Exercise P03 failure isolation only. No simulated rendering success.
        for index, fault in enumerate(("FONT_LOAD", "IMAGE_DECODE", "DOM_MISMATCH", "UNSTABLE",
                                       "PNG_SAVE", "DISK_SHA", "WORKER_TIMEOUT", "JOB_TIMEOUT",
                                       "WORKER_AND_JOB_TIMEOUT")):
            with self.subTest(fault=fault):
                closed = []
                class Probe:
                    def __init__(self, identity):
                        self.slot = identity.slot

                    def check(self, result):
                        if self.slot == "CAR-02" and fault != "JOB_TIMEOUT":
                            raise RuntimeError(fault)

                    def close(self):
                        closed.append(self.slot)
                        if self.slot == "CAR-02" and "JOB" in fault:
                            raise TimeoutError("cleanup")

                self.items = [fixture(self.root, n, str(index))[0] for n in range(4)]
                self.plans = {i.template_id: i.freeze() for i in self.items}
                # Unit-level fault injection only. Do not rerun the real composer 36 times.
                with patch.object(p, "compose_offline") as stub:
                    stub.return_value.svg_sha256 = None
                    results = self.batch(self.items, Probe)
                    self.assertEqual(stub.call_count, 4)
                self.assertEqual(closed, list(p.SLOTS))
                self.assertEqual([bool(r.failure or r.cleanup_error) for r in results],
                                 [False, True, False, False])
                if fault != "JOB_TIMEOUT":
                    self.assertEqual(str(results[1].failure), fault)
                self.assertEqual(bool(results[1].cleanup_error), "JOB" in fault)
                print("OFFLINE_INJECTED", fault, "CAR-02 isolated")
