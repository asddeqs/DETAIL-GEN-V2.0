"""PC04 step 1: bind an existing PNG to its original work order and receipt."""
from hashlib import sha256
from pathlib import Path

from ecommerce_visual.production.candidates.mcs_identity import FrozenTask, TaskError, TaskIdentity, verify_return_identity
from ecommerce_visual.quality.engine_r01.core import _read, _snapshot
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.quality.engine_r01.profiles import MAIN_QA_PROFILE, CAROUSEL_QA_PROFILE, SKU_QA_PROFILE
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.entrypoints.main_imagegen_handoff import ENGINE, SCOPE


VERSION = "product-output-identity/1-candidate"
_PROFILES = {"MAIN": MAIN_QA_PROFILE, "CAROUSEL": CAROUSEL_QA_PROFILE, "SKU": SKU_QA_PROFILE}


def _require(condition, code, detail):
    if not condition:
        raise TaskError(code, detail)


def _pinned_bytes(pin, limit, label):
    _require(type(pin) is EvidencePin, "PC04_EVIDENCE_PIN_REQUIRED", label)
    raw, error, _ = _read(pin.path, limit)
    _require(raw is not None, "PC04_EVIDENCE_UNAVAILABLE", f"{label}: {error}")
    _require(sha256(raw).hexdigest() == pin.sha256, "PC04_EVIDENCE_CHANGED", label)
    return raw


def verify_output_identity(*, expected_identity, request_pin, receipt_pin, image_path, expected_output_sha256=None):
    """Correlate pinned original dispatch/request, receipt and image bytes, without writes.

    The caller supplies the trusted original order and evidence pins. Matching
    file digests establishes content and lineage consistency, not host authentication.
    DETAIL's native identity contract is distinct and needs its own adapter.
    """
    _require(type(expected_identity) is TaskIdentity, "PC04_EXPECTED_IDENTITY_REQUIRED", "Original TaskIdentity required")
    module = expected_identity.module
    profile = _PROFILES[module]
    raw_request = _pinned_bytes(request_pin, profile.max_file_bytes, "request")
    request = strict_json(raw_request)
    raw_receipt = _pinned_bytes(receipt_pin, profile.max_file_bytes, "receipt")
    receipt = strict_json(raw_receipt)
    if module == "MAIN":
        _require(set(request) == {"payload", "sha256"} and type(request["payload"]) is str,
                 "PC04_DISPATCH_INVALID", "Expected original MAIN dispatch envelope")
        payload = request["payload"].encode("utf-8")
        strict_json(payload)
        frozen = FrozenTask(payload, request["sha256"])
        snapshot = frozen.read()
        _require(snapshot["inputs"].get("scope") == SCOPE and snapshot["inputs"].get("engine") == ENGINE
                 and receipt.get("engine") == ENGINE and isinstance(receipt.get("output_path"), str),
                 "PC04_MAIN_RECEIPT_INVALID", "Expected recorded MAIN Codex receipt")
        output_sha256 = receipt.get("output_sha256")
        original_image_ref = receipt["output_path"]
    else:
        frozen = FrozenTask(raw_request, request_pin.sha256)
        snapshot = frozen.read()
        _require(receipt.get("render_status") == "SUCCEEDED",
                 "PC04_RENDER_RECEIPT_INVALID", "Expected successful original render receipt")
        if module == "CAROUSEL":
            _require(isinstance(receipt.get("image"), str) and bool(receipt["image"]),
                     "PC04_RENDER_RECEIPT_INVALID", "Carousel receipt requires its original image reference")
        else:
            _require(receipt.get("scope") == "REAL_PRODUCT_LOCAL_REVIEW"
                     and snapshot["inputs"].get("scope") == receipt["scope"],
                     "PC04_RENDER_RECEIPT_INVALID", "Expected matching SKU local review scope")
        output_sha256 = receipt.get("png_sha256")
        # SKU's existing render receipt carries PNG bytes/digest, not a persisted filename.
        original_image_ref = receipt.get("image")
    _require(snapshot["identity"] == expected_identity.to_dict(), "PC04_REQUEST_IDENTITY_MISMATCH", "Dispatch belongs to another work order")
    verify_return_identity(frozen, receipt)
    _require(type(output_sha256) is str and len(output_sha256) == 64
             and all(c in "0123456789abcdef" for c in output_sha256), "PC04_OUTPUT_SHA_INVALID", "Receipt must bind exact PNG bytes")
    if expected_output_sha256 is not None:
        _require(expected_output_sha256 == output_sha256, "PC04_EXPECTED_OUTPUT_MISMATCH", "Receipt differs from the earlier output record")
    path = Path(image_path)
    _require(path.is_absolute(), "PC04_IMAGE_PATH_INVALID", "Explicit local image path required")
    asset = dict(asset_id=f"{expected_identity.run_id}--{expected_identity.slot}", slot_id=expected_identity.slot,
                 product_id=expected_identity.product_id, sku_id=expected_identity.sku_id,
                 image_path=str(path), expected_sha256=output_sha256)
    image = _snapshot(asset, profile)
    _require(image["raw"] is not None, "PC04_IMAGE_UNAVAILABLE", str(image["read_error"]))
    _require(image["input_sha256"] == output_sha256, "PC04_IMAGE_SHA_MISMATCH", "Image bytes differ from the receipt")
    _require(image["integrity"] and image["format"] == "PNG", "PC04_IMAGE_INVALID", str(image["decode_error"]))
    # Reuse QA's bounded file read and recheck the immutable bytes before returning.
    raw, error, _ = _read(path, profile.max_file_bytes)
    _require(raw is not None and sha256(raw).hexdigest() == output_sha256,
             "PC04_IMAGE_CHANGED", str(error or "PNG changed during verification"))
    return dict(version=VERSION, status="IDENTITY_MATCH", identity=expected_identity.to_dict(),
                frozen_sha256=frozen.sha256, request_sha256=request_pin.sha256, receipt_sha256=receipt_pin.sha256,
                output_sha256=output_sha256, original_image_ref=original_image_ref,
                image_path=image["image_path"], image_size=image["size"], image_format=image["format"],
                host_authenticated=False, product_facts_verified=False, qa_passed=False,
                delivery_authorized=False, production_ready=False)

