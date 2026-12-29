"""Candidate copy, template and composition QA over independently bound observations."""

from pathlib import Path
from PIL import Image, ImageChops
from io import BytesIO

from ecommerce_visual.adapters.resources.template_refs import validate_descriptor, _svg_info
from ecommerce_visual.product_verification.identity import _pinned_bytes
from ecommerce_visual.repositories.product.reader import strict_json
from .core import canonical, sha
from .visual_quality import _VisualQualityDetector, _reference_rows, _require, _text, _number, _review_checks
from . import visual_quality


VERSION = "layout-quality/1-candidate"


def _rule(pin, rule_id):
    rule = strict_json(_pinned_bytes(pin, 1024 * 1024, "visual quality rule"))
    _require(rule.get("rule_id") == rule_id, "LAYOUT_QA_RULE_MISMATCH", rule_id)
    return rule


def _box(value):
    return (type(value) is list and len(value) == 4 and all(type(x) is int for x in value)
            and value[0] < value[2] and value[1] < value[3])


def _inside(box, bounds, tolerance=0):
    return (bounds[0] - tolerance <= box[0] and bounds[1] - tolerance <= box[1]
            and box[2] <= bounds[2] + tolerance and box[3] <= bounds[3] + tolerance)


def _area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def _overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _image_size(raw):
    with Image.open(BytesIO(raw)) as image:
        return list(image.size)


class _LayoutDetector(_VisualQualityDetector):
    @property
    def descriptor(self):
        return dict(super().descriptor, version=VERSION, code_sha256=sha(Path(__file__).read_bytes()),
                    visual_binding_code_sha256=sha(Path(visual_quality.__file__).read_bytes()))


class CopyQualityDetector(_LayoutDetector):
    """Exact comparison with planned text; OCR/visual transcription is an independent input."""

    rule_id = "copy_quality"

    def __init__(self, *, copy_rule_pin, copy_source_pin=None, template_catalog_pin=None,
                 template_source_pin=None, **kwargs):
        super().__init__(**kwargs)
        self._rule_pin = copy_rule_pin
        self._source_pin = copy_source_pin
        self._catalog_pin = template_catalog_pin
        self._template_pin = template_source_pin

    @property
    def descriptor(self):
        return dict(super().descriptor, copy_rule_sha256=self._rule_pin.sha256,
                    copy_source_sha256=self._source_pin.sha256 if self._source_pin else None,
                    template_catalog_sha256=self._catalog_pin.sha256 if self._catalog_pin else None,
                    template_source_sha256=self._template_pin.sha256 if self._template_pin else None)

    def _read_reference(self, role, row):
        if role == "TEMPLATE":
            return _read_template_reference(row, self._template_pin)
        return super()._read_reference(role, row)

    def _evaluate(self, plan, observed, image, references, order):
        _rule(self._rule_pin, "V1-COPY")
        expected = plan.get("expected_text")
        mode = plan.get("copy_mode")
        _require(type(expected) is list and all(type(row) is dict and set(row) == {"slot_id", "text"}
                 and _text(row["slot_id"]) and _text(row["text"]) for row in expected)
                 and len({row["slot_id"] for row in expected}) == len(expected)
                 and mode in ("TEXT_REQUIRED", "NO_ADTEXT") and bool(expected) == (mode == "TEXT_REQUIRED"),
                 "COPY_QA_PLAN_INVALID", "Declare ordered exact text or an explicit no-advertising-text plan")
        if mode == "TEXT_REQUIRED":
            _require(self._source_pin is not None and plan.get("copy_source_sha256") == self._source_pin.sha256,
                     "COPY_QA_SOURCE_REQUIRED", "Expected copy must be tied to independently pinned source")
            source = strict_json(_pinned_bytes(self._source_pin, 1024 * 1024, "planned historical copy"))
            identity, inputs = source.get("identity"), source.get("inputs")
            _require(type(identity) is dict and type(inputs) is dict and
                     (identity.get("product_id"), identity.get("module"), identity.get("slot"),
                      identity.get("task_id"),identity.get("run_id")) ==
                     (order["product_id"], order["production_line"], order["image_slot_id"], order["task_id"], order["run_id"]) and
                     (order["production_line"] != "SKU" or identity.get("sku_id") == order["sku_id"]) and
                     inputs.get("scope") == "LOCAL_REVIEW_ONLY" and plan.get("source_scope") == "LOCAL_REVIEW_ONLY" and
                     inputs.get("copy") == [row["text"] for row in expected],
                     "COPY_QA_SOURCE_MISMATCH", "Copy differs from the pinned local historical plan")
            _require("TEMPLATE" in references and self._catalog_pin is not None and self._template_pin is not None
                     and plan.get("template_catalog_sha256") == self._catalog_pin.sha256,
                     "COPY_QA_TEMPLATE_REQUIRED", "The planned copy order must use the selected template slots")
            descriptor = verify_selected_template(selection=self._selection, catalog_pin=self._catalog_pin,
                                                  source_pin=self._template_pin, source_bytes=references["TEMPLATE"])
            ordered_slots = [slot["slot_id"] for slot in descriptor["text_slots"] if slot["role"] == "COPY"]
            _require([row["slot_id"] for row in expected] == ordered_slots,
                     "COPY_QA_SLOT_ORDER_MISMATCH", "Text slot order differs from the selected template")
        else:
            _require(_text(plan.get("no_text_reason")), "COPY_QA_PLAN_INVALID", "Explicit no-text reason required")
        if observed is None:
            return "BLOCKED", "COPY_QA_OBSERVATION_REQUIRED", "OCR or Codex must transcribe the actual image", {}
        regions, extras = observed.get("text_regions"), observed.get("extra_ad_text")
        _require(type(regions) is dict and type(extras) is list and all(_text(text) for text in extras)
                 and type(observed.get("full_image_checked")) is bool,
                 "COPY_QA_OBSERVATION_INVALID", "Actual text regions, extra text and full-image coverage required")
        required = {row["slot_id"]: row["text"] for row in expected}
        failures, pending = [], []
        if extras or set(regions) - set(required):
            failures.append("UNEXPECTED_AD_TEXT")
        for slot, text in required.items():
            if slot not in regions:
                pending.append(slot + ":NOT_OBSERVED")
                continue
            row = regions[slot]
            _require(type(row) is dict and row.get("status") in ("VISIBLE", "MISSING", "NOT_VISIBLE")
                     and (row["status"] != "VISIBLE" or type(row.get("text")) is str),
                     "COPY_QA_OBSERVATION_INVALID", slot)
            if row["status"] == "MISSING" or (row["status"] == "VISIBLE" and row["text"] != text):
                failures.append(slot + ":TEXT_MISMATCH")
            elif row["status"] == "NOT_VISIBLE":
                pending.append(slot + ":NOT_VISIBLE")
        if not observed["full_image_checked"]:
            pending.append("FULL_IMAGE_NOT_CHECKED")
        evidence = dict(expected=expected, observed=observed, failures=failures, pending=pending,
                        claims_approval="SEPARATE_PC04_REVIEW_REQUIRED")
        state = "FAIL" if failures else "BLOCKED" if pending else "PASS"
        return state, "COPY_REVIEW_" + state, "Exact visible copy compared with the local planned source", evidence


def _read_template_reference(row, source_pin):
    _require(source_pin is not None and row["reference"]["sha256"] == source_pin.sha256,
             "TEMPLATE_QA_REFERENCE_MISMATCH", "Different master supplied")
    return _pinned_bytes(source_pin, 32 * 1024 * 1024, "template SVG")


def verify_selected_template(*, selection, catalog_pin, source_pin, source_bytes=None):
    """Check the chosen catalog descriptor and the exact previously inspected SVG."""
    row = _reference_rows(selection, ["TEMPLATE"])["TEMPLATE"]
    selected = row["evidence"]
    reference = row["reference"]
    _require(selected.get("inspection_status") == "DESCRIPTOR_INSPECTED",
             "TEMPLATE_QA_DESCRIPTOR_REQUIRED", "Original selection has no inspected descriptor")
    catalog = strict_json(_pinned_bytes(catalog_pin, 32 * 1024 * 1024, "template catalog"))
    _require(catalog.get("version") == "template-catalog/1-candidate", "TEMPLATE_QA_CATALOG_INVALID", "Expected template catalog")
    matches = [entry for entry in catalog["templates"] if (entry["template_id"], entry["version"]) ==
               (reference["asset_id"], reference["version"])]
    _require(len(matches) == 1 and matches[0].get("descriptor") is not None,
             "TEMPLATE_QA_DESCRIPTOR_REQUIRED", "Unique selected descriptor required")
    descriptor = validate_descriptor(matches[0]["descriptor"])
    order = selection.read()["work_order"]
    _require(descriptor["artifact_role"] == "MASTER" and (descriptor["template_id"],descriptor["version"]) ==
             (reference["asset_id"],reference["version"]) and descriptor["source_ref"] == selected["source_ref"]
             and descriptor["source_ref"]["sha256"] == source_pin.sha256 == reference["sha256"]
             and descriptor["production_line"] == order["production_line"]
             and order["image_slot_id"] in descriptor["module_scope"]
             and descriptor["canvas_ratio"] == selected["canvas_ratio"],
             "TEMPLATE_QA_REFERENCE_MISMATCH", "Template source, scope or canvas differs from original selection")
    raw = _pinned_bytes(source_pin, 32 * 1024 * 1024, "template SVG") if source_bytes is None else source_bytes
    _require(sha(raw) == source_pin.sha256, "TEMPLATE_QA_REFERENCE_MISMATCH", "Template bytes differ")
    _, _, _, _, actual_canvas = _svg_info(raw)
    _require(actual_canvas == descriptor["canvas_ratio"], "TEMPLATE_QA_REFERENCE_MISMATCH", "Actual SVG canvas differs")
    return descriptor


class TemplateQualityDetector(_LayoutDetector):
    """Verify selected master and compare observed output slots with registered geometry."""

    rule_id = "template_quality"

    def __init__(self, *, template_catalog_pin, template_source_pin, **kwargs):
        super().__init__(**kwargs)
        self._catalog_pin = template_catalog_pin
        self._source_pin = template_source_pin

    @property
    def descriptor(self):
        return dict(super().descriptor, template_catalog_sha256=self._catalog_pin.sha256,
                    template_source_sha256=self._source_pin.sha256)

    def _read_reference(self, role, row):
        if role == "TEMPLATE":
            return _read_template_reference(row, self._source_pin)
        return super()._read_reference(role, row)

    def _evaluate(self, plan, observed, image, references, order):
        _require("TEMPLATE" in references and plan.get("template_catalog_sha256") == self._catalog_pin.sha256,
                 "TEMPLATE_QA_REFERENCE_MISMATCH", "Pinned selected template and catalog required")
        descriptor = verify_selected_template(selection=self._selection, catalog_pin=self._catalog_pin,
                                              source_pin=self._source_pin, source_bytes=references["TEMPLATE"])
        output = plan.get("output_size")
        tolerance = plan.get("anchor_tolerance_px")
        _require(type(output) is list and len(output) == 2 and all(type(x) is int and x > 0 for x in output)
                 and type(tolerance) is int and tolerance >= 0,
                 "TEMPLATE_QA_PLAN_INVALID", "Explicit intended output size and anchor tolerance required")
        actual = _image_size(image)
        canvas = descriptor["canvas_ratio"]
        if actual != output or output[0] * canvas["height"] != output[1] * canvas["width"]:
            return "FAIL", "TEMPLATE_OUTPUT_SIZE_MISMATCH", "Output must match the planned size and template proportions", dict(actual=actual, expected=output)
        if observed is None:
            return "BLOCKED", "TEMPLATE_QA_OBSERVATION_REQUIRED", "Master verified; actual slot positions need image observation", {}
        slots = {slot["slot_id"]: (kind,slot) for kind in ("image_slots", "text_slots") for slot in descriptor[kind]}
        positions = observed.get("slots")
        _require(type(positions) is dict, "TEMPLATE_QA_OBSERVATION_INVALID", "Explicit observed image and text slot inventory required")
        if set(positions) - set(slots):
            return "FAIL", "TEMPLATE_UNEXPECTED_SLOT", "Observed extra template slot", dict(unexpected=sorted(set(positions)-set(slots)))
        if set(positions) != set(slots):
            return "BLOCKED", "TEMPLATE_SLOT_OBSERVATION_MISSING", "Every registered slot needs an observation", dict(missing=sorted(set(slots)-set(positions)))
        vx,vy,vw,vh = canvas["view_box"]
        sx,sy = actual[0]/vw,actual[1]/vh
        failures, pending = [], []
        for name,(kind,slot) in slots.items():
            _require(not slot["transform_chain"], "TEMPLATE_QA_GEOMETRY_UNSUPPORTED", "Transformed slots require verified coordinates")
            item = positions[name]
            _require(type(item) is dict and item.get("status") in ("VISIBLE", "MISSING", "NOT_VISIBLE"),
                     "TEMPLATE_QA_OBSERVATION_INVALID", name)
            if item["status"] == "MISSING":
                failures.append(name+":MISSING")
                continue
            if item["status"] == "NOT_VISIBLE":
                pending.append(name+":NOT_VISIBLE")
                continue
            box = item.get("box")
            _require(_box(box), "TEMPLATE_QA_OBSERVATION_INVALID", "Explicit visible pixel box required: "+name)
            x,y = (slot["x"]-vx)*sx,(slot["y"]-vy)*sy
            if not _inside(box,[0,0,*actual]):
                failures.append(name+":OUTSIDE_CANVAS")
            elif kind == "image_slots" and not _inside(box,[x,y,x+slot["width"]*sx,y+slot["height"]*sy],tolerance):
                failures.append(name+":OUTSIDE_IMAGE_SLOT")
            elif kind == "text_slots" and not _inside([x,y,x,y],box,tolerance):
                failures.append(name+":TEXT_ANCHOR_MISMATCH")
        state = _review_checks(observed.get("checks"), ["no_product_crop", "layout_readability"])
        if state == "FAIL": failures.append("VISUAL_LAYOUT_MISMATCH")
        if state == "BLOCKED": pending.append("VISUAL_LAYOUT_NOT_VISIBLE")
        evidence = dict(template_id=descriptor["template_id"], source_sha256=self._source_pin.sha256,
                        catalog_sha256=self._catalog_pin.sha256, observed=observed, failures=failures, pending=pending)
        state = "FAIL" if failures else "BLOCKED" if pending else "PASS"
        return state,"TEMPLATE_REVIEW_"+state,"Registered slot geometry compared with observed output",evidence


class CompositionQualityDetector(_LayoutDetector):
    """Evaluate explicit subject/photo boundaries, margins, coverage and text keep-out zones."""

    rule_id = "composition_quality"

    def __init__(self, *, composition_rule_pin, template_catalog_pin=None, **kwargs):
        super().__init__(**kwargs)
        self._rule_pin = composition_rule_pin
        self._catalog_pin = template_catalog_pin

    @property
    def descriptor(self):
        result=dict(super().descriptor, composition_rule_sha256=self._rule_pin.sha256)
        if self._catalog_pin is not None:
            result["full_scene_catalog_sha256"]=self._catalog_pin.sha256
        return result

    def _evaluate(self, plan, observed, image, references, order):
        _rule(self._rule_pin,"V1-VISUAL")
        roles=(self._selection.read().get("visual") or {}).get("roles",{})
        template=roles.get("TEMPLATE")
        if (order["production_line"]!="MAIN" or template is None
                or template["reference"]["asset_id"]!="MAIN01-FULL-CANVAS"):
            return evaluate_composition(plan, observed, image)

        # Final-image QA independently uses the same registered full-canvas geometry.
        from ecommerce_visual.entrypoints.template_query import query_template
        _require(self._catalog_pin is not None,"COMPOSITION_QA_PLAN_INVALID","Full scene template catalog required")
        ref=template["reference"]
        checked=query_template(catalog_path=self._catalog_pin.path,catalog_sha256=self._catalog_pin.sha256,
            task_context=order,canvas_ratio=template["evidence"]["canvas_ratio"],template_id=ref["asset_id"],
            template_version=ref["version"],expected_sha256=ref["sha256"],require_complete=True,include_main_layout=True)
        _require(checked["selected"]==template["evidence"],"TEMPLATE_QA_REFERENCE_MISMATCH","Current template differs")
        layout=checked["layout"]
        size=[layout["canvas"]["width"],layout["canvas"]["height"]]
        def xyxy(box):
            return [box["x"],box["y"],box["x"]+box["width"],box["y"]+box["height"]]
        _require(plan.get("output_size")==size and plan.get("subject_region")==xyxy(layout["subject_safe_box"])
                 and plan.get("reserved_regions")==[xyxy(layout["text_safe_area"])]
                 and plan.get("min_photo_coverage")==1,
                 "COMPOSITION_QA_PLAN_INVALID","Final image plan differs from full scene template")
        status,code,reason,evidence=evaluate_composition(plan,observed,image)
        with Image.open(BytesIO(image)) as decoded:
            border=scene_white_border(decoded)
        deformation=("BLOCKED" if observed is None or "deformation" not in observed else
                     _review_checks({"deformation":observed["deformation"]},["deformation"]))
        evidence.update(white_border=border,deformation_status=deformation,template_layout=layout)
        result="FAIL" if status=="FAIL" or deformation=="FAIL" else (
            "BLOCKED" if status!="PASS" or border["status"]!="PASS" or deformation!="PASS" else "PASS")
        return result,"FULL_SCENE_COMPOSITION_"+result,"Template geometry, edge pixels and attributed deformation review",evidence


def evaluate_composition(plan, observed, image):
    """Reuse the existing geometry checks for an independently bound image observation."""
    size = plan.get("output_size")
    target, margins, areas, regions = (plan.get(key) for key in
        ("subject_region", "minimum_margins", "subject_area_range", "reserved_regions"))
    coverage = plan.get("min_photo_coverage")
    _require(type(size) is list and len(size) == 2 and all(type(x) is int and x > 0 for x in size)
             and _box(target) and _inside(target,[0,0,*size]) and type(margins) is list and len(margins)==4
             and all(type(x) is int and x >= 0 for x in margins) and type(areas) is list and len(areas)==2
             and all(_number(x) for x in areas) and 0 <= areas[0] <= areas[1] <= 1
             and type(regions) is list and all(_box(box) and _inside(box,[0,0,*size]) for box in regions)
             and _number(coverage) and 0 <= coverage <= 1,
             "COMPOSITION_QA_PLAN_INVALID", "Explicit canvas, subject region, margins, coverage and reserved regions required")
    actual = _image_size(image)
    if actual != size:
        return "FAIL", "COMPOSITION_OUTPUT_SIZE_MISMATCH", "Image differs from planned geometry",dict(actual=actual,expected=size)
    if observed is None:
        return "BLOCKED", "COMPOSITION_QA_OBSERVATION_REQUIRED", "Actual subject and photo boundaries need observation",{}
    subject, photo = observed.get("subject_box"),observed.get("photo_box")
    _require(_box(subject) and _box(photo), "COMPOSITION_QA_OBSERVATION_INVALID", "Subject and photo pixel boxes required")
    bounds = [0,0,*size]
    if not _inside(subject,bounds) or not _inside(photo,bounds):
        return "FAIL", "COMPOSITION_BOX_OUTSIDE_CANVAS", "Observed box exceeds output bounds",dict(observed=observed)
    subject_fraction = _area(subject)/_area(bounds)
    photo_fraction = _area(photo)/_area(bounds)
    actual_margins = [subject[0],subject[1],size[0]-subject[2],size[1]-subject[3]]
    failures, pending = [], []
    if not _inside(subject,target) or any(a < b for a,b in zip(actual_margins,margins)):
        failures.append("SUBJECT_POSITION_OR_MARGIN")
    if not _inside(subject,photo): failures.append("SUBJECT_OUTSIDE_PHOTO")
    if not areas[0] <= subject_fraction <= areas[1]: failures.append("SUBJECT_AREA")
    if photo_fraction < coverage: failures.append("PHOTO_COVERAGE")
    if any(_overlap(subject,region)>0 for region in regions): failures.append("SUBJECT_TEXT_OVERLAP")
    state = _review_checks(observed.get("checks"),["visual_hierarchy","subject_visibility","crop_quality"])
    if state == "FAIL": failures.append("VISUAL_COMPOSITION_MISMATCH")
    if state == "BLOCKED": pending.append("VISUAL_COMPOSITION_NOT_VISIBLE")
    state = "FAIL" if failures else "BLOCKED" if pending else "PASS"
    return state,"COMPOSITION_REVIEW_"+state,"Observed geometry and hierarchy compared with the planned composition",dict(
        subject_fraction=subject_fraction,photo_fraction=photo_fraction,actual_margins=actual_margins,
        failures=failures,pending=pending,observed=observed)

# Candidate threshold for a nearly white straight edge, measured against actual pixels.
# Natural high-key photography is retained for review if it triggers this conservative hold.
def scene_white_border(image):
    rgb = image.convert("RGB")
    red,green,blue = rgb.split()
    low = ImageChops.darker(ImageChops.darker(red,green),blue)
    content = low.point(lambda value: 255 if value < 248 else 0)
    width,height = rgb.size
    horizontal = list(content.resize((width,1),Image.Resampling.BOX).getdata())
    vertical = list(content.resize((1,height),Image.Resampling.BOX).getdata())

    def edge_width(values):
        count=0
        for value in values:
            if value>2:  # More than about one percent non-white pixels on this scanline.
                break
            count+=1
        return count

    bands=dict(left=edge_width(horizontal),right=edge_width(reversed(horizontal)),
               top=edge_width(vertical),bottom=edge_width(reversed(vertical)))
    thresholds=dict(left=max(2,(width+99)//100),right=max(2,(width+99)//100),
                    top=max(2,(height+99)//100),bottom=max(2,(height+99)//100))
    suspect=[name for name in bands if bands[name]>=thresholds[name]]
    return dict(status="BLOCKED" if suspect else "PASS",candidate_rule="NEAR_WHITE_EDGE_BAND_R01",
                near_white_rgb_min=248,max_nonwhite_scanline_level=2,edge_width_pixels=bands,
                minimum_band_pixels=thresholds,suspect_edges=suspect,
                reason="SUSPECT_WHITE_BORDER" if suspect else None)


def _scene_region(normalized, size):
    _require(type(normalized) is list and len(normalized)==4
             and all(_number(value) and value>=0 for value in normalized),
             "COMPOSITION_QA_PLAN_INVALID","Explicit template region required")
    x,y,w,h=normalized
    _require(w>0 and h>0 and x+w<=1.000000001 and y+h<=1.000000001,
             "COMPOSITION_QA_PLAN_INVALID","Region exceeds its canvas")
    width,height=size
    return [round(x*width),round(y*height),round((x+w)*width),round((y+h)*height)]


def check_main_scene_quality(*, image_bytes, scene_plan, receipt, structure_result, structure_review_pin):
    """Hold a full-scene image before C03. Human/model findings remain independently attributed."""
    _require(sha(image_bytes)==receipt["output_sha256"] and scene_plan["identity"]==receipt["identity"]
             and scene_plan["template_ref"]==receipt["template_ref"],
             "VISUAL_QA_ORDER_MISMATCH","Scene, frozen order and reviewed template differ")
    with Image.open(BytesIO(image_bytes)) as image:
        size=list(image.size)
        _require(size==receipt["scene_size"],"VISUAL_QA_ORDER_MISMATCH","Scene size differs from receipt")
        border=scene_white_border(image)
    binding=dict(identity=receipt["identity"],frozen_sha256=receipt["frozen_sha256"],
                 output_sha256=receipt["output_sha256"],template_ref=receipt["template_ref"],
                 scene_plan_sha256=sha(canonical(scene_plan)))
    plan=dict(output_size=size,subject_region=_scene_region(scene_plan["subject_box"],size),
              minimum_margins=[0,0,0,0],subject_area_range=[0,1],
              reserved_regions=[_scene_region(scene_plan["text_box"],size)],min_photo_coverage=1)
    reasons=[]
    composition=dict(status="BLOCKED",code="COMPOSITION_QA_OBSERVATION_REQUIRED",plan=plan)
    deformation=dict(status="BLOCKED",code="SCENE_DEFORMATION_REVIEW_REQUIRED")
    if border["status"]!="PASS":
        reasons.append(border["reason"])
    structure_status=(structure_result or {}).get("status","BLOCKED")
    observed = None
    if structure_status!="PASS":
        reasons.append((structure_result or {}).get("code","STRUCTURE_REVIEW_REQUIRED"))
    elif structure_result.get("source") == "STRUCTURE_OBSERVER":
        if structure_result["input_sha256"] != receipt["output_sha256"]:
            reasons.append("STRUCTURE_REVIEW_MISMATCH")
        else:
            observed = structure_result["evidence"].get("scene_quality")
    elif (structure_review_pin is None or structure_result["input_sha256"]!=receipt["output_sha256"]
          or structure_result["evidence"].get("review_sha256")!=structure_review_pin.sha256):
        reasons.append("STRUCTURE_REVIEW_MISMATCH")
    else:
        try:
            review=structure_review_pin.read()
            review_binding=review.get("binding",{})
            _require(review_binding.get("identity")==receipt["identity"]
                     and review_binding.get("frozen_sha256")==receipt["frozen_sha256"]
                     and review_binding.get("input_sha256")==receipt["output_sha256"],
                     "VISUAL_QA_ORDER_MISMATCH","Review belongs to another scene or Run")
            observed=review.get("scene_quality")
        except (ValueError,OSError,KeyError,TypeError) as error:
            reasons.append(getattr(error,"code","SCENE_QUALITY_OBSERVATION_INVALID"))
    if observed is not None:
        try:
            _require(type(observed) is dict and set(observed)=={"subject_box","photo_box","checks","deformation"},
                     "VISUAL_QA_OBSERVATION_FIELDS","Composition and deformation findings required")
            state,code,reason,evidence=evaluate_composition(plan,
                {key:observed[key] for key in ("subject_box","photo_box","checks")},image_bytes)
            composition=dict(status=state,code=code,reason=reason,evidence=evidence,plan=plan)
            status=_review_checks({"deformation":observed["deformation"]},["deformation"])
            deformation=dict(status=status,code="SCENE_DEFORMATION_"+status,evidence=observed["deformation"])
        except (ValueError,OSError,KeyError,TypeError) as error:
            reasons.append(getattr(error,"code","SCENE_QUALITY_OBSERVATION_INVALID"))
    for result in (composition,deformation):
        if result["status"]!="PASS":
            reasons.append(result["code"])
    failed=structure_status=="FAIL" or composition["status"]=="FAIL" or deformation["status"]=="FAIL"
    return dict(binding=binding,status="FAIL" if failed else "BLOCKED" if reasons else "PASS",
                white_border=border,composition=composition,deformation=deformation,
                observation_requirements=dict(coordinate_frame="SCENE_PIXELS_XYXY",composition_plan=plan,
                    required_fields=["subject_box","photo_box","checks","deformation"],
                    composition_checks=["visual_hierarchy","subject_visibility","crop_quality"],
                    finding_statuses=["MATCH","MISMATCH","NOT_VISIBLE"]),
                structure_status=structure_status,block_reasons=list(dict.fromkeys(reasons)),
                structure_review_sha256=structure_review_pin.sha256 if structure_review_pin else None,
                production_authorized=False)
