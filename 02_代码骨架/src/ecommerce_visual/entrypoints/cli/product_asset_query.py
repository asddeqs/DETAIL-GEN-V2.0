"""Read-only common product asset search and material scope check."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.product_asset_query import query_product_assets
from ecommerce_visual.repositories.asset.registry import RepositoryError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--product-id", required=True)
    parser.add_argument("--sku-id")
    parser.add_argument("--asset-type", default="REAL_PRODUCT_PHOTO")
    parser.add_argument("--asset-id")
    parser.add_argument("--expected-version")
    parser.add_argument("--expected-sha256")
    parser.add_argument("--task-context", type=Path)
    parser.add_argument("--require-material", action="store_true")
    args = parser.parse_args(argv)
    try:
        context = json.loads(args.task_context.read_bytes()) if args.task_context else None
        result = query_product_assets(catalog_path=args.catalog, catalog_sha256=args.catalog_sha256,
            product_id=args.product_id, sku_id=args.sku_id, task_context=context, asset_type=args.asset_type,
            asset_id=args.asset_id, expected_version=args.expected_version, expected_sha256=args.expected_sha256,
            require_material=args.require_material)
    except (ValueError, OSError, TypeError, KeyError, RepositoryError) as error:
        print(json.dumps(dict(code=getattr(error, "code", "PRODUCT_ASSET_INPUT_INVALID"), message=str(error)), ensure_ascii=True),
              file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
