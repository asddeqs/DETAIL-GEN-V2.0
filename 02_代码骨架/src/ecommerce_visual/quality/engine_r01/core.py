"""Configurable technical QA and bound detector boundary; never authorizes release."""
from copy import deepcopy
from fractions import Fraction
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import tempfile
import uuid
import warnings

from PIL import Image, ImageFile
from . import VERSION
from .legacy_image_details import _image_details
from .profiles import QAProfile, TECHNICAL, VISUAL, VISUAL_EXTENSIONS, PRODUCT_RULES, RULES, MODES, CRITICAL

STATUSES = frozenset({"PASS", "WARNING", "FAIL", "BLOCKED", "NOT_CHECKED"})


class QAConfigError(ValueError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha(value):
    return hashlib.sha256(value).hexdigest()


def _valid_sha(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _positive(value):
    return type(value) is int and value > 0


def _validate_profile(p):
    if not isinstance(p, QAProfile) or p.production_line not in {"MAIN", "CAROUSEL", "SKU", "DETAIL"}:
        raise QAConfigError("QAProfile and explicit production line required")
    if not p.name or not p.allowed_formats or not set(p.allowed_formats) <= {"PNG", "JPEG"}:
        raise QAConfigError("Current reused decoder supports PNG/JPEG only")
    if set(p.modes) - set(RULES) or set(p.detectors) - set(VISUAL + VISUAL_EXTENSIONS):
        raise QAConfigError("Unknown rule or detector")
    modes = p.rule_modes()
    if any(x not in MODES for x in modes.values()) or any(modes[x] not in {"required", "blocking"} for x in CRITICAL):
        raise QAConfigError("Invalid modes or downgraded identity/integrity/binding/persistence")
    if not _positive(p.max_file_bytes) or not _positive(p.max_decode_pixels):
        raise QAConfigError("Positive processing limits required")
    if type(p.ratio_tolerance) not in (int, float) or not math.isfinite(p.ratio_tolerance) or p.ratio_tolerance < 0:
        raise QAConfigError("Invalid ratio tolerance")
    if p.expected_size is not None and (len(p.expected_size) != 2 or not all(_positive(x) for x in p.expected_size)):
        raise QAConfigError("Expected size must contain two positive integers")
    if p.aspect_ratio is not None and (len(p.aspect_ratio) != 2 or not all(_positive(x) for x in p.aspect_ratio)):
        raise QAConfigError("Aspect ratio must contain two positive integers")
    for value in (p.expected_width, p.min_height, p.max_height, p.min_pixels):
        if value is not None and not _positive(value): raise QAConfigError("Invalid dimension/resolution requirement")
    if p.min_height is not None and p.max_height is not None and p.min_height > p.max_height:
        raise QAConfigError("Inverted height bounds")
    if p.min_dpi is not None and (type(p.min_dpi) not in (int, float) or not math.isfinite(p.min_dpi) or p.min_dpi <= 0):
        raise QAConfigError("Invalid DPI requirement")
    if any(type(x) is not str or not x.strip() for x in p.expected_slots) or len(set(p.expected_slots)) != len(p.expected_slots):
        raise QAConfigError("Slots must be explicit, nonempty strings without duplicates")
    if p.filename_pattern is not None:
        try: re.compile(p.filename_pattern)
        except re.error as exc: raise QAConfigError("Invalid filename pattern") from exc
    for detector in p.detectors.values():
        desc = detector.descriptor
        if not isinstance(desc, dict) or not all(type(desc.get(x)) is str and desc[x] for x in ("id", "version")) or not _valid_sha(desc.get("code_sha256")):
            raise QAConfigError("Detector needs id/version/code_sha256 provenance")
    canonical(p.descriptor())


def _read(path, max_bytes):
    try:
        with Path(path).open("rb") as stream:
            before = os.fstat(stream.fileno())
            if before.st_size > max_bytes: return None, "FILE_TOO_LARGE", before.st_size
            raw = stream.read(max_bytes + 1); after = os.fstat(stream.fileno())
        if len(raw) > max_bytes: return None, "FILE_TOO_LARGE", len(raw)
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
            return None, "INPUT_CHANGED_DURING_READ", len(raw)
        return raw, None, len(raw)
    except FileNotFoundError: return None, "FILE_MISSING", None
    except (OSError, ValueError, TypeError) as exc: return None, "READ_ERROR:" + type(exc).__name__, None


def _snapshot(asset, p):
    path = asset.get("image_path")
    raw, error, length = _read(path, p.max_file_bytes)
    try:
        resolved = str(Path(path).resolve()) if isinstance(path, str) and path else None
    except (OSError, ValueError):
        resolved = None
    snap = {"asset_id": asset.get("asset_id"), "slot_id": asset.get("slot_id"),
            "product_id": asset.get("product_id"), "sku_id": asset.get("sku_id"),
            "image_path": resolved,
            "input_sha256": sha(raw) if raw is not None else None, "bytes": length,
            "format": None, "size": None, "dpi": None, "integrity": False,
            "read_error": error, "decode_error": None, "raw": raw}
    if raw is None: return snap
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as image:
                snap["format"] = image.format; snap["size"] = list(image.size); snap["dpi"] = image.info.get("dpi")
        if snap["size"][0] * snap["size"][1] > p.max_decode_pixels:
            snap["decode_error"] = "PIXEL_LIMIT"; return snap
        if ImageFile.LOAD_TRUNCATED_IMAGES:
            snap["decode_error"] = "DECODER_ENVIRONMENT"; return snap
        size, mime = _image_details(raw)  # Verbatim reused MAIN-GEN pure detector.
        snap["size"] = list(size); snap["integrity"] = True
    except Exception as exc:
        snap["decode_error"] = type(exc).__name__ + ": " + str(exc)
    return snap


def _facts(ctx):
    facts = ctx.get("facts")
    if not isinstance(facts, dict) or not isinstance(facts.get("record"), dict): return False
    if not all(type(facts.get(x)) is str and facts[x] for x in ("source_ref", "record_sha256", "approval_ref")): return False
    if not _valid_sha(facts["record_sha256"]) or sha(canonical(facts["record"])) != facts["record_sha256"]: return False
    if facts["record"].get("product_id") != ctx.get("product_id"): return False
    if ctx.get("production_line") == "SKU":
        skus = facts["record"].get("sku_ids")
        if not isinstance(skus, list) or ctx.get("sku_id") not in skus: return False
    return True  # Consistent caller-supplied provenance only; not independent approval authentication.


def _result(rule, state, code, reason, p, snap=None, evidence=None):
    mode = p.rule_modes()[rule]
    if state == "FAIL":
        if mode in {"optional", "warning"}: state = "WARNING"
        elif mode == "blocking": state = "BLOCKED"
    elif state in {"BLOCKED", "NOT_CHECKED"}:
        state = "BLOCKED" if mode in {"required", "blocking"} else "NOT_CHECKED"
    return {"rule_id": rule, "mode": mode, "status": state, "code": code, "reason": reason,
            "asset_id": snap.get("asset_id") if snap else None,
            "slot_id": snap.get("slot_id") if snap else None,
            "input_sha256": snap.get("input_sha256") if snap else None,
            "evidence": evidence or {}}


def _technical(rule, ctx, asset, s, p):
    def verdict(ok, code, reason, evidence=None):
        return _result(rule, "PASS" if ok else "FAIL", "OK" if ok else code, reason, p, s, evidence)
    def missing(code, reason): return _result(rule, "BLOCKED", code, reason, p, s)
    if rule == "identity":
        if not all(type(ctx.get(k)) is str and ctx[k].strip() for k in ("task_id", "product_id", "production_line")):
            return missing("IDENTITY_MISSING", "Explicit task/product/production line required")
        if not all(type(asset.get(k)) is str and asset[k].strip() for k in ("asset_id", "slot_id", "product_id")):
            return missing("ASSET_IDENTITY_MISSING", "Explicit asset/slot/product required")
        ok = ctx["production_line"] == p.production_line and asset["product_id"] == ctx["product_id"]
        if ctx.get("slot_id") is not None: ok = ok and asset["slot_id"] == ctx["slot_id"]
        if ctx["production_line"] == "SKU":
            if not ctx.get("sku_id"): return missing("SKU_IDENTITY_MISSING", "SKU must be explicit")
            ok = ok and asset.get("sku_id") == ctx["sku_id"]
        elif asset.get("sku_id") is not None or ctx.get("sku_id") is not None: ok = False
        return verdict(ok, "IDENTITY_MISMATCH", "Correlation only; not product fact or usage approval")
    if rule == "exists": return verdict(s["raw"] is not None, s["read_error"] or "FILE_UNAVAILABLE", "Readable bounded regular image input required")
    if rule == "sha256":
        if s["input_sha256"] is None: return missing("SHA_UNAVAILABLE", "Input bytes unavailable")
        expected = asset.get("expected_sha256")
        if not _valid_sha(expected): return missing("EXPECTED_SHA_REQUIRED", "Caller must supply the task-bound input SHA256")
        return verdict(s["input_sha256"] == expected, "SHA_MISMATCH", "Actual bytes compared with expected SHA", {"expected": expected, "actual": s["input_sha256"]})
    if rule == "format":
        if s["format"] is None: return missing("FORMAT_UNAVAILABLE", "Cannot inspect format")
        extension = Path(s["image_path"]).suffix.lower()
        extensions = {"PNG": {".png"}, "JPEG": {".jpg", ".jpeg"}}
        return verdict(s["format"] in p.allowed_formats and extension in extensions.get(s["format"], set()), "FORMAT_MISMATCH", "Actual format and filename extension checked", {"actual": s["format"]})
    if rule == "integrity":
        if s["raw"] is None: return missing(s["read_error"], "Cannot decode unavailable bytes")
        if s["decode_error"] in {"DECODER_ENVIRONMENT", "PIXEL_LIMIT"}: return missing(s["decode_error"], "Strict decoder prerequisites not met")
        return verdict(s["integrity"], "DECODE_FAILED", s["decode_error"] or "verify + full decode + frame/orientation/end-marker checks")
    if rule == "filename":
        if not p.filename_pattern: return missing("NAMING_RULE_REQUIRED", "Task-specific filename pattern missing")
        return verdict(bool(s["image_path"]) and re.fullmatch(p.filename_pattern, Path(s["image_path"]).name) is not None,
                       "FILENAME_MISMATCH", "Task-configured basename pattern")
    if rule == "directory":
        if not p.delivery_root: return missing("DELIVERY_ROOT_REQUIRED", "Task-specific delivery root missing")
        if not s["image_path"]: return missing("PATH_REQUIRED", "Image path unavailable")
        return verdict(Path(s["image_path"]).is_relative_to(Path(p.delivery_root).resolve()), "DIRECTORY_MISMATCH", "Resolved containment only; not asset-use permission")
    if not s["integrity"]: return missing("DECODE_PREREQUISITE", "Geometry/pixel checks require complete decode")
    width, height = s["size"]
    if rule == "dimensions":
        if p.expected_size is not None: ok = (width, height) == tuple(p.expected_size)
        elif p.production_line == "DETAIL" and p.expected_width is not None and p.min_height is not None and p.max_height is not None:
            ok = width == p.expected_width and p.min_height <= height <= p.max_height
        else: return missing("DIMENSION_RULE_REQUIRED", "Exact size, or DETAIL width and height bounds, must be configured")
        return verdict(ok, "DIMENSION_MISMATCH", "Task-specific pixel dimensions", {"actual": [width, height]})
    if rule == "aspect":
        ratio = p.aspect_ratio or p.expected_size
        if ratio is None: return missing("RATIO_NOT_CONFIGURED", "No fixed ratio configured; DETAIL may explicitly leave it optional")
        return verdict(abs(Fraction(width, height) - Fraction(*ratio)) <= p.ratio_tolerance,
                       "ASPECT_MISMATCH", "Configured ratio and tolerance")
    if rule == "resolution":
        if p.min_pixels is None: return missing("RESOLUTION_RULE_REQUIRED", "Explicit minimum pixel count required")
        return verdict(width * height >= p.min_pixels, "RESOLUTION_TOO_LOW", "Pixel count, distinct from optional DPI metadata", {"pixels": width * height})
    if rule == "dpi":
        if p.min_dpi is None: return missing("DPI_NOT_CONFIGURED", "No DPI rule configured")
        if not s["dpi"]: return missing("DPI_METADATA_MISSING", "DPI not inferred from pixels")
        return verdict(min(s["dpi"]) >= p.min_dpi, "DPI_TOO_LOW", "Declared DPI metadata only")
    if rule == "declared_region_bounds":
        if not p.regions: return missing("REGIONS_NOT_CONFIGURED", "No declared layout boxes")
        ok = all(isinstance(v, (list, tuple)) and len(v) == 4 and all(type(x) is int for x in v)
                 and 0 <= v[0] < v[2] <= width and 0 <= v[1] < v[3] <= height for v in p.regions.values())
        return verdict(ok, "REGION_OUT_OF_BOUNDS", "Declared box geometry only; actual logo/text localization is separate", dict(p.regions))
    raise QAConfigError("Unexpected technical rule")


def _visual(rule, ctx, snap, p, binding):
    detector = p.detectors.get(rule)
    if detector is None: return _result(rule, "NOT_CHECKED", "NOT_IMPLEMENTED", "No actual detector registered", p, snap)
    if not snap["integrity"]: return _result(rule, "BLOCKED", "DECODE_PREREQUISITE", "Detector input unavailable", p, snap)
    if (_technical("identity", ctx, snap, snap, p)["status"] != "PASS"
            or snap["slot_id"] not in p.expected_slots):
        return _result(rule, "BLOCKED", "IDENTITY_PREREQUISITE", "Detector cannot assess cross-bound task/product/slot/SKU", p, snap)
    if rule in PRODUCT_RULES and not _facts(ctx):
        return _result(rule, "BLOCKED", "FORMAL_FACTS_REQUIRED", "Referenced product facts and owner-confirmation reference required; vision cannot supply missing facts", p, snap)
    public = {k: deepcopy(v) for k, v in snap.items() if k != "raw"}; public["image_bytes"] = snap["raw"]
    try:
        result = detector.check(rule, deepcopy(public), deepcopy(ctx), deepcopy(binding))
        keys = ("input_sha256", "asset_id", "slot_id")
        if not isinstance(result, dict) or result.get("status") not in STATUSES or not result.get("reason") or not result.get("code"):
            raise ValueError("Detector result contract")
        if any(result.get(k) != snap[k] for k in keys) or any(result.get(k) != binding[k] for k in ("context_sha256", "profile_sha256")):
            raise ValueError("Detector receipt binding")
        if not isinstance(result["code"], str) or not isinstance(result["reason"], str):
            raise ValueError("Detector reason/code must be strings")
        canonical(result)  # Non-serializable evidence is a detector failure, never a late report crash.
        return _result(rule, result["status"], result["code"], result["reason"], p, snap, deepcopy(result.get("evidence")))
    except Exception as exc:
        return _result(rule, "BLOCKED", "DETECTOR_ERROR", type(exc).__name__ + ": " + str(exc), p, snap)


def _summary(rules):
    counts = {state: sum(x["status"] == state for x in rules) for state in STATUSES}
    overall = next((x for x in ("FAIL", "BLOCKED", "WARNING") if counts[x]), "PASS")
    if not rules or counts["PASS"] == 0 and counts["NOT_CHECKED"] and overall == "PASS": overall = "NOT_CHECKED"
    return {"pass_count": counts["PASS"], "warning_count": counts["WARNING"], "fail_count": counts["FAIL"],
            "blocked_count": counts["BLOCKED"], "not_checked_count": counts["NOT_CHECKED"], "overall_status": overall}


def _bindings(ctx, assets, profile, snapshots):
    return {"context_sha256": sha(canonical(ctx)), "profile_sha256": sha(canonical(profile.descriptor())),
            "images": [{"asset": a, "resolved_path": s["image_path"], "input_sha256": s["input_sha256"]} for a, s in zip(assets, snapshots)]}


def run_qa(task_context, image_assets, qa_profile):
    """Return persisted batch/per-asset QA; every PASS is scoped, never authorization."""
    _validate_profile(qa_profile); p = qa_profile
    if type(task_context) is not dict or type(image_assets) is not list or any(type(x) is not dict for x in image_assets):
        raise QAConfigError("Explicit context object and image asset list required")
    ctx, assets = deepcopy(task_context), deepcopy(image_assets)
    canonical(ctx); canonical(assets)
    snaps = [_snapshot(x, p) for x in assets]; bindings = _bindings(ctx, assets, p, snaps)
    detector_binding = {k: bindings[k] for k in ("context_sha256", "profile_sha256")}
    group = []
    for name in ("quantity", "sequence", "asset_uniqueness"):
        if not p.expected_slots:
            group.append(_result(name, "BLOCKED", "EXPECTED_SLOTS_REQUIRED", "Explicit expected ordered slots required", p)); continue
        ok = len(assets) == len(p.expected_slots) if name == "quantity" else (
            tuple(x.get("slot_id") for x in assets) == p.expected_slots if name == "sequence" else
            all(type(x.get("asset_id")) is str and x["asset_id"] for x in assets) and len({x["asset_id"] for x in assets}) == len(assets))
        group.append(_result(name, "PASS" if ok else "FAIL", "OK" if ok else name.upper() + "_MISMATCH", "Configured image-set contract", p))
    reports = []
    active_extensions = tuple(rule for rule in VISUAL_EXTENSIONS if rule in p.rule_modes())
    for asset, snap in zip(assets, snaps):
        rules = [_technical(rule, ctx, asset, snap, p) for rule in TECHNICAL if rule != "input_unchanged"]
        rules += [_technical(rule, ctx, asset, snap, p) for rule in ("dpi", "declared_region_bounds")]
        rules += [_visual(rule, ctx, snap, p, detector_binding) for rule in VISUAL]
        verified_input = all(row["status"] == "PASS" for row in rules if row["rule_id"] in ("identity", "sha256"))
        rules += [(_visual(rule, ctx, snap, p, detector_binding) if verified_input else
                   _result(rule, "BLOCKED", "VISUAL_INPUT_IDENTITY_REQUIRED", "Original image identity and SHA must pass", p, snap))
                  for rule in active_extensions]
        raw, error, _ = _read(snap["image_path"], p.max_file_bytes)
        same = raw is not None and sha(raw) == snap["input_sha256"]
        rules.append(_result("input_unchanged", "PASS" if same else "FAIL", "OK" if same else "INPUT_CHANGED", "Readback before report publication", p, snap))
        reports.append({"task_id": ctx.get("task_id"), "product_id": ctx.get("product_id"),
            "production_line": ctx.get("production_line"), "slot_id": snap["slot_id"], "asset_id": snap["asset_id"],
            "image_path": snap["image_path"], "input_sha256": snap["input_sha256"],
            "qa_profile": {"name": p.name, "sha256": bindings["profile_sha256"]},
            "rule_results": rules, **_summary(rules), "report_path": None})
    if sha(canonical(p.descriptor())) != bindings["profile_sha256"]:
        raise QAConfigError("QA profile changed during execution; no report published")
    report = {"qa_engine_version": VERSION, "task_id": ctx.get("task_id"), "product_id": ctx.get("product_id"),
        "production_line": ctx.get("production_line"), "slot_id": reports[0]["slot_id"] if len(reports) == 1 else ctx.get("slot_id"),
        "asset_id": reports[0]["asset_id"] if len(reports) == 1 else None,
        "image_path": reports[0]["image_path"] if len(reports) == 1 else None,
        "input_sha256": reports[0]["input_sha256"] if len(reports) == 1 else None,
        "qa_profile": {"name": p.name, "sha256": bindings["profile_sha256"], "configuration": p.descriptor()},
        "input_binding": bindings, "input_binding_sha256": sha(canonical(bindings)), "assets": reports,
        "rule_results": group, "report_path": None, "release_authorized": False, "usage_authorized": False,
        "scope": "configured checks only; NOT_CHECKED remains unverified"}
    target = Path(p.report_dir).resolve() / ("qa-" + uuid.uuid4().hex + ".json") if p.report_dir else None
    report["report_path"] = str(target) if target else None
    for item in reports: item["report_path"] = report["report_path"]
    group.append(_result("report_persistence", "PASS" if target else "BLOCKED", "OK" if target else "REPORT_DIR_REQUIRED", "Explicit independent QA report directory", p))
    def seal():
        report.update(_summary(group + [x for a in reports for x in a["rule_results"]]))
        report.pop("report_sha256", None); report["report_sha256"] = sha(canonical(report))
    seal()
    if target:
        temporary = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix="qa-", suffix=".tmp", dir=target.parent)
            with os.fdopen(fd, "wb") as stream: stream.write(canonical(report)); stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, target)
        except OSError as exc:
            report["report_path"] = None
            for item in reports: item["report_path"] = None
            group[-1] = _result("report_persistence", "BLOCKED", "REPORT_WRITE_FAILED", type(exc).__name__, p)
            seal()
        finally:
            if temporary and os.path.exists(temporary):
                try: os.unlink(temporary)
                except OSError: pass  # Failed publication remains BLOCKED, even if cleanup is denied.
    return json.loads(canonical(report))  # In-memory and persisted JSON have identical types.


def is_report_current(report, task_context, image_assets, qa_profile):
    """Integrity/freshness check, not reviewer authentication or publication approval."""
    try:
        _validate_profile(qa_profile)
        body = {k: v for k, v in report.items() if k != "report_sha256"}
        if sha(canonical(body)) != report["report_sha256"] or report["qa_engine_version"] != VERSION: return False
        snaps = []
        for asset in image_assets:
            path = asset.get("image_path"); raw, error, _ = _read(path, qa_profile.max_file_bytes)
            if raw is None: return False
            snaps.append({"image_path": str(Path(path).resolve()), "input_sha256": sha(raw)})
        binding = _bindings(task_context, image_assets, qa_profile, snaps)
        return binding == report["input_binding"] and sha(canonical(binding)) == report["input_binding_sha256"]
    except (KeyError, TypeError, ValueError, OSError): return False
