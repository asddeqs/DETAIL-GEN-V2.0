"""Submit a completed daily Codex work order to the configured quality library."""
import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.codex_daily_quality import submit_codex_daily_quality


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--host-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        result = submit_codex_daily_quality(host_path=args.host, host_sha256=args.host_sha256)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(json.dumps(dict(status="BLOCKED", code=getattr(error,"code",type(error).__name__),
                              reason=str(error),delivery_authorized=False),ensure_ascii=True))
        return 2
    print(json.dumps(result,ensure_ascii=True,indent=2))
    return 0 if result["quality_status"] == "PASS" and result["qa_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

