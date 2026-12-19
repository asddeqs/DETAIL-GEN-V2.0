"""Select and pin daily work-order assets before compilation or rendering."""
import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.codex_daily_assets import prepare_daily_assets,prepare_daily_replacement_assets
from ecommerce_visual.production.candidates.mcs_identity import TaskError


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    hosts=parser.add_mutually_exclusive_group(required=True)
    hosts.add_argument("--pc03-host",type=Path)
    hosts.add_argument("--replacement-host",type=Path)
    parser.add_argument("--pc03-host-sha256")
    parser.add_argument("--replacement-host-sha256")
    parser.add_argument("--work-root",required=True,type=Path)
    args=parser.parse_args(argv)
    try:
        if args.replacement_host is not None:
            if not args.replacement_host_sha256 or args.pc03_host_sha256 is not None:
                raise TaskError("CODEX_DAILY_HOST_PIN_REQUIRED","Replacement host needs its own digest")
            result=prepare_daily_replacement_assets(replacement_host_path=args.replacement_host,
                replacement_host_sha256=args.replacement_host_sha256,work_root=args.work_root)
        else:
            if not args.pc03_host_sha256 or args.replacement_host_sha256 is not None:
                raise TaskError("CODEX_DAILY_HOST_PIN_REQUIRED","PC03 host needs its own digest")
            result=prepare_daily_assets(pc03_host_path=args.pc03_host,pc03_host_sha256=args.pc03_host_sha256,work_root=args.work_root)
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:
        print(json.dumps(dict(code=getattr(error,"code","CODEX_DAILY_INPUT_INVALID"),message=str(error)),ensure_ascii=True),file=sys.stderr)
        return 2
    print(json.dumps(result,ensure_ascii=True,indent=2))
    if args.replacement_host is not None:
        return 2 if result["status"] in ("BLOCKED","WAITING_CURRENT_REVIEW") else 0
    return 2 if result["status"]=="SELECTION_INCOMPLETE" else 0


if __name__=="__main__":
    raise SystemExit(main())


