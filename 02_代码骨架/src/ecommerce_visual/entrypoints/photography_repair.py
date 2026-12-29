"""Continue a reviewed single-slot photography repair through return and QA."""

from pathlib import Path

from ecommerce_visual.entrypoints.carousel_repair_review import verify_carousel_repair_review
from ecommerce_visual.entrypoints.local_product_catalog import _json_bytes, _write
from ecommerce_visual.execution.image_generation.recovery import _exclusive_run
from ecommerce_visual.product_verification.identity import _pinned_bytes, _require
from ecommerce_visual.quality.engine_r01.core import canonical, sha
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin
from ecommerce_visual.repositories.product.reader import strict_json


LIMIT = 24 * 1024 * 1024


def _read(pin, label):
    return strict_json(_pinned_bytes(pin, LIMIT, label))


def _sku_repair(*, review_pin, identity, previous, replacement, badcase_pin):
    review = _read(review_pin, "SKU repair approval")
    badcase = _read(badcase_pin, "original SKU BadCase")
    before, after = previous.read(), replacement.read()
    _require(review.get("schema") == "sku-photography-repair-review/1"
             and review.get("status") == "APPROVED_FOR_TEST" and review.get("new_identity") == identity.to_dict()
             and review.get("badcase_sha256") == badcase_pin.sha256
             and review.get("replacement_sha256") == replacement.sha256
             and all(type(review.get(key)) is str and review[key].strip() for key in ("reviewer", "correction")),
             "SKU_REPAIR_REVIEW_REQUIRED", "Approval must bind the archived rejection and its new Run")
    replay = badcase.get("replay", {})
    original = before["identity"]
    _require(badcase.get("schema") == "sku-photography-qa/1" and badcase.get("status") == "REJECTED"
             and badcase.get("identity") == original and replay.get("frozen_sha256") == previous.sha256,
             "SKU_REPAIR_BADCASE_MISMATCH", "Expected the original archived rejection")
    _pinned_bytes(EvidencePin(badcase_pin.path.parent / "image.png", badcase["output_sha256"]), LIMIT, "archived SKU image")
    _require(identity.module == "SKU" and after["identity"] == identity.to_dict() and original["run_id"] != identity.run_id
             and all(original[key] == value for key, value in identity.to_dict().items() if key != "run_id"),
             "SKU_REPAIR_RUN_MISMATCH", "Repair must use a new Run for the original SKU and slot")
    _require(all(before["inputs"][key] == after["inputs"][key] for key in ("scope", "facts"))
             and {key: value["sha256"] for key, value in before["inputs"]["references"].items()}
             == {key: value["sha256"] for key, value in after["inputs"]["references"].items()},
             "SKU_REPAIR_REFERENCE_CHANGED", "Repair keeps the original SKU facts and reference assets")
    return dict(review_sha256=review_pin.sha256, badcase_sha256=badcase_pin.sha256,
                previous_run_id=original["run_id"], new_run_id=identity.run_id,
                template_sha256=replay["template_sha256"], correction=review["correction"])


def _continue(*, identity, frozen, admission, work_root, generate, recheck):
    """Host callbacks return pins; a resumed attempt never blindly resubmits generation."""
    _require(identity.to_dict() == frozen.read()["identity"], "PHOTO_REPAIR_ORDER_MISMATCH", "Expected the approved repair Run")
    binding = dict(identity=identity.to_dict(), request_sha256=frozen.sha256, admission=admission)
    folder = Path(work_root) / ("repair-" + sha(canonical(identity.to_dict())))
    with _exclusive_run(folder):
        started = folder / "started.json"
        recovering = started.is_file()
        _write(started, _json_bytes(binding))
        returned = folder / "return.json"
        if returned.is_file():
            record = strict_json(returned.read_bytes())
            _require(record["binding"] == binding, "PHOTO_REPAIR_RETURN_MISMATCH", "Saved return belongs to another Run")
            native = EvidencePin(Path(record["path"]), record["sha256"])
        else:
            native_pin = generate(frozen, recover_only=recovering)
            if native_pin is None:
                return dict(status="WAITING_FOR_IMAGE_RETURN", binding=binding, delivery_authorized=False)
            raw = _pinned_bytes(native_pin, LIMIT, "bound repair image return")
            plate = folder / "native.png"
            native = EvidencePin(plate, _write(plate, raw))
            _write(returned, _json_bytes(dict(binding=binding, path=str(plate.resolve()), sha256=native.sha256)))
        _pinned_bytes(native, LIMIT, "bound repair image return")
        completed = folder / "recheck-pointer.json"
        if completed.is_file():
            record = strict_json(completed.read_bytes())
            _require(record["binding"] == binding, "PHOTO_REPAIR_RECHECK_MISMATCH", "Saved recheck belongs to another Run")
            review = EvidencePin(Path(record["path"]), record["sha256"])
        else:
            review = recheck(frozen, native)
        qa = _read(review, "repair QA receipt")
        inspection = qa.get("context", {}).get("pc04_inspection", {})
        composition = inspection.get("composition", {}) if identity.module == "CAROUSEL" else qa.get("replay", {})
        _require(qa.get("identity") == binding["identity"]
                 and (composition.get("input_sha256") if identity.module == "CAROUSEL" else composition.get("plate_sha256")) == native.sha256
                 and qa.get("output_sha256") == composition.get("output_sha256")
                 and (inspection if identity.module == "CAROUSEL" else composition).get("frozen_sha256") == frozen.sha256
                 and ("template_sha256" not in admission or composition.get("template_sha256") == admission["template_sha256"]),
                 "PHOTO_REPAIR_RECHECK_MISMATCH", "Recheck must use the returned plate, original template and exact Run")
        code = qa.get("carousel_structure_code") if identity.module == "CAROUSEL" else qa.get("automatic_observer_code")
        if code == "CODEX_VISUAL_REVIEW_PENDING" and qa.get("decision", qa["status"]) != "REJECTED":
            packet = qa["codex_visual_request"]
            native_request = _read(EvidencePin(Path(packet["path"]), packet["sha256"]), "pending Codex packet")
            _require(native_request["binding"]["identity"] == binding["identity"]
                     and native_request["binding"]["output_sha256"] == qa["output_sha256"],
                     "PHOTO_REPAIR_RECHECK_MISMATCH", "Codex packet must review this repaired image")
            pending = dict(status="WAITING_FOR_CODEX_RECHECK", binding=binding, native_sha256=native.sha256,
                           output_sha256=qa["output_sha256"], codex_visual_request=packet, delivery_authorized=False)
            _write(folder / ("pending-" + packet["sha256"] + ".json"), _json_bytes(pending))
            return pending
        _write(completed, _json_bytes(dict(binding=binding, path=str(review.path), sha256=review.sha256)))
    return dict(status="RECHECK_RECORDED", binding=binding, native_sha256=native.sha256,
                qa_disposition=qa.get("decision", qa["status"]), recheck_sha256=review.sha256,
                delivery_authorized=False)


def complete_photography_repair_codex_review(*, pending, response, resume):
    """Write an image-bound Codex observation and continue the original repair immediately."""
    from ecommerce_visual.entrypoints.codex_visual_review import submit_codex_visual_review

    _require(pending.get("status") == "WAITING_FOR_CODEX_RECHECK", "PHOTO_REPAIR_RECHECK_NOT_PENDING",
             "Expected a repair waiting for this Codex response")
    packet = pending["codex_visual_request"]
    request = EvidencePin(Path(packet["path"]), packet["sha256"])
    document = _read(request, "pending Codex packet")
    _require(document["binding"]["identity"] == pending["binding"]["identity"]
             and document["binding"]["output_sha256"] == pending["output_sha256"],
             "PHOTO_REPAIR_RECHECK_MISMATCH", "Codex response must belong to the waiting repair image")
    submit_codex_visual_review(request_pin=request, response=response)
    result = resume()
    _require(result.get("binding") == pending["binding"] and result.get("native_sha256") == pending["native_sha256"],
             "PHOTO_REPAIR_RECHECK_MISMATCH", "Resume must continue the same bound repair")
    return result


def resume_carousel_photography_repair(*, identity, locked, review_pin, work_root, generate, recheck):
    """Use the existing archived CAROUSEL review and its locked generation request."""
    roles = locked.call.manifest.read()["evidence"]["visual"]["roles"]
    refs = {"photo": roles["PHOTO"]["evidence"][0], "style": roles["STYLE"]["reference"],
            "template": roles["TEMPLATE"]["reference"]}
    compiled = {key: dict(resource_id=value["asset_id"], version=value["version"], sha256=value["sha256"])
                for key, value in refs.items()}
    admission = verify_carousel_repair_review(review_pin=review_pin, identity=identity, compiled_references=compiled)
    admission["template_sha256"] = refs["template"]["sha256"]
    return _continue(identity=identity, frozen=locked.call.frozen, admission=admission,
                     work_root=work_root, generate=generate, recheck=recheck)


def resume_sku_photography_repair(*, identity, previous, replacement, badcase_pin, review_pin, work_root, generate, recheck):
    admission = _sku_repair(review_pin=review_pin, identity=identity, previous=previous,
                           replacement=replacement, badcase_pin=badcase_pin)
    return _continue(identity=identity, frozen=replacement, admission=admission,
                     work_root=work_root, generate=generate, recheck=recheck)
