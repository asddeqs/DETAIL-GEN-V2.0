"""Reproduce a locked SKU layout to check the actual image against its approved inputs."""

from io import BytesIO
from fractions import Fraction
from math import ceil, floor

from PIL import Image

from ecommerce_visual.execution.image_generation.execution_lock import LockedImageExecution
from ecommerce_visual.product_verification.identity import _require
from ecommerce_visual.production.candidates.sku_svg_renderer import SkuSvgRenderer


def sku_structure_check(*, frozen, manifest_reference, png_bytes, replay):
    check_id = "SKU-PRODUCT-STRUCTURE"
    if replay is None:
        return dict(check_id=check_id, status="NOT_VERIFIED", observed="Missing locked SKU render replay")
    locked, renderer = replay
    _require(type(locked) is LockedImageExecution and type(renderer) is SkuSvgRenderer and locked.call.frozen == frozen
             and locked.call.manifest.reference() == manifest_reference,
             "SKU_QA_REPLAY_MISMATCH", "Use the original locked SKU Run and native renderer")
    args = locked.invocation_arguments()
    expected = renderer(frozen, args["template_bytes"], args["photo_bytes"])["png"]
    inputs = frozen.read()["inputs"]
    with Image.open(BytesIO(expected)) as approved, Image.open(BytesIO(png_bytes)) as actual:
        approved = approved.convert("RGBA")
        actual = actual.convert("RGBA")
    matches = approved.size == actual.size and approved.tobytes() == actual.tobytes()
    observed = dict(pixels_match_locked_render=matches, call_sha256=locked.call.sha256)
    if not matches and approved.size == actual.size:
        placements = inputs["shared_subject_render"]["geometry"]["inputs"]["placements"]
        blank = renderer.render_empty_slots_for_qa(frozen, args["template_bytes"], args["photo_bytes"],
                                                   slots=inputs["product_objects"])
        with Image.open(BytesIO(blank)) as background:
            background = background.convert("RGBA")
        missing = []
        for index, placement in enumerate(placements, 1):
            x1, y1, x2, y2 = (Fraction(*value) for value in placement["subject_bounds"])
            box = (floor(x1), floor(y1), ceil(x2), ceil(y2))
            empty = background.crop(box).tobytes()
            if approved.crop(box).tobytes() != empty and actual.crop(box).tobytes() == empty:
                missing.append(dict(position=index, slot=placement["object_id"]))
        if missing:
            indices = "、".join(str(item["position"]) for item in missing)
            observed.update(code="SKU_PRODUCT_SLOT_EMPTY", missing_slots=missing,
                            expected_quantity=inputs["facts"]["pieces_per_sales_unit"],
                            reason=f"工单要求 {inputs['facts']['pieces_per_sales_unit']} 只，第 {indices} 个商品位为空。")
    return dict(check_id=check_id, status="OBSERVED_MATCH" if matches else "MISMATCH",
                observed=observed)
