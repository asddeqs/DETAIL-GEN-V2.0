"""Read shared MAIN style and per-slot photography references before building orders."""

from ecommerce_visual.adapters.resources.library_refs import inspect_asset_ref
from ecommerce_visual.production.candidates.carousel_batch import CAROUSEL_SLOTS
from ecommerce_visual.production.candidates.mcs_identity import TaskError


_REFERENCE_PERMISSIONS = {"APPROVED", "APPROVED_REFERENCE_USE", "USER_DESIGNATED_REFERENCE", "ALLOW_SCOPE"}


def _inspect(repository, product_id, library, pin, allowed_uses):
    if type(pin) is not dict or set(pin) != {"asset_id", "version", "sha256"}:
        raise TaskError("CAROUSEL_REFERENCE_PIN_REQUIRED", f"{library}: exact ID, version and SHA256 required")
    result = inspect_asset_ref(
        repository=repository, library_id=library, asset_id=pin["asset_id"],
        expected_version=pin["version"], expected_sha256=pin["sha256"], verify_sha=True,
    )
    if result["status"] != "OK" or len(result["items"]) != 1:
        raise TaskError("CAROUSEL_REFERENCE_BLOCKED", f"{library}: {pin['asset_id']} failed library validation")
    item = result["items"][0]
    record = item["record"]
    if (item["integrity"]["status"] != "MATCH" or any(record[key] != value for key, value in pin.items())
            or record["product_id"] not in (None, product_id) or record["sku_id"] is not None):
        raise TaskError("CAROUSEL_REFERENCE_MISMATCH", f"{library}: reference differs from the selected product or pin")
    if record["usage_permission"] not in _REFERENCE_PERMISSIONS or not allowed_uses.intersection(record["usage_scope"]):
        raise TaskError("CAROUSEL_REFERENCE_SCOPE", f"{library}: reference use has not been declared")
    return {**pin, "library_id": library}


def read_carousel_reference_inputs(*, repository, color_style, shooting_by_slot):
    """Verify the reference files and keep the supplied shooting settings per slot."""
    if type(shooting_by_slot) is not dict or set(shooting_by_slot) != set(CAROUSEL_SLOTS):
        raise TaskError("CAROUSEL_SHOOTING_COVERAGE", "Assign photography references to all four slots")
    product_id = color_style["product_id"]
    shared = _inspect(repository, product_id, "STYLE", color_style["style_reference"], {"STYLE_REFERENCE"})
    inputs = {}
    for slot in CAROUSEL_SLOTS:
        shot = shooting_by_slot[slot]
        if (type(shot) is not dict or not {"reference", "camera_angle", "lighting"} <= set(shot)
                or set(shot) - {"reference", "camera_angle", "lighting", "iso"}
                or not all(type(shot[key]) is str and shot[key].strip() for key in ("camera_angle", "lighting"))):
            raise TaskError("CAROUSEL_SHOOTING_INVALID", f"{slot}: specify a camera angle, lighting and reference")
        iso = shot.get("iso")
        if iso is not None and (type(iso) is not int or iso <= 0):
            raise TaskError("CAROUSEL_ISO_INVALID", f"{slot}: ISO must be a recorded positive integer")
        photo = _inspect(
            repository, product_id, "PHOTOGRAPHY", shot["reference"], {"COMPOSITION_REFERENCE", "STYLE_REFERENCE"},
        )
        inputs[slot] = {
            "shared_style_asset": dict(shared),
            "photography_reference": photo,
            "shooting": {"camera_angle": shot["camera_angle"], "lighting": shot["lighting"], "iso": iso},
        }
    return inputs
