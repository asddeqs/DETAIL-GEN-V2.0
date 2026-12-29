"""Candidate PC04-to-QA review contract with separately pinned formal sign-off."""

from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.quality.engine_r01.core import canonical, sha


VERSION = "pc04-qa-review/1-candidate"
TEST_SCOPE = "SYNTHETIC_TEST_ONLY"
FORMAL_SCOPE = "FORMAL_PC04_REVIEW"
FORMAL_VERSION = "pc04-qa-review/2-candidate"
AUTHORITY_VERSION = "pc04-qa-approval/1-candidate"


def review_binding(inspection):
    """Bind an independent review to the original output and complete PC04 result."""
    return dict(identity=inspection["identity"], output_sha256=inspection["output_sha256"],
                inspection_sha256=sha(canonical(inspection)),
                constraint_manifest=inspection.get("constraint_manifest"),
                frozen_sha256=inspection.get("frozen_sha256"))


def _text(value):
    return type(value) is str and bool(value.strip())


def verify_formal_authority(inspection, review, review_sha256, authority_pin):
    """The host supplies the independent approval pin, never the review itself."""
    authority = strict_json(_pinned_bytes(authority_pin, 1024 * 1024, "formal PC04 approval"))
    _require(authority.get("schema") == AUTHORITY_VERSION and authority.get("status") == "APPROVED"
             and authority.get("scope") == FORMAL_SCOPE
             and authority.get("binding") == review_binding(inspection)
             and authority.get("review_sha256") == review_sha256
             and authority.get("facts_record_sha256") == sha(canonical(review["record"]))
             and authority.get("review_authority_ref") == review["review_authority_ref"]
             and authority.get("approval_ref") == review["approval_ref"]
             and authority.get("source_ref") == review["source_ref"]
             and _text(authority.get("approved_by")),
             "PC04_FORMAL_APPROVAL_MISMATCH", "Independent approval must cover these exact facts and image")
    return authority


def review_pc04_quality(inspection, review_pin=None, formal_authority_pin=None, execution_scope=None):
    """Return explicit per-check dispositions and optional isolated QA fact input."""
    checks = inspection["checks"]
    if isinstance(checks, dict):
        checks = [dict(check_id=key, status=value) for key, value in checks.items()]
    rows = [dict(check_id=row["check_id"], observation_status=row["status"],
                 status=("FAIL" if row["status"] == "MISMATCH" else
                         "PASS" if row["status"] == "IDENTITY_MATCH" else "BLOCKED")) for row in checks]
    result = dict(version=VERSION, binding=review_binding(inspection), rows=rows,
                  status="FAIL" if inspection["mismatches"] else "BLOCKED",
                  review_sha256=None, structure_status="BLOCKED", facts=None,
                  formal_facts_verified=False, production_authorized=False)
    if review_pin is None:
        _require(formal_authority_pin is None, "PC04_FORMAL_REVIEW_REQUIRED", "Approval requires its review")
        return result

    _require(inspection.get("scope") == "PC04_DAILY_MANIFEST_REVIEW",
             "PC04_QA_REVIEW_SCOPE_INVALID", "Only original daily manifest evidence supports this candidate")
    review = strict_json(_pinned_bytes(review_pin, 1024 * 1024, "independent PC04 QA review"))
    _require(type(review) is dict, "PC04_QA_REVIEW_REQUIRED", "Expected a review object")
    formal = review.get("scope") == FORMAL_SCOPE
    _require(type(review) is dict and ((review.get("schema") == VERSION and review.get("scope") == TEST_SCOPE) or
             (review.get("schema") == FORMAL_VERSION and formal)),
             "PC04_QA_FORMAL_REVIEW_UNAVAILABLE", "Expected explicit review schema and scope")
    _require(formal == (formal_authority_pin is not None), "PC04_FORMAL_APPROVAL_REQUIRED",
             "Formal review needs an independently supplied approval pin")
    if formal:
        scopes = {"MAIN": ("MAIN01_CODEX_IMAGEGEN_LOCAL_REVIEW",),
                  "CAROUSEL": (None, "REAL_PRODUCT_LOCAL_REVIEW"),
                  "SKU": ("REAL_PRODUCT_LOCAL_REVIEW", "SKU_SCENE_LOCAL_REVIEW")}
        _require(execution_scope in scopes.get(inspection["identity"]["module"], ()) and not inspection.get("review_only")
                 and inspection.get("constraint_decision") == "READY_FOR_HOST_HANDOFF",
                 "PC04_FORMAL_EXECUTION_REQUIRED", "Synthetic or review-only execution cannot be upgraded")
    _require(review.get("binding") == result["binding"],
             "PC04_QA_REVIEW_BINDING_MISMATCH", "Review belongs to a different inspection or output")
    _require(review.get("status") == "SIGNED_OFF" and all(_text(review.get(key)) for key in
             ("reviewer", "review_authority_ref", "source_ref", "approval_ref")),
             "PC04_QA_REVIEW_REQUIRED", "An attributed independent review and fact references are required")

    findings = review.get("findings")
    pending_rows = [row for row in rows if row["observation_status"] != "IDENTITY_MATCH"]
    expected_ids = {row["check_id"] for row in pending_rows}
    automatic = {}
    independently_reviewable = set()
    if formal and inspection["identity"]["module"] == "CAROUSEL":
        handoff = inspection.get("carousel_review_handoff", {})
        if handoff.get("output_sha256") == inspection["output_sha256"]:
            automatic = handoff.get("verified_findings", {})
            independently_reviewable = set(handoff.get("remaining_check_ids", ()))
    _require(type(findings) is dict and set(findings) <= expected_ids and
             set(findings) | set(automatic) == expected_ids
             and all(type(item) is dict and item.get("status") in ("MATCH", "MISMATCH", "NOT_VERIFIED")
                     and _text(item.get("evidence_ref")) for item in [*findings.values(), *automatic.values()]),
             "PC04_QA_REVIEW_CHECKLIST_INCOMPLETE", "Review must cover every original non-identity check")
    findings = dict(automatic, **findings)
    for row in pending_rows:
        finding = findings[row["check_id"]]
        if row["status"] == "FAIL" or finding["status"] == "MISMATCH":
            row["status"] = "FAIL"
        elif finding["status"] == "MATCH" and row["observation_status"] in (
                "OBSERVED_MATCH", "MATERIAL_EVIDENCE_REQUIRED"):
            # Material requires an independent evidence reference, required above.
            row["status"] = "PASS"
        elif (finding["status"] == "MATCH" and row["observation_status"] == "NOT_VERIFIED"
              and row["check_id"] in independently_reviewable):
            row["status"] = "PASS"

    record = review.get("record")
    identity = inspection["identity"]
    _require(type(record) is dict and record.get("product_id") == identity["product_id"]
             and type(record.get("sku_ids")) is list and
             (identity["sku_id"] is None or identity["sku_id"] in record["sku_ids"]),
             "PC04_QA_REVIEW_FACT_IDENTITY_MISMATCH", "Fact record must identify this product and SKU")
    requirements, structure = record.get("structure_requirements"), review.get("structure_findings")
    _require(type(requirements) is dict and bool(requirements) and
             all(_text(key) and _text(value) for key, value in requirements.items()) and
             type(structure) is dict and set(structure) == set(requirements) and
             all(type(item) is dict and item.get("status") in ("MATCH", "MISMATCH", "NOT_VISIBLE")
                 and _text(item.get("observation")) for item in structure.values()),
             "PC04_QA_REVIEW_STRUCTURE_INCOMPLETE", "Every independent structure requirement needs a finding")
    states = {item["status"] for item in structure.values()}
    structure_status = "FAIL" if "MISMATCH" in states else "BLOCKED" if "NOT_VISIBLE" in states else "PASS"
    if any(row["check_id"] == "LOCK-02" and row["status"] != "PASS" for row in rows):
        structure_status = "FAIL" if any(row["check_id"] == "LOCK-02" and row["status"] == "FAIL" for row in rows) else "BLOCKED"
    statuses = {row["status"] for row in rows} | {structure_status}
    result.update(status="FAIL" if "FAIL" in statuses else "BLOCKED" if "BLOCKED" in statuses else "PASS",
                  review_sha256=review_pin.sha256, structure_status=structure_status,
                  scope=FORMAL_SCOPE if formal else TEST_SCOPE, facts=dict(record=record, record_sha256=sha(canonical(record)),
                                             source_ref=review["source_ref"], approval_ref=review["approval_ref"]))
    if formal:
        from ecommerce_visual.quality.engine_r01.profiles import VISUAL_EXTENSIONS
        visual = review.get("visual_findings")
        _require(type(visual) is dict and set(visual) == set(VISUAL_EXTENSIONS)
                 and all(type(item) is dict and item.get("status") in ("PASS", "FAIL", "BLOCKED")
                         and _text(item.get("evidence_ref")) and _text(item.get("observation"))
                         for item in visual.values()),
                 "PC04_FORMAL_VISUAL_REVIEW_INCOMPLETE", "All visual domains require an actual review finding")
        authority = verify_formal_authority(inspection, review, review_pin.sha256, formal_authority_pin)
        result.update(formal_facts_verified=result["status"] == "PASS", visual_findings=visual,
                      formal_review=review, formal_approval_sha256=formal_authority_pin.sha256,
                      formal_approval=authority)
    return result



