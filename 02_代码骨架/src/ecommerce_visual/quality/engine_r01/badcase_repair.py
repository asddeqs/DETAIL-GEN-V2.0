"""Candidate immutable BAD CASE archive and per-image repair planning; no dispatch."""

from dataclasses import dataclass
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from ecommerce_visual.entrypoints.daily_manifest_order import read_daily_frozen_request, load_daily_manifest
from ecommerce_visual.production.candidates.constraint_receipt import verify_execution_receipt
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity, validate_batch
from ecommerce_visual.product_verification.identity import _pinned_bytes, verify_output_identity
from ecommerce_visual.repositories.product.reader import strict_json
from .core import canonical, sha, _read
from .main_imagegen_review import EvidencePin
from .profiles import QAProfile
from .quality_reporting import build_quality_report


VERSION = "badcase-repair-plan/1-candidate"
_IDENTITY_RULES = frozenset(("identity", "sha256", "exists", "input_unchanged", "report_persistence"))


class BadCaseError(ValueError):
    pass


def _require(ok, code):
    if not ok:
        raise BadCaseError(code)


@dataclass(frozen=True)
class RepairReview:
    """One independently pinned execution and the QA report for exactly its slot."""
    expected_identity: TaskIdentity
    request_pin: EvidencePin
    receipt_pin: EvidencePin
    quality_report_path: Path
    native_report: dict
    task_context: dict
    image_assets: list
    qa_profile: QAProfile
    pc04_decision: str | None = None
    manifest_dir: Path | None = None
    legacy_evidence_pins: tuple[tuple[str, EvidencePin], ...] = ()
    native_image_bytes: bytes | None = None


def _evidence(review):
    identity = review.expected_identity
    _require(type(identity) is TaskIdentity and len(review.image_assets) == 1 and
             review.qa_profile.expected_slots == (identity.slot,), "BADCASE_SINGLE_SLOT_EVIDENCE_REQUIRED")
    asset, ctx = review.image_assets[0], review.task_context
    _require((ctx.get("product_id"),ctx.get("task_id"),ctx.get("run_id"),ctx.get("production_line"),ctx.get("slot_id"),ctx.get("sku_id")) ==
             (identity.product_id,identity.task_id,identity.run_id,identity.module,identity.slot,identity.sku_id)
             and (asset.get("product_id"),asset.get("slot_id"),asset.get("sku_id")) ==
             (identity.product_id,identity.slot,identity.sku_id), "BADCASE_ORDER_MISMATCH")
    summary = build_quality_report(native_report=review.native_report,task_context=ctx,image_assets=review.image_assets,
                                   qa_profile=review.qa_profile,pc04_decision=review.pc04_decision)
    summary_path = Path(review.quality_report_path)
    _require(summary["source_freshness"] == "CURRENT", "BADCASE_REPORT_STALE")
    _require(summary_path.is_absolute() and summary_path.resolve().parent == Path(summary["native_report"]["path"]).parent.resolve()
             and summary_path.name == "quality-"+summary["report_sha256"]+".json"
             and summary_path.read_bytes() == canonical(summary), "BADCASE_REPORT_MISMATCH")
    _require(len(summary["images"]) == 1 and summary["images"][0]["slot_id"] == identity.slot and
             all(row["status"] == "PASS" for row in summary["group_checks"]), "BADCASE_GROUP_EVIDENCE_INVALID")
    checks = summary["images"][0]["checks"]
    _require(all(row["status"] == "PASS" for row in checks if row["rule_id"] in _IDENTITY_RULES),
             "BADCASE_IMAGE_IDENTITY_UNVERIFIED")
    image_path = Path(asset["image_path"])
    _require(image_path.is_absolute(),"BADCASE_IMAGE_PATH_INVALID")
    raw,_,_ = _read(image_path,review.qa_profile.max_file_bytes)
    expected = asset.get("expected_sha256")
    _require(raw is not None and sha(raw) == expected == summary["images"][0]["input_sha256"],
             "BADCASE_IMAGE_CHANGED")
    request = _pinned_bytes(review.request_pin,review.qa_profile.max_file_bytes,"original repair request")
    receipt_bytes = _pinned_bytes(review.receipt_pin,review.qa_profile.max_file_bytes,"original execution receipt")
    frozen = read_daily_frozen_request(request,identity)
    original = frozen.read()["inputs"]
    inspection = ctx.get("pc04_inspection")
    native = raw
    if review.native_image_bytes is not None:
        native = review.native_image_bytes
        composition = (inspection or {}).get("composition") or {}
        _require(identity.module == "CAROUSEL" and inspection is not None and "constraint_manifest" in original
                 and type(native) is bytes and len(native) <= review.qa_profile.max_file_bytes
                 and sha(native) == inspection.get("native_output_sha256") == composition.get("input_sha256")
                 and expected == composition.get("output_sha256"),
                 "BADCASE_COMPOSITION_MISMATCH")
    manifest_bytes = None
    if "constraint_manifest" in original:
        _require(review.manifest_dir is not None, "BADCASE_ORIGINAL_MANIFEST_REQUIRED")
        binding = load_daily_manifest(frozen,review.manifest_dir)
        correlation = verify_execution_receipt(frozen=frozen,expected_frozen_sha256=frozen.sha256,
            **binding,receipt=strict_json(receipt_bytes),png_bytes=native)
        manifest_bytes = binding["manifest"].payload
    else:
        correlation = verify_output_identity(expected_identity=identity,request_pin=review.request_pin,
            receipt_pin=review.receipt_pin,image_path=image_path,expected_output_sha256=expected)
    _require(correlation["output_sha256"] == sha(native),"BADCASE_OUTPUT_MISMATCH")
    if inspection is not None:
        _require(inspection["identity"] == identity.to_dict() and inspection["output_sha256"] == expected and
                 inspection.get("request_sha256",review.request_pin.sha256) == review.request_pin.sha256 and
                 inspection.get("execution_receipt_sha256",review.receipt_pin.sha256) == review.receipt_pin.sha256 and
                 inspection.get("receipt_sha256",review.receipt_pin.sha256) == review.receipt_pin.sha256,
                 "BADCASE_PC04_EVIDENCE_MISMATCH")
    files = {"original.png":raw,"original-request.json":request,"execution-receipt.json":receipt_bytes,
             "native-qa.json":canonical(review.native_report),"quality-report.json":canonical(summary),
             "qa-context.json":canonical(ctx)}
    if manifest_bytes is not None:
        files["constraint-manifest.json"] = manifest_bytes
    if review.native_image_bytes is not None:
        files["native-output.png"] = native
    if review.legacy_evidence_pins:
        _require(inspection is not None and inspection.get("scope") == "PC04_LEGACY_REVIEW" and
                 manifest_bytes is None, "BADCASE_LEGACY_SCOPE_INVALID")
        refs = [dict(name=name,path=str(pin.path),sha256=pin.sha256) for name,pin in review.legacy_evidence_pins]
        _require(refs == inspection.get("legacy_evidence") and len({item["name"] for item in refs}) == len(refs),
                 "BADCASE_LEGACY_EVIDENCE_MISMATCH")
        for name,pin in review.legacy_evidence_pins:
            _require(name in ("legacy-checklist.json","legacy-observation.json","legacy-reference.json","legacy-size-review.json") or
                     re.fullmatch(r"legacy-reference-[0-9]{3,}[.]bin", name) is not None,
                     "BADCASE_LEGACY_EVIDENCE_NAME")
            files[name] = _pinned_bytes(pin,review.qa_profile.max_file_bytes,"historical QA evidence")
    elif inspection is not None and inspection.get("scope") == "PC04_LEGACY_REVIEW":
        _require(False,"BADCASE_LEGACY_EVIDENCE_REQUIRED")
    return identity,summary,checks,files,original


def _repair_focus(row):
    """Describe the narrow affected layer; the original product/task facts stay pinned."""
    if row["rule_id"] in ("filename","directory","dpi"):
        return "OUTPUT_METADATA"
    if row["domain"] == "technical":
        return "OUTPUT_TECHNICAL"
    return {"product":"PRODUCT_CONSTRAINTS","person":"PERSON","scene":"SCENE","lighting":"LIGHTING",
            "copy":"COPY","template":"TEMPLATE","composition":"COMPOSITION"}[row["domain"]]


def _slot_plan(review):
    identity,summary,checks,files,original = _evidence(review)
    failed = [dict(rule_id=row["rule_id"],code=row["code"],reason=row["reason"],focus=_repair_focus(row))
              for row in checks if row["status"] == "FAIL"]
    # PC04 can independently reject an observed conflict while native QA is still
    # blocked on facts. Preserve the actual conflicting lock/role, not a guess.
    inspection = review.task_context.get("pc04_inspection") or {}
    for mismatch in inspection.get("mismatches",[]):
        role = mismatch.removeprefix("VISUAL-")
        focus = {"CHARACTER":"PERSON","ACTION":"PERSON","SCENE":"SCENE","STYLE":"LIGHTING",
                 "TEMPLATE":"TEMPLATE","PHOTO":"PRODUCT_CONSTRAINTS"}.get(role,"PRODUCT_CONSTRAINTS")
        if mismatch.startswith("ANATOMY-"):
            focus = "PERSON"
        elif mismatch == "TEXT-SUBJECT-OCCLUSION":
            focus = "COMPOSITION"
        details = {}
        if mismatch == "SKU-PRODUCT-STRUCTURE":
            check = next((row for row in inspection["checks"] if row["check_id"] == mismatch), {})
            details = check.get("observed", {})
        failed.append(dict(rule_id=mismatch, code=details.get("code", "PC04_OBSERVED_MISMATCH"),
                           reason=details.get("reason", "Original PC04 observation differs from the checked requirement"),
                           focus=focus))
    output_sha = summary["images"][0]["input_sha256"]
    item = dict(identity=identity.to_dict(),output_sha256=output_sha,quality_report_sha256=summary["report_sha256"],
                native_report_sha256=summary["native_report"]["report_sha256"],quality_status=summary["quality_status"],
                image_path=review.image_assets[0]["image_path"],action="RETAIN_UNCHANGED",repair_id=None,
                archive_case=None,repair_mode=None,failed_checks=failed,execution_scope=original.get("scope"),qa_scope=summary["scope"])
    if not failed:
        if summary["quality_status"] != "PASS":
            item["action"] = "WAIT_FOR_EVIDENCE"
        return item,None
    # A retry ID belongs to one failed output, independently of the number of
    # QA reports rechecking it. A separate case ID preserves each exact report.
    repair_id = "repair-"+sha(canonical(dict(identity=identity.to_dict(),output_sha256=output_sha)))
    case_id = "case-"+sha(canonical(dict(repair_id=repair_id,quality_report_sha256=summary["report_sha256"])))
    item.update(action="REPAIR_DRAFT",repair_id=repair_id,archive_case=case_id)
    metadata_only = all(row["focus"] == "OUTPUT_METADATA" for row in failed)
    item["repair_mode"] = "METADATA_ONLY" if metadata_only else "TARGETED_REVIEW"
    draft = dict(version=VERSION,repair_id=repair_id,previous_run_id=identity.run_id,
                 original_identity=identity.to_dict(),original_output_sha256=output_sha,
                 original_request_sha256=review.request_pin.sha256,original_receipt_sha256=review.receipt_pin.sha256,
                 quality_report_sha256=summary["report_sha256"],failed_checks=failed,
                 affected_layers=sorted({row["focus"] for row in failed}),
                 original_bindings={key:original[key] for key in ("constraint_manifest","constraint_content_binding",
                     "dispatcher_selection","dispatcher_style","style_reference","template_id","template_version","template_sha256") if key in original},
                 repair_mode=item["repair_mode"],
                 new_run_required=not metadata_only,new_run_id=None,status="WAITING_REPAIR_REVIEW",render_authorized=False,production_authorized=False)
    files["repair-draft.json"] = canonical(draft)
    case = dict(version=VERSION,case_id=case_id,repair_id=repair_id,identity=identity.to_dict(),scope=summary["scope"],
                original_image_path=item["image_path"],original_output_sha256=output_sha,
                quality_report_sha256=summary["report_sha256"],failed_checks=failed,
                files={name:sha(data) for name,data in files.items()},production_authorized=False)
    files["case.json"] = canonical(case)
    return item,files


def archive_badcase_repairs(*, reviews, expected_slots, batch_id, archive_root, expected_identities=None):
    """Plan a complete ordered image group and atomically archive failed images only.

    Per-slot reports keep the original execution identity explicit. No new Run,
    renderer call, downstream retry, or business state transition occurs here.
    """
    _require(type(reviews) in (list,tuple) and bool(reviews) and all(type(item) is RepairReview for item in reviews)
             and type(expected_slots) in (list,tuple) and bool(expected_slots)
             and all(type(slot) is str and bool(slot) for slot in expected_slots)
             and len(set(expected_slots)) == len(expected_slots) and type(batch_id) is str and bool(batch_id.strip()),
             "BADCASE_BATCH_INVALID")
    identities = [review.expected_identity for review in reviews]
    validate_batch(identities)
    _require((expected_identities is None and len(identities)==1) or
             (type(expected_identities) in (list,tuple) and all(type(item) is TaskIdentity for item in expected_identities) and
              tuple(expected_identities)==tuple(identities)), "BADCASE_BATCH_IDENTITY_MISMATCH")
    _require(tuple(identity.slot for identity in identities) == tuple(expected_slots) and
             len({(i.product_id,i.module) for i in identities}) == 1, "BADCASE_BATCH_IDENTITY_MISMATCH")
    root = Path(archive_root)
    _require(root.is_absolute() and root.is_dir(), "BADCASE_ARCHIVE_ROOT_REQUIRED")
    root = root.resolve()
    slots, archives = [], {}
    for review in reviews:
        item,files = _slot_plan(review)
        slots.append(item)
        if files is not None:
            archives[item["archive_case"]] = files
    # Native CAROUSEL orders predate an explicit scope field. Preserve its
    # absence after the original request/receipt verification, without inventing one.
    _require(all((type(item["execution_scope"]) is str and item["execution_scope"]) or
                 (identity.module == "CAROUSEL" and item["execution_scope"] is None)
                 for identity,item in zip(identities,slots)) and
             len({item["execution_scope"] for item in slots})==1,"BADCASE_BATCH_SCOPE_MISMATCH")
    plan = dict(version=VERSION,batch_id=batch_id,product_id=identities[0].product_id,production_line=identities[0].module,
                expected_slots=list(expected_slots),expected_identities=[identity.to_dict() for identity in identities],
                execution_scope=slots[0]["execution_scope"],slots=slots,
                repair_slots=[item["identity"]["slot"] for item in slots if item["action"] == "REPAIR_DRAFT"],
                retain_slots=[item["identity"]["slot"] for item in slots if item["action"] == "RETAIN_UNCHANGED"],
                pending_slots=[item["identity"]["slot"] for item in slots if item["action"] == "WAIT_FOR_EVIDENCE"],
                archived_files={case:{name:sha(data) for name,data in files.items()} for case,files in archives.items()},
                render_authorized=False,dispatch_authorized=False,delivery_authorized=False,production_ready=False)
    plan["plan_sha256"] = sha(canonical(plan))
    target = root / ("repair-plan-"+plan["plan_sha256"])
    payload = canonical(plan)

    def verify_archive():
        _require(target.is_dir() and not target.is_symlink(),"BADCASE_ARCHIVE_CONFLICT")
        _require((target/"repair-plan.json").read_bytes() == payload,"BADCASE_ARCHIVE_CONFLICT")
        expected = {"repair-plan.json"}
        for case,files in archives.items():
            for name,data in files.items():
                relative = case+"/"+name
                expected.add(relative)
                _require((target/case/name).read_bytes() == data,"BADCASE_ARCHIVE_CONFLICT")
        entries = list(target.rglob("*"))
        _require(not any(path.is_symlink() for path in entries),"BADCASE_ARCHIVE_CONFLICT")
        actual = {path.relative_to(target).as_posix() for path in entries if path.is_file()}
        _require(actual == expected,"BADCASE_ARCHIVE_CONFLICT")

    # Validate all reports before writing anything, including retained/pending slots.
    # Repeat at publication to avoid archiving newly changed source bytes.
    with TemporaryDirectory(prefix=".badcase-stage-",dir=root) as temporary:
        stage = Path(temporary)/"payload"
        stage.mkdir()
        for case,files in archives.items():
            folder = stage/case
            folder.mkdir()
            for name,data in files.items():
                (folder/name).write_bytes(data)
        (stage/"repair-plan.json").write_bytes(payload)
        for review,item in zip(reviews,slots):
            again,_ = _slot_plan(review)
            _require(again == item,"BADCASE_SOURCE_CHANGED")
        if not target.exists():
            try:
                os.rename(stage,target)
            except OSError:
                if not target.is_dir():
                    raise
        verify_archive()
    return dict(plan_path=str(target/"repair-plan.json"),plan_file_sha256=sha(payload),plan=plan)


def _read_pinned_plan(plan_pin):
    raw=_pinned_bytes(plan_pin,32*1024*1024,"repair batch plan")
    plan=strict_json(raw)
    _require(plan.get("version") == VERSION and plan.get("plan_sha256") ==
             sha(canonical({key:value for key,value in plan.items() if key!="plan_sha256"})) and
             raw == canonical(plan) and plan.get("dispatch_authorized") is False,
             "BADCASE_PLAN_MISMATCH")
    directory=Path(plan_pin.path).parent.resolve()
    _require(Path(plan_pin.path).name == "repair-plan.json" and directory.name=="repair-plan-"+plan["plan_sha256"],
             "BADCASE_PLAN_MISMATCH")
    return plan,directory


def _verified_archived_draft(directory, plan, item):
    case = item["archive_case"]
    _require(type(case) is str and re.fullmatch(r"case-[0-9a-f]{64}",case) is not None,"BADCASE_PLAN_MISMATCH")
    folder=directory/case
    _require(folder.is_dir() and not folder.is_symlink(),"BADCASE_ARCHIVE_CONFLICT")
    hashes=plan["archived_files"][case]
    for name,checksum in hashes.items():
        _require(Path(name).name==name and not (folder/name).is_symlink() and
                 sha((folder/name).read_bytes())==checksum,"BADCASE_ARCHIVE_CONFLICT")
    draft=strict_json((folder/"repair-draft.json").read_bytes())
    _require(draft["repair_id"]==item["repair_id"] and draft["original_identity"]==item["identity"] and
             draft["original_output_sha256"]==item["output_sha256"] and draft["render_authorized"] is False,
             "BADCASE_REPAIR_DRAFT_MISMATCH")
    return draft


def verify_badcase_repair_plan(*, plan_pin, archive_root):
    """Read a pinned plan and all its existing archives without creating repairs."""
    plan,directory=_read_pinned_plan(plan_pin)
    root=Path(archive_root).resolve()
    _require(directory.parent == root and directory.is_dir() and not Path(plan_pin.path).parent.is_symlink(),
             "BADCASE_ARCHIVE_CONFLICT")
    items=plan["slots"]
    identities=[TaskIdentity(**item["identity"]) for item in items]
    validate_batch(identities)
    _require(bool(identities) and plan["expected_identities"]==[identity.to_dict() for identity in identities] and
             plan["expected_slots"]==[identity.slot for identity in identities] and
             len(set(plan["expected_slots"]))==len(identities) and
             all((identity.product_id,identity.module)==(plan["product_id"],plan["production_line"]) for identity in identities) and
             all(item["execution_scope"]==plan["execution_scope"] for item in items) and
             all(item["action"] in ("REPAIR_DRAFT","RETAIN_UNCHANGED","WAIT_FOR_EVIDENCE") for item in items),
             "BADCASE_PLAN_MISMATCH")
    for action, key in (("REPAIR_DRAFT","repair_slots"),("RETAIN_UNCHANGED","retain_slots"),("WAIT_FOR_EVIDENCE","pending_slots")):
        _require(plan[key]==[item["identity"]["slot"] for item in items if item["action"]==action],"BADCASE_PLAN_MISMATCH")
    drafts=[]
    expected_files={"repair-plan.json"}
    cases=[item["archive_case"] for item in items if item["action"]=="REPAIR_DRAFT"]
    _require(len(set(cases))==len(cases) and set(plan["archived_files"])==set(cases),"BADCASE_PLAN_MISMATCH")
    for item in items:
        if item["action"]!="REPAIR_DRAFT":
            _require(item["repair_id"] is None and item["archive_case"] is None and not item["failed_checks"],"BADCASE_PLAN_MISMATCH")
            continue
        draft=_verified_archived_draft(directory,plan,item)
        case=item["archive_case"]
        hashes=plan["archived_files"][case]
        _require({"original.png","original-request.json","execution-receipt.json","native-qa.json","quality-report.json",
                  "qa-context.json","repair-draft.json","case.json"}<=set(hashes),"BADCASE_ARCHIVE_CONFLICT")
        archived=strict_json((directory/case/"case.json").read_bytes())
        _require(archived["case_id"]==case and archived["repair_id"]==item["repair_id"] and
                 archived["identity"]==item["identity"] and archived["original_output_sha256"]==item["output_sha256"]==hashes["original.png"] and
                 archived["quality_report_sha256"]==item["quality_report_sha256"]==draft["quality_report_sha256"] and
                 archived["failed_checks"]==item["failed_checks"]==draft["failed_checks"] and draft["repair_mode"]==item["repair_mode"] and
                 draft["previous_run_id"]==item["identity"]["run_id"] and draft["new_run_id"] is None and
                 draft["new_run_required"]==(item["repair_mode"]!="METADATA_ONLY") and archived["production_authorized"] is False and
                 draft["original_request_sha256"]==hashes["original-request.json"] and
                 draft["original_receipt_sha256"]==hashes["execution-receipt.json"] and
                 archived["files"]=={name:checksum for name,checksum in hashes.items() if name!="case.json"},
                 "BADCASE_REPAIR_DRAFT_MISMATCH")
        drafts.append(draft)
        expected_files.update(case+"/"+name for name in hashes)
    entries=list(directory.rglob("*"))
    _require(not any(path.is_symlink() for path in entries) and
             {path.relative_to(directory).as_posix() for path in entries if path.is_file()}==expected_files,
             "BADCASE_ARCHIVE_CONFLICT")
    return dict(plan=plan,drafts=drafts)


def select_repair_drafts(*, plan_pin, reviews, repair_ids):
    """Revalidate the entire prior group and return only selected failed-slot drafts.

    A later execution adapter must obtain its own authorization and new Run as
    applicable. A retained or pending image has no eligible repair ID.
    """
    plan,directory=_read_pinned_plan(plan_pin)
    _require(type(reviews) in (list,tuple) and len(reviews)==len(plan["slots"]) and
             all(type(review) is RepairReview for review in reviews),"BADCASE_BATCH_INVALID")
    archive_hashes={}
    for review,item in zip(reviews,plan["slots"]):
        actual,files = _slot_plan(review)
        _require(actual == item,"BADCASE_SOURCE_CHANGED")
        if files is not None:
            archive_hashes[item["archive_case"]]={name:sha(data) for name,data in files.items()}
    _require(archive_hashes==plan["archived_files"] and
             plan["expected_identities"]==[item["identity"] for item in plan["slots"]] and
             all(item["execution_scope"]==plan["execution_scope"] for item in plan["slots"]) and
             plan["expected_slots"]==[item["identity"]["slot"] for item in plan["slots"]] and
             plan["repair_slots"]==[item["identity"]["slot"] for item in plan["slots"] if item["action"]=="REPAIR_DRAFT"] and
             plan["retain_slots"]==[item["identity"]["slot"] for item in plan["slots"] if item["action"]=="RETAIN_UNCHANGED"] and
             plan["pending_slots"]==[item["identity"]["slot"] for item in plan["slots"] if item["action"]=="WAIT_FOR_EVIDENCE"],
             "BADCASE_PLAN_MISMATCH")
    _require(type(repair_ids) in (list,tuple) and all(type(value) is str and value for value in repair_ids)
             and len(set(repair_ids)) == len(repair_ids),"BADCASE_REPAIR_SELECTION_INVALID")
    eligible={item["repair_id"]:item for item in plan["slots"] if item["action"]=="REPAIR_DRAFT"}
    _require(all(value in eligible for value in repair_ids),"BADCASE_REPAIR_TARGET_NOT_ELIGIBLE")
    drafts=[]
    for repair_id in repair_ids:
        item=eligible[repair_id]
        drafts.append(_verified_archived_draft(directory,plan,item))
    return dict(status="REPAIR_DRAFTS_SELECTED",plan_sha256=plan["plan_sha256"],drafts=drafts,
                render_authorized=False,dispatch_authorized=False,production_authorized=False)




