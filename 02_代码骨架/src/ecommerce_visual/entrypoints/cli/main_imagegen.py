"""Prepare a MAIN-01 Codex ImageGen call or send its local result to QA."""

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ecommerce_visual.entrypoints.main_imagegen_handoff import prepare_main_imagegen, submit_main_imagegen_qa, submit_daily_main_imagegen_qa
from ecommerce_visual.entrypoints.main_imagegen_daily import check_daily_main_pc01, check_daily_main_execution, prepare_daily_main_imagegen
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin


def _pin(path, digest):
    if (path is None) != (digest is None):
        raise ValueError("Both the host evidence path and SHA256 are required")
    return None if path is None else EvidencePin(path, digest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", aliases=["daily-prepare"], help="Prepare the MAIN order after PC03")
    prepare.add_argument("--check-only", action="store_true", help="Check PC01 or PC03 when a PC03 host is supplied")
    legacy = commands.add_parser("review-prepare", help="Explicit R01 compatibility path for local reviews")
    daily_check = commands.add_parser("daily-check", help="Check PC01 without reserving an ImageGen run")
    pc03_check = commands.add_parser("pc03-check", help="Validate PC03 on daily MAIN ingress without reserving a run")
    pc03_check.add_argument("--pc03-host", required=True, type=Path)
    pc03_check.add_argument("--pc03-host-sha256", required=True)
    pc03_check.add_argument("--manifest-dir", type=Path, help="Save the PC03 evidence manifest in this absolute directory")
    prepare.add_argument("--pc03-host", type=Path)
    prepare.add_argument("--pc03-host-sha256")
    prepare.add_argument("--manifest-dir", type=Path)
    for command in (prepare, legacy, daily_check, pc03_check):
        command.add_argument("--request", required=True, type=Path)
    for command in (prepare, legacy):
        command.add_argument("--approval", required=command is legacy, type=Path)
        command.add_argument("--approval-sha256", required=command is legacy)
        command.add_argument("--work-root", required=command is legacy, type=Path)
    for command in (prepare, daily_check, pc03_check):
        command.add_argument("--pc01-host", required=True, type=Path)
        command.add_argument("--pc01-host-sha256", required=True)
        command.add_argument("--product-photo-catalog", type=Path)
        command.add_argument("--product-photo-catalog-sha256")
    submit = commands.add_parser("submit")
    submit.add_argument("--run-directory", required=True, type=Path)
    submit.add_argument("--tool-result", required=True, type=Path)
    submit.add_argument("--structure-facts", type=Path)
    submit.add_argument("--structure-facts-sha256")
    submit.add_argument("--structure-review", type=Path)
    submit.add_argument("--structure-review-sha256")
    daily_submit = commands.add_parser("daily-submit", help="Submit the bound daily MAIN output to PC04 and QA")
    daily_submit.add_argument("--run-directory", required=True, type=Path)
    daily_submit.add_argument("--request-sha256", required=True)
    daily_submit.add_argument("--tool-result", required=True, type=Path)
    daily_submit.add_argument("--tool-result-sha256", required=True)
    daily_submit.add_argument("--manifest-dir", required=True, type=Path)
    daily_submit.add_argument("--structure-facts", type=Path, help="Approved facts for full-scene review")
    daily_submit.add_argument("--structure-facts-sha256")
    daily_submit.add_argument("--structure-review", type=Path, help="Review for the original returned full-scene PNG")
    daily_submit.add_argument("--structure-review-sha256")
    daily_submit.add_argument("--observation", type=Path)
    daily_submit.add_argument("--observation-sha256")
    daily_submit.add_argument("--pc04-review", type=Path)
    daily_submit.add_argument("--pc04-review-sha256")
    daily_submit.add_argument("--pc04-approval", type=Path)
    daily_submit.add_argument("--pc04-approval-sha256")
    daily_submit.add_argument("--badcase-root", type=Path)
    daily_submit.add_argument("--badcase-batch-id")
    daily_submit.add_argument("--quality-root", type=Path, help="Existing quality library root; route reports and BAD CASE automatically")
    args = parser.parse_args(argv)

    try:
        if args.command in ("prepare", "daily-check", "daily-prepare"):
            request = json.loads(args.request.read_bytes())
            inputs = dict(request=request, host_path=args.pc01_host, host_sha256=args.pc01_host_sha256,
                          photo_catalog_path=args.product_photo_catalog,
                          photo_catalog_sha256=args.product_photo_catalog_sha256)
            if args.command == "daily-check":
                result = check_daily_main_pc01(**inputs)
            elif args.check_only:
                if args.pc03_host is None and args.pc03_host_sha256 is None and args.manifest_dir is None:
                    result = check_daily_main_pc01(**inputs)
                else:
                    result = check_daily_main_execution(**inputs, pc03_host_path=args.pc03_host,
                        pc03_host_sha256=args.pc03_host_sha256, manifest_dir=args.manifest_dir)
            else:
                if None in (args.approval, args.approval_sha256, args.work_root):
                    raise TaskError("MAIN_IMAGEGEN_APPROVAL_REQUIRED", "A dispatch requires approval, its SHA256 and work root")
                result = prepare_daily_main_imagegen(**inputs, approval_path=args.approval,
                    approval_sha256=args.approval_sha256, work_root=args.work_root,
                    pc03_host_path=args.pc03_host, pc03_host_sha256=args.pc03_host_sha256,
                    manifest_dir=args.manifest_dir)
        elif args.command == "pc03-check":
            from ecommerce_visual.entrypoints.main_imagegen_pc03 import check_daily_main_pc03
            result = check_daily_main_pc03(request=json.loads(args.request.read_bytes()),
                host_path=args.pc01_host, host_sha256=args.pc01_host_sha256,
                pc03_host_path=args.pc03_host, pc03_host_sha256=args.pc03_host_sha256, manifest_dir=args.manifest_dir,
                photo_catalog_path=args.product_photo_catalog, photo_catalog_sha256=args.product_photo_catalog_sha256)
        elif args.command == "review-prepare":
            request = json.loads(args.request.read_bytes())
            result = prepare_main_imagegen(identity=TaskIdentity(**request["identity"]),
                compiled=request["compiled"], files=request["files"], approval_path=args.approval,
                approval_sha256=args.approval_sha256, work_root=args.work_root)
        elif args.command == "daily-submit":
            result = submit_daily_main_imagegen_qa(run_directory=args.run_directory,
                request_sha256=args.request_sha256, receipt_pin=EvidencePin(args.tool_result,args.tool_result_sha256),
                manifest_dir=args.manifest_dir, observation_pin=_pin(args.observation,args.observation_sha256),
                review_pin=_pin(args.pc04_review,args.pc04_review_sha256),
                formal_authority_pin=_pin(args.pc04_approval,args.pc04_approval_sha256),
                structure_facts=_pin(args.structure_facts, args.structure_facts_sha256),
                structure_review=_pin(args.structure_review, args.structure_review_sha256),
                badcase_root=args.badcase_root,badcase_batch_id=args.badcase_batch_id,quality_root=args.quality_root)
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
    if args.command == "daily-submit" and args.quality_root is not None:
        return 0 if result["quality_status"] == "PASS" and result["qa_passed"] else 2
    return 2 if result["status"] == "BLOCKED" and args.command in ("prepare", "daily-prepare", "pc03-check") else 0


if __name__ == "__main__":
    raise SystemExit(main())







