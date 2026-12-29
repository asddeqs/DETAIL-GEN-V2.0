"""Build and validate image observations for a returned MAIN scene."""

from hashlib import sha256

from .core import canonical


def scene_structure_request(manifest, receipt, references):
    """Use the checked work-order facts and the exact product reference used at dispatch."""
    document = manifest.read()
    facts = document["evidence"]["product"]
    visual = document["evidence"]["visual"]
    if not facts.get("pc02_handoff_ready") or not visual.get("visual_constraints_ready"):
        return None
    proposal = document["requirements"]["product_plan"]["proposal"]
    shape = proposal.get("structure")
    if not isinstance(shape, dict) or not shape.get("components"):
        return None
    photos = [ref for ref in references if ref["role"] == "product"]
    if not photos:
        return None
    checks = {
        "outline": {"product_type": shape["product_type"], "compare_with_product_photos": True},
        "product_proportions": {"compare_with_product_photos": True,
                                "check": "Compare visible length and proportions at comparable viewpoints; do not infer exact dimensions"},
        **{"component:" + key: component for key, component in sorted(shape["components"].items())},
    }
    if "CHARACTER" in visual["roles"]:
        checks["human_anatomy"] = {"check": "Check visible limb count, joint direction and body proportions"}
    color = proposal.get("colors")
    if color is not None:
        checks["color"] = color
    body = {
        "identity": receipt["identity"],
        "frozen_sha256": receipt["frozen_sha256"],
        "output_sha256": receipt["output_sha256"],
        "constraint_manifest": manifest.reference(),
        "product_reference_sha256": {ref["asset_id"]: ref["sha256"] for ref in photos},
        "checks": checks,
        "severity_criteria": {
            "MAJOR": "Clearly wrong product length or proportions, incorrect human anatomy, or a substantial product difference from the reference",
            "MINOR": "Small local differences that leave product identity, overall shape and human anatomy intact",
            "UNKNOWN": "Visibility or angle does not establish severity",
        },
    }
    return {"binding": body, "request_sha256": sha256(canonical(body)).hexdigest(),
            "scene_path": receipt["output_path"], "product_references": photos}


def check_structure_observation(request, observation):
    """Reject wrong, incomplete or stale results without creating a human sign-off."""
    output_sha256 = request["binding"]["output_sha256"]
    result = {"input_sha256": output_sha256, "status": "BLOCKED", "source": "STRUCTURE_OBSERVER"}
    if (type(observation) is not dict or observation.get("request_sha256") != request["request_sha256"]
            or not isinstance(observation.get("observer"), str) or not observation["observer"].strip()):
        return dict(result, code="STRUCTURE_OBSERVATION_BINDING_INVALID")
    findings = observation.get("findings")
    if (type(findings) is not dict or findings.keys() != request["binding"]["checks"].keys()
            or any(type(item) is not dict or item.get("status") not in ("MATCH", "MISMATCH", "NOT_VISIBLE")
                   or item.get("severity") not in (None, "MAJOR", "MINOR", "UNKNOWN")
                   or (item.get("status") != "MISMATCH" and item.get("severity") == "MAJOR")
                   or not isinstance(item.get("observation"), str) or not item["observation"].strip()
                   for item in findings.values())):
        return dict(result, code="STRUCTURE_CHECKLIST_INCOMPLETE")
    states = {item["status"] for item in findings.values()}
    result["evidence"] = dict(observer=observation["observer"], findings=findings,
                              observation_sha256=sha256(canonical(observation)).hexdigest())
    if isinstance(observation.get("provider_response_id"), str) and observation["provider_response_id"]:
        result["evidence"]["provider_response_id"] = observation["provider_response_id"]
    if "scene_quality" in observation:
        result["evidence"]["scene_quality"] = observation["scene_quality"]
    if any(item["status"] == "MISMATCH" and item.get("severity") == "MAJOR" for item in findings.values()):
        return dict(result, status="FAIL", code="STRUCTURE_MISMATCH")
    if "MISMATCH" in states:
        return dict(result, code="STRUCTURE_DETAIL_REVIEW_REQUIRED")
    if "NOT_VISIBLE" in states:
        return dict(result, code="STRUCTURE_NOT_VISIBLE")
    return dict(result, status="PASS", code="STRUCTURE_OBSERVATION_MATCH")
