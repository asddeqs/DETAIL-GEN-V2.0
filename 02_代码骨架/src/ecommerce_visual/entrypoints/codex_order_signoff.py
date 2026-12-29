"""Build an image-bound review packet and gate all lines of one delivery together."""

from collections import defaultdict
from pathlib import Path

from ecommerce_visual.entrypoints.daily_delivery import prepare_daily_delivery
from ecommerce_visual.entrypoints.local_product_catalog import _json_bytes, _write
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.product_verification.qa_review_bridge import review_binding
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.quality.engine_r01.core import sha
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.repositories.product.reader import strict_json


MAX_IMAGE = 24 * 1024 * 1024
MAX_REPORT = 8 * 1024 * 1024


def _image_binding(document):
    if document.get("scene_receipt") is not None and "final_qa" in document:
        return document["scene_receipt"].get("identity"), document["final_qa"].get("output_sha256")
    return document.get("identity"), document.get("output_sha256")


def _current_rows(packet_pin, images):
    packet = strict_json(_pinned_bytes(packet_pin, MAX_REPORT, "current order sign-off packet"))
    _require(packet.get("schema") == "codex-order-signoff/1" and len(packet["rows"]) == len(images),
             "ORDER_SIGNOFF_COVERAGE", "Expected all current order slots")
    for row, image in zip(packet["rows"], images, strict=True):
        _pinned_bytes(image, MAX_IMAGE, "current order image")
        _require(row["output_sha256"] == image.sha256,
                 "ORDER_SIGNOFF_OUTPUT_CHANGED", "An image changed; rebuild the sign-off packet")
    return packet["rows"]


def prepare_codex_order_signoff(*, expected_identities, evidence, work_root):
    """Copy only the images and reports the reviewer needs; this cannot issue approval."""
    _require(expected_identities and len(expected_identities) == len(evidence)
             and all(type(item) is TaskIdentity for item in expected_identities)
             and len({item.product_id for item in expected_identities}) == 1
             and len({(item.module, item.slot, item.sku_id) for item in expected_identities}) == len(expected_identities),
             "ORDER_SIGNOFF_COVERAGE", "Expected an exact unique list of current image slots for the product")
    rows, copies = [], []
    for index, (identity, item) in enumerate(zip(expected_identities, evidence, strict=True), 1):
        image, report = item["image_pin"], item["qa_receipt_pin"]
        image_bytes = _pinned_bytes(image, MAX_IMAGE, "current order image")
        raw = _pinned_bytes(report, MAX_REPORT, "current QA evidence")
        document = strict_json(raw)
        task = identity.to_dict()
        inspection = document.get("context", {}).get("pc04_inspection")
        task_in_report, output_sha = _image_binding(document)
        _require(task == task_in_report and image.sha256 == output_sha, "ORDER_SIGNOFF_IMAGE_BINDING",
                 "The evidence does not cover the listed work order and exact current image")
        folder = f"{index:02}-{identity.module}"
        final_qa = document.get("final_qa", {})
        layout_pending = {name: check["codes"] for name, check in final_qa.get("checks", {}).items()
                          if check["status"] != "PASS"}
        rows.append(dict(identity=task, output_sha256=image.sha256, evidence_sha256=report.sha256,
            image=f"{folder}/image.png", evidence=f"{folder}/qa.json", qa_status=document.get("decision", document.get("status")),
            layout_pending=layout_pending, pending_check_ids=document.get("carousel_review_handoff", {}).get("remaining_check_ids", []),
            formal_review_binding=review_binding(inspection) if inspection is not None else None))
        copies.extend(((rows[-1]["image"], image_bytes), (rows[-1]["evidence"], raw)))
    packet = dict(schema="codex-order-signoff/1", rows=rows)
    raw = _json_bytes(packet)
    root = Path(work_root).resolve() / ("signoff-" + sha(raw)[:24])
    for relative, content in copies:
        _write(root / relative, content)
    path = root / "request.json"
    return EvidencePin(path, _write(path, raw))


def prepare_signed_order_delivery(*, packet_pin, images, formal_evidence, delivery_version, delivery_profiles):
    """Return native delivery plans only if every current slot passes its formal gate."""
    rows = _current_rows(packet_pin, images)
    _require(len(formal_evidence) == len(rows), "ORDER_SIGNOFF_COVERAGE", "Supply evidence or an explicit missing slot")
    groups = defaultdict(list)
    pending = []
    for row, item in zip(rows, formal_evidence, strict=True):
        identity = TaskIdentity(**row["identity"])
        if item is None:
            pending.append(dict(identity=row["identity"], reason="FORMAL_APPROVAL_MISSING"))
            continue
        receipt = strict_json(_pinned_bytes(item["qa_receipt_pin"], MAX_REPORT, "signed QA receipt"))
        _require(_image_binding(receipt) == (row["identity"], row["output_sha256"]),
                 "ORDER_SIGNOFF_OUTPUT_CHANGED", "Signed QA must match the current image and Run")
        if receipt.get("decision") != "FORMAL_QA_PASS" or item.get("formal_authority_pin") is None or item.get("formal_review_pin") is None:
            pending.append(dict(identity=row["identity"], reason="FORMAL_APPROVAL_MISSING"))
            continue
        groups[identity.module].append((identity, item))
    if pending:
        return dict(status="BLOCKED", pending=pending, plans=[], delivery_authorized=False)
    plans = []
    for module, items in groups.items():
        identities, evidence = zip(*items, strict=True)
        result = prepare_daily_delivery(expected_identities=identities, evidence=evidence,
            delivery_version=delivery_version, delivery_profile=delivery_profiles[module], mode="FORMAL")
        if result["status"] != "PREPARED":
            return dict(status="BLOCKED", pending=result["errors"], plans=[], delivery_authorized=False)
        plans.extend(result["plans"])
    return dict(status="PREPARED", pending=[], plans=plans, delivery_authorized=False)


def prepare_signed_local_order_handoff(*, packet_pin, images, verify_slots):
    """Stage the entire current order for local handoff using the existing line verifiers."""
    rows = _current_rows(packet_pin, images)
    _require(len(verify_slots) == len(rows), "ORDER_SIGNOFF_COVERAGE", "Supply a verifier or a missing marker for every image")
    pending, verified = [], []
    for row, verify in zip(rows, verify_slots, strict=True):
        if verify is None:
            pending.append(dict(identity=row["identity"], reason="FORMAL_APPROVAL_MISSING"))
            continue
        result = verify()
        bound = result.get("binding", {})
        _require(bound.get("identity") == row["identity"] and bound.get("output_sha256") == row["output_sha256"],
                 "ORDER_SIGNOFF_OUTPUT_CHANGED", "Signed handoff evidence must bind the current slot and image")
        if result.get("schema") != "photography-local-delivery/1" or result.get("status") != "READY_FOR_LOCAL_HANDOFF":
            pending.append(dict(identity=row["identity"], reason="FORMAL_QA_NOT_READY"))
        else:
            verified.append(result)
    return dict(status="BLOCKED" if pending else "READY_FOR_LOCAL_HANDOFF", pending=pending,
                verified_count=len(verified), handoff_items=[] if pending else verified,
                commercial_release=False, delivery_authorized=False)
