"""Connect a replacement draft to current product, asset, constraint and QA planning."""
from pathlib import Path

from ecommerce_visual.entrypoints.legacy_work_order_prepare import prepare_replacement_work_order
from ecommerce_visual.entrypoints.specification_work_order import prepare_specification_work_order, prepare_specification_daily_assets
from ecommerce_visual.entrypoints.codex_daily_assets import load_daily_dispatcher
from ecommerce_visual.entrypoints.daily_pc03 import check_daily_pc03
from ecommerce_visual.entrypoints.main_imagegen_pc03 import check_daily_main_before_prompt
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.production.candidates.sku_owner_facts import SkuOwnerFacts
from ecommerce_visual.production.candidates.sku_run_bindings import SkuRunBindings
from ecommerce_visual.production.candidates.constraint_manifest_binding import freeze_manifest_review_task
from ecommerce_visual.product_constraints.work_order_manifest import WorkOrderConstraintManifest
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.product_verification.manifest_inspection import build_manifest_checklist
from ecommerce_visual.repositories.product.reader import SourceRef, strict_json

VERSION = "replacement-work-order-preflight/1-candidate"


def _review_checklist(identity, prepared, checked):
    """Prepare PC04's existing checklist in a non-executable review envelope."""
    record = checked["pc03"]["constraint_manifest"]
    if record["status"] != "CREATED":
        return dict(status="WAITING_CONSTRAINT_MANIFEST",reason=record.get("reason"))
    manifest = WorkOrderConstraintManifest(Path(record["path"]).read_bytes(),record["reference"]["sha256"])
    body = manifest.read()
    content = prepared["content_binding"]
    _require(body["work_order"] == prepared["work_order"] and body["content_binding"] == content,
             "REPLACEMENT_MANIFEST_IDENTITY_MISMATCH","Current manifest differs from new order")
    inputs = dict(constraint_content_binding=content)
    admission = body["evidence"]["admission"]
    selected = admission.get("dispatcher_selection")
    if identity.module == "MAIN":
        inputs["binding"] = dict(identity=identity.to_dict(),sales_sku_id=prepared["work_order"]["sku_id"])
        compiled = body["requirements"]["compiled_prompt"]
        if compiled is not None:
            inputs["binding"]["prompt_sha256"] = compiled["sha256"]
    else:
        if identity.module == "SKU":
            inputs["facts"] = prepared["expected_specification"]
        if selected is not None:
            roles = selected["roles"]
            style = roles.get("STYLE",{}).get("references",[])
            photos = roles.get("PHOTO",{}).get("references",[])
            templates = roles.get("TEMPLATE",{}).get("references",[])
            if not style or not photos or (identity.module == "SKU" and not templates):
                return dict(status="WAITING_ASSET_EVIDENCE",reason="PC04_NATIVE_REFERENCE_INCOMPLETE")
            inputs.update(dispatcher_selection=selected,style_reference=style[0])
            if identity.module == "CAROUSEL":
                refs = [*photos,*style,*roles.get("ACTION",{}).get("references",[])]
                inputs["references"] = [dict(file_id=item["asset_id"],sha256=item["sha256"]) for item in refs]
                character = roles.get("CHARACTER")
                if character is not None:
                    inputs.update(character=dict(reference=character["references"][0]),image_set_id=selected["image_set_id"])
            else:
                template=templates[0]
                inputs.update(template_id=template["asset_id"],template_version=template["version"],
                              template_sha256=template["sha256"],photo_sha256=photos[0]["sha256"])
    frozen = freeze_manifest_review_task(identity=identity,planned_inputs=inputs,manifest=manifest,
        expected_reference=record["reference"],expected_content_binding=content)
    checklist = build_manifest_checklist(frozen=frozen,expected_frozen_sha256=frozen.sha256,manifest=manifest,
        expected_reference=record["reference"],expected_content_binding=content)
    return dict(status="WAITING_OUTPUT",checklist=checklist,review_frozen_sha256=frozen.sha256,
                review_only=True,qa_passed=False)


def prepare_replacement_preflight(*, draft_pin, original_request_pin, carousel_order_pin=None,
                                  config_path,config_sha256,catalogs,visual_plan,work_root,visual_rule_plan=None,
                                  historical_fact_roots=None):
    """Recheck the exact draft against present-day sources. Never render or dispatch."""
    draft = strict_json(_pinned_bytes(draft_pin,8*1024*1024,"replacement draft"))
    source = TaskIdentity(**draft["source"]["identity"])
    original = prepare_replacement_work_order(expected_identity=source,request_pin=original_request_pin,
        carousel_order_pin=carousel_order_pin,conversion_id=draft["conversion_id"])
    _require(original == draft,"REPLACEMENT_DRAFT_MISMATCH","Draft differs from original conversion")
    identity = TaskIdentity(**draft["identity"])
    root = Path(work_root)
    _require(root.is_absolute() and root.is_dir(),"REPLACEMENT_WORK_ROOT_INVALID","Existing isolation root required")
    _require(visual_rule_plan is None or visual_rule_plan.get("work_order")==draft["work_order"],
             "SPECIFICATION_ORDER_MISMATCH","Current visual plan belongs to another work order")
    base = dict(version=VERSION,identity=identity.to_dict(),source=draft["source"],draft_sha256=draft["draft_sha256"],
                generation_authorized=False,production_authorized=False,delivery_authorized=False,qa_passed=False)
    # Read by the stable registered SKU and original size/count. Resolve a label
    # difference only with the independently pinned historical master and owner facts.
    request = dict(draft["specification_request"])
    old_color = request.pop("color",None)
    try:
        prepared = prepare_specification_work_order(config_path=config_path,config_sha256=config_sha256,
                                                     work_root=root,**request)
    except (ValueError,OSError) as exc:
        return dict(base,status="BLOCKED",pc01=dict(status="BLOCKED",reason=getattr(exc,"code",type(exc).__name__),detail=str(exc)),
                    assets=None,pc03=None,pc04=None)
    _require(prepared["identity"] == draft["identity"] and prepared["work_order"] == draft["work_order"],
             "REPLACEMENT_CURRENT_IDENTITY_MISMATCH","Current product identity differs from draft")
    current_color = prepared["product_query"]["sku"]["color"] if prepared["product_query"]["sku"] else None
    color_mapping = None
    if old_color is not None and old_color != current_color:
        blocker = dict(status="BLOCKED",reason="REPLACEMENT_COLOR_REVIEW_REQUIRED",
                       historical_color=old_color,current_color=current_color,identity=prepared["identity"])
        if historical_fact_roots is None:
            return dict(base,status="BLOCKED",pc01=blocker,assets=None,pc03=None,pc04=None)
        try:
            historical = draft["historical_intent"]
            refs = historical["fact_sources"]
            _require(identity.module == "SKU" and source.sku_id == identity.sku_id and
                     prepared["compatibility"]["compatibility_mode"] == "REGISTERED_CODE",
                     "REPLACEMENT_COLOR_SOURCE_MISMATCH","An exact registered SKU is required")
            previous = SkuOwnerFacts(roots=historical_fact_roots,master_ref=SourceRef(**refs["master"]),
                confirmation_ref=SourceRef(**refs["owner_confirmation"])).read_for_run(
                    SkuRunBindings([source]),source,include_master_color=True)
            _require(previous["facts"] == historical["facts"] and
                     previous["facts"]["color"] == old_color and previous["master_color"] == current_color,
                     "REPLACEMENT_COLOR_SOURCE_MISMATCH","Historical confirmed label and immutable master must match current SKU color")
            color_mapping = dict(status="VERIFIED_HISTORICAL_LABEL",historical_color=old_color,
                current_color=current_color,original_identity=source.to_dict(),current_identity=identity.to_dict(),
                historical_sources=previous["sources"],
                current_master_ref=prepared["product_query"]["evidence"]["master_ref"],
                current_product_fingerprint=prepared["content_binding"]["product_sha256"],
                current_sku_fingerprint=prepared["content_binding"]["sku_sha256"])
        except (ValueError,OSError,TypeError,KeyError,AttributeError) as exc:
            blocker.update(reason=getattr(exc,"code",type(exc).__name__),detail=str(exc))
            return dict(base,status="BLOCKED",pc01=blocker,assets=None,pc03=None,pc04=None)
    selected = prepare_specification_daily_assets(prepared,catalogs=catalogs,visual_plan=visual_plan,
        visual_rule_plan=visual_rule_plan,task_type=draft["task_type"],work_root=root)
    host = dict(pc03_host_path=Path(selected["pc03_host_path"]),pc03_host_sha256=selected["pc03_host_sha256"])
    dispatcher,selection=load_daily_dispatcher(**host)
    _require(dispatcher.work_order==prepared["work_order"],"REPLACEMENT_SELECTION_IDENTITY_MISMATCH",
             "Selected assets differ from new order")
    manifest_dir=root/"manifests"
    if identity.module == "MAIN":
        checked=check_daily_main_before_prompt(identity=identity,manifest_dir=manifest_dir,**host)
    else:
        checked=check_daily_pc03(identity=identity,manifest_dir=manifest_dir,compiled_result=None,
                                 dispatcher=dispatcher,selection=selection,**host)
    pc04 = _review_checklist(identity,prepared,checked)
    pc01 = dict(status="CHECKED_CANDIDATE",work_order=prepared["work_order"],
                content_binding=prepared["content_binding"],expected_specification=prepared["expected_specification"])
    if color_mapping is not None:
        pc01["color_mapping"] = color_mapping
    return dict(base,status="WAITING_CURRENT_REVIEW",pc01=pc01,assets=selected,pc03=checked,pc04=pc04)



