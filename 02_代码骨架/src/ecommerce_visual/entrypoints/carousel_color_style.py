"""Project the locked color fields from a MAIN M07 review into CAROUSEL."""

from hashlib import sha256
import json

from ecommerce_visual.production.candidates.mcs_identity import TaskError


def lock_carousel_color_style(*, product_id, main_review, m07_bytes):
    """Use the host-selected MAIN review and its pinned M07 output."""
    identity = main_review.get("identity", {})
    if (identity.get("module"), identity.get("slot"), identity.get("product_id")) != (
        "MAIN", "MAIN-01", product_id,
    ) or type(identity.get("run_id")) is not str or not identity["run_id"].strip():
        raise TaskError("CAROUSEL_MAIN_STYLE_SCOPE", "Expected the selected product's MAIN-01 review")
    digest = sha256(m07_bytes).hexdigest()
    if digest != main_review.get("m07_file_sha256"):
        raise TaskError("CAROUSEL_MAIN_STYLE_CHANGED", "Main M07 bytes differ from the review pin")
    try:
        m07 = json.loads(m07_bytes)
        style = m07["style"]
        reference = main_review["inputs"]["style_ref"]
        palette = {key: m07["parameters"][key] for key in
                   ("color_system", "primary_colors", "secondary_colors")}
    except (ValueError, TypeError, KeyError) as error:
        raise TaskError("CAROUSEL_MAIN_STYLE_INVALID", "Main review and M07 must contain a color reference") from error
    if (style.get("confirmation_status") != "CONFIRMED"
            or style.get("style_source") != reference.get("resource_id")
            or style.get("style_version") != reference.get("version")):
        raise TaskError("CAROUSEL_MAIN_STYLE_MISMATCH", "M07 style differs from the confirmed main reference")
    if (type(palette["color_system"]) is not str or not palette["color_system"].strip()
            or any(type(palette[key]) is not list
                   or any(type(color) is not str or not color.strip() for color in palette[key])
                   for key in ("primary_colors", "secondary_colors"))):
        raise TaskError("CAROUSEL_MAIN_PALETTE_INVALID", "Main M07 must specify a color system and color lists")
    return {
        "product_id": product_id,
        "main_run_id": identity["run_id"],
        "main_m07_sha256": digest,
        "style_reference": {"asset_id": reference["resource_id"], "version": reference["version"],
                            "sha256": reference["sha256"]},
        "palette": palette,
    }
