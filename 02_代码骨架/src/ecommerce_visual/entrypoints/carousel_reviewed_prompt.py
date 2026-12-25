"""Convert a separately checked CAROUSEL section review into compiler inputs."""

from hashlib import sha256
from pathlib import Path

from ecommerce_visual.entrypoints.local_product_catalog import _write
from ecommerce_visual.entrypoints.main_slot_autofill import SECTIONS, prepare_eight_slots
from ecommerce_visual.production.main.prompt_r01.mapping import IMAGE
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical, digest


VERSION = "carousel-prompt-sections-review/1-candidate"


def prepare_reviewed_carousel_prompt(*, order, visual, approval_pin, work_root):
    """Use reviewed section bytes and a live, exact visual review for this run."""
    path, pin = approval_pin
    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError("CAROUSEL_PROMPT_REVIEW_CHANGED")
    review = strict_json(raw)
    if (type(review) is not dict or order["production_line"] != "CAROUSEL" or review.get("version") != VERSION
            or review.get("decision") != "APPROVED" or review.get("commercial_release") is not False
            or review.get("revoked", False) is not False
            or review.get("work_order") != order or review.get("visual_sha256") != digest(visual)
            or type(review.get("sections")) is not dict
            or set(review.get("sections", {})) != set(SECTIONS) | {IMAGE}):
        raise ValueError("CAROUSEL_PROMPT_REVIEW_SCOPE_MISMATCH")
    root = Path(work_root).resolve()
    reader = ProductSourceReader(roots={"PROJECT_ROOT": str(root)})
    refs = {}
    for section, fields in review["sections"].items():
        payload = canonical(dict(work_order=order, section=section, fields=fields,
                                 status="CONFIRMED", mode="REVIEW_ONLY"))
        key = sha256(payload).hexdigest()
        filename = f"carousel-section-{key}.json"
        _write(root / filename, payload)
        refs[section] = SourceRef("PROJECT_ROOT", filename, key, VERSION)
    plan_ref = refs.pop(IMAGE)
    filled = prepare_eight_slots(reader=reader, work_order=order, section_refs=refs, plan_ref=plan_ref,
                                 visual_report=visual, conflict_report=visual["visual_rule_report"])
    if filled["status"] != "READY_FOR_LOCAL_CHECK":
        raise ValueError("CAROUSEL_PROMPT_SECTIONS_BLOCKED: " + ", ".join(filled["block_reasons"]))
    return dict(reader=reader, section_refs=refs, plan_ref=plan_ref, reviewed_request=filled["request"],
                expected_reviewed_request_digest=filled["request_sha256"])
