"""Check and prepare an isolated delivery for one synthetic SKU render."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp

from ecommerce_visual.delivery import engine_r01 as delivery
from ecommerce_visual.delivery.engine_r01.profiles import TECHNICAL_RULES
from ecommerce_visual.production.candidates.mcs_identity import (
    FrozenTask,
    TaskError,
    verify_return_identity,
)
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings
from ecommerce_visual.quality import engine_r01 as qa


def prepare_sku_delivery_trial(
    *, bindings: SkuRunBindings, identity, receipt, work_root, delivery_root, delivery_version,
):
    """Run native technical QA and prepare a separate SKU delivery plan."""
    assigned = bindings.resolve(identity)
    if (type(receipt) is not dict or receipt.get("receipt_version") != "sku-render-trial/1"
            or receipt.get("mode") != "SYNTHETIC_TEST_ONLY" or receipt.get("render_status") != "SUCCEEDED"
            or type(receipt.get("frozen_payload")) is not bytes):
        raise TaskError("SKU_RENDER_RECEIPT_REQUIRED", "Expected a completed synthetic SKU render receipt")
    frozen = FrozenTask(receipt["frozen_payload"], receipt.get("frozen_sha256", ""))
    verify_return_identity(frozen, receipt)
    request = frozen.read()
    inputs = request["inputs"]
    if request["identity"] != assigned.to_dict() or inputs.get("mode") != "SYNTHETIC_TEST_ONLY":
        raise TaskError("SKU_DELIVERY_RUN_MISMATCH", "Render receipt belongs to a different assigned run")
    if any(receipt.get(key) != inputs.get(key) for key in
           ("template_id", "template_version", "template_sha256")):
        raise TaskError("SKU_DELIVERY_TEMPLATE_MISMATCH", "Receipt template differs from the frozen render")
    expected_style = bindings.style_for(assigned).reference()
    if receipt.get("style_reference") != expected_style or inputs.get("style_reference") != expected_style:
        raise TaskError("SKU_DELIVERY_STYLE_MISMATCH", "Receipt style differs from the Run assignment")
    png = receipt.get("png")
    if type(png) is not bytes or not png or sha256(png).hexdigest() != receipt.get("png_sha256"):
        raise TaskError("SKU_DELIVERY_PNG_MISMATCH", "PNG bytes differ from the render receipt")
    dimensions = (inputs["canvas"]["width"], inputs["canvas"]["height"])
    if any(type(value) not in (int, float) or value <= 0 or value % 1 for value in dimensions):
        raise TaskError("SKU_DELIVERY_CANVAS_INVALID", "Canvas must use positive whole pixels")
    size = tuple(map(int, dimensions))

    work, target = Path(work_root), Path(delivery_root)
    if not work.is_absolute() or not work.is_dir() or not target.is_absolute():
        raise TaskError("SKU_DELIVERY_ROOT_REQUIRED", "Use an existing work root and an absolute delivery root")
    attempt = Path(mkdtemp(prefix="sku-qa-", dir=work.resolve()))
    image_dir = attempt / "images"
    image_dir.mkdir()
    path = image_dir / f"{assigned.slot}.png"
    path.write_bytes(png)

    profile = replace(
        qa.SKU_QA_PROFILE, expected_slots=(assigned.slot,), expected_size=size,
        aspect_ratio=size, min_pixels=size[0] * size[1], allowed_formats=("PNG",),
        filename_pattern=r"SKU-[0-9]+\.png", delivery_root=str(image_dir),
        report_dir=str(attempt / "reports"), modes={"product_structure": "optional"},
    )
    context = {
        "task_id": assigned.task_id, "product_id": assigned.product_id, "production_line": "SKU",
        "sku_id": assigned.sku_id, "run_id": assigned.run_id, "scope": "SYNTHETIC_TECHNICAL_ONLY",
        "frozen_sha256": frozen.sha256, "template_sha256": inputs["template_sha256"],
        "style_reference": inputs.get("style_reference"),
    }
    spec = {
        "asset_id": assigned.slot, "slot_id": assigned.slot, "sku_id": assigned.sku_id,
        "sequence": 1, "role": "IMAGE", "extension": ".png", "expected_sha256": receipt["png_sha256"],
    }
    images = [{**context, **spec, "image_path": str(path)}]
    report = qa.run_qa(context, images, profile)
    result = {"identity": assigned.to_dict(), "qa_report": report, "delivery_plan": None}
    if report["overall_status"] != "PASS" or not qa.is_report_current(report, context, images, profile):
        return result

    delivery_context = {
        **context, "delivery_version": delivery_version, "sku_ids": [assigned.sku_id],
        "expected_assets": [spec], "qa_bindings": {
            report["report_sha256"]: {"context": context, "profile_sha256": report["qa_profile"]["sha256"]},
        },
    }
    delivery_profile = delivery.DeliveryProfile(str(target / "SKU_TRIAL"), (str(image_dir),))
    delivery_profile = replace(delivery_profile, required_qa_rules={
        **delivery_profile.required_qa_rules, "SKU": TECHNICAL_RULES,
    })
    result["delivery_plan"] = delivery.prepare_delivery(
        delivery_context, [{**context, **spec, "source_path": str(path)}], [report], delivery_profile,
    )
    return result
