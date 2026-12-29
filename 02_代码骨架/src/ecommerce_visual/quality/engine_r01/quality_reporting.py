"""Candidate consolidated QA score and evidence report; no new release authority."""

from collections import Counter
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ecommerce_visual.repositories.product.reader import strict_json
from .core import canonical, sha, run_qa, is_report_current, _validate_profile, _summary, VERSION as QA_VERSION
from .profiles import TECHNICAL, VISUAL, VISUAL_EXTENSIONS


VERSION = "unified-quality-report/1-candidate"
_DOMAINS = {
    "technical": TECHNICAL + ("dpi", "quantity", "sequence", "asset_uniqueness", "report_persistence", "blur"),
    "product": ("product_structure", "product_color", "product_material", "product_details", "wear_position", "reference_consistency"),
    "person": ("person_quality", "deformation"),
    "scene": ("scene_quality",),
    "lighting": ("lighting_quality",),
    "copy": ("copy_quality", "ocr", "copy_completeness", "typo"),
    "template": ("template_quality", "declared_region_bounds", "logo_recognition", "logo_position", "text_region"),
    "composition": ("composition_quality", "subject_occlusion"),
}
_RULE_DOMAIN = {rule: domain for domain,rules in _DOMAINS.items() for rule in rules}
_GROUP = ("quantity", "sequence", "asset_uniqueness", "report_persistence")
_ASSESSED = frozenset({"PASS", "FAIL", "WARNING"})
_STATUSES = _ASSESSED | {"BLOCKED", "NOT_CHECKED"}


class QualityReportError(ValueError):
    pass


def _require(ok, code):
    if not ok:
        raise QualityReportError(code)


def _percent(part, whole):
    return round(part * 100 / whole, 2) if whole else None


def _score(rows, current):
    """Equal weight per configured check, with missing evidence visible in coverage."""
    selected = [row for row in rows if row["scored"]]
    counts = Counter(row["status"] for row in selected)
    assessed = sum(counts[state] for state in _ASSESSED)
    complete = bool(selected) and assessed == len(selected)
    return dict(expected=len(selected), assessed=assessed, passed=counts["PASS"], failed=counts["FAIL"],
                warning=counts["WARNING"], blocked=counts["BLOCKED"], not_checked=counts["NOT_CHECKED"],
                coverage_pct=_percent(assessed,len(selected)) if current else None,
                provisional_pass_rate_pct=_percent(counts["PASS"],assessed) if current else None,
                score_pct=_percent(counts["PASS"],len(selected)) if complete and current else None,
                status=("NOT_CONFIGURED" if not selected else "STALE_OR_UNAVAILABLE" if not current else
                        "COMPLETE" if complete else "INCOMPLETE"))


def _verified_native(report, context, assets, profile):
    _validate_profile(profile)
    checksum = sha(canonical({key:value for key,value in report.items() if key != "report_sha256"}))
    _require(report.get("qa_engine_version") == QA_VERSION and report.get("report_sha256") == checksum,
             "QUALITY_NATIVE_REPORT_DIGEST_MISMATCH")
    path = report.get("report_path")
    _require(type(path) is str and Path(path).is_absolute(), "QUALITY_NATIVE_REPORT_NOT_PERSISTED")
    _require(profile.report_dir and Path(path).resolve().parent == Path(profile.report_dir).resolve(),
             "QUALITY_NATIVE_REPORT_PATH_MISMATCH")
    try:
        raw = Path(path).read_bytes()
        persisted = strict_json(raw)
    except (ValueError,OSError) as exc:
        raise QualityReportError("QUALITY_NATIVE_REPORT_FILE_UNAVAILABLE") from exc
    _require(persisted == report and raw == canonical(report), "QUALITY_NATIVE_REPORT_FILE_MISMATCH")
    binding = report["input_binding"]
    _require(report["input_binding_sha256"] == sha(canonical(binding)) and
             binding["context_sha256"] == sha(canonical(context)) and
             binding["profile_sha256"] == sha(canonical(profile.descriptor())) and
             canonical([row["asset"] for row in binding["images"]]) == canonical(assets) and
             report["qa_profile"]["sha256"] == binding["profile_sha256"],
             "QUALITY_NATIVE_REPORT_BINDING_MISMATCH")
    return dict(path=path, report_sha256=checksum, file_sha256=sha(raw)), is_report_current(report,context,assets,profile)


def _row(raw, modes, scored_rules, slot, asset_id):
    rule = raw.get("rule_id")
    _require(rule in _RULE_DOMAIN and raw.get("mode") == modes.get(rule) and raw.get("status") in _STATUSES,
             "QUALITY_NATIVE_RULE_INVALID")
    return dict(rule_id=rule, domain=_RULE_DOMAIN[rule], status=raw["status"], mode=raw["mode"],
                code=raw["code"], reason=raw["reason"], slot_id=slot, asset_id=asset_id,
                source="NATIVE_QA", scored=rule in scored_rules)


def _quality_rows(report, profile):
    modes = profile.rule_modes()
    # Existing optional legacy checks remain visible, but only configured mandatory
    # checks and explicit detector registrations enter this candidate score.
    scored_rules = {rule for rule,mode in modes.items() if mode in ("required","blocking")} | set(profile.detectors)
    per_image = tuple(rule for rule in TECHNICAL + ("dpi","declared_region_bounds") + VISUAL + VISUAL_EXTENSIONS if rule in modes)
    native_groups = report["rule_results"]
    _require(tuple(row["rule_id"] for row in native_groups) == _GROUP, "QUALITY_NATIVE_GROUP_MISMATCH")
    rows = [_row(row,modes,scored_rules,None,None) for row in native_groups]
    images, raw_images = [], report["assets"]
    _require(len(raw_images) == len(report["input_binding"]["images"]), "QUALITY_NATIVE_ASSET_COUNT_MISMATCH")
    by_slot = Counter(item["slot_id"] for item in raw_images if type(item["slot_id"]) is str)
    for item,original in zip(raw_images,report["input_binding"]["images"]):
        slot,asset_id = item["slot_id"],item["asset_id"]
        _require((slot,asset_id,item["input_sha256"]) == (original["asset"].get("slot_id"),
                 original["asset"].get("asset_id"),original["input_sha256"]), "QUALITY_NATIVE_ASSET_MISMATCH")
        checks = item["rule_results"]
        _require(len(checks) == len(per_image) and set(row["rule_id"] for row in checks) == set(per_image),
                 "QUALITY_NATIVE_RULE_COVERAGE_MISMATCH")
        _require(all(item.get(key) == value for key,value in _summary(checks).items()), "QUALITY_NATIVE_ASSET_SUMMARY_MISMATCH")
        eligible = type(slot) is str and slot in profile.expected_slots and by_slot[slot] == 1
        projected = [_row(row,modes,scored_rules if eligible else set(),slot,asset_id) for row in checks]
        images.append(dict(slot_id=slot,asset_id=asset_id,input_sha256=item["input_sha256"],
                           native_status=item["overall_status"],checks=projected))
        rows.extend(projected)
    # Missing/duplicated planned images cannot silently shrink the denominator.
    for slot in profile.expected_slots:
        if by_slot[slot] != 1:
            missing = [dict(rule_id=rule,domain=_RULE_DOMAIN[rule],status="BLOCKED",mode=modes[rule],
                            code="QUALITY_EXPECTED_SLOT_UNRESOLVED",reason="Expected image is missing or duplicated",
                            slot_id=slot,asset_id=None,source="EXPECTED_COVERAGE",scored=True)
                       for rule in per_image if rule in scored_rules]
            rows.extend(missing)
            images.append(dict(slot_id=slot,asset_id=None,input_sha256=None,native_status="NOT_VERIFIED",checks=missing))
    _require(all(report.get(key) == value for key,value in
                 _summary(native_groups + [row for item in raw_images for row in item["rule_results"]]).items()),
             "QUALITY_NATIVE_SUMMARY_MISMATCH")
    return rows,images


def _pc04(context, decision):
    inspection, quality = context.get("pc04_inspection"), context.get("pc04_quality")
    if inspection is None:
        _require(decision is None and quality is None, "QUALITY_PC04_BINDING_MISMATCH")
        return dict(status="NOT_SUBMITTED",decision=None)
    _require(decision in (None,"PENDING_FACTS","REJECTED","SYNTHETIC_QA_PASS","FORMAL_QA_PASS"), "QUALITY_PC04_DECISION_INVALID")
    rejected = bool(inspection.get("mismatches")) or decision == "REJECTED" or (quality or {}).get("status") == "FAIL"
    if decision == "SYNTHETIC_QA_PASS":
        _require(context.get("scope") == "SYNTHETIC_TEST_ONLY" and (quality or {}).get("status") == "PASS" and not rejected,
                 "QUALITY_PC04_DECISION_MISMATCH")
    formal = decision == "FORMAL_QA_PASS"
    if formal:
        _require(context.get("scope") == "FORMAL_PC04_REVIEW" and quality.get("status") == "PASS"
                 and quality.get("formal_facts_verified") is True and not rejected,
                 "QUALITY_PC04_DECISION_MISMATCH")
    status = "FAIL" if rejected else "PASS" if decision in ("SYNTHETIC_QA_PASS","FORMAL_QA_PASS") else "BLOCKED"
    result = dict(status=status,decision=decision,inspection_sha256=sha(canonical(inspection)),
                quality_status=(quality or {}).get("status"),review_sha256=(quality or {}).get("review_sha256"),
                checks=(quality or {}).get("rows",inspection.get("checks")),scope=context.get("scope"),
                formal_facts_verified=bool(formal))
    if "carousel_review_handoff" in inspection:
        result["carousel_review_handoff"] = inspection["carousel_review_handoff"]
    return result


def build_quality_report(*, native_report, task_context, image_assets, qa_profile, pc04_decision=None):
    """Summarise a persisted current QA execution; never adjudicate approval."""
    reference,current = _verified_native(native_report,task_context,image_assets,qa_profile)
    rows,images = _quality_rows(native_report,qa_profile)
    product_gate = _pc04(task_context,pc04_decision)
    domain_scores = {domain:_score([row for row in rows if row["domain"] == domain],current) for domain in _DOMAINS}
    score = _score(rows,current)
    all_domains = all(value["expected"] for value in domain_scores.values())
    native_status = native_report["overall_status"]
    native_gate = ("FAIL" if native_status == "FAIL" or product_gate["status"] == "FAIL" else
            "BLOCKED" if not current or native_status == "BLOCKED" or product_gate["status"] in ("BLOCKED","NOT_SUBMITTED") else native_status)
    gate = ("FAIL" if native_gate == "FAIL" else "BLOCKED" if native_gate == "BLOCKED" or
            score["status"] != "COMPLETE" or not all_domains else native_gate)
    # Full image-quality score is deliberately unavailable until all eight domains are
    # configured and resolved. The separate native/PC04 gate still controls disposition.
    report = dict(version=VERSION,score_policy="EQUAL_CONFIGURED_CHECKS_CANDIDATE",scope=task_context.get("scope","QA_REVIEW"),
                  identity={key:task_context.get(key) for key in ("product_id","task_id","run_id","production_line","sku_id","slot_id")},
                  native_report=reference,native_qa_status=native_status,source_freshness="CURRENT" if current else "STALE_OR_UNAVAILABLE",
                  profile_sha256=native_report["qa_profile"]["sha256"],input_binding_sha256=native_report["input_binding_sha256"],
                  pc04=product_gate,native_gate_status=native_gate,quality_status=gate,configured_score=score,domain_scores=domain_scores,
                  domains_configured=sum(bool(value["expected"]) for value in domain_scores.values()),
                  overall_score_pct=score["score_pct"] if all_domains else None,
                  images=[dict(item,score=_score(item["checks"],current)) for item in images],
                  group_checks=[row for row in rows if row["rule_id"] in _GROUP],
                  issues=[row for row in rows if row["status"] in ("FAIL","BLOCKED","WARNING") or
                          (row["scored"] and row["status"] == "NOT_CHECKED")],
                  release_authorized=False,delivery_authorized=False,production_ready=False)
    report["report_sha256"] = sha(canonical(report))
    return report


def publish_quality_report(**kwargs):
    """Persist an immutable, separate summary beside its original QA report."""
    report = build_quality_report(**kwargs)
    path = Path(report["native_report"]["path"]).parent / ("quality-"+report["report_sha256"]+".json")
    payload = canonical(report)
    with NamedTemporaryFile(dir=path.parent,suffix=".tmp",delete=False) as stream:
        temporary=Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        try:
            if os.name == "nt":
                os.rename(temporary,path)
            else:
                os.link(temporary,path)
        except FileExistsError:
            _require(path.read_bytes() == payload,"QUALITY_REPORT_EVIDENCE_CONFLICT")
    finally:
        temporary.unlink(missing_ok=True)
    _require(path.read_bytes() == payload,"QUALITY_REPORT_PERSISTENCE_MISMATCH")
    return dict(report_path=str(path),report=report)


def run_scored_qa(task_context, image_assets, qa_profile):
    """Generic entry for a native QA run plus its consolidated candidate report."""
    native = run_qa(task_context,image_assets,qa_profile)
    summary = publish_quality_report(native_report=native,task_context=task_context,image_assets=image_assets,qa_profile=qa_profile)
    return dict(native_report=native,quality_report=summary)


def is_quality_report_current(report_path, **kwargs):
    """Recheck the native file, current image bytes, exact scope and summary checksum."""
    try:
        expected = build_quality_report(**kwargs)
        path = Path(report_path)
        return (expected["source_freshness"] == "CURRENT" and path.is_absolute() and
                path.resolve().parent == Path(expected["native_report"]["path"]).parent.resolve() and
                path.name == "quality-"+expected["report_sha256"]+".json" and
                path.read_bytes() == canonical(expected))
    except (ValueError,OSError,KeyError,TypeError):
        return False

