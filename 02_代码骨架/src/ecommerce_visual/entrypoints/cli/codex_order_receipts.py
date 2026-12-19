"""Submit or summarize Codex execution receipts for a pinned order."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.codex_order_receipts import summarize_codex_order_receipts, submit_codex_execution_receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    summary = commands.add_parser("summary")
    submit = commands.add_parser("submit")
    qa = commands.add_parser("qa", help="Submit completed order receipts to the configured daily QA library")
    qa_orders = commands.add_parser("qa-orders", help="Create independent QA work orders from completed receipts")
    qa_standards = commands.add_parser("qa-standards", help="Resolve each QA work order's original standards without running QA")
    qa_auto = commands.add_parser("qa-auto", help="Enable automatic QA on each completed execution receipt and catch up ready images")
    qa_results = commands.add_parser("qa-results", help="Collect existing QA receipts and verified BAD CASE results")
    qa_summary = commands.add_parser("qa-summary", help="Summarize all expected Runs of the original parent QA order")
    for command in (summary, submit, qa, qa_orders, qa_standards, qa_auto, qa_results, qa_summary):
        command.add_argument("--order", type=Path, required=True)
        command.add_argument("--order-sha256", required=True)
        command.add_argument("--style", type=Path, required=True)
        command.add_argument("--style-sha256", required=True)
    submit.add_argument("--run-id", required=True)
    submit.add_argument("--receipt", type=Path, required=True)
    submit.add_argument("--receipt-sha256", required=True)
    submit.add_argument("--image", type=Path, required=True)
    for command in (qa, qa_standards, qa_auto, qa_results, qa_summary):
        command.add_argument("--quality-root", type=Path, required=True)
        if command != qa_summary:
            command.add_argument("--run-id", action="append", help="Select one or more original Runs; omit for the entire order")
        command.add_argument("--planned-sizes", type=Path, help="JSON map of original Run IDs to planned width and height")
        command.add_argument("--planned-standards", type=Path, help="JSON map of original Runs to identity-bound planned QA requirements")
    qa_orders.add_argument("--run-id", action="append", help="Select one or more original Runs; omit for the entire order")
    args = parser.parse_args(argv)
    pins = dict(order_path=args.order, order_sha256=args.order_sha256,
                style_path=args.style, style_sha256=args.style_sha256)
    try:
        if args.command == "summary":
            result = summarize_codex_order_receipts(**pins)
        elif args.command == "qa-summary":
            from ecommerce_visual.entrypoints.codex_qa_summary import summarize_codex_order_quality
            from ecommerce_visual.repositories.product.reader import strict_json

            sizes = strict_json(args.planned_sizes.read_bytes()) if args.planned_sizes is not None else None
            plans = strict_json(args.planned_standards.read_bytes()) if args.planned_standards is not None else None
            result = summarize_codex_order_quality(**pins, quality_root=args.quality_root,
                planned_sizes_by_run=sizes, planned_standards_by_run=plans)
        elif args.command == "qa-orders":
            from ecommerce_visual.entrypoints.codex_qa_work_orders import create_codex_qa_work_orders

            result = create_codex_qa_work_orders(**pins, run_ids=args.run_id)
        elif args.command in ("qa", "qa-standards", "qa-auto", "qa-results"):
            from ecommerce_visual.entrypoints.codex_daily_quality import (read_codex_order_quality_standards,
                submit_codex_order_quality, collect_codex_order_quality_results)
            from ecommerce_visual.entrypoints.codex_auto_qa import configure_codex_order_auto_qa
            from ecommerce_visual.repositories.product.reader import strict_json

            sizes = strict_json(args.planned_sizes.read_bytes()) if args.planned_sizes is not None else None
            plans = strict_json(args.planned_standards.read_bytes()) if args.planned_standards is not None else None
            execute = {"qa": submit_codex_order_quality, "qa-standards": read_codex_order_quality_standards,
                       "qa-auto": configure_codex_order_auto_qa, "qa-results": collect_codex_order_quality_results}[args.command]
            result = execute(**pins, quality_root=args.quality_root, run_ids=args.run_id,
                             planned_sizes_by_run=sizes, planned_standards_by_run=plans)
        else:
            result = submit_codex_execution_receipt(**pins, run_id=args.run_id, receipt_path=args.receipt,
                receipt_sha256=args.receipt_sha256, image_path=args.image)
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json.dumps(dict(status="REJECTED", code=getattr(error, "code", "CODEX_RECEIPT_INVALID"),
                              message=str(error)), ensure_ascii=True), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    if args.command == "qa" and result["status"] != "RECEIVED_BY_QA":
        return 2
    if args.command == "qa-orders" and result["status"] != "QA_WORK_ORDERS_READY":
        return 2
    if args.command == "qa-standards" and result["status"] != "QA_STANDARD_READY":
        return 2
    if args.command == "qa-results" and result["status"] != "QA_RESULT_COLLECTED":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
