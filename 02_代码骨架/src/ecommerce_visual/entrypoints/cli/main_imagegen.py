"""Prepare a MAIN-01 Codex ImageGen call or send its local result to QA."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.main_imagegen_handoff import prepare_main_imagegen, submit_main_imagegen_qa
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin


def _pin(path, digest):
    if (path is None) != (digest is None):
        raise ValueError("Both the host evidence path and SHA256 are required")
    return None if path is None else EvidencePin(path, digest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--request", required=True, type=Path)
    prepare.add_argument("--approval", required=True, type=Path)
    prepare.add_argument("--approval-sha256", required=True)
    prepare.add_argument("--work-root", required=True, type=Path)
    submit = commands.add_parser("submit")
    submit.add_argument("--run-directory", required=True, type=Path)
    submit.add_argument("--tool-result", required=True, type=Path)
    submit.add_argument("--structure-facts", type=Path)
    submit.add_argument("--structure-facts-sha256")
    submit.add_argument("--structure-review", type=Path)
    submit.add_argument("--structure-review-sha256")
    args = parser.parse_args(argv)

    try:
        if args.command == "prepare":
            request = json.loads(args.request.read_bytes())
            result = prepare_main_imagegen(identity=TaskIdentity(**request["identity"]),
                compiled=request["compiled"], files=request["files"], approval_path=args.approval,
                approval_sha256=args.approval_sha256, work_root=args.work_root)
        else:
            result = submit_main_imagegen_qa(run_directory=args.run_directory,
                tool_result=json.loads(args.tool_result.read_bytes()),
                structure_facts=_pin(args.structure_facts, args.structure_facts_sha256),
                structure_review=_pin(args.structure_review, args.structure_review_sha256))
    except TaskError as error:
        print(json.dumps(dict(code=error.code, message=str(error)), ensure_ascii=True), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps(dict(code="MAIN_IMAGEGEN_INPUT_INVALID", message=str(error)), ensure_ascii=True),
              file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
