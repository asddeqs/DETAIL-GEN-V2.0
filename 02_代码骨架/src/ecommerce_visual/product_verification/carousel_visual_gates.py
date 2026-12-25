"""Block carousel delivery when the image-bound anatomy or text review is missing or fails."""

from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.repositories.product.reader import strict_json


ANATOMY_CHECKS = ("leg_continuity", "leg_count_and_occlusion", "hands")
TEXT_CHECK = "TEXT-SUBJECT-OCCLUSION"
TEXT_REGION_SCHEMA = "carousel-text-region-observation/2"
TEXT_REGION_COVERAGE = "ALL_PRODUCTS_IN_TEXT_REGION"
LEGACY_TEXT_REGION_SCHEMA = "carousel-text-region-observation/1"


def _read_review(pin, schemas, identity, output_sha256):
    review = strict_json(_pinned_bytes(pin, 1024 * 1024, schemas[0]))
    _require(type(review) is dict and review.get("schema") in schemas and review.get("identity") == identity
             and review.get("output_sha256") == output_sha256,
             "PC04_CAROUSEL_REVIEW_MISMATCH", "The observations must belong to the exact final image")
    return review


def read_text_regions(pin, identity, output_sha256):
    if pin is None:
        return None
    review = _read_review(pin, (TEXT_REGION_SCHEMA, LEGACY_TEXT_REGION_SCHEMA), identity, output_sha256)
    legacy = review["schema"] == LEGACY_TEXT_REGION_SCHEMA
    coverage = "ALL_SUBJECTS_IN_TEXT_REGION" if legacy else TEXT_REGION_COVERAGE
    region_fields = {"label", "polygon"} if legacy else {"label", "polygon", "kind"}
    regions = review.get("regions")
    _require(review.get("coverage") == coverage and type(regions) is list
             and type(review.get("observation")) is str and review["observation"].strip(),
             "PC04_CAROUSEL_TEXT_REGIONS_INVALID", "Record coverage and reviewed regions")
    for region in regions:
        _require(type(region) is dict and set(region) == region_fields
                 and (legacy or region["kind"] in ("person", "product"))
                 and type(region["label"]) is str and region["label"].strip()
                 and type(region["polygon"]) is list and len(region["polygon"]) >= 3
                 and all(type(point) is list and len(point) == 2
                         and all(type(value) is int and 0 <= value < 800 for value in point)
                         for point in region["polygon"]),
                 "PC04_CAROUSEL_TEXT_REGIONS_INVALID", "A protected polygon must be on the reviewed 800×800 canvas")
    return regions


def add_carousel_visual_gates(inspection, *, wearing, anatomy_pin, text_region_pin):
    checks = inspection["checks"]
    if wearing:
        findings = None
        if anatomy_pin is not None:
            review = _read_review(anatomy_pin, ("carousel-anatomy-observation/1",),
                                  inspection["identity"], inspection["output_sha256"])
            findings = review.get("findings")
            _require(type(findings) is dict and set(findings) == set(ANATOMY_CHECKS)
                     and all(type(item) is dict and item.get("status") in ("MATCH", "MISMATCH", "NOT_VERIFIED")
                             and type(item.get("observation")) is str and item["observation"].strip()
                             for item in findings.values()),
                     "PC04_ANATOMY_FINDINGS_INVALID", "Supply a finding for each anatomy check")
            inspection["anatomy_review"] = dict(findings=findings, sha256=anatomy_pin.sha256)
        for key in ANATOMY_CHECKS:
            finding = findings[key] if findings is not None else dict(status="NOT_VERIFIED",
                observation="No image-bound anatomy review was supplied")
            status = "OBSERVED_MATCH" if finding["status"] == "MATCH" else finding["status"]
            checks.append(dict(check_id="ANATOMY-" + key, status=status, observed=finding["observation"]))
    overlap = inspection["composition"].get("text_overlap")
    if text_region_pin is None:
        checks.append(dict(check_id=TEXT_CHECK, status="NOT_VERIFIED",
                           observed="No image-bound product region review was supplied"))
    else:
        _require(type(overlap) is list, "PC04_CAROUSEL_TEXT_REGIONS_INVALID", "Missing rendered pixel intersection")
        overlapped_kinds = {region["kind"] for region in overlap if region["pixels"]}
        check_status = "OBSERVED_MATCH"
        if "product" in overlapped_kinds:
            check_status = "MISMATCH"
        elif "unclassified" in overlapped_kinds:
            check_status = "NOT_VERIFIED"
        checks.append(dict(check_id=TEXT_CHECK, status=check_status, observed=overlap,
                           observation_sha256=text_region_pin.sha256))
