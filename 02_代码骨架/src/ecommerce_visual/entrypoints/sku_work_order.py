"""Render one real SKU work order through host-pinned sources for local acceptance."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image

from ecommerce_visual.entrypoints.sku_render_trial import read_sku_style_reference, select_sku_template
from ecommerce_visual.production.candidates.mcs_identity import FrozenTask, TaskIdentity, TaskError, freeze_candidate, verify_return_identity


def prepare_shared_sku_reference(*, bindings, identity, source_identity, catalogs,
                                 source_asset_id, target_asset_id, reference_sha256, shared_subject=False):
    """Prepare an immutable offline reference for one SKU, using separately granted scope.

    Both registry records may point to the same underlying file.  Packaging quantity
    belongs to the target order; it does not determine the number of source photos.
    This does not establish that a photo contains a complete isolated single item.
    """
    from ecommerce_visual.entrypoints.product_query import query_product
    from ecommerce_visual.entrypoints.product_asset_query import query_product_assets
    from ecommerce_visual.product_facts.content_binding import make_content_binding

    target = bindings.resolve(identity)
    source = bindings.resolve(source_identity)
    if target.product_id != source.product_id:
        raise TaskError("SKU_FACT_IDENTITY_MISMATCH", "Shared reference must belong to the same product")
    if any(type(asset_id) is not str or not asset_id.strip() for asset_id in (source_asset_id, target_asset_id)):
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Both scopes require an explicit registered asset ID")
    if type(shared_subject) is not bool or (shared_subject and source_asset_id != target_asset_id):
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "A shared subject must use one identical registered asset ID")

    def read_order(assigned, asset_id):
        context = dict(product_id=assigned.product_id, sku_id=assigned.sku_id,
                       production_line="SKU", task_id=assigned.task_id, run_id=assigned.run_id)
        product_path, product_pin = catalogs["product"]
        product = query_product(config_path=product_path, config_sha256=product_pin,
                                product_id=assigned.product_id, sku_id=assigned.sku_id, task_context=context)
        binding = make_content_binding(context, product["fingerprints"])
        photo_path, photo_pin = catalogs["photo"]
        selected = query_product_assets(catalog_path=photo_path, catalog_sha256=photo_pin,
            product_id=assigned.product_id, sku_id=assigned.sku_id,
            task_context=dict(context, image_slot_id=assigned.slot), asset_id=asset_id, require_material=True,
            shared_sku_subject=shared_subject)
        if len(selected["candidates"]) != 1:
            raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Expected one exact registered reference")
        candidate, = selected["candidates"]
        if candidate["sha256"] != reference_sha256:
            raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Reference differs from the expected shared bytes")
        return product, binding, candidate

    source_product, source_binding, source_photo = read_order(source, source_asset_id)
    target_product, target_binding, target_photo = read_order(target, target_asset_id)
    if (source_binding["product_sha256"] != target_binding["product_sha256"]
            or any(source_product["sku"][field] != target_product["sku"][field]
                   for field in ("color", "size_or_spec"))):
        raise TaskError("SKU_FACT_IDENTITY_MISMATCH", "Shared reference requires matching product, color and size")
    raw = Path(target_photo["file_path"]).read_bytes()
    if sha256(raw).hexdigest() != reference_sha256:
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Shared reference changed after lookup")
    try:
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Expected one reference image")
            image.load()
            size = list(image.size)
    except (OSError, SyntaxError) as exc:
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Shared reference is unreadable") from exc
    frozen_inputs = dict(scope="OFFLINE_REFERENCE_REVIEW", source_identity=source.to_dict(),
        source_content_binding=source_binding, content_binding=target_binding,
        source_asset=dict(asset_id=source_photo["asset_id"], version=source_photo["version"], sha256=reference_sha256),
        target_asset=dict(asset_id=target_photo["asset_id"], version=target_photo["version"], sha256=reference_sha256),
        catalog_pins={key: catalogs[key][1] for key in ("product", "photo")},
        image_size=size, pieces_per_sales_unit=target_product["sku"]["packaging"]["pieces_per_sales_unit"])
    if shared_subject:
        frozen_inputs["shared_subject"] = True
    frozen = freeze_candidate(target, frozen_inputs)
    return dict(status="REFERENCE_VERIFIED", frozen=frozen, photo_bytes=raw,
                subject_geometry_status="REVIEW_REQUIRED", generation_authorized=False)


def plan_shared_sku_layout(*, bindings, identity, reference, catalogs, canvas_ratio):
    """Plan one independent SKU layout using the live, verified template slots.

    Slot rectangles are placement limits. The actual single-product geometry and
    visual acceptance must be established before filling any slot or rendering.
    """
    from ecommerce_visual.entrypoints.template_query import query_template
    from ecommerce_visual.repositories.product.reader import strict_json

    assigned = bindings.resolve(identity)
    if (type(reference) is not dict or reference.get("status") != "REFERENCE_VERIFIED"
            or type(reference.get("frozen")) is not FrozenTask):
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "An independently verified SKU reference is required")
    snapshot = reference["frozen"].read()
    if snapshot["identity"] != assigned.to_dict():
        raise TaskError("SKU_RUN_BINDING_MISMATCH", "Reference belongs to a different SKU Run")
    inputs = snapshot["inputs"]
    if inputs.get("scope") != "OFFLINE_REFERENCE_REVIEW":
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Expected a shared offline reference")
    source = TaskIdentity(**inputs["source_identity"])
    pin = inputs["target_asset"]["sha256"]
    if type(reference.get("photo_bytes")) is not bytes or sha256(reference["photo_bytes"]).hexdigest() != pin:
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Reference bytes differ from the frozen record")
    current = prepare_shared_sku_reference(bindings=bindings, identity=assigned, source_identity=source,
        catalogs=catalogs, source_asset_id=inputs["source_asset"]["asset_id"],
        target_asset_id=inputs["target_asset"]["asset_id"], reference_sha256=pin,
        shared_subject=inputs.get("shared_subject", False))
    if current["frozen"] != reference["frozen"]:
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Material or product evidence changed; prepare a new reference")

    quantity = inputs["pieces_per_sales_unit"]
    context = dict(inputs["content_binding"]["task_context"], image_slot_id=assigned.slot)
    template_path, template_pin = catalogs["template"]
    result = query_template(catalog_path=template_path, catalog_sha256=template_pin, task_context=context,
        canvas_ratio=canvas_ratio, pieces_per_sales_unit=quantity, require_complete=True)
    selected = result["selected"]
    if selected["use_status"] not in ("OFFLINE_SCOPE_MATCH", "MATERIAL_SCOPE_MATCH"):
        raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Template use is not approved for this SKU scope")
    # Read the very same descriptor already validated by query_template, never a second template choice.
    raw = Path(template_path).read_bytes()
    if sha256(raw).hexdigest() != template_pin:
        raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Template catalog changed after selection")
    row, = [item for item in strict_json(raw)["templates"]
            if (item["template_id"], item["version"]) == (selected["template_id"], selected["version"])]
    slots = [slot for slot in row["descriptor"]["image_slots"] if slot["role"] == "PRODUCT"]
    if len(slots) != quantity:
        raise TaskError("SKU_TEMPLATE_QUANTITY_MISMATCH", "Template positions differ from the sales quantity")
    placements = []
    for slot in slots:
        if slot["transform_chain"] or slot["fill_mode"] != "FIT_NO_CROP":
            raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Placement requires an untransformed non-cropping slot")
        placements.append(dict(slot_id=slot["slot_id"], object_id=slot["object_id"],
            bounds={key: slot[key] for key in ("x", "y", "width", "height")},
            source_sha256=pin, fit_mode="FIT_NO_CROP", preserve_aspect_ratio=True))
    plan = freeze_candidate(assigned, dict(scope="OFFLINE_SKU_PLACEMENT_PLAN", reference_sha256=reference["frozen"].sha256,
        content_binding=inputs["content_binding"], template_catalog_sha256=template_pin,
        template_ref=dict(asset_id=selected["template_id"], version=selected["version"], sha256=selected["source_ref"]["sha256"]),
        canvas=selected["canvas_ratio"], pieces_per_sales_unit=quantity, placements=placements))
    return dict(status="PLACEMENT_PLAN_PREPARED", frozen=plan, subject_geometry_status="REVIEW_REQUIRED",
                generation_authorized=False)


def check_shared_sku_geometry(*, bindings, identity, reference, plan, catalogs, subject_mask, geometry_review):
    """Check the exact current placement plan against one pinned, reviewed subject mask.

    Only geometry is calculated. The original pixels, mask and placement plan are
    never modified and the result has no rendering authorization.
    """
    from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
    from ecommerce_visual.rendering.product_fitter import FitError, PinnedImage, _open_image

    assigned = bindings.resolve(identity)
    if (type(plan) is not dict or plan.get("status") != "PLACEMENT_PLAN_PREPARED"
            or type(plan.get("frozen")) is not FrozenTask):
        raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "A frozen placement plan is required")
    snapshot = plan["frozen"].read()
    if snapshot["identity"] != assigned.to_dict():
        raise TaskError("SKU_RUN_BINDING_MISMATCH", "Placement belongs to another SKU Run")
    inputs = snapshot["inputs"]
    current = plan_shared_sku_layout(bindings=bindings, identity=assigned, reference=reference,
        catalogs=catalogs, canvas_ratio=inputs["canvas"])
    if current["frozen"] != plan["frozen"]:
        raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Placement or live source evidence changed")

    if type(subject_mask) is not PinnedImage or type(geometry_review) is not EvidencePin:
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Pinned single-subject mask and geometry review required")
    pin = inputs["placements"][0]["source_sha256"]
    binding = dict(product_id=assigned.product_id, product_sha256=inputs["content_binding"]["product_sha256"],
                   source_sha256=pin, mask_sha256=subject_mask.sha256)
    try:
        review = geometry_review.read()
        if (type(review) is not dict or review.get("binding") != binding
                or review.get("scope") not in ("SYNTHETIC_TEST_ONLY", "LOCAL_VISUAL_REVIEW")
                or type(review.get("subject_count")) is not int or review["subject_count"] != 1
                or review.get("complete_subject") is not True
                or type(review.get("reviewer")) is not str or not review["reviewer"].strip()):
            raise ValueError("Single complete subject review does not match the referenced material")
        image = _open_image(PinnedImage(reference["photo_bytes"], pin))
        mask = _open_image(subject_mask, mask=True)
        if mask.size != image.size:
            raise ValueError("Mask dimensions differ from the orientation-corrected photograph")
    except (FitError, OSError, ValueError, TypeError, KeyError) as exc:
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", str(exc)) from exc

    subject = mask.getbbox()
    geometry = _checked_sku_positions(inputs, subject, pin)
    verified = freeze_candidate(assigned, dict(scope="OFFLINE_SKU_GEOMETRY_REVIEW", placement_plan_sha256=plan["frozen"].sha256,
        review_sha256=geometry_review.sha256, review_scope=review["scope"], subject_mask_sha256=subject_mask.sha256,
        source_subject_bounds=list(subject), placements=geometry))
    return dict(status="PLACEMENT_GEOMETRY_VERIFIED", frozen=verified, generation_authorized=False)


def _checked_sku_positions(inputs, subject, pin):
    from fractions import Fraction
    from itertools import combinations
    from ecommerce_visual.quality.engine_r01.layout_quality import _inside, _overlap
    from ecommerce_visual.rendering.product_fitter import FitTransform

    subject_width, subject_height = subject[2] - subject[0], subject[3] - subject[1]
    canvas_x, canvas_y, canvas_width, canvas_height = inputs["canvas"]["view_box"]
    canvas = (canvas_x, canvas_y, canvas_x + canvas_width, canvas_y + canvas_height)
    slots = []
    for placement in inputs["placements"]:
        box = placement["bounds"]
        x, y, width, height = (Fraction(str(box[key])) for key in ("x", "y", "width", "height"))
        bounds = (x, y, x + width, y + height)
        if width <= 0 or height <= 0 or not _inside(bounds, canvas):
            raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Product slot crosses the canvas boundary")
        slots.append((placement, bounds))
    # A single scale for every instance also keeps identical products at identical visual size.
    scale = min(min((box[2] - box[0]) / subject_width, (box[3] - box[1]) / subject_height) for _, box in slots)
    placed = []
    for placement, bounds in slots:
        x = (bounds[0] + bounds[2] - subject_width * scale) / 2
        y = (bounds[1] + bounds[3] - subject_height * scale) / 2
        transform = FitTransform(scale, 0, x - subject[0] * scale, y - subject[1] * scale)
        left, top = transform.apply(subject[:2])
        right, bottom = transform.apply(subject[2:])
        box = (left, top, right, bottom)
        if not _inside(box, bounds) or not _inside(box, canvas):
            raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Product would be cropped or leave its assigned slot")
        placed.append((placement, transform, box))
    for (_, _, first), (_, _, second) in combinations(placed, 2):
        if _overlap(first, second) > 0:
            raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Placed products overlap")

    def rational(value):
        return [value.numerator, value.denominator]

    return [dict(object_id=placement["object_id"], source_sha256=pin,
                 scale=rational(transform.a), translation=[rational(transform.x), rational(transform.y)],
                 subject_bounds=[rational(value) for value in box])
            for placement, transform, box in placed]


def prepare_shared_sku_render_input(*, bindings, identity, reference, plan, catalogs,
                                    subject_mask, geometry_review, template_bytes):
    """Connect the live reference and geometry gate to SKU renderer preparation only."""
    from ecommerce_visual.production.candidates.sku_svg_renderer import SkuSvgRenderer

    geometry = check_shared_sku_geometry(bindings=bindings, identity=identity, reference=reference,
        plan=plan, catalogs=catalogs, subject_mask=subject_mask, geometry_review=geometry_review)
    svg = SkuSvgRenderer.prepare_shared_subject(plan=plan['frozen'], geometry=geometry['frozen'],
        svg=template_bytes, photo=reference['photo_bytes'], subject_mask=subject_mask)
    bound = freeze_candidate(bindings.resolve(identity), dict(scope='OFFLINE_SKU_RENDER_INPUT',
        geometry_sha256=geometry['frozen'].sha256, placement_plan_sha256=plan['frozen'].sha256,
        prepared_svg_sha256=sha256(svg).hexdigest()))
    return dict(status='RENDER_INPUT_PREPARED', frozen=bound, geometry=geometry['frozen'],
                svg_bytes=svg, generation_authorized=False)


def verify_sku_renderer_return(*, frozen, receipt_identity, returned, canvas):
    """Validate the native SKU callback response before using its PNG."""
    verify_return_identity(frozen, returned)
    if "constraint_manifest" in receipt_identity and returned.get("constraint_manifest") != receipt_identity["constraint_manifest"]:
        raise TaskError("RECEIPT_MANIFEST_MISMATCH", "SKU renderer must echo the frozen manifest reference")
    if returned.get("dispatcher_selection_sha256") != receipt_identity.get("dispatcher_selection_sha256"):
        raise TaskError("RECEIPT_DISPATCHER_SELECTION_MISMATCH", "SKU renderer must echo the original selection")
    png = returned["png"]
    with Image.open(BytesIO(png), formats=("PNG",)) as image:
        if image.size != (canvas["width"], canvas["height"]):
            raise TaskError("SKU_PNG_SIZE_MISMATCH", "PNG does not match the selected template dimensions")
        image.load()
    return png


def prepare_shared_sku_batch(*, work_order, requests_by_run, catalogs, max_workers=4):
    """Run independent offline preparations for the SKU children of an existing Codex order."""
    from concurrent.futures import ThreadPoolExecutor
    from copy import deepcopy
    from ecommerce_visual.entrypoints.codex_work_orders import VERSION
    from ecommerce_visual.entrypoints.product_query import query_product
    from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings
    from ecommerce_visual.repositories.product.sku_source import digest

    order = deepcopy(work_order)
    jobs = deepcopy(requests_by_run)
    sources = {key: (Path(catalogs[key][0]), catalogs[key][1]) for key in ("product", "photo", "template")}
    if (type(order) is not dict or order.get("version") != VERSION
            or order.get("record_sha256") != digest({k: v for k, v in order.items() if k != "record_sha256"})
            or order.get("catalog_sha256") != sources["product"][1]):
        raise TaskError("CODEX_WORK_ORDER_CHANGED", "Expected the original pinned Codex work order")
    children = [child for child in order["child_orders"] if child["order"]["production_line"] == "SKU"]
    if len(children) != 1 or children[0]["status"] != "WAITING_PREFLIGHT":
        raise TaskError("SKU_ASSIGNMENTS_REQUIRED", "A prepared SKU child order is required")
    tasks = children[0]["tasks"]
    identities = [TaskIdentity(**task["identity"]) for task in tasks]
    bindings = SkuRunBindings(identities)
    by_run = {identity.run_id: identity for identity in identities}
    if type(jobs) is not dict or set(jobs) - by_run.keys():
        raise TaskError("SKU_RUN_UNASSIGNED", "Preparation requests must belong to this SKU child order")
    if type(max_workers) is not int or max_workers < 1:
        raise ValueError("max_workers must be a positive integer")

    def prepare(task):
        identity = TaskIdentity(**task["identity"])
        stages = {}
        result = dict(identity=identity.to_dict(), stages=stages, generation_authorized=False)
        try:
            job = jobs.get(identity.run_id)
            required = {"source_run_id", "source_asset_id", "target_asset_id", "reference_sha256", "canvas_ratio",
                        "subject_mask", "geometry_review"}
            if type(job) is not dict or not required <= set(job) <= required | {"shared_subject", "template_bytes"}:
                raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Explicit preparation inputs are required for this Run")
            source = by_run.get(job["source_run_id"])
            if source is None:
                raise TaskError("SKU_RUN_UNASSIGNED", "Source Run is outside this SKU child order")
            expected = task["specification_request"]
            context = dict(product_id=identity.product_id, sku_id=identity.sku_id, production_line="SKU",
                           task_id=identity.task_id, run_id=identity.run_id)
            product = query_product(config_path=sources["product"][0], config_sha256=sources["product"][1],
                                    product_id=identity.product_id, sku_id=identity.sku_id, task_context=context)
            record = product["sku"]
            if (expected != dict(context, image_slot_id=identity.slot, color=record["color"],
                                 size_or_spec=record["size_or_spec"], pieces_per_sales_unit=record["packaging"]["pieces_per_sales_unit"])
                    or any(product["fingerprints"][key] != task["sku_evidence"]["fingerprints"][key]
                           for key in ("product_sha256", "sku_sha256"))):
                raise TaskError("SKU_FACT_IDENTITY_MISMATCH", "Order facts differ from the current pinned product")
            reference = prepare_shared_sku_reference(bindings=bindings, identity=identity, source_identity=source,
                catalogs=sources, source_asset_id=job["source_asset_id"], target_asset_id=job["target_asset_id"],
                reference_sha256=job["reference_sha256"], shared_subject=job.get("shared_subject", False))
            stages["reference"] = reference["frozen"]
            plan = plan_shared_sku_layout(bindings=bindings, identity=identity, reference=reference,
                catalogs=sources, canvas_ratio=job["canvas_ratio"])
            stages["placement"] = plan["frozen"]
            if "template_bytes" in job:
                prepared = prepare_shared_sku_render_input(bindings=bindings, identity=identity, reference=reference,
                    plan=plan, catalogs=sources, subject_mask=job["subject_mask"],
                    geometry_review=job["geometry_review"], template_bytes=job["template_bytes"])
                stages["geometry"] = prepared["geometry"]
                stages["render_input"] = prepared["frozen"]
                return dict(result, status="RENDER_INPUT_PREPARED")
            geometry = check_shared_sku_geometry(bindings=bindings, identity=identity, reference=reference,
                plan=plan, catalogs=sources, subject_mask=job["subject_mask"], geometry_review=job["geometry_review"])
            stages["geometry"] = geometry["frozen"]
            return dict(result, status="GEOMETRY_READY_FOR_REVIEW")
        except (ValueError, OSError) as error:
            return dict(result, status="BLOCKED", error=dict(code=getattr(error, "code", None), message=str(error)))
        except Exception as error:
            return dict(result, status="ERROR", error=dict(type=type(error).__name__, message=str(error)))

    with ThreadPoolExecutor(max_workers=min(max_workers, len(tasks))) as pool:
        results = list(pool.map(prepare, tasks))
    return dict(order_id=order["order_id"], child_order_id=children[0]["child_order_id"],
                order_sha256=order["record_sha256"], results=results, generation_authorized=False)


def render_sku_work_order(
    *, bindings, identity, owner_facts, templates, canvas_ratio, photo_bytes, photo_sha256, render,
    checked_pc03=None, shared_render_input=None,
):
    """Use confirmed SKU facts and return a PNG bound to the exact review Run."""
    assigned = bindings.resolve(identity)
    confirmed = owner_facts.read_for_run(bindings, assigned)
    if (confirmed["status"] != "OWNER_FACTS_ACCEPTED_CANDIDATE"
            or confirmed["identity"] != assigned.to_dict()):
        raise TaskError("SKU_FACT_IDENTITY_MISMATCH", "Confirmed SKU facts must match this Run")
    facts = confirmed["facts"]
    if sha256(photo_bytes).hexdigest() != photo_sha256:
        raise TaskError("SKU_PHOTO_PIN_MISMATCH", "Product photograph differs from the host pin")
    roles = {}
    if checked_pc03 is not None:
        from ecommerce_visual.entrypoints.daily_pc03 import selected_roles

        roles = selected_roles(checked_pc03)
    style = read_sku_style_reference(assigned, templates, bindings.style_for(assigned),
                                     checked_style=roles.get("STYLE"))
    template_ref = roles.get("TEMPLATE", {}).get("reference", {})
    selected = select_sku_template(templates, slot=assigned.slot, canvas_ratio=canvas_ratio,
                                   template_id=template_ref.get("asset_id"), template_version=template_ref.get("version"))
    inspected = templates.inspect_template(
        selected["template_id"], selected["version"], production=False,
        context={"production_line": "SKU", "module_scope": assigned.slot, "canvas_ratio": canvas_ratio,
                 "product_id": assigned.product_id, "sku_id": assigned.sku_id},
    )
    slots = [item["object_id"] for item in selected["image_slots"] if item["role"] == "PRODUCT"]
    if len(slots) != facts["pieces_per_sales_unit"]:
        raise TaskError("SKU_TEMPLATE_QUANTITY_MISMATCH", "Template product positions must match the confirmed count")
    inputs = {
        "scope": "REAL_PRODUCT_LOCAL_REVIEW", "facts": facts, "fact_sources": confirmed["sources"],
        "style_reference": style, "photo_sha256": photo_sha256, "template_id": selected["template_id"],
        "template_version": selected["version"], "template_sha256": inspected["actual_sha256"],
        "canvas": inspected["canvas"], "product_objects": slots,
    }
    if shared_render_input is not None:
        from ecommerce_visual.production.candidates.sku_svg_renderer import SkuSvgRenderer

        plan = shared_render_input['plan']['inputs']
        if (checked_pc03 is None or plan['template_ref'] != dict(asset_id=inputs['template_id'],
                version=inputs['template_version'], sha256=inputs['template_sha256'])
                or plan['pieces_per_sales_unit'] != facts['pieces_per_sales_unit']
                or [item['object_id'] for item in plan['placements']] != slots):
            raise TaskError('SKU_DAILY_TEMPLATE_MISMATCH', 'Shared placement differs from the daily master')
        fonts = selected['font_dependencies']
        local_template = roles.get('TEMPLATE', {}).get('evidence', {}).get('local_sku_render_authorized') is True
        if (len(fonts) != 1 or fonts[0]['license_status'] not in (
                ('APPROVED', 'REVIEW_REQUIRED') if local_template else ('APPROVED',))
                or fonts != shared_render_input['font_dependencies']):
            raise TaskError('SKU_TEMPLATE_USE_DENIED', 'Approved template font is required')
        inputs['shared_subject_render'] = dict(shared_render_input,
            font_sha256=fonts[0]['file_ref']['sha256'], font_family=fonts[0]['family'],
            style_tone=SkuSvgRenderer.template_tone(roles.get("STYLE")),
            include_color=not local_template)
    if checked_pc03 is None:
        frozen = freeze_candidate(assigned, inputs)
        receipt_identity = dict(identity=assigned.to_dict(), frozen_sha256=frozen.sha256)
    else:
        from ecommerce_visual.entrypoints.daily_manifest_order import bind_daily_frozen_order
        frozen, receipt_identity = bind_daily_frozen_order(identity=assigned, inputs=inputs, checked=checked_pc03)
    returned = render(frozen, inspected["template_bytes"], photo_bytes)
    png = verify_sku_renderer_return(frozen=frozen, receipt_identity=receipt_identity, returned=returned, canvas=canvas_ratio)
    return frozen, {
        **receipt_identity,
        "png_sha256": sha256(png).hexdigest(), "png": png, "render_status": "SUCCEEDED",
        "scope": "REAL_PRODUCT_LOCAL_REVIEW", "style_reference": style,
    }


def render_daily_sku_work_order(*, bindings, identity, owner_facts, templates, canvas_ratio,
                                photo_bytes, photo_sha256, render, pc03_host_path=None,
                                pc03_host_sha256=None, manifest_dir=None, compiled_result=None,
                                dispatcher=None, selection=None, shared_subject_evidence=None):
    """Daily SKU entry: check live PC03 and native render inputs before calling the renderer."""
    from ecommerce_visual.entrypoints.daily_pc03 import check_daily_pc03, selected_roles, block_entry

    if identity.module != "SKU":
        raise TaskError("SKU_DAILY_IDENTITY_INVALID", "Expected a SKU work order")
    checked = check_daily_pc03(identity=identity, pc03_host_path=pc03_host_path,
        pc03_host_sha256=pc03_host_sha256, manifest_dir=manifest_dir, compiled_result=compiled_result,
        dispatcher=dispatcher,selection=selection)
    roles = selected_roles(checked)
    reasons = []
    if type(photo_bytes) is not bytes or sha256(photo_bytes).hexdigest() != photo_sha256:
        reasons.append("SKU_PHOTO_PIN_MISMATCH")
    if "PHOTO" in roles and photo_sha256 not in {item["sha256"] for item in roles["PHOTO"]["evidence"]}:
        reasons.append("SKU_DAILY_PHOTO_MISMATCH")
    shared = roles.get('PHOTO', {}).get('shared_subject') is True
    shared_input = None
    if shared:
        checked = dict(checked, shared_subject_geometry_status='REVIEW_REQUIRED')
        if shared_subject_evidence is None:
            reasons.append('SKU_DAILY_PHOTO_MISMATCH')
        elif not reasons:
            try:
                shared_input = _daily_shared_render_input(bindings=bindings, identity=identity,
                    pc03_host_path=pc03_host_path, pc03_host_sha256=pc03_host_sha256,
                    photo_role=roles['PHOTO'], canvas_ratio=canvas_ratio, photo_sha256=photo_sha256,
                    evidence=shared_subject_evidence)
                checked = dict(checked, shared_subject_geometry_status='VERIFIED')
            except (ValueError, OSError, KeyError, TypeError) as error:
                reasons.append(getattr(error, 'code', 'SKU_DAILY_PHOTO_MISMATCH'))
                checked = dict(checked, shared_subject_geometry_status='BLOCKED', shared_subject_error=str(error))
    elif shared_subject_evidence is not None:
        reasons.append('SKU_DAILY_PHOTO_MISMATCH')
    checked = block_entry(checked, reasons)
    if not checked["constraint_handoff_ready"]:
        return checked
    if shared:
        from ecommerce_visual.production.candidates.sku_svg_renderer import SkuSvgRenderer
        template_role = roles.get("TEMPLATE", {})
        template_authorized = (template_role.get("use_status") == "MATERIAL_SCOPE_MATCH"
                               or template_role.get("evidence", {}).get("local_sku_render_authorized") is True)
        if (type(getattr(render, 'shared_subject_backend', None)) is not SkuSvgRenderer
                or not template_authorized):
            return block_entry(checked, ['SKU_DAILY_TEMPLATE_MISMATCH'])
    if checked["pc03"].get("dispatcher_selection_check", {}).get("status") != "PASS":
        raise TaskError("SKU_DAILY_DISPATCHER_REQUIRED", "Daily preparation requires the new dispatcher evidence")

    def checked_render(frozen, template_bytes, original_photo):
        snapshot = frozen.read()
        inputs = snapshot["inputs"]
        if snapshot["identity"] != identity.to_dict():
            raise TaskError("SKU_DAILY_ORDER_MISMATCH", "Renderer inputs belong to another order")
        evidence = checked["pc03"]["constraint_manifest"]["manifest"]["evidence"]["product"]
        spec = evidence["expected_specification"]
        facts = inputs["facts"]
        if (facts["size_or_spec"], facts["pieces_per_sales_unit"]) != (spec["size_or_spec"], spec["pieces_per_sales_unit"]):
            raise TaskError("SKU_DAILY_SPEC_MISMATCH", "Native facts differ from PC03")
        if ("STYLE" not in roles or inputs["style_reference"] != roles["STYLE"]["reference"]):
            raise TaskError("SKU_DAILY_STYLE_MISMATCH", "Native style differs from PC03")
        template = dict(asset_id=inputs["template_id"], version=inputs["template_version"], sha256=inputs["template_sha256"])
        if ("TEMPLATE" not in roles or template != roles["TEMPLATE"]["reference"]
                or sha256(template_bytes).hexdigest() != template["sha256"]):
            raise TaskError("SKU_DAILY_TEMPLATE_MISMATCH", "Native template differs from PC03")
        if ("PHOTO" not in roles or inputs["photo_sha256"] != photo_sha256
                or sha256(original_photo).hexdigest() != photo_sha256):
            raise TaskError("SKU_DAILY_PHOTO_MISMATCH", "Native photo differs from PC03")
        return render(frozen, template_bytes, original_photo)

    frozen, receipt = render_sku_work_order(bindings=bindings, identity=identity, owner_facts=owner_facts,
        templates=templates, canvas_ratio=canvas_ratio, photo_bytes=photo_bytes,
        photo_sha256=photo_sha256, render=checked_render, checked_pc03=checked,
        shared_render_input=shared_input)
    return dict(status="RENDERED_LOCAL_REVIEW", frozen=frozen, receipt=receipt, pc03=checked)


def _daily_shared_render_input(*, bindings, identity, pc03_host_path, pc03_host_sha256,
                               photo_role, canvas_ratio, photo_sha256, evidence):
    from base64 import b64encode
    from ecommerce_visual.repositories.product.reader import strict_json

    if type(evidence) is not dict or set(evidence) != {'subject_mask', 'geometry_review'}:
        raise TaskError('SKU_DAILY_PHOTO_MISMATCH', 'Explicit mask and geometry review required')
    path = Path(pc03_host_path).resolve()
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != pc03_host_sha256:
        raise TaskError('DAILY_PC03_HOST_CHANGED', 'PC03 host changed before shared geometry check')
    catalog_refs = strict_json(raw)['catalogs']
    catalogs = {key: ((path.parent / catalog_refs[key]['path']).resolve(), catalog_refs[key]['sha256'])
                for key in ('product', 'photo', 'template')}
    row, = photo_role['evidence']
    reference = prepare_shared_sku_reference(bindings=bindings, identity=identity, source_identity=identity,
        catalogs=catalogs, source_asset_id=row['asset_id'], target_asset_id=row['asset_id'],
        reference_sha256=photo_sha256, shared_subject=True)
    plan = plan_shared_sku_layout(bindings=bindings, identity=identity, reference=reference,
        catalogs=catalogs, canvas_ratio=canvas_ratio)
    mask = evidence['subject_mask']
    checked = check_shared_sku_geometry(bindings=bindings, identity=identity, reference=reference,
        plan=plan, catalogs=catalogs, subject_mask=mask, geometry_review=evidence['geometry_review'])
    if checked['frozen'].read()['inputs']['review_scope'] != 'LOCAL_VISUAL_REVIEW':
        raise TaskError('SKU_DAILY_PHOTO_MISMATCH', 'Daily production requires a local review of the actual subject')
    template_raw = catalogs['template'][0].read_bytes()
    if sha256(template_raw).hexdigest() != catalogs['template'][1]:
        raise TaskError('SKU_DAILY_TEMPLATE_MISMATCH', 'Template catalog changed before the render binding')
    template_ref = plan['frozen'].read()['inputs']['template_ref']
    row, = [row for row in strict_json(template_raw)['templates']
            if (row['template_id'], row['version']) == (template_ref['asset_id'], template_ref['version'])]
    return dict(plan=plan['frozen'].read(), geometry=checked['frozen'].read(),
        mask_sha256=mask.sha256, mask_base64=b64encode(mask.data).decode('ascii'),
        font_dependencies=row['descriptor']['font_dependencies'])


def submit_daily_sku_work_order_to_qa(*, expected_identity, request_pin, receipt_pin,
                                      manifest_dir, image_path, qa_profile, observation_pin=None, review_pin=None, formal_authority_pin=None,
                                      badcase_root=None, badcase_batch_id=None, quality_root=None, qa_execution_id=None,
                                      sku_replay=None, sku_scene_replay=None, sku_scene_review_pin=None):
    """Daily SKU QA, correlated to the original sales specification and render receipt."""
    from ecommerce_visual.entrypoints.pc04_qa_connection import submit_daily_manifest_to_qa

    if expected_identity.module != "SKU":
        raise TaskError("SKU_DAILY_QA_ORDER_MISMATCH", "Expected a SKU order")
    return submit_daily_manifest_to_qa(expected_identity=expected_identity,request_pin=request_pin,
        receipt_pin=receipt_pin,manifest_dir=manifest_dir,image_path=image_path,qa_profile=qa_profile,
        observation_pin=observation_pin, review_pin=review_pin,formal_authority_pin=formal_authority_pin,badcase_root=badcase_root,badcase_batch_id=badcase_batch_id,quality_root=quality_root,qa_execution_id=qa_execution_id,
        sku_replay=sku_replay, sku_scene_replay=sku_scene_replay, sku_scene_review_pin=sku_scene_review_pin)


