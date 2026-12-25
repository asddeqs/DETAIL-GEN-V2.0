"""Open a checked pilot Registry and suggest visual references for review."""

from hashlib import sha256
import json
from pathlib import Path

from ecommerce_visual.services.asset_registry_intake import open_asset_registry
from ecommerce_visual.services.visual_asset_candidates import find_visual_candidates


def _blocked(code):
    return {"status": "BLOCKED", "candidates": [], "diagnostics": [{"code": code}]}


def search_visual_assets(*, brief, product_id, registry_file, registry_ref, device_config,
                         expected_config_sha256, expected_device_id, expected_registry_sha256,
                         evidence_file, expected_evidence_sha256, limit=3):
    try:
        raw = Path(evidence_file).read_bytes()
    except OSError:
        return _blocked("TAG_DOCUMENT_UNAVAILABLE")
    if sha256(raw).hexdigest() != expected_evidence_sha256:
        return _blocked("TAG_DOCUMENT_SHA_MISMATCH")
    try:
        evidence = json.loads(raw)
    except (ValueError, RecursionError):
        return _blocked("TAG_DOCUMENT_INVALID")
    tags = evidence.get("assets") if isinstance(evidence, dict) else None
    if not isinstance(tags, dict) or any(
        not isinstance(record, dict) or not isinstance(record.get("legacy_identity"), dict)
        for record in tags.values()
    ):
        return _blocked("TAG_DOCUMENT_INVALID")
    intake = open_asset_registry(
        source_path=registry_file, registry_ref=registry_ref, device_config=device_config,
        expected_config_sha256=expected_config_sha256, expected_device_id=expected_device_id,
        expected_source_sha256=expected_registry_sha256,
    )
    return find_visual_candidates(repository=intake.repository, brief=brief, product_id=product_id,
                                  tag_evidence=tags, limit=limit)
