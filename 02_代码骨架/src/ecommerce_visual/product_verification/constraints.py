"""PC04 step 2: build a per-image checklist from live PC02 and archived work-order facts."""
from ecommerce_visual.entrypoints.product_pc02_r02 import ProductConstraintConnection
from ecommerce_visual.product_constraints.engine_r03 import TASKS, _LOCKS
from ecommerce_visual.product_verification.identity import verify_output_identity, _pinned_bytes, _require
from ecommerce_visual.repositories.product.reader import strict_json


VERSION = "product-checklist/1-candidate"


def _original_inputs(identity, request_pin):
    raw = _pinned_bytes(request_pin, 32*1024*1024, "request")
    data = strict_json(raw)
    if identity.module == "MAIN":
        data = strict_json(data["payload"].encode("utf-8"))
    return data["inputs"]


def read_original_order_plan(identity, inputs, carousel_order_pin=None):
    """Keep historical work-order declarations separate from a current review."""
    if identity.module == "MAIN":
        return "MAIN", inputs["binding"]["sales_sku_id"], dict(reference_rules=inputs["binding"]["references"],
                     original_prompt_sha256=inputs["binding"]["prompt_sha256"])
    if identity.module == "CAROUSEL":
        raw = _pinned_bytes(carousel_order_pin, 32*1024*1024, "carousel work order")
        _require(carousel_order_pin.sha256 == inputs["work_order_sha256"],
                 "PC04_ORIGINAL_ORDER_MISMATCH", "Frozen render request references a different work order")
        order = strict_json(raw)
        _require(order["identity"] == identity.to_dict(), "PC04_ORIGINAL_ORDER_IDENTITY_MISMATCH", "Wrong carousel work order")
        # Retain the appearance projections for this product-bearing review; the
        # historical selling point is recorded separately, not automatically verified.
        return "STRUCTURE_MATERIAL_COLOR", None, dict(focus=order["inputs"].get("focus"),
            original_work_order_sha256=carousel_order_pin.sha256, original_copy=inputs.get("copy"))
    facts = inputs["facts"]
    count = facts["pieces_per_sales_unit"]
    _require(type(count) is int and count in (1,2), "PC04_SKU_PROFILE_UNSUPPORTED", "Existing PC02 single/pair profiles only")
    return ("SKU_SINGLE" if count == 1 else "SKU_PAIR"), identity.sku_id, dict(facts=facts, fact_sources=inputs.get("fact_sources"))


def _checklist_rows(pc01, pc02, historical):
    actual = {fact["attribute"]:fact for fact in pc01["facts"]}
    rows = {row["lock_id"]:row for row in pc02["lock_results"]}
    labels = {"LOCK-01":"商品及图片身份", "LOCK-02":"商品结构", "LOCK-03":"商品材质",
              "LOCK-04":"商品颜色", "LOCK-05":"销售规格及包装数量"}
    rows_out=[]
    for lock in pc02["required_lock_ids"]:
        evidence=rows.get(lock)
        source = []
        if lock == "LOCK-01":
            source=[actual[key] for key in ("product_id","sku_id") if key in actual]
        elif lock == "LOCK-04":
            source=[actual[key] for key in ("color","sales_color","visual_color","sku_color") if key in actual]
        elif lock == "LOCK-05":
            source=[actual[key] for key in ("sku_id","size","pieces") if key in actual]
        rows_out.append(dict(lock_id=lock, label=labels[lock], required=True,
            fact_status=evidence["fact_status"] if evidence else "NOT_EVALUATED",
            pc02_decision=evidence["decision"] if evidence else "NOT_RUN",
            current_source_facts=source, pc02_evidence=evidence,
            original_reference=historical if lock != "LOCK-01" else None,
            image_check_status="IDENTITY_MATCH" if lock == "LOCK-01" and evidence
                               and evidence["decision"] == "LOCK_REQUIREMENTS_MET" else "NOT_RUN"))
    return rows_out


def build_product_checklist(*, expected_identity, request_pin, receipt_pin, image_path, config_path, config_sha256,
                            task_type, review_ref=None, review_pins=frozenset(), proposal=None,
                            expected_output_sha256=None, carousel_order_pin=None, expected_content_binding=None, legacy_review_sources=frozenset()):
    """Verify output first; evaluate PC02 for that exact historical work order.

    A current review cannot retroactively become the generation-time approval.
    Missing original PC02 evidence is kept explicit; unexecuted locks stay unverified.
    """
    image=verify_output_identity(expected_identity=expected_identity,request_pin=request_pin,receipt_pin=receipt_pin,
                                 image_path=image_path,expected_output_sha256=expected_output_sha256)
    original=_original_inputs(expected_identity,request_pin)
    expected_task,sku_id,historical=read_original_order_plan(expected_identity,original,carousel_order_pin)
    _require(task_type == expected_task, "PC04_TASK_PROFILE_MISMATCH", "Wrong PC02 task projection for the archived work order")
    context=dict(product_id=expected_identity.product_id,sku_id=sku_id,production_line=expected_identity.module,
                 task_id=expected_identity.task_id,run_id=expected_identity.run_id)
    response = ProductConstraintConnection(review_pins, legacy_review_sources).evaluate(config_path=config_path,config_sha256=config_sha256,
        product_id=context["product_id"],sku_id=sku_id,task_context=context,task_type=task_type,
        review_ref=review_ref,proposal={} if proposal is None else proposal,expected_content_binding=expected_content_binding)
    pc01,pc02=response["pc01"],response["pc02"]
    _require(pc01["task_context"] == context and pc02["product_id"] == context["product_id"]
             and pc02["sku_id"] == sku_id and pc02["line"] == context["production_line"]
             and pc02["task_scope"] == {key:context[key] for key in ("task_id","run_id")}
             and pc01["source_digest"] == pc02["source_digest"],
             "PC04_CONSTRAINT_IDENTITY_MISMATCH", "PC02 evidence belongs to another work order")
    expected_locks=["LOCK-01", *(_LOCKS[key] for key in TASKS[task_type])]
    _require(pc02["required_lock_ids"] == expected_locks,"PC04_REQUIRED_LOCKS_MISMATCH", "PC02 required locks changed")
    if expected_identity.module == "SKU":
        values={fact["attribute"]:fact["authoritative_value"] for fact in pc01["facts"]}
        _require(values.get("size") == historical["facts"]["size_or_spec"]
                 and values.get("pieces") == historical["facts"]["pieces_per_sales_unit"],
                 "PC04_ORIGINAL_SPEC_MISMATCH", "Current registered SKU differs from archived render facts")
    return dict(version=VERSION, status="CHECKLIST_CREATED", image_identity=image, historical_task=historical,
                task_type=task_type, task_context=context, source_digest=pc02["source_digest"], content_binding=pc01["content_binding"],
                generation_time_pc02_binding="NOT_AVAILABLE_IN_HISTORICAL_OUTPUT", current_pc02=pc02,
                source_questions=response["source_questions"], checklist=_checklist_rows(pc01,pc02,historical),
                current_constraint_evidence_ready=pc02["overall_decision"] == "CONSTRAINT_REQUIREMENTS_MET",
                product_facts_verified=False, qa_passed=False, delivery_authorized=False, production_ready=False)




