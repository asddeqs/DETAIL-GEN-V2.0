"""Validate a structured Codex order request from standard input."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.codex_order_intake import normalize_codex_order, query_codex_order
from ecommerce_visual.repositories.product.reader import strict_json


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--config-sha256")
    parser.add_argument("--work-root", type=Path, help="Create a candidate parent and child work-order record")
    parser.add_argument("--intent-id", help="Stable host identifier for retries of the same new order")
    args = parser.parse_args(argv)
    if (args.config is None) != (args.config_sha256 is None):
        parser.error("--config and --config-sha256 must be provided together")
    if args.work_root is not None and args.config is None:
        parser.error("--work-root requires product catalog configuration")
    if args.intent_id is not None and args.work_root is None:
        parser.error("--intent-id requires --work-root")
    try:
        raw = sys.stdin.buffer.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("Order request exceeds 1 MiB")
        request = strict_json(raw)
        if args.work_root is not None:
            from ecommerce_visual.entrypoints.codex_work_orders import create_codex_work_order
            result = create_codex_work_order(request, config_path=args.config, config_sha256=args.config_sha256,
                                            work_root=args.work_root, intent_id=args.intent_id)
        elif args.config is not None:
            result = query_codex_order(request, config_path=args.config, config_sha256=args.config_sha256)
        else:
            result = normalize_codex_order(request)
    except (ValueError, OSError) as error:
        print(json.dumps({"status": "REJECTED", "code": getattr(error, "code", "CODEX_ORDER_REQUEST_INVALID"),
                          "message": str(error)}, ensure_ascii=True), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
