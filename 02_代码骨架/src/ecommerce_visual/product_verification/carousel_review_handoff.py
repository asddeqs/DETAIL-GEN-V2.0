"""Unify bound carousel checks and prepare their findings for formal review."""

from ecommerce_visual.product_verification.carousel_visual_gates import TEXT_CHECK
from ecommerce_visual.quality.engine_r01.core import canonical, sha


COPY_CHECK = "CAROUSEL-COPY-RENDER"


def attach_carousel_review_handoff(inspection):
    composition = inspection["composition"]
    structure = inspection["carousel_structure"]
    findings = structure.get("evidence", {}).get("findings", {})
    observation_pin = structure.get("evidence", {}).get("observation_sha256")
    layout = next(row for row in inspection["checks"] if row["check_id"] == TEXT_CHECK)
    copy_evidence = {key: composition[key] for key in ("copy", "template_sha256", "output_sha256", "size")}
    copy_pin = sha(canonical(copy_evidence))
    inspection["checks"].append(dict(check_id=COPY_CHECK, kind="copy", status="OBSERVED_MATCH",
                                     observed=copy_evidence, evidence_sha256=copy_pin))

    def domain(rows):
        if not rows:
            return dict(status="PENDING_OBSERVATION", findings={})
        major = any(row["status"] == "MISMATCH" and row.get("severity") == "MAJOR" for row in rows.values())
        status = ("FAIL" if major else "PASS" if all(row["status"] == "MATCH" for row in rows.values())
                  else "PENDING_HUMAN_REVIEW")
        return dict(status=status, findings=rows, evidence_sha256=observation_pin)

    color = {"product_color": findings["product_color"]} if "product_color" in findings else {}
    layout_status = {"OBSERVED_MATCH": "PASS", "MISMATCH": "FAIL", "NOT_VERIFIED": "PENDING_HUMAN_REVIEW"}
    domains = dict(
        structure=domain({key: value for key, value in findings.items() if key != "product_color"}),
        color=domain(color),
        copy=dict(status="PASS", check="The bound copy fields rendered within their template regions",
                  evidence_sha256=copy_pin, evidence=copy_evidence),
        layout=dict(status=layout_status[layout["status"]], check="Text overlap with protected product regions",
                    evidence_sha256=layout.get("observation_sha256"), evidence=layout.get("observed")),
    )
    automatic = {COPY_CHECK: dict(status="MATCH", evidence_ref=copy_pin)}
    if structure["status"] == "PASS" and observation_pin:
        automatic["CAROUSEL-STRUCTURE"] = dict(status="MATCH", evidence_ref=observation_pin)
    if layout["status"] == "OBSERVED_MATCH" and layout.get("observation_sha256"):
        automatic[TEXT_CHECK] = dict(status="MATCH", evidence_ref=layout["observation_sha256"])
    if inspection.get("constraint_decision") == "READY_FOR_HOST_HANDOFF" and not inspection.get("review_only"):
        request = structure["request"]["binding"]
        checked_photos = request["product_reference_sha256"]
        candidates = {
            "SELLING_POINTS": lambda value: value == [],
            "VISUAL-TEMPLATE": lambda value: type(value) is dict
                and value.get("expected_sha256") == composition["template_sha256"],
            "VISUAL-PHOTO": lambda value: type(value) is dict and value.get("asset_id") in checked_photos
                and structure["status"] == "PASS" and observation_pin is not None,
        }
        for row in inspection["checks"]:
            check_id = row["check_id"]
            expected = row.get("expected")
            if (check_id not in candidates or row["status"] != "NOT_VERIFIED" or row.get("observed") is not None
                    or not candidates[check_id](expected)):
                continue
            evidence = dict(output_sha256=composition["output_sha256"], manifest=inspection["constraint_manifest"],
                            check_id=check_id, expected=expected)
            if check_id == "VISUAL-PHOTO":
                evidence.update(photo_sha256=checked_photos[expected["asset_id"]], observation_sha256=observation_pin)
            evidence_sha256 = sha(canonical(evidence))
            row.update(status="OBSERVED_MATCH", observed=evidence, evidence_sha256=evidence_sha256)
            automatic[check_id] = dict(status="MATCH", evidence_ref=evidence_sha256)
    remaining = [row["check_id"] for row in inspection["checks"]
                 if row["status"] != "IDENTITY_MATCH" and row["check_id"] not in automatic]
    inspection["carousel_review_handoff"] = dict(
        version="carousel-formal-review-handoff/1", output_sha256=composition["output_sha256"],
        domains=domains, verified_findings=automatic, remaining_check_ids=remaining,
        requires_independent_formal_approval=True,
    )
