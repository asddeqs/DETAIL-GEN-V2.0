"""Prepare daily delivery from a host-pinned set of original QA records."""
import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.delivery.engine_r01.profiles import DeliveryProfile
from ecommerce_visual.entrypoints.daily_delivery import prepare_daily_delivery
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity
from ecommerce_visual.product_verification.identity import _pinned_bytes
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.repositories.product.reader import strict_json


def _pin(record):
    return EvidencePin(Path(record["path"]), record["sha256"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--host-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        host = strict_json(_pinned_bytes(EvidencePin(args.host, args.host_sha256), 8 * 1024 * 1024, "daily delivery host"))
        profile = DeliveryProfile(**host["delivery_profile"])
        evidence = [dict(qa_receipt_pin=_pin(item["qa_receipt_pin"]),
                         request_pin=_pin(item["request_pin"]),
                         execution_receipt_pin=_pin(item["execution_receipt_pin"]),
                         manifest_dir=Path(item["manifest_dir"]),
                         formal_review_pin=_pin(item["formal_review_pin"]) if item.get("formal_review_pin") else None,
                         formal_authority_pin=_pin(item["formal_authority_pin"]) if item.get("formal_authority_pin") else None) for item in host["evidence"]]
        result = prepare_daily_delivery(expected_identities=[TaskIdentity(**item) for item in host["expected_identities"]],
            evidence=evidence, delivery_version=host["delivery_version"], delivery_profile=profile,
            mode=host.get("mode", "FORMAL"), repair_plan_pin=_pin(host["repair_plan_pin"]) if host.get("repair_plan_pin") else None)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        result = dict(status="BLOCKED", errors=[dict(code=getattr(exc, "code", type(exc).__name__), reason=str(exc))],
                      plans=[], delivery_authorized=False)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["status"] == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())

