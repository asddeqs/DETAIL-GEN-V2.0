"""Register a local migration catalog or bind one MAIN review order."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.local_product_catalog import append_migration_product, bind_local_order, register_migration_catalog


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    register = commands.add_parser("register")
    register.add_argument("--original", type=Path, required=True)
    register.add_argument("--original-sha256", required=True)
    register.add_argument("--root", type=Path, required=True)
    register.add_argument("--config", type=Path, required=True)
    append = commands.add_parser("append")
    append.add_argument("--original", type=Path, required=True)
    append.add_argument("--original-sha256", required=True)
    append.add_argument("--base-config", type=Path, required=True)
    append.add_argument("--base-config-sha256", required=True)
    append.add_argument("--config", type=Path, required=True)
    append.add_argument("--revision", required=True)
    bind = commands.add_parser("bind")
    bind.add_argument("--config", type=Path, required=True)
    bind.add_argument("--config-sha256", required=True)
    bind.add_argument("--order", type=Path, required=True)
    bind.add_argument("--host", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "register":
            result = register_migration_catalog(original=args.original, original_sha256=args.original_sha256,
                                                root=args.root, config_path=args.config)
        elif args.command == "append":
            result = append_migration_product(original=args.original, original_sha256=args.original_sha256,
                base_config=args.base_config, base_config_sha256=args.base_config_sha256,
                config_path=args.config, revision=args.revision)
        else:
            result = bind_local_order(config_path=args.config, config_sha256=args.config_sha256,
                                      order=json.loads(args.order.read_bytes()), host_path=args.host)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps(dict(code=getattr(error, "code", "LOCAL_CATALOG_INPUT_INVALID"), message=str(error))),
              file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
