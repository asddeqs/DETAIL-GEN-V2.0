"""R04 candidate correlation for MAIN, CAROUSEL and SKU execution receipts."""
from hashlib import sha256

from .constraint_manifest_binding import verify_manifest_bound_task
from .mcs_identity import TaskError, verify_return_identity


def _require(condition, code, detail):
    if not condition:
        raise TaskError(code, detail)


def execution_receipt_identity(*, frozen, expected_frozen_sha256, manifest,
                               expected_reference, expected_content_binding):
    """Provide the exact references a later execution receipt must echo."""
    result = verify_manifest_bound_task(
        frozen=frozen, manifest=manifest, expected_reference=expected_reference,
        expected_content_binding=expected_content_binding)
    _require(frozen.sha256 == expected_frozen_sha256,
             "RECEIPT_FREEZE_PIN_MISMATCH", "Independent frozen request pin differs")
    _require(not result["review_only"], "RECEIPT_REVIEW_ONLY",
             "A review-only order cannot have an execution receipt")
    reference = dict(identity=result["identity"], frozen_sha256=frozen.sha256,
                     constraint_manifest=result["constraint_manifest"])
    dispatcher_style = frozen.read()["inputs"].get("dispatcher_style")
    if dispatcher_style is not None:
        reference["dispatcher_selection_sha256"] = dispatcher_style["selection_sha256"]
    dispatcher_selection = frozen.read()["inputs"].get("dispatcher_selection")
    if dispatcher_selection is not None:
        reference["dispatcher_selection_sha256"] = dispatcher_selection["selection_sha256"]
    return reference


def verify_execution_receipt(*, frozen, expected_frozen_sha256, manifest,
                             expected_reference, expected_content_binding,
                             receipt, png_bytes):
    """Verify native receipt fields, the echoed manifest and exact output bytes.

    This is a correlation check for the next PC04 stage; the native renderer,
    PNG validation, host authentication and QA remain separate requirements.
    """
    expected = execution_receipt_identity(
        frozen=frozen, expected_frozen_sha256=expected_frozen_sha256,
        manifest=manifest, expected_reference=expected_reference,
        expected_content_binding=expected_content_binding)
    verify_return_identity(frozen, receipt)
    _require(receipt.get("constraint_manifest") == expected["constraint_manifest"],
             "RECEIPT_MANIFEST_MISMATCH", "Execution must echo the frozen manifest reference")
    _require(receipt.get("dispatcher_selection_sha256") == expected.get("dispatcher_selection_sha256"),
             "RECEIPT_DISPATCHER_SELECTION_MISMATCH", "Execution must echo the original dispatcher selection")
    module = expected["identity"]["module"]
    if module == "MAIN":
        from ecommerce_visual.entrypoints.main_imagegen_handoff import ENGINE
        _require(receipt.get("engine") == ENGINE and
                 type(receipt.get("output_path")) is str and bool(receipt["output_path"]),
                 "RECEIPT_MAIN_INVALID", "Expected MAIN ImageGen output receipt")
        digest = receipt.get("output_sha256")
    else:
        _require(receipt.get("render_status") == "SUCCEEDED",
                 "RECEIPT_RENDER_NOT_SUCCEEDED", "Only completed execution can be correlated")
        if module == "CAROUSEL":
            _require(type(receipt.get("image")) is str and bool(receipt["image"]),
                     "RECEIPT_CAROUSEL_INVALID", "Original output reference required")
        else:
            _require(receipt.get("scope") == frozen.read()["inputs"].get("scope"),
                     "RECEIPT_SKU_SCOPE_MISMATCH", "SKU execution scope differs")
        digest = receipt.get("png_sha256")
    _require(type(png_bytes) is bytes and png_bytes.startswith(b"\x89PNG\r\n\x1a\n"),
             "RECEIPT_PNG_REQUIRED", "Exact PNG output bytes required")
    _require(digest == sha256(png_bytes).hexdigest(),
             "RECEIPT_OUTPUT_MISMATCH", "Output checksum differs")
    # If the native SKU receipt includes bytes, they must also match.
    _require("png" not in receipt or receipt["png"] == png_bytes,
             "RECEIPT_OUTPUT_MISMATCH", "Embedded output differs")
    return dict(expected, status="RECEIPT_CONSTRAINT_MATCH",
                output_sha256=digest, host_authenticated=False,
                qa_passed=False, production_ready=False)
