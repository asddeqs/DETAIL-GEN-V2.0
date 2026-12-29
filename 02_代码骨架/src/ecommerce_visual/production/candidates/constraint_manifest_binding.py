"""Bind immutable constraint evidence to a new MCS candidate snapshot.

Existing MCS identity, freeze and receipt verification are not modified.
Blocked PC03 evidence can be frozen only in a separate non-executable review
envelope. This module reserves no Run and calls no renderer.
"""
from ecommerce_visual.product_constraints.work_order_manifest import WorkOrderConstraintManifest
from ecommerce_visual.product_facts.content_binding import verify_content_binding
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity, FrozenTask, TaskError, freeze_candidate
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import canonical

REVIEW_SCOPE = "PC03_CONSTRAINT_BINDING_REVIEW_ONLY"
FIELD = "constraint_manifest"


def _require(ok, code, detail):
    if not ok:
        raise TaskError(code, detail)


def _verified_manifest(identity, inputs, manifest, expected_reference, expected_content_binding):
    _require(type(identity) is TaskIdentity and type(inputs) is dict
             and type(manifest) is WorkOrderConstraintManifest,
             "MANIFEST_FREEZE_INPUT_INVALID", "Native task, inputs and immutable manifest required")
    body = manifest.read()
    reference = manifest.reference()
    _require(type(expected_reference) is dict and expected_reference == reference,
             "MANIFEST_FREEZE_REFERENCE_MISMATCH", "Independent PC03 manifest ID, version and SHA256 differ")
    verify_content_binding(expected_content_binding, body["content_binding"])
    order = body["work_order"]
    dispatcher_selection = body["evidence"]["admission"].get("dispatcher_selection")
    _require(inputs.get("dispatcher_selection") == dispatcher_selection,
             "MANIFEST_FREEZE_DISPATCHER_SELECTION_MISMATCH", "Frozen order differs from original PC03 selection")
    if dispatcher_selection is not None:
        from ecommerce_visual.product_constraints.dispatcher_selection_evidence import verify_native_selection
        verify_native_selection(identity, inputs, dispatcher_selection)
    _require((order["product_id"], order["task_id"], order["run_id"], order["production_line"], order["image_slot_id"])
             == (identity.product_id, identity.task_id, identity.run_id, identity.module, identity.slot),
             "MANIFEST_FREEZE_ORDER_MISMATCH", "Manifest belongs to a different task, Run or slot")
    if identity.module == "MAIN":
        binding = inputs.get("binding")
        _require(type(binding) is dict and binding.get("identity") == identity.to_dict()
                 and "sales_sku_id" in binding and binding["sales_sku_id"] == order["sku_id"],
                 "MANIFEST_FREEZE_SKU_MISMATCH", "MAIN sales SKU must match the original binding")
        compiled = body["requirements"]["compiled_prompt"]
        if compiled is not None:
            _require(binding.get("prompt_sha256") == compiled["sha256"],
                     "MANIFEST_FREEZE_PROMPT_MISMATCH", "MAIN prompt differs from recorded compiled bytes")
        dispatcher_style = body["evidence"]["admission"].get("dispatcher_style")
        if dispatcher_style is not None:
            from ecommerce_visual.product_constraints.dispatcher_style_evidence import verify_style_evidence
            light = verify_style_evidence(dispatcher_style, order, expected_content_binding, body["evidence"]["visual"])
            _require(inputs.get("dispatcher_style") == dispatcher_style and
                     [row for row in binding.get("references", []) if row["role"] == "light"] == [light],
                     "MANIFEST_FREEZE_DISPATCHER_STYLE_MISMATCH", "Frozen MAIN light differs from original PC03 selection")
        else:
            _require("dispatcher_style" not in inputs, "MANIFEST_FREEZE_DISPATCHER_STYLE_MISMATCH", "Dispatcher style lacks original PC03 evidence")
    else:
        _require(order["sku_id"] == identity.sku_id,
                 "MANIFEST_FREEZE_SKU_MISMATCH", "Manifest selected a different SKU")
    if identity.module == "SKU":
        product = body["evidence"]["product"]
        specification = product.get("expected_specification") if isinstance(product, dict) else None
        _require(type(specification) is dict and type(inputs.get("facts")) is dict
                 and type(specification.get("pieces_per_sales_unit")) is int
                 and specification["pieces_per_sales_unit"] > 0
                 and type(specification.get("size_or_spec")) is str and bool(specification["size_or_spec"].strip()),
                 "MANIFEST_FREEZE_SPEC_REQUIRED", "SKU manifest and planned facts must contain the checked specification")
        facts = inputs["facts"]
        _require(type(facts.get("pieces_per_sales_unit")) is int and
                 (facts.get("size_or_spec"), facts.get("pieces_per_sales_unit")) ==
                 (specification.get("size_or_spec"), specification.get("pieces_per_sales_unit")),
                 "MANIFEST_FREEZE_SPEC_MISMATCH", "SKU planned size or packaging count differs")
    return body, reference


def freeze_manifest_bound_task(*, identity, inputs, manifest, expected_reference, expected_content_binding):
    """Freeze a new candidate only after all manifest constraint gates are ready.

    Readiness here is only PC03 constraint readiness, never production approval.
    The normal host approval and execution interfaces are separate.
    """
    _require(type(inputs) is dict and FIELD not in inputs and inputs.get("scope") != REVIEW_SCOPE,
             "MANIFEST_FREEZE_ALREADY_BOUND", "A new, unbound draft input is required")
    # Snapshot caller-owned draft data before checking and freezing it.
    inputs = strict_json(canonical(inputs))
    body, reference = _verified_manifest(identity, inputs, manifest, expected_reference, expected_content_binding)
    _require(body["evidence"]["admission"]["constraint_handoff_ready"] is True,
             "MANIFEST_FREEZE_ADMISSION_BLOCKED", "PC03 constraints have not cleared")
    return freeze_candidate(identity, dict(inputs, constraint_manifest=reference))


def freeze_manifest_review_task(*, identity, planned_inputs, manifest, expected_reference, expected_content_binding):
    """Bind blocked or ready evidence for offline inspection without a dispatch shape."""
    _require(type(planned_inputs) is dict and FIELD not in planned_inputs,
             "MANIFEST_FREEZE_ALREADY_BOUND", "A new, unbound draft input is required")
    planned_inputs = strict_json(canonical(planned_inputs))
    _, reference = _verified_manifest(identity, planned_inputs, manifest, expected_reference, expected_content_binding)
    return freeze_candidate(identity, dict(scope=REVIEW_SCOPE, planned_inputs=planned_inputs,
        constraint_manifest=reference, generation_authorized=False))


def verify_manifest_bound_task(*, frozen, manifest, expected_reference, expected_content_binding):
    """Read back the reference and original input identity from a bound snapshot."""
    _require(type(frozen) is FrozenTask, "MANIFEST_FREEZE_INPUT_INVALID", "Native frozen candidate required")
    record = frozen.read()
    _require(strict_json(frozen.payload) == record and canonical(record) == frozen.payload,
             "MANIFEST_FREEZE_ENCODING_INVALID", "Expected native canonical frozen request")
    _require(type(record.get("inputs")) is dict, "MANIFEST_FREEZE_INPUT_INVALID", "Frozen inputs required")
    inputs = record["inputs"]
    _require(inputs.get(FIELD) == expected_reference,
             "MANIFEST_FREEZE_REFERENCE_MISMATCH", "Frozen manifest reference differs")
    identity = TaskIdentity(**record["identity"])
    review_only = inputs.get("scope") == REVIEW_SCOPE
    if review_only:
        _require(set(inputs) == {"scope", "planned_inputs", FIELD, "generation_authorized"}
                 and inputs["generation_authorized"] is False and type(inputs["planned_inputs"]) is dict
                 and FIELD not in inputs["planned_inputs"],
                 "MANIFEST_FREEZE_REVIEW_INVALID", "Review envelope cannot be used as dispatch")
        planned = inputs["planned_inputs"]
    else:
        planned = {key: value for key, value in inputs.items() if key != FIELD}
    body, reference = _verified_manifest(identity, planned, manifest, expected_reference, expected_content_binding)
    _require(review_only or body["evidence"]["admission"]["constraint_handoff_ready"] is True,
             "MANIFEST_FREEZE_ADMISSION_BLOCKED", "Execution-shaped candidate requires cleared PC03 constraints")
    return dict(status="MANIFEST_BOUND",identity=identity.to_dict(),frozen_sha256=frozen.sha256,
                constraint_manifest=reference,review_only=review_only,
                constraint_decision=body["evidence"]["admission"]["constraint_decision"],
                generation_authorized=False,production_ready=False)

