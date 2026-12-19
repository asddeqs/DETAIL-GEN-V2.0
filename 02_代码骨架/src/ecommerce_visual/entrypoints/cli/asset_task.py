"""Run a read-only asset task from an explicit local JSON request."""

import argparse
import json
from pathlib import Path
import sys

from ecommerce_visual.entrypoints.asset_task import run_asset_task
from ecommerce_visual.repositories.asset.registry import RepositoryError
from ecommerce_visual.adapters.resources.library_refs import LibraryAdapterError
from ecommerce_visual.services.asset_registry_intake import LegacyAssetTrial
from ecommerce_visual.services.asset_registry_preflight import RegistryPreflightError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, type=Path, help="Path to the local task request JSON")
    args = parser.parse_args(argv)
    try:
        request = json.loads(args.task.read_bytes())
        if not isinstance(request, dict):
            raise ValueError("Task request must be a JSON object")
        trial = request.pop("legacy_trial", None)
        if trial is not None:
            trial = LegacyAssetTrial(**trial)
        result = run_asset_task(**request, legacy_trial=trial)
    except RegistryPreflightError as exc:
        print(json.dumps({"code": exc.code, "message": str(exc), "details": exc.details}), file=sys.stderr)
        return 2
    except (RepositoryError, LibraryAdapterError) as exc:
        print(json.dumps(exc.to_dict()), file=sys.stderr)
        return 2
    except (OSError, TypeError, ValueError) as exc:
        print(json.dumps({"code": "ASSET_TASK_REQUEST_INVALID", "message": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0 if result["status"] == "OK" else 2


if __name__ == "__main__":
    raise SystemExit(main())
