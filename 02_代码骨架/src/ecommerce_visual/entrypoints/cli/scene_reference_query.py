"""Select one read-only person/scene reference from the common catalog."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.scene_reference_query import query_scene_reference
from ecommerce_visual.repositories.asset.registry import RepositoryError


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog",type=Path,required=True)
    parser.add_argument("--catalog-sha256",required=True)
    parser.add_argument("--order",type=Path,required=True)
    parser.add_argument("--require-current-scope",action="store_true")
    args=parser.parse_args(argv)
    try:
        result=query_scene_reference(catalog_path=args.catalog,catalog_sha256=args.catalog_sha256,
            require_current_scope=args.require_current_scope,**json.loads(args.order.read_bytes()))
    except (ValueError,OSError,TypeError,KeyError,RepositoryError) as error:
        print(json.dumps(dict(code=getattr(error,"code","SCENE_REFERENCE_INPUT_INVALID"),message=str(error)),ensure_ascii=True),file=sys.stderr)
        return 2
    print(json.dumps(result,ensure_ascii=True,indent=2));return 0


if __name__=='__main__':
    raise SystemExit(main())
