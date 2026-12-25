"""Query the shared product library without executing any production module."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.product_query import query_product


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--config-sha256", required=True)
    parser.add_argument("--product-id", required=True)
    parser.add_argument("--sku-id")
    parser.add_argument("--task-context", type=Path)
    args = parser.parse_args(argv)
    try:
        context = json.loads(args.task_context.read_bytes()) if args.task_context is not None else None
        result = query_product(config_path=args.config, config_sha256=args.config_sha256,
                               product_id=args.product_id, sku_id=args.sku_id, task_context=context)
    except (ValueError, OSError, TypeError, KeyError) as error:
        print(json.dumps(dict(code=getattr(error, "code", "PRODUCT_QUERY_INPUT_INVALID"), message=str(error))), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
