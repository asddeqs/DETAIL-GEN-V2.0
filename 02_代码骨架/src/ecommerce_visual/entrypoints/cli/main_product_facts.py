"""Read MAIN-01 product facts and emit a candidate M02 receipt per task."""

import argparse
import json
from pathlib import Path
import sys

from ecommerce_visual.entrypoints.main_approved_product_facts import MainApprovedProductFacts
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import reference, text


def _read(path):
    return strict_json(path.read_bytes(), str(path))


def _diagnostic(exc, stage):
    return {"code": getattr(exc, "code", "M02_INPUT_INVALID"), "stage": stage,
            "location": getattr(exc, "location", str(getattr(exc, "filename", "") or stage)),
            "message": str(exc)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, type=Path, help="Host-controlled catalog and review references")
    parser.add_argument("--task", required=True, action="append", type=Path, help="Task request JSON. Repeat for multiple tasks.")
    parser.add_argument("--allow-missing-materials", action="store_true",
                        help="Continue without a material claim and return a question for the user")
    args = parser.parse_args(argv)
    try:
        host = _read(args.host)
        if (set(host) != {"device_config", "descriptor_ref", "trusted_reviews"}
                or not text(host["device_config"]) or type(host["trusted_reviews"]) is not list):
            raise ValueError("Host JSON requires device_config, descriptor_ref and trusted_reviews")
        intake = MainApprovedProductFacts.from_device_config(
            device_config=args.host.absolute().parent / host["device_config"],
            descriptor_ref=reference(host["descriptor_ref"]),
            trusted_reviews=[reference(ref) for ref in host["trusted_reviews"]],
        )
    except (OSError, ValueError) as exc:
        print(json.dumps(_diagnostic(exc, "host")), file=sys.stderr)
        return 2

    exit_code = 0
    for path in args.task:
        try:
            request = _read(path)
            if "task" not in request or set(request) - {"task", "review_ref"}:
                raise ValueError("Request JSON requires task and may contain review_ref")
            raw_ref = request.get("review_ref")
            result = intake.accept(task=request["task"], review_ref=reference(raw_ref) if raw_ref is not None else None,
                                   allow_missing_materials=args.allow_missing_materials)
        except (OSError, ValueError) as exc:
            result = {"status": "BLOCKED", "facts": {}, "production_authorized": False,
                      "blockers": [_diagnostic(exc, "request")]}
        print(json.dumps(result))
        if result["status"] == "BLOCKED":
            exit_code = 2
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
