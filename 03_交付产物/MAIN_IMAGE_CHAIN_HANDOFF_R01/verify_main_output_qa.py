"""Replay a completed real PNG into MAIN QA, then exercise rejection cases offline."""

from contextlib import closing
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent / 'source'))
from main_output_qa import MainHandoffError, assess_completed_main_output
from main_output_delivery_plan import prepare_main_output_delivery
from ecommerce_visual.adapters.legacy.main.runtime_binding import sha
from ecommerce_visual.delivery.engine_r01 import DeliveryProfile
from ecommerce_visual.production.candidates.main_edge61_contract import Edge61Error
from ecommerce_visual.production.candidates.main_edge61_state import RunStateStore
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def read_completed(request):
    state = request["state"]
    anchor = state["anchor"]
    store = RunStateStore(state["path"], anchor_path=anchor["path"], expected_anchor_sha256=anchor["sha256"])
    require(store.store_id == state["store_id"], "Unexpected state store")
    with closing(sqlite3.connect(store.path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        record = dict(db.execute("SELECT * FROM runs WHERE run_id=?", (request["identity"]["run_id"],)).fetchone())
    record["identity"] = json.loads(record.pop("identity_json"))
    record["receipt"] = json.loads(record.pop("receipt_json"))
    record["manual_reconciliation_required"] = record["state"] in ("RUNNING", "UNKNOWN_EXECUTION")
    return record, store.path


def assert_blocked(label, expected, **kwargs):
    try:
        assess_completed_main_output(**kwargs)
    except (MainHandoffError, Edge61Error) as error:
        actual = getattr(error, "code", str(error))
        require(actual == expected, (label, expected, actual))
        return {"case": label, "rejected": actual}
    raise RuntimeError(f"Unexpected QA admission for {label}")


def main(draft, out):
    data = json.loads(draft.read_bytes())
    candidate, request = data["candidate"], data["proposed_request"]
    record, state_file = read_completed(request)
    target = Path(request["output_target"])
    outcome_path = target.parents[1] / "AUDIT/ENTRY_OUTCOME.json"
    outcome = json.loads(outcome_path.read_bytes())
    before = {path: sha(path) for path in (target, state_file, outcome_path)}
    require(outcome["ok"] is True and outcome["final_png_sha256"] == before[target],
            "Real-run result differs")
    expected = dict(run_record=record, expected_identity=TaskIdentity(**request["identity"]),
                    request_sha256=request["request_sha256"], candidate_commit=candidate["commit"],
                    expected_profile=candidate["profile"], expected_target=target)
    assessment = assess_completed_main_output(**expected, report_directory=out / "QA")
    require(assessment["file_checks_pass"] and assessment["report_current"]
            and assessment["image_sha256"] == before[target], "Technical QA did not pass")
    rules = assessment["qa_report"]["assets"][0]["rule_results"]
    structure = next(rule for rule in rules if rule["rule_id"] == "product_structure")
    require(assessment["qa_status"] == "BLOCKED" and structure["status"] == "BLOCKED"
            and assessment["release_authorized"] is False, "Expected actual MAIN QA gate")
    delivery_root = out / "UNCOMMITTED_DELIVERY"
    plan = prepare_main_output_delivery(
        assessment, delivery_version="QA-HANDOFF-R01",
        delivery_profile=DeliveryProfile(delivery_root=str(delivery_root), input_roots=(str(target.parent),)),
    )
    require(plan["delivery_status"] == "BLOCKED" and plan["errors"][0]["code"] == "QA_STATUS"
            and plan["publication_authorized"] is False and not delivery_root.exists(),
            ("Expected actual Delivery to reject blocked QA", plan["errors"]))

    with TemporaryDirectory(prefix="main-qa-block-", dir=out) as folder:
        folder = Path(folder)
        blocks = {**expected, "report_directory": folder / "QA"}
        reviewed = []
        bad = deepcopy(record)
        bad["state"] = "UNKNOWN_EXECUTION"
        reviewed.append(assert_blocked("unknown_run", "COMPLETED_RUN_REQUIRED",
                                       **dict(blocks, run_record=bad)))
        bad = deepcopy(record)
        bad["receipt"]["result"]["identity"]["run_id"] = "OTHER_RUN"
        reviewed.append(assert_blocked("wrong_run", "RECEIPT_IDENTITY_MISMATCH", **dict(blocks, run_record=bad)))
        bad = deepcopy(record)
        bad["receipt"]["result"]["identity"]["slot"] = "CAR-01"
        reviewed.append(assert_blocked("wrong_slot", "RECEIPT_IDENTITY_MISMATCH", **dict(blocks, run_record=bad)))
        bad = deepcopy(record)
        bad["receipt"]["attempt"] = "OTHER_ATTEMPT"
        reviewed.append(assert_blocked("wrong_attempt", "ATTEMPT_MISMATCH", **dict(blocks, run_record=bad)))
        reviewed.append(assert_blocked("wrong_request", "REQUEST_MISMATCH", **dict(blocks, request_sha256="0"*64)))
        bad = deepcopy(record)
        bad["receipt"]["result"]["target_path"] = str(target.with_name("other.png"))
        reviewed.append(assert_blocked("wrong_target", "TARGET_MISMATCH", **dict(blocks, run_record=bad)))
        bad = deepcopy(record)
        bad["receipt"]["result"]["memory_sha256"] = "0"*64
        reviewed.append(assert_blocked("wrong_digest", "OUTPUT_SHA_MISMATCH", **dict(blocks, run_record=bad)))
        changed_root = folder / "output"
        changed_root.mkdir()
        changed_target = changed_root / target.name
        byte_data = bytearray(target.read_bytes())
        byte_data[-20] ^= 1
        changed_target.write_bytes(byte_data)
        require(changed_target.stat().st_size == target.stat().st_size and
                hashlib.sha256(byte_data).hexdigest() != before[target], "Fault injection did not change SHA")
        bad = deepcopy(record)
        bad["target"] = bad["receipt"]["target_path"] = bad["receipt"]["result"]["target_path"] = str(changed_target)
        reviewed.append(assert_blocked("same_size_file_changed", "OUTPUT_SHA_MISMATCH",
                                       **dict(blocks, run_record=bad, expected_target=changed_target)))
        require(not blocks["report_directory"].exists(), "Rejected handoff reached QA")
    require(all(sha(path) == original for path, original in before.items()), "Existing run evidence changed")
    return {"optimize": sys.flags.optimize, "verified_input": assessment["identity"],
            "same_run_attempt": assessment["attempt"], "input_sha256": assessment["image_sha256"],
            "file_checks_pass": assessment["file_checks_pass"], "qa_status": assessment["qa_status"],
            "qa_report_path": assessment["qa_report"]["report_path"], "qa_blocker": structure["code"],
            "release_authorized": assessment["release_authorized"], "rejections": reviewed,
            "delivery_status": plan["delivery_status"], "delivery_errors": plan["errors"],
            "existing_run_unchanged": True}


if __name__ == "__main__":
    print(json.dumps(main(*(Path(argument).resolve() for argument in sys.argv[1:])),
                     ensure_ascii=False, indent=2))
