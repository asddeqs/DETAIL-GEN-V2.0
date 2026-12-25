"""Local SVG rasterization for synthetic and checked shared-subject SKU orders."""

from dataclasses import dataclass
from base64 import b64encode, b64decode
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from .mcs_identity import FrozenTask, TaskError, TaskIdentity, freeze_candidate


_RENDER = """
const fs = require('fs');
const { Resvg } = require(process.argv[1]);
const svg = fs.readFileSync(0);
const font = {loadSystemFonts: false};
if (process.argv[2]) { font.fontFiles = [process.argv[2]]; font.defaultFontFamily = process.argv[3]; }
const png = new Resvg(svg, {font}).render().asPng();
process.stdout.write(png);
"""


@dataclass(frozen=True)
class SkuSvgRenderer:
    """Use a host-configured Node and local resvg package with the frozen SVG bytes."""

    node: Path
    resvg: Path
    timeout_seconds: float = 30
    font: Path | None = None

    @staticmethod
    def prepare_shared_subject(*, plan, geometry, svg, photo, subject_mask):
        """Prepare the product layer in memory from a verified offline placement plan."""
        from ecommerce_visual.entrypoints.sku_work_order import _checked_sku_positions
        from ecommerce_visual.rendering.product_fitter import FitError, PinnedImage, _open_image

        planned, checked = plan.read(), geometry.read()
        inputs, evidence = planned['inputs'], checked['inputs']
        if (planned['identity'] != checked['identity'] or planned['identity']['module'] != 'SKU'
                or inputs.get('scope') != 'OFFLINE_SKU_PLACEMENT_PLAN'
                or evidence.get('scope') != 'OFFLINE_SKU_GEOMETRY_REVIEW'
                or evidence.get('placement_plan_sha256') != plan.sha256):
            raise TaskError('SKU_RUN_BINDING_MISMATCH', 'Geometry must belong to this placement and Run')
        if sha256(svg).hexdigest() != inputs['template_ref']['sha256']:
            raise TaskError('SKU_RENDER_TEMPLATE_MISMATCH', 'SVG differs from the planned template')
        pin = inputs['placements'][0]['source_sha256']
        try:
            image = _open_image(PinnedImage(photo, pin))
            mask = _open_image(subject_mask, mask=True)
            if mask.size != image.size or subject_mask.sha256 != evidence['subject_mask_sha256']:
                raise FitError('Mask differs from the reviewed subject')
        except FitError as exc:
            raise TaskError('SKU_PHOTO_PIN_MISMATCH', str(exc)) from exc
        box = mask.getbbox()
        placements = _checked_sku_positions(inputs, box, pin)
        if list(box) != evidence['source_subject_bounds'] or placements != evidence['placements']:
            raise TaskError('SKU_DAILY_TEMPLATE_MISMATCH', 'Placement differs from verified geometry')

        # Preserve the original RGB pixels and apply only the reviewed binary alpha.
        cutout = image.crop(box).convert('RGBA')
        cutout.putalpha(mask.crop(box))
        encoded = BytesIO()
        cutout.save(encoded, format='PNG')
        href = 'data:image/png;base64,' + b64encode(encoded.getvalue()).decode('ascii')
        root = ET.fromstring(svg)
        namespace = '{http://www.w3.org/2000/svg}'
        images = list(root.iter(namespace + 'image'))
        ids = [item['object_id'] for item in placements]
        if (root.tag != namespace + 'svg' or root.get('data-production-line') != 'SKU'
                or len(ids) != inputs['pieces_per_sales_unit'] or len(set(ids)) != len(ids)
                or any(sum(node.get('id') == name for node in images) != 1 for name in ids)):
            raise TaskError('SKU_DAILY_TEMPLATE_MISMATCH', 'Template product image slots differ from the plan')
        for placement in placements:
            node = next(node for node in images if node.get('id') == placement['object_id'])
            left, top, right, bottom = (Fraction(*value) for value in placement['subject_bounds'])
            for key, value in zip(('x', 'y', 'width', 'height'), (left, top, right-left, bottom-top)):
                node.set(key, format(float(value), '.15g'))
            node.set('preserveAspectRatio', 'xMidYMid meet')
            node.set('href', href)
        return ET.tostring(root, encoding='utf-8')

    def __call__(self, frozen: FrozenTask, svg: bytes, photo: bytes | None = None) -> dict:
        return self._render(frozen, svg, photo, empty_product_slots=())

    def render_empty_slots_for_qa(self, frozen, svg, photo, *, slots):
        """Produce a comparison image with selected product layers removed."""
        return self._render(frozen, svg, photo, empty_product_slots=tuple(slots))["png"]

    def _render(self, frozen, svg, photo, *, empty_product_slots):
        request = frozen.read()
        inputs = request["inputs"]
        shared = inputs.get('shared_subject_render')
        if request["identity"]["module"] != "SKU" or (shared is None and inputs.get("mode") != "SYNTHETIC_TEST_ONLY"):
            raise TaskError("SKU_RENDER_SCOPE_INVALID", "Expected a synthetic SKU render request")
        if type(svg) is not bytes or sha256(svg).hexdigest() != inputs.get("template_sha256"):
            raise TaskError("SKU_RENDER_TEMPLATE_MISMATCH", "SVG bytes differ from the frozen template")
        if not (self.node.is_absolute() and self.node.is_file()
                and self.resvg.is_absolute() and self.resvg.is_dir()):
            raise TaskError("SKU_RENDERER_UNAVAILABLE", "Configure local Node and resvg paths")

        receipt = {'identity': request['identity'], 'frozen_sha256': frozen.sha256}
        if shared is None:
            return dict(receipt, png=self._rasterize(svg))
        if (inputs.get('scope') != 'REAL_PRODUCT_LOCAL_REVIEW' or 'constraint_manifest' not in inputs
                or 'dispatcher_selection' not in inputs or type(photo) is not bytes
                or sha256(photo).hexdigest() != inputs['photo_sha256']):
            raise TaskError('SKU_RENDER_SCOPE_INVALID', 'Shared rendering requires the checked daily order and original photo')
        from ecommerce_visual.rendering.product_fitter import PinnedImage
        identity = TaskIdentity(**request['identity'])
        if any(shared[key]['identity'] != request['identity'] for key in ('plan', 'geometry')):
            raise TaskError('SKU_RUN_BINDING_MISMATCH', 'Shared render evidence belongs to another Run')
        plan = freeze_candidate(identity, shared['plan']['inputs'])
        geometry = freeze_candidate(identity, shared['geometry']['inputs'])
        mask = PinnedImage(b64decode(shared['mask_base64'], validate=True), shared['mask_sha256'])
        if (inputs['product_objects'] != [item['object_id'] for item in plan.read()['inputs']['placements']]
                or inputs['facts']['pieces_per_sales_unit'] != plan.read()['inputs']['pieces_per_sales_unit']):
            raise TaskError('SKU_DAILY_TEMPLATE_MISMATCH', 'Shared renderer quantity differs from frozen facts')
        svg = self.prepare_shared_subject(plan=plan, geometry=geometry, svg=svg, photo=photo, subject_mask=mask)
        svg = self.apply_template_tone(svg, shared.get('style_tone'))
        svg = self.fill_labels(svg, inputs['facts'], shared['font_family'],
                               include_color=shared.get('include_color', True))
        if empty_product_slots:
            if not set(empty_product_slots) <= set(inputs["product_objects"]):
                raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Unknown SKU product slot")
            root = ET.fromstring(svg)
            for parent in root.iter():
                for child in list(parent):
                    if child.tag == "{http://www.w3.org/2000/svg}image" and child.get("id") in empty_product_slots:
                        parent.remove(child)
            svg = ET.tostring(root, encoding="utf-8")
        if self.font is None or not self.font.is_absolute() or not self.font.is_file():
            raise TaskError('SKU_RENDERER_UNAVAILABLE', 'Configure the registered local SKU font')
        font_bytes = self.font.read_bytes()
        if sha256(font_bytes).hexdigest() != shared['font_sha256']:
            raise TaskError('SKU_RENDER_TEMPLATE_MISMATCH', 'Local font differs from the approved template font')
        # The subprocess receives the bytes that were checked, even if the host font changes concurrently.
        with TemporaryDirectory() as directory:
            pinned_font = Path(directory) / self.font.name
            pinned_font.write_bytes(font_bytes)
            png = self._rasterize(svg, pinned_font, shared['font_family'])
        return dict(receipt, png=png, constraint_manifest=inputs['constraint_manifest'],
                    dispatcher_selection_sha256=inputs['dispatcher_selection']['selection_sha256'])

    @staticmethod
    def template_tone(style):
        """Translate the approved neutral tone into colors for the two template surfaces."""
        if not style or style.get("use_status") not in ("OFFLINE_SCOPE_MATCH", "MATERIAL_SCOPE_MATCH"):
            return None
        evidence = style.get("evidence", {})
        palette = evidence.get("palette") or {}
        if ("tone" not in evidence.get("uses", ()) or palette.get("color_system") != "中性"
                or palette.get("primary_colors") != ["浅灰"] or palette.get("secondary_colors") != ["白色"]):
            return None
        return dict(background="#E0E3E4", panel="#FFFFFF")

    @staticmethod
    def apply_template_tone(svg, tone):
        if tone is None:
            return svg
        root = ET.fromstring(svg)
        rectangles = [node for node in root if node.tag == "{http://www.w3.org/2000/svg}rect"]
        if (len(rectangles) != 2 or rectangles[0].get("width") != root.get("width")
                or rectangles[0].get("height") != root.get("height")
                or rectangles[1].get("rx") is None):
            raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Expected SKU background and panel surfaces")
        rectangles[0].set("fill", tone["background"])
        rectangles[1].set("fill", tone["panel"])
        return ET.tostring(root, encoding="utf-8")

    @staticmethod
    def fill_labels(svg, facts, font_family, *, include_color=True):
        root = ET.fromstring(svg)
        texts = {node.get('id'): node for node in root.iter('{http://www.w3.org/2000/svg}text')}
        if set(texts) != {'spec', 'quantity'} or any(node.get('font-family') != font_family for node in texts.values()):
            raise TaskError('SKU_DAILY_TEMPLATE_MISMATCH', 'Expected the registered SKU text and font binding')
        size_label = f"{facts['size_or_spec']}码"
        texts['spec'].text = f"{facts['color']}｜{size_label}" if include_color else size_label
        texts['quantity'].text = {1: '单只装', 2: '两只装'}[facts['pieces_per_sales_unit']]
        return ET.tostring(root, encoding='utf-8')

    def _rasterize(self, svg, font=None, family=None):
        command = [str(self.node), '-e', _RENDER, str(self.resvg)]
        if font is not None:
            command.extend([str(font), family])
        try:
            result = subprocess.run(
                command,
                input=svg, capture_output=True, check=True, timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise TaskError("SKU_RENDER_TIMEOUT", "Local SVG rendering timed out") from exc
        except subprocess.CalledProcessError as exc:
            detail = exc.stderr.decode("utf-8", errors="replace").strip()[-600:]
            raise TaskError("SKU_RENDER_FAILED", detail or f"Renderer exited with code {exc.returncode}") from exc
        except OSError as exc:
            raise TaskError("SKU_RENDERER_UNAVAILABLE", "Could not start the local renderer") from exc
        return result.stdout
