"""Historical output QA using original identity and existing archived observations."""
from dataclasses import replace
from pathlib import Path

from ecommerce_visual.entrypoints.daily_manifest_order import read_daily_frozen_request
from ecommerce_visual.entrypoints.work_order_router import route_work_order, QA_EXISTING_OUTPUT
from ecommerce_visual.entrypoints.pc04_qa_connection import quality_library_profile, _submit_verified_inspection
from ecommerce_visual.product_verification.identity import _require, _pinned_bytes
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.product_verification.inspection import inspect_product_image
from ecommerce_visual.product_verification.qa_review_bridge import review_pc04_quality


def submit_legacy_work_order_to_qa(*, expected_identity, request_pin, receipt_pin, image_path,
                                   expected_output_sha256, checklist_pin, observation_pin,
                                   reference_pin, reference_image_pins, qa_profile, quality_root,
                                   expected_content_binding=None, size_review_pin=None):
    """Inspect the actual old output. Do not reconstruct a generation-time manifest."""
    route = route_work_order(expected_identity=expected_identity, request_pin=request_pin,
                             purpose=QA_EXISTING_OUTPUT)
    _require(route["route"] == "LEGACY_QA", "LEGACY_QA_ORDER_REQUIRED",
             "Manifest-bound work orders use their original daily QA contract")
    reference_image_pins = tuple(reference_image_pins)
    _require(bool(reference_image_pins), "LEGACY_QA_REFERENCE_REQUIRED", "Original reference images required")
    inspection = inspect_product_image(expected_identity=expected_identity, request_pin=request_pin,
        receipt_pin=receipt_pin, image_path=image_path, expected_output_sha256=expected_output_sha256,
        checklist_pin=checklist_pin, observation_pin=observation_pin, reference_pin=reference_pin,
        reference_image_pins=reference_image_pins, expected_content_binding=expected_content_binding)
    evidence = (("legacy-checklist.json", checklist_pin), ("legacy-observation.json", observation_pin),
                ("legacy-reference.json", reference_pin),
                *((f"legacy-reference-{index:03d}.bin", item) for index,item in enumerate(reference_image_pins,1)))
    if size_review_pin is not None:
        _require(expected_identity.module == "MAIN","LEGACY_QA_SIZE_REVIEW_SCOPE_INVALID","Local MAIN size review only")
        original = read_daily_frozen_request(_pinned_bytes(request_pin,8*1024*1024,"original request"),expected_identity)
        original_size = original.read()["inputs"]["binding"]["expected_size"]
        decision = strict_json(_pinned_bytes(size_review_pin,1024*1024,"historical MAIN size decision"))
        size = decision.get("review_expected_size")
        _require(decision.get("schema") == "main-local-review-size-decision/1" and
                 decision.get("identity") == expected_identity.to_dict() and
                 decision.get("original_frozen_sha256") == original.sha256 and
                 decision.get("image_sha256") == inspection["output_sha256"] and
                 decision.get("original_expected_size") == original_size and
                 decision.get("format") == "PNG" and decision.get("byte_count") == Path(image_path).stat().st_size and
                 decision.get("authority_scope") == "仅重新核验这张原尺寸的待审图" and
                 type(decision.get("authority")) is str and bool(decision["authority"].strip()) and
                 all(decision.get(key) is False for key in ("store_upload_attempted","delivery_authorized","publication_authorized")) and
                 type(size) is list and len(size)==2 and all(type(n) is int and n>0 for n in size) and size[0]==size[1],
                 "LEGACY_QA_SIZE_REVIEW_MISMATCH","Size decision must cover only this original image and historical work order")
        qa_profile = replace(qa_profile,expected_size=tuple(size),aspect_ratio=(1,1),min_pixels=size[0]*size[1])
        inspection["historical_size_review"] = dict(original_expected_size=original_size,
            review_expected_size=size,decision_sha256=size_review_pin.sha256,scope=decision["authority_scope"])
        evidence += (("legacy-size-review.json",size_review_pin),)
    inspection.update(scope="PC04_LEGACY_REVIEW", generation_time_pc02_binding="NOT_AVAILABLE_IN_HISTORICAL_OUTPUT",
        frozen_sha256=route["original_frozen_sha256"], request_sha256=request_pin.sha256,
        execution_receipt_sha256=receipt_pin.sha256,
        legacy_evidence=[dict(name=name,path=str(item.path),sha256=item.sha256) for name,item in evidence])
    quality = review_pc04_quality(inspection)
    profile, archive_root = quality_library_profile(expected_identity,qa_profile,quality_root)
    repair = dict(expected_identity=expected_identity,request_pin=request_pin,receipt_pin=receipt_pin,
                  manifest_dir=None,archive_root=archive_root,batch_id=expected_identity.task_id,
                  legacy_evidence_pins=evidence)
    return _submit_verified_inspection(inspection,profile,image_path,quality=quality,repair=repair)

