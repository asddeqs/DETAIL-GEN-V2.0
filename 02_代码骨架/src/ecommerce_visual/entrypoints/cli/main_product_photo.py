"""Resolve the registered MAIN-01 photo for a product/SKU work order."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.main_product_photo import query_configured_main_photo
from ecommerce_visual.repositories.asset.registry import RepositoryError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order", required=True, type=Path)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--catalog-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        result = query_configured_main_photo(order=json.loads(args.order.read_bytes()),
            catalog_path=args.catalog, catalog_sha256=args.catalog_sha256)
    except (OSError, ValueError, KeyError, TypeError, RepositoryError) as error:
        print(json.dumps(dict(code=getattr(error, "code", "PHOTO_TASK_INVALID"), message=str(error)), ensure_ascii=True),
              file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
