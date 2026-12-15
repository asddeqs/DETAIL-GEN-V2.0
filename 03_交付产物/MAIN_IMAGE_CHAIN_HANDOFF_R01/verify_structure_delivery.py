"""Exercise completed C03-shaped Run -> structure QA -> local Delivery offline."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent / "source"))
from main_output_qa import assess_completed_main_output
from main_output_delivery_plan import prepare_main_output_delivery
from product_structure_review import EvidencePin, ProductStructureReview
from ecommerce_visual.adapters.legacy.main.runtime_binding import sha
from ecommerce_visual.delivery.engine_r01 import DeliveryProfile, commit_delivery, inspect_delivery
from ecommerce_visual.production.candidates.main_edge61_bridge import canonical
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity


def require(condition, what):
    if not condition:
        raise RuntimeError(what)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def put(path, payload):
    path.write_bytes(canonical(payload))
    return EvidencePin(path, sha(path))


def plan_delivery(assessment, image, root):
    return prepare_main_output_delivery(
        assessment, delivery_version="TEST-ONLY-R01",
        delivery_profile=DeliveryProfile(delivery_root=str(root / "DELIVERY"), input_roots=(str(image.parent),)),
    )


def exercise(root):
    image = root / "OUTPUT" / "MAIN-01.png"
    image.parent.mkdir()
    identity = TaskIdentity("TEST-STRUCTURE-PRODUCT", "TEST-STRUCTURE-TASK", "TEST-STRUCTURE-RUN",
                            "MAIN", "MAIN-01")
    request_sha = digest(b"TEST-ONLY-APPROVAL-BOUND-REQUEST")
    store = RunStateStore.create(root / "runs.sqlite", anchor_path=root / "anchor.json",
                                 store_id="TEST-ONLY-STRUCTURE-STORE")
    ticket = store.reserve(identity, request_sha, image)
    canvas = Image.new("RGB", (800, 800), "#f6f4ef")
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((245, 110, 555, 690), 30, fill="#263443")
    for y in (242, 446):
        draw.rectangle((202, y, 598, y + 39), fill="#ea8738")
    canvas.save(image)
    png_sha = sha(image)
    expected = identity.to_dict()
    worker_sha = digest(b"TEST-ONLY-WORKER-REQUEST")
    commit = "f" * 40
    profile = {"width": 800, "height": 800, "browser_version": "TEST", "browser_sha256": "e" * 64,
               "driver_version": "TEST"}
    frame = {"scope": "TEST-ONLY-FRAME"}
    result = {
        "ok": True, "engine_id": "MAIN-GEN-C03", "identity": expected, "request_sha256": worker_sha,
        "code_commit": commit, "supervision": {"job_empty_verified": True}, "target_path": str(image),
        "width": 800, "height": 800, "byte_count": image.stat().st_size, "png_decode_verified": True,
        **{key: png_sha for key in ("memory_sha256", "disk_sha256", "output_sha256", "verified_png_sha256")},
        "render_evidence": {
            "profile": profile, "profile_sha256": digest(canonical(profile)), "browser_version_observed": "TEST",
            "browser_sha256_observed": "e" * 64, "driver_version_observed": "TEST",
            "render_checks_verified": True, "visual_approved": False, "font_resource_sha256s": ["TEST"],
            "font_license_sha256": "TEST", "protocol_version": "TEST", "png_sha256": png_sha,
            "stable_frames": [frame, frame], "post_frame": frame,
        },
    }
    store.finish(ticket, state="COMPLETED", receipt={
        "attempt": ticket["attempt"], "identity": expected, "manual_reconciliation_required": False,
        "request_sha256": request_sha, "target_path": str(image), "result": result,
    })
    row = store.read(identity)
    facts_pin = put(root / "facts.json", {
        "schema": "main-structure-facts/1", "status": "APPROVED", "source_ref": "TEST_ONLY_DRAWING",
        "approval_ref": "TEST_ONLY_EXPECTATION",
        "record": {"product_id": expected["product_id"], "structure_requirements": {
            "BODY": "One continuous body", "STRAPS": "Two orange straps",
        }},
    })
    facts = ProductStructureReview(facts_pin).task_facts(expected["product_id"])
    review = {
        "schema": "main-structure-review/1", "status": "SIGNED_OFF", "reviewer": "TEST_ONLY_REVIEWER",
        "review_authority_ref": "TEST_ONLY_LOCAL_REVIEW",
        "binding": {
            **{key: expected[key] for key in ("product_id", "task_id", "run_id")},
            "production_line": expected["module"], "slot_id": expected["slot"], "input_sha256": png_sha,
            "request_sha256": request_sha, "attempt": ticket["attempt"],
            "facts_file_sha256": facts_pin.sha256, "facts_record_sha256": facts["record_sha256"],
        },
        "findings": {
            "BODY": {"status": "MATCH", "observation": "One blue shape in the synthetic drawing"},
            "STRAPS": {"status": "MATCH", "observation": "Two orange shapes in the synthetic drawing"},
        },
    }
    args = dict(run_record=row, expected_identity=identity, request_sha256=request_sha,
                candidate_commit=commit, expected_profile=profile, expected_target=image,
                report_directory=root / "QA")

    def run_review(data, name):
        assessment = assess_completed_main_output(**args, structure_review=ProductStructureReview(
            facts_pin, put(root / name, data),
        ))
        rule = next(item for item in assessment["qa_report"]["assets"][0]["rule_results"]
                    if item["rule_id"] == "product_structure")
        require(assessment["file_checks_pass"], "Expected one valid synthetic PNG")
        return assessment, rule

    bad = []
    for name, expected_code in (
        ("pending", "STRUCTURE_REVIEW_PENDING"), ("unseen", "STRUCTURE_NOT_VISIBLE"),
        ("wrong_component", "STRUCTURE_MISMATCH"), ("wrong_run", "STRUCTURE_REVIEW_MISMATCH"),
    ):
        case = deepcopy(review)
        if name == "pending":
            case["status"] = "PENDING_REVIEW"
        elif name == "unseen":
            case["findings"]["STRAPS"]["status"] = "NOT_VISIBLE"
        elif name == "wrong_component":
            case["findings"]["STRAPS"]["status"] = "MISMATCH"
        else:
            case["binding"]["run_id"] = "OTHER-TEST-RUN"
        assessment, rule = run_review(case, f"{name}.json")
        plan = plan_delivery(assessment, image, root)
        require(rule["code"] == expected_code and plan["delivery_status"] == "BLOCKED"
                and plan["errors"][0]["code"] == "QA_STATUS", (name, plan["errors"]))
        bad.append(dict(case=name, qa=rule["status"], code=rule["code"], delivery=plan["delivery_status"]))
    require(not (root / "DELIVERY").exists(), "Blocked QA created a delivery path")

    assessment, rule = run_review(review, "signed-test-review.json")
    plan = plan_delivery(assessment, image, root)
    require(rule["code"] == "STRUCTURE_REVIEW_MATCH" and plan["delivery_status"] == "PREPARED",
            ("Positive handoff", plan.get("errors")))
    denied = commit_delivery(plan)
    require(denied["delivery_status"] != "COMMITTED" and denied["errors"][0]["code"] == "AUTHORIZATION_REQUIRED",
            "Plan committed without test authorization")
    plan["authorization"] = {
        **{key: plan[key] for key in ("delivery_id", "task_id", "product_id", "production_line",
                                      "delivery_version", "plan_sha256")},
        "action": "COMMIT_DELIVERY", "authority_kind": "EXPLICIT_TASK_APPROVAL",
        "approved_by": "TEST_ONLY_LOCAL_SIMULATOR", "approval_ref": "TEMPORARY_SYNTHETIC_FILES_ONLY",
    }
    committed = commit_delivery(plan)
    require(committed["delivery_status"] == "COMMITTED", ("Test local commit", committed.get("errors")))
    inspected = inspect_delivery(plan)
    archive = Path(inspected["zip_path"])
    require(inspected["delivery_status"] == "COMMITTED" and inspected["publication_authorized"] is False
            and sha(archive) == inspected["zip_sha256"], "Inspection failed")
    member = next(item["path"] for item in inspected["asset_list"] if item["role"] == "IMAGE")
    with ZipFile(archive) as package:
        require(digest(package.read(member)) == png_sha, "Package PNG bytes differed")
    require(sha(image) == png_sha and not assessment["release_authorized"], "Source or authority changed")
    return {"optimize": sys.flags.optimize, "scope": "SYNTHETIC_TEST_ONLY", "blocked": bad,
            "without_authorization": denied["errors"][0]["code"], "positive": {
                "structure": rule["status"], "qa": assessment["qa_status"], "delivery": inspected["delivery_status"],
                "png_sha256": png_sha, "zip_sha256": inspected["zip_sha256"], "png_member": member,
                "publication_authorized": inspected["publication_authorized"],
            }}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="structure-delivery-joint-", dir=Path(sys.argv[1]).resolve()) as folder:
        print(json.dumps(exercise(Path(folder)), ensure_ascii=False, indent=2))
