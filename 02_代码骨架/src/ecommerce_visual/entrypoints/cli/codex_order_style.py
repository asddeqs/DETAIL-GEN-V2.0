"""Prepare the common MAIN color reference for an existing Codex work order."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.codex_order_style import bind_codex_order_style


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order", type=Path, required=True)
    parser.add_argument("--order-sha256", required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--main-review", type=Path)
    parser.add_argument("--main-review-sha256")
    parser.add_argument("--main-m07", type=Path)
    args = parser.parse_args(argv)
    try:
        result = bind_codex_order_style(order_path=args.order, order_sha256=args.order_sha256,
            catalog_path=args.catalog, catalog_sha256=args.catalog_sha256, main_review_path=args.main_review,
            main_review_sha256=args.main_review_sha256, main_m07_path=args.main_m07)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
        print(json.dumps(dict(status="REJECTED", code=getattr(error, "code", "CODEX_STYLE_INVALID"),
                              message=str(error)), ensure_ascii=True), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
