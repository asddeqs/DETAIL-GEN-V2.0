"""Connect persisted daily QA evidence to the existing delivery planner.

The host supplies the current order identities and independent evidence pins.
Planning never publishes a delivery or upgrades synthetic review evidence.
"""
from pathlib import Path

from ecommerce_visual.delivery.engine_r01.core import prepare_delivery
from ecommerce_visual.delivery.engine_r01.profiles import DeliveryProfile
from ecommerce_visual.entrypoints.daily_manifest_order import read_daily_frozen_request, load_daily_manifest
from ecommerce_visual.entrypoints.pc04_qa_connection import SUMMARY_VERSION, FORMAL_SUMMARY_VERSION
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity, validate_batch
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.quality.engine_r01.core import canonical, sha, _read
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.repositories.product.reader import strict_json


def _need(ok, code):
    _require(ok, code, "Daily delivery evidence did not satisfy the gate")


def _record(path, field, expected, limit):
    raw = _pinned_bytes(EvidencePin(Path(path), expected), limit, field)
    record = strict_json(raw)
    _need(raw == canonical(record), "DELIVERY_EVIDENCE_ENCODING")
    return record


def _digest(record, field, expected):
    _need(record.get(field) == expected == sha(canonical({
        key: value for key, value in record.items() if key != field
    })), "DELIVERY_EVIDENCE_DIGEST")


def _repair(plan, rows):
    _digest(plan, "plan_sha256", plan.get("plan_sha256"))
    identities = [row["identity"] for row in rows]
    _need(plan["expected_identities"] == identities and
          plan["expected_slots"] == [item["slot"] for item in identities],
          "DELIVERY_REPAIR_IDENTITY")
    _need(not plan["repair_slots"] and not plan["pending_slots"] and
          plan["retain_slots"] == plan["expected_slots"], "DELIVERY_REPAIR_PENDING")
    _need(len(plan["slots"]) == len(rows), "DELIVERY_REPAIR_IDENTITY")
    for item, row in zip(plan["slots"], rows):
        _need(item["identity"] == row["identity"] and item["action"] == "RETAIN_UNCHANGED" and
              item["output_sha256"] == row["output_sha256"] and
              item["quality_report_sha256"] == row["quality_report_sha256"] and
              item["native_report_sha256"] == row["qa_report_sha256"], "DELIVERY_REPAIR_STALE")


def _inputs(identity, evidence, profile, mode):
    limit = profile.max_metadata_bytes
    pin = evidence["qa_receipt_pin"]
    raw = _pinned_bytes(pin, limit, "daily QA receipt")
    row = strict_json(raw)
    _need(raw == canonical(row), "DELIVERY_EVIDENCE_ENCODING")
    _digest(row, "receipt_sha256", row["receipt_sha256"])
    _need(row["version"] in (SUMMARY_VERSION, FORMAL_SUMMARY_VERSION) and row["status"] == "RECEIVED_BY_QA" and
          row["identity"] == identity.to_dict(), "DELIVERY_ORDER_IDENTITY")
    context = row["context"]
    inspection = context["pc04_inspection"]
    _need(sha(canonical(context)) == row["context_sha256"] and
          inspection["identity"] == row["identity"] and
          inspection["output_sha256"] == row["output_sha256"], "DELIVERY_CONTEXT_BINDING")
    request_pin, execution_pin = evidence["request_pin"], evidence["execution_receipt_pin"]
    frozen = read_daily_frozen_request(_pinned_bytes(request_pin, limit, "original order"), identity)
    binding = load_daily_manifest(frozen, evidence["manifest_dir"])
    _pinned_bytes(execution_pin, limit, "original execution receipt")
    _need(inspection["request_sha256"] == request_pin.sha256 and
          inspection["execution_receipt_sha256"] == execution_pin.sha256 and
          inspection["content_binding"] == binding["expected_content_binding"],
          "DELIVERY_EXECUTION_BINDING")
    quality_path = Path(row["quality_report"])
    quality_raw, error, _ = _read(quality_path, limit)
    _need(quality_raw is not None, "DELIVERY_EVIDENCE_UNAVAILABLE")
    quality = strict_json(quality_raw)
    _need(quality_raw == canonical(quality), "DELIVERY_EVIDENCE_ENCODING")
    _digest(quality, "report_sha256", row["quality_report_sha256"])
    _need(quality_path.name == "quality-" + row["quality_report_sha256"] + ".json",
          "DELIVERY_QUALITY_PATH")
    native_ref = quality["native_report"]
    _need(native_ref["path"] == row["qa_report"] and
          native_ref["report_sha256"] == row["qa_report_sha256"], "DELIVERY_NATIVE_BINDING")
    native = _record(native_ref["path"], "native QA report", native_ref["file_sha256"], limit)
    _digest(native, "report_sha256", row["qa_report_sha256"])
    _need(quality["identity"] == {key: context.get(key) for key in
          ("product_id", "task_id", "run_id", "production_line", "sku_id", "slot_id")} and
          quality["profile_sha256"] == native["qa_profile"]["sha256"] and
          quality["input_binding_sha256"] == native["input_binding_sha256"] and
          quality["pc04"]["inspection_sha256"] == sha(canonical(inspection)) and
          quality["pc04"]["decision"] == row["decision"], "DELIVERY_QUALITY_BINDING")
    _need(row["quality_status"] == quality["quality_status"] == "PASS" and
          row["qa_status"] == native["overall_status"] == quality["native_qa_status"] == "PASS" and
          quality["source_freshness"] == "CURRENT" and quality["domains_configured"] == 8 and
          quality["configured_score"]["status"] == "COMPLETE" and quality["pc04"]["status"] == "PASS",
          "DELIVERY_QA_NOT_PASSED")
    if mode == "FORMAL":
        _need(row["product_facts_verified"] is True and row["qa_passed"] is True and
              quality["pc04"]["formal_facts_verified"] is True and
              row["version"] == FORMAL_SUMMARY_VERSION and row["decision"] == "FORMAL_QA_PASS" and
              context["scope"] == "FORMAL_PC04_REVIEW" and frozen.read()["inputs"].get("scope") != "SYNTHETIC_TEST_ONLY",
              "DELIVERY_FORMAL_QA_REQUIRED")
        from ecommerce_visual.product_verification.qa_review_bridge import review_pc04_quality
        reviewed = context["pc04_quality"]
        approval_pin = evidence.get("formal_authority_pin")
        review_pin = evidence.get("formal_review_pin")
        _need(approval_pin is not None and review_pin is not None and
              approval_pin.sha256 == reviewed["formal_approval_sha256"] and
              review_pin.sha256 == reviewed["review_sha256"], "DELIVERY_FORMAL_APPROVAL_REQUIRED")
        current = review_pc04_quality(inspection, review_pin, approval_pin, frozen.read()["inputs"].get("scope"))
        _need(current == reviewed and current["formal_facts_verified"] is True,
              "DELIVERY_FORMAL_APPROVAL_MISMATCH")
    else:
        _need(row["decision"] == "SYNTHETIC_QA_PASS" and context["scope"] == "SYNTHETIC_TEST_ONLY",
              "DELIVERY_TEST_SCOPE")
    if "badcase_repair_plan" in row:
        repair = _record(row["badcase_repair_plan"], "repair plan",
                         row["badcase_repair_plan_file_sha256"], limit)
        _need(repair["plan_sha256"] == row["badcase_repair_plan_sha256"], "DELIVERY_REPAIR_STALE")
        _repair(repair, [row])
    _need(not row.get("repair_slots") and not row.get("pending_repair_slots"), "DELIVERY_REPAIR_PENDING")
    images = native["input_binding"]["images"]
    _need(len(images) == 1 and images[0]["input_sha256"] == row["output_sha256"],
          "DELIVERY_IMAGE_BINDING")
    asset = images[0]["asset"]
    spec = dict(asset_id=asset["asset_id"], slot_id=identity.slot, sku_id=identity.sku_id,
                sequence=1, role="IMAGE", extension=".png", expected_sha256=row["output_sha256"])
    return row, native, context, spec, dict(spec, source_path=asset["image_path"],
        task_id=identity.task_id, product_id=identity.product_id, production_line=identity.module)


def prepare_daily_delivery(*, expected_identities, evidence, delivery_version, delivery_profile,
                           mode="FORMAL", repair_plan_pin=None):
    """Validate the whole expected group before returning any native plans.

    Each work order retains its own native delivery package and original task ID.
    Synthetic plans are previews only; no commit or publication is performed.
    """
    try:
        _need(mode in ("FORMAL", "SYNTHETIC_TEST_ONLY") and isinstance(delivery_profile, DeliveryProfile),
              "DELIVERY_MODE")
        _need(expected_identities and len(expected_identities) == len(evidence) and
              all(type(item) is TaskIdentity for item in expected_identities), "DELIVERY_EXPECTED_ORDERS")
        _need(len({(x.task_id, x.run_id) for x in expected_identities}) == len(expected_identities) and
              len({(x.sku_id, x.slot) for x in expected_identities}) == len(expected_identities) and
              len({(x.product_id, x.module) for x in expected_identities}) == 1, "DELIVERY_GROUP_IDENTITY")
        validate_batch(expected_identities)
        verified = [_inputs(identity, item, delivery_profile, mode)
                    for identity, item in zip(expected_identities, evidence)]
        if repair_plan_pin is not None:
            plan = strict_json(_pinned_bytes(repair_plan_pin, delivery_profile.max_metadata_bytes, "batch repair plan"))
            _repair(plan, [item[0] for item in verified])
        plans = []
        for identity, (row, native, context, spec, asset) in zip(expected_identities, verified):
            ctx = dict(task_id=identity.task_id, product_id=identity.product_id, production_line=identity.module,
                       delivery_version=delivery_version, sku_ids=[identity.sku_id] if identity.sku_id else [],
                       expected_assets=[spec], qa_bindings={row["qa_report_sha256"]: dict(
                           context=context, profile_sha256=native["qa_profile"]["sha256"])},
                       daily_delivery_scope=mode, daily_qa_receipt_sha256=row["receipt_sha256"],
                       quality_report_sha256=row["quality_report_sha256"])
            plan = prepare_delivery(ctx, [asset], [native], delivery_profile)
            if plan["delivery_status"] != "PREPARED":
                return dict(status="BLOCKED", mode=mode, errors=plan["errors"], plans=[], delivery_authorized=False)
            plans.append(plan if mode == "FORMAL" else dict(delivery_status="SYNTHETIC_PREVIEW", task_id=identity.task_id, product_id=identity.product_id, production_line=identity.module, file_list=plan["file_list"], qa_summary=plan["qa_summary"]))
        return dict(status="PREPARED" if mode == "FORMAL" else "SYNTHETIC_PREVIEW",
                    mode=mode, errors=[], plans=plans, delivery_authorized=False)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        return dict(status="BLOCKED", mode=mode, errors=[dict(code=getattr(exc, "code", type(exc).__name__),
                    reason=str(exc))], plans=[], delivery_authorized=False)



