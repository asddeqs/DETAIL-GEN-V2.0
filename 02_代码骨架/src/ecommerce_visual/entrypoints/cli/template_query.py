"""Read-only template selection for a work order."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.template_query import query_template
from ecommerce_visual.repositories.asset.registry import RepositoryError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--order", type=Path, required=True)
    parser.add_argument("--require-complete", action="store_true")
    parser.add_argument("--require-approval", action="store_true")
    args = parser.parse_args(argv)
    try:
        order = json.loads(args.order.read_bytes())
        result = query_template(catalog_path=args.catalog, catalog_sha256=args.catalog_sha256,
            require_complete=args.require_complete, require_approval=args.require_approval, **order)
    except (ValueError, OSError, TypeError, KeyError, RepositoryError) as error:
        print(json.dumps(dict(code=getattr(error, "code", "TEMPLATE_QUERY_INPUT_INVALID"), message=str(error)),ensure_ascii=True),file=sys.stderr)
        return 2
    print(json.dumps(result,ensure_ascii=True,indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
