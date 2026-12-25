"""Candidate task-specific QA configuration shared by the four production lines."""

from dataclasses import replace
from pathlib import Path
import re

from .core import QAConfigError, _positive, _validate_profile
from .profiles import (
    MAIN_QA_PROFILE, CAROUSEL_QA_PROFILE, SKU_QA_PROFILE, DETAIL_QA_PROFILE, VISUAL, VISUAL_EXTENSIONS,
)


_BASES = {
    "MAIN": MAIN_QA_PROFILE, "CAROUSEL": CAROUSEL_QA_PROFILE,
    "SKU": SKU_QA_PROFILE, "DETAIL": DETAIL_QA_PROFILE,
}
_SLOT_PATTERNS = {
    "MAIN": r"MAIN-01", "CAROUSEL": r"CAR-0[1-4]",
    "SKU": r"SKU-(?:0[1-9]|[1-9][0-9]+)", "DETAIL": r"(?:M[0-9]{2}|LONG)",
}


def _require(condition, code, detail):
    if not condition:
        raise QAConfigError(f"{code}: {detail}")


def build_task_qa_profile(*, production_line, expected_slots, delivery_root, report_dir,
                          filename_pattern, expected_size=None, detail_height_range=None,
                          expected_width=None, min_pixels=None, min_dpi=None,
                          allowed_formats=("PNG",), required_visual_rules=(), detectors=None):
    """Build from the work order's planned geometry and output rules, never output pixels.

    A profile covers one geometry. Different DETAIL page/long-image geometries or
    different SKU identities require independent profiles/calls. Existing visual
    defaults remain; callers can add mandatory visual rules without weakening them.
    The result is a configuration, not a product review or release decision.
    """
    _require(type(production_line) is str and production_line in _BASES,
             "QA_LINE_INVALID", "Select MAIN, CAROUSEL, SKU or DETAIL")
    _require(type(expected_slots) in (tuple, list) and bool(expected_slots)
             and all(type(slot) is str and re.fullmatch(_SLOT_PATTERNS[production_line], slot)
                     for slot in expected_slots)
             and len(set(expected_slots)) == len(expected_slots),
             "QA_SLOTS_INVALID", "Unique ordered slots must belong to the production line")
    slots = tuple(expected_slots)
    _require(production_line != "SKU" or len(slots) == 1,
             "QA_SKU_PROFILE_SCOPE", "Use one profile per SKU slot and identity")
    _require(production_line != "DETAIL" or "LONG" not in slots or slots == ("LONG",),
             "QA_DETAIL_PROFILE_SCOPE", "The stitched image requires its own geometry")
    if expected_size is not None:
        _require(type(expected_size) in (tuple, list) and len(expected_size) == 2
                 and all(_positive(value) for value in expected_size)
                 and expected_width is None and detail_height_range is None,
                 "QA_GEOMETRY_INVALID", "Provide one explicit positive width/height pair")
        size = tuple(expected_size)
        width, min_height, max_height, ratio = None, None, None, size
        pixel_floor = size[0] * size[1]
    else:
        _require(production_line == "DETAIL" and _positive(expected_width)
                 and type(detail_height_range) in (tuple, list) and len(detail_height_range) == 2
                 and all(_positive(value) for value in detail_height_range)
                 and detail_height_range[0] <= detail_height_range[1],
                 "QA_GEOMETRY_INVALID", "DETAIL requires explicit width and two ordered height bounds")
        size, ratio = None, None
        width = expected_width
        min_height, max_height = detail_height_range
        pixel_floor = width * min_height
    _require(min_pixels is None or _positive(min_pixels), "QA_RESOLUTION_INVALID", "Positive pixel floor required")
    _require(type(filename_pattern) is str and bool(filename_pattern.strip()),
             "QA_FILENAME_RULE_REQUIRED", "Use a declared filename pattern")
    try:
        re.compile(filename_pattern)
        source, reports = Path(delivery_root), Path(report_dir)
    except (TypeError, ValueError, re.error) as exc:
        raise QAConfigError("QA_PATH_OR_FILENAME_INVALID: Invalid path or filename pattern") from exc
    _require(source.is_absolute() and reports.is_absolute() and source.resolve() != reports.resolve(),
             "QA_PATH_INVALID", "Explicit absolute image and separate report directories required")
    _require(type(allowed_formats) in (tuple, list) and bool(allowed_formats)
             and all(type(value) is str and value in {"PNG", "JPEG"} for value in allowed_formats),
             "QA_FORMAT_INVALID", "Declare supported image formats")
    _require(type(required_visual_rules) in (tuple, list) and
             all(type(rule) is str and rule in VISUAL + VISUAL_EXTENSIONS for rule in required_visual_rules),
             "QA_VISUAL_RULE_INVALID", "Only existing visual QA rules can be made mandatory")
    modes = {rule: "required" for rule in required_visual_rules}
    if min_dpi is not None:
        modes["dpi"] = "required"
    if ratio is not None:
        modes["aspect"] = "required"
    profile = replace(_BASES[production_line], expected_slots=slots,
                      expected_size=size, expected_width=width, min_height=min_height,
                      max_height=max_height, aspect_ratio=ratio,
                      min_pixels=pixel_floor if min_pixels is None else min_pixels,
                      min_dpi=min_dpi, allowed_formats=tuple(allowed_formats),
                      filename_pattern=filename_pattern, delivery_root=str(source.resolve()),
                      report_dir=str(reports.resolve()), modes=modes,
                      detectors={} if detectors is None else detectors)
    _validate_profile(profile)
    return profile
