"""Render and check the local SKU photography proof against its saved inputs."""

from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

from ecommerce_visual.adapters.resources.template_refs import _svg_info
from ecommerce_visual.entrypoints.local_product_catalog import _json_bytes, _write
from ecommerce_visual.entrypoints.sku_scene_work_order import PHOTOGRAPHY_SCOPE, sku_scene_plate_bytes
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.production.candidates.sku_svg_renderer import SkuSvgRenderer
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.repositories.product.reader import strict_json


def render_sku_photography(*, frozen, plate_pin, receipt_pin, catalog_pin, renderer):
    """Resolve the photography SVG and fill its captions from the frozen SKU facts."""
    body = frozen.read()
    identity, inputs = body["identity"], body["inputs"]
    _require(identity["module"] == "SKU" and inputs.get("scope") == PHOTOGRAPHY_SCOPE,
             "SKU_PHOTOGRAPHY_RENDER_SCOPE", "Expected a frozen local SKU photography request")
    response = strict_json(_pinned_bytes(receipt_pin, 1024 * 1024, "SKU photography receipt"))
    _require(response.get("identity") == identity and response.get("output_sha256") == plate_pin.sha256,
             "SKU_PHOTOGRAPHY_RECEIPT_MISMATCH", "Photo must come from the original SKU receipt")
    plate = sku_scene_plate_bytes(frozen=frozen, scene_path=plate_pin.path, response=response)
    catalog = strict_json(_pinned_bytes(catalog_pin, 1024 * 1024, "SKU photography template catalog"))
    facts = inputs["facts"]
    entries = [entry for entry in catalog["templates"] if entry["slot"] == identity["slot"]
               and entry["pieces_per_sales_unit"] == facts["pieces_per_sales_unit"]]
    _require(catalog.get("schema") == "sku-photography-template-catalog/1" and len(entries) == 1,
             "SKU_PHOTOGRAPHY_TEMPLATE_REQUIRED", "Expected one registered SVG for this slot and quantity")
    entry, = entries
    root = catalog_pin.path.parent.resolve()
    template_path = (root / entry["svg"]["relative_path"]).resolve()
    font_path = (root / entry["font"]["relative_path"]).resolve()
    _require(template_path.is_relative_to(root) and font_path.is_relative_to(root)
             and type(renderer) is SkuSvgRenderer and renderer.font == font_path,
             "SKU_PHOTOGRAPHY_TEMPLATE_SCOPE", "Template and font must come from the configured library")
    font_pin = EvidencePin(font_path, entry["font"]["sha256"])
    _pinned_bytes(font_pin, 32 * 1024 * 1024, "SKU photography font")
    raw = _pinned_bytes(EvidencePin(template_path, entry["svg"]["sha256"]), 1024 * 1024, "SKU photography SVG")
    svg, nodes, urls, families, canvas = _svg_info(raw)
    required_objects = {"photo": "image", "spec": "text", "quantity": "text"}
    _require(svg.get("data-production-line") == "SKU" and set(nodes) == set(required_objects)
             and all(nodes[key]["kind"] == kind for key, kind in required_objects.items())
             and not urls and families == {entry["font"]["family"]},
             "SKU_PHOTOGRAPHY_TEMPLATE_INVALID", "Expected one photo slot, two empty text slots and no external assets")
    _require(all(not len(nodes[key]["element"]) and not (nodes[key]["element"].text or "").strip()
                 for key in ("spec", "quantity")), "SKU_PHOTOGRAPHY_TEMPLATE_INVALID", "Copy fields must be empty")
    with Image.open(BytesIO(plate)) as image:
        size = list(image.size)
    _require(canvas["width"] == canvas["height"] and canvas["view_box"] == [0, 0, canvas["width"], canvas["height"]],
             "SKU_PHOTOGRAPHY_TEMPLATE_INVALID", "Expected a square template with one full-frame plate")
    svg.set("width", str(size[0]))
    svg.set("height", str(size[1]))
    nodes["photo"]["element"].set("href", "data:image/png;base64," + b64encode(plate).decode("ascii"))
    labels = dict(spec=facts["size_or_spec"] + " 码", quantity=entry["quantity_label"])
    for key, text in labels.items():
        nodes[key]["element"].text = text
    image = renderer._rasterize(ET.tostring(svg, encoding="utf-8"), font_path, entry["font"]["family"])
    with Image.open(BytesIO(image), formats=("PNG",)) as result:
        _require(list(result.size) == size, "SKU_PHOTOGRAPHY_RENDER_GEOMETRY", "Template must retain the complete square photo")
        result.verify()
    _pinned_bytes(font_pin, 32 * 1024 * 1024, "SKU photography font")
    return image, dict(identity=identity, frozen_sha256=frozen.sha256, plate_sha256=plate_pin.sha256,
        catalog_sha256=catalog_pin.sha256, template_id=entry["template_id"], template_sha256=entry["svg"]["sha256"],
        output_sha256=sha256(image).hexdigest(), size=size, labels=labels)


def check_sku_photography(*, frozen, image_pin, observation_pin=None, product_photo_pin=None,
                          codex_visual_queue=None, badcase_root=None, **render_inputs):
    """Replay the exact SVG and judge only supplied image-bound visual observations."""
    image = _pinned_bytes(image_pin, 20 * 1024 * 1024, "final SKU photography PNG")
    approved, render = render_sku_photography(frozen=frozen, **render_inputs)
    facts = frozen.read()["inputs"]["facts"]
    observed = None
    if observation_pin is not None:
        observed = strict_json(_pinned_bytes(observation_pin, 1024 * 1024, "SKU photography observation"))
        _require(observed.get("schema") == "sku-photography-observation/1" and observed.get("identity") == render["identity"]
                 and observed.get("output_sha256") == image_pin.sha256
                 and type(observed.get("observer")) is str and observed["observer"].strip(),
                 "SKU_PHOTOGRAPHY_OBSERVATION_MISMATCH", "Observations must bind this exact image and SKU")
    checks = {"template_replay": dict(status="PASS" if approved == image else "FAIL",
        reason=None if approved == image else "成图与工单经原 SVG 套版后的结果不一致")}
    expected = dict(size_label=render["labels"]["spec"], quantity_label=render["labels"]["quantity"],
                    product_count=facts["pieces_per_sales_unit"], products_overlap=False, structure_matches=True)
    observer_code = None
    pending_packet = None
    if codex_visual_queue is not None:
        from ecommerce_visual.entrypoints.codex_visual_review import prepare_codex_visual_review

        ref = frozen.read()["inputs"]["references"]["product"]
        _require(observation_pin is None and product_photo_pin is not None and product_photo_pin.sha256 == ref["sha256"],
                 "SKU_PHOTOGRAPHY_OBSERVATION_MISMATCH", "Codex review requires the original work-order product photo")
        if approved == image:
            packet = prepare_codex_visual_review(queue_root=codex_visual_queue, kind="sku", image_pin=image_pin,
                references={ref["asset_id"]: product_photo_pin}, binding=dict(identity=render["identity"],
                output_sha256=image_pin.sha256, frozen_sha256=frozen.sha256, checks=expected))
            path = packet.path.with_name("observation.json")
            if path.is_file():
                observed = strict_json(path.read_bytes())
                _require(observed.get("codex_request_sha256") == packet.sha256 and observed.get("output_sha256") == image_pin.sha256
                         and observed.get("identity") == render["identity"],
                         "SKU_PHOTOGRAPHY_OBSERVATION_MISMATCH", "Saved Codex response belongs to another image")
            else:
                observer_code = "CODEX_VISUAL_REVIEW_PENDING"
                pending_packet = dict(path=str(packet.path), sha256=packet.sha256)
    elif product_photo_pin is not None:
        _require(observation_pin is None and product_photo_pin.sha256 == frozen.read()["inputs"]["references"]["product"]["sha256"],
                 "SKU_PHOTOGRAPHY_OBSERVATION_MISMATCH", "Automatic review requires the original work-order product photo")
        if approved == image:
            from ecommerce_visual.quality.engine_r01.carousel_openai_observer import observe_sku_photography

            try:
                observed = observe_sku_photography(image_pin=image_pin, reference_pin=product_photo_pin, expected=expected)
            except TaskError as error:
                observer_code = error.code
            else:
                observed.update(schema="sku-photography-observation/1", identity=render["identity"],
                                output_sha256=image_pin.sha256)
    reasons = dict(size_label="尺码文字与工单不一致", quantity_label="装数文字与工单不一致",
                   product_count="画面里的商品件数与工单不一致", products_overlap="商品相互重叠",
                   structure_matches="商品结构与实拍不一致")
    findings = observed.get("findings") if observed is not None else dict.fromkeys(expected)
    _require(type(findings) is dict and set(findings) == set(expected)
             and all(value is None or type(value) is type(expected[key]) for key, value in findings.items())
             and (findings["product_count"] is None or findings["product_count"] >= 0),
             "SKU_PHOTOGRAPHY_OBSERVATION_INVALID", "Use a value or null for each required observation")
    for key, value in expected.items():
        actual = findings[key]
        matches = ("".join(actual.split()) == "".join(value.split())
                   if isinstance(actual, str) and isinstance(value, str) else actual == value)
        checks[key] = dict(expected=value, observed=actual,
            status="PENDING_HUMAN_REVIEW" if actual is None else "PASS" if matches else "FAIL",
            reason="看不清，请人工核对" if actual is None else reasons[key] if not matches else None)
    states = {check["status"] for check in checks.values()}
    status = "REJECTED" if "FAIL" in states else "PENDING_HUMAN_REVIEW" if "PENDING_HUMAN_REVIEW" in states else "PASS_LOCAL_QA"
    receipt = dict(schema="sku-photography-qa/1", status=status, identity=render["identity"],
                   output_sha256=image_pin.sha256, replay=render, checks=checks,
                   observation_sha256=observation_pin.sha256 if observation_pin else None,
                   formal_release=False)
    if product_photo_pin is not None:
        receipt["automatic_observation"] = observed
        receipt["automatic_observer_code"] = observer_code
    if pending_packet is not None:
        receipt["codex_visual_request"] = pending_packet
    if status == "REJECTED" and badcase_root is not None:
        case = Path(badcase_root) / ("case-" + sha256(_json_bytes(receipt)).hexdigest())
        _write(case / "image.png", image)
        if observed is not None:
            observation_bytes = (_pinned_bytes(observation_pin, 1024 * 1024, "SKU photography observation")
                                 if observation_pin is not None else _json_bytes(observed))
            _write(case / "observation.json", observation_bytes)
        _write(case / "qa.json", _json_bytes(receipt))
        receipt["badcase_path"] = str(case.resolve())
    return receipt


def prepare_sku_photography_signoff(*, frozen, image_pin, qa_pin):
    """Prepare the exact current local QA result for independent sign-off."""
    _pinned_bytes(image_pin, 20 * 1024 * 1024, "current SKU sign-off image")
    qa = strict_json(_pinned_bytes(qa_pin, 8 * 1024 * 1024, "current SKU QA"))
    body = frozen.read()
    _require(body["identity"]["module"] == "SKU" and body["inputs"].get("scope") == PHOTOGRAPHY_SCOPE
             and qa.get("schema") == "sku-photography-qa/1" and qa.get("identity") == body["identity"]
             and qa.get("output_sha256") == image_pin.sha256
             and qa.get("replay", {}).get("frozen_sha256") == frozen.sha256
             and qa["replay"].get("output_sha256") == image_pin.sha256,
             "SKU_SIGNOFF_IMAGE_MISMATCH", "SKU sign-off must cover the exact current image and QA Run")
    checks = qa.get("checks", {})
    _require(qa.get("status") == "PASS_LOCAL_QA"
             and set(checks) == {"template_replay", "size_label", "quantity_label", "product_count",
                                 "products_overlap", "structure_matches"}
             and all(row["status"] == "PASS" for row in checks.values()),
             "SKU_SIGNOFF_QA_NOT_PASSED", "All current SKU QA checks must pass before sign-off")
    return dict(schema="sku-photography-signoff-request/1", status="AWAITING_REVIEWER",
                binding=dict(identity=qa["identity"], frozen_sha256=frozen.sha256,
                             output_sha256=image_pin.sha256, qa_sha256=qa_pin.sha256,
                             template_sha256=qa["replay"]["template_sha256"]),
                check_results=checks, facts=body["inputs"]["facts"], delivery_authorized=False)


def record_sku_photography_signoff(*, frozen, image_pin, qa_pin, approval_pin):
    """Accept a separately supplied reviewer decision, never self-approve a QA result."""
    request = prepare_sku_photography_signoff(frozen=frozen, image_pin=image_pin, qa_pin=qa_pin)
    approval = strict_json(_pinned_bytes(approval_pin, 1024 * 1024, "independent SKU sign-off"))
    _require(approval.get("schema") == "sku-photography-signoff/1" and approval.get("status") == "APPROVED"
             and approval.get("binding") == request["binding"]
             and all(type(approval.get(key)) is str and approval[key].strip() for key in ("reviewer", "source_ref")),
             "SKU_SIGNOFF_APPROVAL_MISMATCH", "Independent approval must identify the current SKU, image, and QA record")
    return dict(schema="sku-photography-signed-review/1", status="SIGNOFF_RECORDED", binding=request["binding"],
                approval_sha256=approval_pin.sha256, reviewer=approval["reviewer"], delivery_authorized=False)
