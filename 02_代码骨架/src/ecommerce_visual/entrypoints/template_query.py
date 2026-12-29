"""Common, read-only template selection by work-order line, slot, canvas and SKU count."""

from hashlib import sha256
from math import gcd
from pathlib import Path

from ecommerce_visual.adapters.resources.template_refs import TemplateAdapter, _svg_info, validate_descriptor
from ecommerce_visual.repositories.asset.reader import ReaderFactory
from ecommerce_visual.repositories.product.reader import strict_json


LINES = frozenset({"MAIN", "CAROUSEL", "SKU", "DETAIL"})


class TemplateQueryError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(f"{code}: {detail}")


def require(ok, code, detail):
    if not ok:
        raise TemplateQueryError(code, detail)


def _text(value):
    return type(value) is str and bool(value.strip()) and value.strip() == value


def _read(path, pin, code):
    raw = Path(path).read_bytes()
    require(sha256(raw).hexdigest() == pin, code, str(path))
    return raw


def _main_layout(reader, descriptor, canvas_ratio, context):
    """Read the pinned MAIN master and preserve explicit guide geometry."""
    source = descriptor["source_ref"]
    raw = reader.read_template_bytes(dict(root=source["root"],relative_path=source["relative_path"]),
        expected_sha256=source["sha256"],max_bytes=32*1024*1024)["bytes"]
    svg,nodes,_,_,canvas = _svg_info(raw)
    require(canvas == canvas_ratio and canvas_ratio["view_box"] == [0,0,canvas_ratio["width"],canvas_ratio["height"]],
            "TEMPLATE_QUERY_SOURCE_MISMATCH", "Template canvas differs")
    width,height = canvas_ratio["width"],canvas_ratio["height"]
    slots = descriptor["image_slots"]
    require(len(slots)==1 and slots[0]["role"]=="PRODUCT" and slots[0]["fill_mode"]=="FIT_NO_CROP"
            and not slots[0]["transform_chain"] and descriptor["fill_rules"]["allow_product_crop"] is False,
            "TEMPLATE_QUERY_DESCRIPTOR_INCOMPATIBLE", "Expected one non-distorting MAIN photo slot")
    metadata_nodes = [node for node in svg if node.tag == "{http://www.w3.org/2000/svg}metadata"]
    require(len(metadata_nodes)==1 and type(metadata_nodes[0].text) is str,
            "TEMPLATE_QUERY_DESCRIPTOR_INCOMPATIBLE", "Explicit template layout metadata required")
    metadata = strict_json(metadata_nodes[0].text.encode("utf8"))
    def box(values):
        require(type(values) is list and len(values)==4 and all(type(v) is int for v in values)
                and values[0]>=0 and values[1]>=0 and values[2]>0 and values[3]>0
                and values[0]+values[2]<=width and values[1]+values[3]<=height,
                "TEMPLATE_QUERY_CANVAS_INVALID", "Guide or photo outside canvas")
        return dict(zip(("x","y","width","height"),values))
    def guide(metadata_key,object_id):
        value=box(metadata.get(metadata_key))
        node=nodes.get(object_id)
        require(node is not None and node["kind"]=="rect" and not node["transform_chain"]
                and not node["clip_path_chain"],"TEMPLATE_QUERY_SOURCE_MISMATCH",object_id)
        element=node["element"]
        require(all(element.get(key)==str(number) for key,number in value.items()),
                "TEMPLATE_QUERY_SOURCE_MISMATCH", "Guide rectangle and metadata differ: "+object_id)
        return value
    subject=guide("subject_safe_box","mg-main-01-subject-guide")
    text=guide("text_box","mg-main-01-text-guide")
    overlap=(min(subject["x"]+subject["width"],text["x"]+text["width"])>max(subject["x"],text["x"])
             and min(subject["y"]+subject["height"],text["y"]+text["height"])>max(subject["y"],text["y"]))
    require(not overlap,"TEMPLATE_QUERY_DESCRIPTOR_INCOMPATIBLE","Subject and text guides overlap")
    divisor=gcd(width,height)
    return dict(work_order=dict(context),template_ref=dict(asset_id=descriptor["template_id"],
                    version=descriptor["version"],sha256=source["sha256"]),
                canvas=dict(width=width,height=height),aspect_ratio=f"{width//divisor}:{height//divisor}",
                crop_boundary=dict(x=0,y=0,width=width,height=height),
                photo_box=box([slots[0][key] for key in ("x","y","width","height")]),
                subject_safe_box=subject,text_safe_area=text,generation_authorized=False)


def query_template(*, catalog_path, catalog_sha256, task_context, canvas_ratio,
                   pieces_per_sales_unit=None, template_id=None, template_version=None,
                   expected_sha256=None, require_complete=False, require_approval=False, include_main_layout=False,
                   include_text_slots=False, carousel_review_pin=None):
    """Select only one compatible registered template; return evidence, never render."""
    keys = {"product_id", "sku_id", "production_line", "image_slot_id", "task_id", "run_id"}
    require(type(task_context) is dict and set(task_context) == keys
            and all(_text(task_context[key]) for key in keys - {"sku_id"})
            and (task_context["sku_id"] is None or _text(task_context["sku_id"])),
            "TEMPLATE_QUERY_CONTEXT_INVALID", "Explicit work-order context required")
    ctx = dict(task_context)
    line, slot = ctx["production_line"], ctx["image_slot_id"]
    require(type(include_main_layout) is bool and (not include_main_layout or line=="MAIN"),
            "TEMPLATE_QUERY_LINE_INVALID", "MAIN layout reader is isolated from other lines")
    require(line in LINES, "TEMPLATE_QUERY_LINE_INVALID", line)
    def whole_pixels(value):
        return type(value) is int or (type(value) is float and value.is_integer())

    require(type(canvas_ratio) is dict and set(canvas_ratio) == {"width", "height", "view_box"}
            and all(whole_pixels(canvas_ratio[key]) and canvas_ratio[key] > 0 for key in ("width", "height"))
            and type(canvas_ratio["view_box"]) is list and len(canvas_ratio["view_box"]) == 4
            and all(whole_pixels(v) for v in canvas_ratio["view_box"])
            and all(v > 0 for v in canvas_ratio["view_box"][2:]), "TEMPLATE_QUERY_CANVAS_INVALID", "Exact canvas required")
    canvas_ratio = dict(width=int(canvas_ratio["width"]), height=int(canvas_ratio["height"]),
                        view_box=[int(value) for value in canvas_ratio["view_box"]])
    require(type(require_complete) is bool and type(require_approval) is bool and ((template_id is None and template_version is None and expected_sha256 is None)
            or (all(_text(v) for v in (template_id, template_version)) and
                (expected_sha256 is None or _text(expected_sha256)))), "TEMPLATE_QUERY_PIN_INVALID", "Use an explicit ID and version")
    if line == "SKU":
        require(_text(ctx["sku_id"]) and type(pieces_per_sales_unit) is int and pieces_per_sales_unit > 0,
                "TEMPLATE_QUERY_SKU_REQUIRED", "SKU needs an explicit sales SKU and quantity")
    elif pieces_per_sales_unit is not None:
        require(type(pieces_per_sales_unit) is int and pieces_per_sales_unit > 0,
                "TEMPLATE_QUERY_QUANTITY_INVALID", "Positive integer quantity required")

    path = Path(catalog_path).resolve()
    catalog = strict_json(_read(path, catalog_sha256, "TEMPLATE_CATALOG_CHANGED"))
    require(catalog["version"] == "template-catalog/1-candidate", "TEMPLATE_CATALOG_INVALID", "Unsupported catalog")
    device = (path.parent / catalog["device_config"]).resolve()
    registry = (path.parent / catalog["registry_file"]).resolve()
    _read(registry, catalog["registry_sha256"], "TEMPLATE_REGISTRY_CHANGED")
    reader = ReaderFactory.create(device_config=device, registry_ref=catalog["registry_ref"],
        expected_config_sha256=catalog["device_sha256"], expected_device_id=catalog["device_id"])
    entries = catalog["templates"]
    identities = [(row["template_id"], row["version"]) for row in entries]
    require(len(set(identities)) == len(identities), "TEMPLATE_CATALOG_CONFLICT", "Duplicate ID/version")
    candidates = [row for row in entries if row["production_line"] == line and slot in row["module_scope"]
                  and row["canvas_ratio"] == canvas_ratio and row["status"] in ("APPROVED", "CANDIDATE", "TEST_ONLY")
                  and (line != "SKU" or row["product_slot_count"] == pieces_per_sales_unit)
                  and (template_id is None or (row["template_id"], row["version"]) == (template_id, template_version))]
    require(candidates, "TEMPLATE_QUERY_NO_MATCH", f"{line}/{slot}/{canvas_ratio}/{pieces_per_sales_unit}")
    if len(candidates) > 1 and template_id is None:
        defaults = [row for row in candidates if row.get("default_for_slot") is True]
        if defaults:
            candidates = defaults
    require(len(candidates) == 1, "TEMPLATE_QUERY_AMBIGUOUS", "More than one matching template; specify ID/version")
    row = candidates[0]
    source = row["source_ref"]
    require(expected_sha256 is None or source["sha256"] == expected_sha256, "TEMPLATE_QUERY_PIN_MISMATCH", row["template_id"])
    descriptor = row["descriptor"]
    if descriptor is not None:
        d = validate_descriptor(descriptor)
        require(all(d[key] == row[key] for key in ("template_id", "version", "production_line", "module_scope", "canvas_ratio", "source_ref", "status")),
                "TEMPLATE_CATALOG_DESCRIPTOR_MISMATCH", row["template_id"])
        require(d["artifact_role"] == "MASTER" and (line != "SKU" or d["compatibility"]["native_sku"] and
                sum(slot["role"] == "PRODUCT" for slot in d["image_slots"]) == pieces_per_sales_unit),
                "TEMPLATE_QUERY_DESCRIPTOR_INCOMPATIBLE", row["template_id"])
        require("DENY" not in d["permissions"].values(), "TEMPLATE_QUERY_USE_DENIED", row["template_id"])
        adapter = TemplateAdapter(reader=reader, device_config=reader.device_config, registry_ref=catalog["registry_ref"], descriptors=[d])
        checked = adapter.inspect_template(d["template_id"], d["version"], production=False,
            context=dict(production_line=line, module_scope=slot, canvas_ratio=canvas_ratio,
                         product_id=ctx["product_id"], sku_id=ctx["sku_id"]))
        require(checked["integrity"] == "MATCH", "TEMPLATE_QUERY_FILE_UNVERIFIED", d["template_id"])
        inspection = "DESCRIPTOR_INSPECTED"
    else:
        # Historical layouts lack a complete reusable descriptor. They are source candidates only.
        require(not require_complete and not include_main_layout, "TEMPLATE_DESCRIPTOR_REQUIRED", row["template_id"])
        payload = reader.read_template_bytes(dict(root=source["root"], relative_path=source["relative_path"]),
                                             expected_sha256=source["sha256"], max_bytes=32*1024*1024)
        svg, _, _, _, actual_canvas = _svg_info(payload["bytes"])
        require(actual_canvas == row["canvas_ratio"] and (row.get("svg_root_id") is None or svg.get("id") == row["svg_root_id"]),
                "TEMPLATE_QUERY_SOURCE_MISMATCH", row["template_id"])
        inspection = "SOURCE_PIN_MATCH_DESCRIPTOR_REQUIRED"
    approval = row.get("approval_ref")
    use_status = "REVIEW_REQUIRED"
    local_sku_render = False
    if approval is not None:
        from ecommerce_visual.infrastructure.paths.path_resolver import resolve_path
        resolved = resolve_path("PROJECT_ROOT", approval["relative_path"], reader.device_config["roots"])
        require(resolved["target_status"] == "FILE", "TEMPLATE_APPROVAL_UNAVAILABLE", approval["relative_path"])
        evidence = strict_json(_read(resolved["resolved_path"], approval["sha256"], "TEMPLATE_APPROVAL_CHANGED"))
        binding = {key: ctx[key] for key in ("product_id", "sku_id", "production_line", "image_slot_id")}
        binding["template_ref"] = dict(resource_id=row["template_id"], version=row["version"], sha256=source["sha256"])
        approved = (evidence.get("version") in ("hx57-main-template-commercial-approval/1", "template-use-approval/1-candidate")
                    and evidence.get("decision") == "APPROVED" and evidence.get("revoked", False) is False
                    and evidence.get("binding") == binding and descriptor is not None
                    and descriptor["status"] == "APPROVED" and all(v == "APPROVED" for v in descriptor["permissions"].values())
                    and all(font["license_status"] == "APPROVED" for font in descriptor["font_dependencies"])
                    and all(dep["permission_status"] == "APPROVED" for dep in descriptor["dependency_refs"]))
        offline = (evidence.get("version") == "template-use-approval/1-candidate"
                   and evidence.get("scope") == "OFFLINE_SKU_REFERENCE_CHECK"
                   and evidence.get("decision") == "APPROVED" and evidence.get("revoked", False) is False
                   and evidence.get("binding") == binding and line == "SKU"
                   and evidence.get("output_authorized") is False
                   and evidence.get("commercial_release") is False
                   and descriptor is not None and descriptor["status"] in ("APPROVED", "CANDIDATE", "TEST_ONLY")
                   and descriptor["permissions"]["template_use"] in ("APPROVED", "LOCAL_REVIEW")
                   and descriptor["permissions"]["embedded_content"] in ("APPROVED", "LOCAL_REVIEW")
                   and all(font["license_status"] != "DENY" for font in descriptor["font_dependencies"])
                   and all(dep["permission_status"] != "DENY" for dep in descriptor["dependency_refs"]))
        local_sku_render = (evidence.get("version") == "template-use-approval/1-candidate"
                   and evidence.get("scope") == "LOCAL_SKU_RENDER_CHECK"
                   and evidence.get("decision") == "APPROVED" and evidence.get("revoked", False) is False
                   and evidence.get("binding") == binding and evidence.get("work_order") == ctx
                   and line == "SKU" and evidence.get("output_authorized") is True
                   and evidence.get("commercial_release") is False
                   and descriptor is not None and descriptor["status"] in ("APPROVED", "CANDIDATE", "TEST_ONLY")
                   and descriptor["permissions"]["template_use"] in ("APPROVED", "LOCAL_REVIEW")
                   and descriptor["permissions"]["embedded_content"] in ("APPROVED", "LOCAL_REVIEW")
                   and evidence.get("fonts") == descriptor["font_dependencies"]
                   and all(font["license_status"] != "DENY" for font in descriptor["font_dependencies"])
                   and all(dep["permission_status"] != "DENY" for dep in descriptor["dependency_refs"]))
        local_main_render = (evidence.get("version") == "template-use-approval/1-candidate"
                   and evidence.get("scope") == "LOCAL_MAIN_RENDER_CHECK"
                   and evidence.get("decision") == "APPROVED" and evidence.get("revoked", False) is False
                   and evidence.get("binding") == binding and evidence.get("work_order") == ctx
                   and line == "MAIN" and evidence.get("output_authorized") is True
                   and evidence.get("commercial_release") is False
                   and descriptor is not None
                   and descriptor["permissions"]["template_use"] in ("APPROVED", "LOCAL_REVIEW")
                   and descriptor["permissions"]["embedded_content"] in ("APPROVED", "LOCAL_REVIEW")
                   and evidence.get("fonts") == descriptor["font_dependencies"]
                   and all(font["license_status"] != "DENY" for font in descriptor["font_dependencies"])
                   and all(dep["permission_status"] != "DENY" for dep in descriptor["dependency_refs"]))
        reuse_binding = dict(production_line=line, image_slot_id=slot, canvas_ratio=canvas_ratio,
                             pieces_per_sales_unit=pieces_per_sales_unit if line == "SKU" else None,
                             template_ref=binding["template_ref"])
        product_ids = evidence.get("product_ids")
        covers_product = ((evidence.get("all_registered_products") is True and product_ids is None)
                          or (evidence.get("all_registered_products") in (None, False)
                              and type(product_ids) is list and all(_text(item) for item in product_ids)
                              and ctx["product_id"] in product_ids))
        reusable_local_render = (line in {"MAIN", "CAROUSEL", "SKU"}
                   and evidence.get("version") == "template-use-approval/1-candidate"
                   and evidence.get("scope") == "REUSABLE_LOCAL_TEMPLATE_RENDER"
                   and evidence.get("decision") == "APPROVED" and evidence.get("revoked", False) is False
                   and evidence.get("output_authorized") is True and evidence.get("commercial_release") is False
                   and evidence.get("binding") == reuse_binding
                   and covers_product
                   and descriptor is not None
                   and descriptor["permissions"]["template_use"] in ("APPROVED", "LOCAL_REVIEW")
                   and descriptor["permissions"]["embedded_content"] in ("APPROVED", "LOCAL_REVIEW")
                   and evidence.get("fonts") == descriptor["font_dependencies"]
                   and evidence.get("dependencies") == descriptor["dependency_refs"]
                   and all(font["license_status"] != "DENY" for font in descriptor["font_dependencies"])
                   and all(dep["permission_status"] != "DENY" for dep in descriptor["dependency_refs"]))
        local_sku_render = local_sku_render or (line == "SKU" and reusable_local_render)
        offline = offline or local_sku_render or local_main_render or reusable_local_render
        use_status = "MATERIAL_SCOPE_MATCH" if approved else ("OFFLINE_SCOPE_MATCH" if offline else "OUT_OF_SCOPE")
    if carousel_review_pin is not None:
        require(line == "CAROUSEL" and descriptor is not None and expected_sha256 is not None,
                "TEMPLATE_CAROUSEL_REVIEW_SCOPE_MISMATCH", "Exact carousel template and descriptor required")
        review_path, review_pin = carousel_review_pin
        review = strict_json(_read(review_path, review_pin, "TEMPLATE_CAROUSEL_REVIEW_CHANGED"))
        fonts = [dict(dependency_id=font["dependency_id"], file_sha256=font["file_ref"]["sha256"],
                      license_sha256=font["license_ref"]["sha256"]) for font in d["font_dependencies"]]
        dependencies = [dict(uri=dep["uri"], file_sha256=dep["file_ref"]["sha256"]) for dep in d["dependency_refs"]]
        require(type(review) is dict and review.get("version") == "template-use-approval/1-candidate"
                and review.get("scope") == "OFFLINE_CAROUSEL_REFERENCE_CHECK"
                and review.get("decision") == "APPROVED" and review.get("revoked", False) is False
                and review.get("commercial_release") is False and review.get("output_authorized") is False
                and review.get("binding") == dict(work_order=ctx, template_ref=dict(resource_id=row["template_id"],
                    version=row["version"], sha256=source["sha256"]))
                and review.get("reviewed_dependencies") == dict(fonts=fonts, external=dependencies, embedded_content=True)
                and all(font["license_status"] != "DENY" for font in d["font_dependencies"])
                and all(dep["permission_status"] != "DENY" for dep in d["dependency_refs"]),
                "TEMPLATE_CAROUSEL_REVIEW_SCOPE_MISMATCH", "Review must cover the selected template and dependencies")
        if use_status != "MATERIAL_SCOPE_MATCH":
            use_status = "OFFLINE_SCOPE_MATCH"
        _read(review_path, review_pin, "TEMPLATE_CAROUSEL_REVIEW_CHANGED")
    if require_approval:
        require(use_status == "MATERIAL_SCOPE_MATCH", "TEMPLATE_QUERY_USE_DENIED", row["template_id"])
    layout = _main_layout(reader,d,canvas_ratio,ctx) if include_main_layout else None
    _read(registry, catalog["registry_sha256"], "TEMPLATE_REGISTRY_CHANGED")
    _read(device, catalog["device_sha256"], "TEMPLATE_CONFIG_CHANGED")
    _read(path, catalog_sha256, "TEMPLATE_CATALOG_CHANGED")
    result = dict(status="OK", task_context=ctx, selected=dict(template_id=row["template_id"], version=row["version"],
        production_line=line, module_scope=slot, canvas_ratio=canvas_ratio, source_ref=source,
        product_slot_count=row["product_slot_count"], inspection_status=inspection, use_status=use_status,
        source_status=row["status"]), production_authorized=False, render_validation="NOT_EXECUTED")
    if local_sku_render:
        result["selected"]["local_sku_render_authorized"] = True
    if layout is not None:
        result["layout"] = layout
    if carousel_review_pin is not None:
        result["selected"]["carousel_review_sha256"] = review_pin
    if include_text_slots:
        require(descriptor is not None, "TEMPLATE_DESCRIPTOR_REQUIRED", row["template_id"])
        result["copy_slot_ids"] = [entry["slot_id"] for entry in descriptor["text_slots"]
                                   if entry["role"] == "COPY"]
    return result
