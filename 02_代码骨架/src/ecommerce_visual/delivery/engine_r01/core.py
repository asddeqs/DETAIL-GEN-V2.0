"""Prepare only reads. Commit requires explicit, plan-bound task authorization."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from string import Formatter
import uuid

from . import VERSION
from .profiles import DeliveryProfile
from .legacy_files import digest, relative_name, verify_tree
from .archive_tools import build_zip, verify_zip

LINES = {"MAIN", "CAROUSEL", "SKU", "DETAIL"}
STATES = {"PASS", "WARNING", "FAIL", "BLOCKED", "NOT_CHECKED"}
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


class DeliveryError(ValueError):
    def __init__(self, code, reason):
        self.code = code
        super().__init__(reason)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def hash_value(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _need(ok, code, reason):
    if not ok:
        raise DeliveryError(code, reason)


def _sha(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


def _leaf(value):
    _need(type(value) is str and 0 < len(value) <= 220, "UNSAFE_NAME", "Nonempty bounded filename/component required")
    relative_name(value)
    _need("/" not in value and not re.search(r'[<>:"|?*\x00-\x1f]', value)
          and not value.endswith((".", " ")) and value.split(".")[0].upper() not in RESERVED,
          "UNSAFE_NAME", "Nonportable name or reserved device name")
    return value


def _absolute(value):
    _need(type(value) is str and Path(value).is_absolute(), "ABSOLUTE_PATH_REQUIRED", "Device configuration must supply an absolute path")
    return Path(os.path.abspath(value))


def _guard(path):
    """Reject links/reparse points before resolution can hide junctions."""
    path = _absolute(str(path))
    for item in [*reversed(path.parents), path]:
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        _need(not stat.S_ISLNK(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 1024),
              "LINK_OR_REPARSE_REJECTED", "Symlinks and junction/reparse paths are not accepted")
    return path


def _contained(root, relative):
    relative_name(relative)
    base = _guard(_absolute(root))
    target = _guard(base / relative)
    _need(target.is_relative_to(base), "PATH_ESCAPE", "Destination escaped configured root")
    return target


def _read(path, limit):
    path = _guard(_absolute(str(path)))
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        _need(stat.S_ISREG(before.st_mode), "NOT_REGULAR_FILE", "Only regular source files allowed")
        _need(before.st_size <= limit, "FILE_LIMIT", "File exceeds configured byte limit")
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    _need(len(raw) <= limit, "FILE_LIMIT", "File grew beyond configured byte limit")
    _need((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) ==
          (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns),
          "SOURCE_CHANGED_DURING_READ", "Source changed during read")
    return raw


def _profile(p):
    _need(isinstance(p, DeliveryProfile), "PROFILE_REQUIRED", "Explicit DeliveryProfile required")
    d = json.loads(canonical(p.descriptor()))
    _guard(_absolute(d["delivery_root"]))
    _need(isinstance(d["input_roots"], list) and bool(d["input_roots"]), "INPUT_ROOT_REQUIRED", "Explicit allowed source roots required")
    for root in d["input_roots"]:
        _guard(_absolute(root))
    for key in ("max_file_bytes", "max_total_bytes", "max_metadata_bytes", "max_files"):
        _need(type(d[key]) is int and d[key] > 0, "INVALID_LIMIT", "Positive processing limits required")
    _need(type(d["allow_warnings"]) is bool and type(d["sequence_directories"]) is bool, "INVALID_POLICY", "Explicit boolean policy required")
    _need(set(d["naming_templates"]) == LINES and set(d["required_qa_rules"]) == LINES and set(d["line_directories"]) == LINES,
          "LINE_CONFIGURATION", "Each production line needs independent configuration")
    fields = {"product_id", "production_line", "task_id", "slot_id", "sku_id", "sequence", "version", "extension"}
    for template in d["naming_templates"].values():
        parsed = list(Formatter().parse(template))
        actual = {field for _, field, _, _ in parsed if field is not None}
        _need(actual == fields and all(not conversion and "{" not in (fmt or "") and "}" not in (fmt or "") for _, _, fmt, conversion in parsed),
              "NAMING_TEMPLATE", "Template must use exactly eight declared fields without traversal/conversion")
    folders = [_leaf(x) for x in d["line_directories"].values()]
    _need(len({x.casefold() for x in folders} | {"qa", "manifest", "report"}) == 7,
          "DIRECTORY_COLLISION", "Line directories must be distinct from QA/MANIFEST/REPORT")
    for rules in d["required_qa_rules"].values():
        _need(isinstance(rules, list) and len(rules) == len(set(rules)) and all(type(x) is str and x for x in rules)
              and {"identity", "sha256", "integrity", "input_unchanged"} <= set(rules),
              "QA_COVERAGE_POLICY", "Identity/integrity/SHA checks cannot be omitted")
    _need(isinstance(d["accepted_qa_versions"], list) and d["accepted_qa_versions"], "QA_VERSION_POLICY", "Accepted QA versions required")
    for key in ("image_extensions", "document_extensions"):
        _need(bool(d[key]) and all(type(x) is str and re.fullmatch(r"\.[a-z0-9]+", x) for x in d[key]),
              "EXTENSION_POLICY", "Explicit safe extensions required")
    return d


def _rule_status(rules, allow_warnings):
    _need(isinstance(rules, list) and rules, "QA_RULES_MISSING", "Actual QA rule results required")
    _need(len({r["rule_id"] for r in rules}) == len(rules), "QA_RULE_DUPLICATE", "Duplicate rule results rejected")
    for rule in rules:
        _need(rule["status"] in STATES and rule.get("reason") and rule.get("code"), "QA_RULE_FORMAT", "Rule status/reason/code required")
        _need(rule["status"] not in {"FAIL", "BLOCKED"}, "QA_REJECTED", "QA FAIL/BLOCKED cannot enter a committed package")
        if rule.get("mode") in {"required", "blocking"}:
            _need(rule["status"] == "PASS" or allow_warnings and rule["status"] == "WARNING",
                  "QA_REQUIRED_UNCHECKED", "Mandatory checks must actually run")


def _check_counts(report, rules):
    counts = {s: sum(r["status"] == s for r in rules) for s in STATES}
    for state in STATES:
        _need(report[state.lower() + "_count"] == counts[state], "QA_COUNTS_MISMATCH", "QA counts do not describe actual rules")
    expected = next((s for s in ("FAIL", "BLOCKED", "WARNING") if counts[s]), "PASS")
    if not counts["PASS"] and counts["NOT_CHECKED"] and expected == "PASS":
        expected = "NOT_CHECKED"
    _need(report["overall_status"] == expected, "QA_SUMMARY_MISMATCH", "QA overall status contradicts rules")


def _qa(ctx, assets, reports, p):
    images = {a["asset_id"]: a for a in assets if a["role"] == "IMAGE"}
    _need(isinstance(reports, list), "QA_RESULTS_REQUIRED", "Supply original QA JSON results, never filenames alone")
    pins = ctx.get("qa_bindings")
    _need(isinstance(pins, dict) and len(pins) == len(reports), "QA_PINS_REQUIRED", "Task must pin exact QA reports, contexts, and profiles")
    covered, summaries, warnings = set(), [], []
    for report in reports:
        checksum = report["report_sha256"]
        _need(_sha(checksum) and hash_value({k: v for k, v in report.items() if k != "report_sha256"}) == checksum,
              "QA_REPORT_SHA", "QA report checksum changed")
        _need(checksum in pins and report["qa_engine_version"] in p["accepted_qa_versions"], "QA_VERSION_OR_PIN", "Unpinned or unsupported QA version")
        pin, binding = pins[checksum], report["input_binding"]
        qctx = pin["context"]
        for key in ("task_id", "product_id", "production_line"):
            _need(report[key] == ctx[key] == qctx[key], "QA_IDENTITY", "QA belongs to another task/product/line")
        _need(hash_value(binding) == report["input_binding_sha256"] and hash_value(qctx) == binding["context_sha256"],
              "QA_CONTEXT_SHA", "QA context or image binding changed")
        _need(pin["profile_sha256"] == binding["profile_sha256"] == report["qa_profile"]["sha256"] == hash_value(report["qa_profile"]["configuration"]),
              "QA_PROFILE_SHA", "QA profile differs from task selection")
        _need(report["overall_status"] == "PASS" or p["allow_warnings"] and report["overall_status"] == "WARNING",
              "QA_STATUS", "QA state is not permitted for delivery")
        _rule_status(report["rule_results"], p["allow_warnings"])
        bound = binding["images"]
        _need(len(bound) == len(report["assets"]) and bound, "QA_ASSET_LIST", "QA must bind every reported image")
        all_rules = list(report["rule_results"])
        for result, source in zip(report["assets"], bound):
            aid = result["asset_id"]
            _need(aid in images and aid not in covered, "QA_EXTRA_OR_DUPLICATE", "Unexpected or duplicate QA assets")
            a, original = images[aid], source["asset"]
            covered.add(aid)
            for key in ("task_id", "product_id", "production_line"):
                _need(result[key] == ctx[key], "QA_ASSET_IDENTITY", "Per-image QA identity mismatched")
            _need(original["asset_id"] == aid and original["product_id"] == a["product_id"] and original["slot_id"] == a["slot_id"] == result["slot_id"],
                  "QA_SLOT_BINDING", "Image/slot/product QA cross-binding")
            _need(original.get("sku_id") == a["sku_id"] and (ctx["production_line"] != "SKU" or qctx.get("sku_id") == a["sku_id"]),
                  "QA_SKU_BINDING", "QA SKU mismatch")
            _need(result["input_sha256"] == source["input_sha256"] == original["expected_sha256"] == a["expected_sha256"],
                  "QA_IMAGE_SHA", "Image bytes no longer match QA")
            for name in (result["image_path"], source["resolved_path"], original["image_path"]):
                _need(_absolute(name) == _absolute(a["source_path"]), "QA_PATH_BINDING", "QA path differs from source")
            rules = result["rule_results"]
            _rule_status(rules, p["allow_warnings"])
            _check_counts(result, rules)
            lookup = {r["rule_id"]: r for r in rules}
            for key in p["required_qa_rules"][ctx["production_line"]]:
                _need(key in lookup and (lookup[key]["status"] == "PASS" or p["allow_warnings"] and lookup[key]["status"] == "WARNING"),
                      "QA_COVERAGE_MISSING", "Necessary QA check missing or not performed: " + key)
            for rule in rules:
                _need(rule.get("asset_id") == aid and rule.get("slot_id") == a["slot_id"] and rule.get("input_sha256") == a["expected_sha256"],
                      "QA_RULE_BINDING", "Per-rule image binding differs")
            all_rules.extend(rules)
        _check_counts(report, all_rules)
        warnings.extend({"code": r["code"], "reason": r["reason"], "asset_id": r.get("asset_id"), "qa_report_sha256": checksum}
                        for r in all_rules if r["status"] == "WARNING")
        summaries.append({"report_sha256": checksum, "overall_status": report["overall_status"],
                          "not_checked_count": report["not_checked_count"], "assets": [x["asset_id"] for x in report["assets"]]})
    _need(covered == set(images), "QA_IMAGE_MISSING", "Every image needs its exact QA binding")
    return summaries, warnings


def _build(ctx, assets, qa, profile):
    p = _profile(profile)
    _need(type(ctx) is dict and type(assets) is list and bool(assets), "INPUT_CONTRACT", "Task object and nonempty ordered assets required")
    _need(len(canonical({"context": ctx, "assets": assets, "qa": qa, "profile": p})) <= p["max_metadata_bytes"],
          "METADATA_LIMIT", "Metadata exceeds configured bound")
    for key in ("task_id", "product_id", "delivery_version"):
        _leaf(ctx[key])
    _need(ctx["product_id"].casefold() not in {".attempts", ".claims"}, "RESERVED_NAMESPACE", "Product cannot use engine control directories")
    line = ctx["production_line"]
    _need(line in LINES, "PRODUCTION_LINE", "Unsupported line")
    skus = ctx.get("sku_ids", [])
    _need(isinstance(skus, list) and all(type(x) is str for x in skus) and len(skus) == len({x.casefold() for x in skus}),
          "SKU_CONFIGURATION", "Portable, case-distinct SKU list required")
    for sku in skus:
        _leaf(sku)
    _need(bool(skus) if line == "SKU" else not skus, "SKU_CONFIGURATION", "Only SKU delivery uses the SKU list")
    expected = ctx["expected_assets"]
    _need(isinstance(expected, list) and 0 < len(expected) == len(assets) <= p["max_files"], "FILE_COUNT", "Exact approved asset count required")
    fields = {"asset_id", "slot_id", "sku_id", "sequence", "role", "extension", "expected_sha256"}
    records, enriched = [], []
    ids, sources, hashes, targets, positions, slots = set(), set(), set(), set(), set(), set()
    total = 0
    for item, spec in zip(assets, expected):
        _need(set(spec) == fields, "EXPECTED_ASSET_CONTRACT", "Expected record must declare exactly seven contract fields")
        for key in ("asset_id", "slot_id"):
            _leaf(spec[key])
        _need(spec["role"] in {"IMAGE", "DOCUMENT"} and type(spec["sequence"]) is int and spec["sequence"] > 0,
              "ASSET_ORDER", "Positive sequence and explicit role required")
        _need(all(item.get(k) == spec[k] for k in ("asset_id", "slot_id", "sku_id", "sequence", "role")),
              "ASSET_ORDER_OR_SCOPE", "Asset list differs from approved order/slot/SKU")
        _need(all(item.get(k) == ctx[k] for k in ("task_id", "product_id", "production_line")),
              "ASSET_IDENTITY", "Cross-product/task/line mix rejected")
        sku, ext = spec["sku_id"], spec["extension"]
        _need(sku in skus if line == "SKU" else sku is None, "SKU_MISMATCH", "SKU is outside the approved task")
        _need(ext in p["image_extensions" if spec["role"] == "IMAGE" else "document_extensions"],
              "EXTENSION_REJECTED", "Extension not approved for asset role")
        _need(_sha(spec["expected_sha256"]), "EXPECTED_SHA", "Preapproved raw-byte SHA required")
        source = _guard(_absolute(item["source_path"]))
        _need(any(source.is_relative_to(_guard(_absolute(base))) for base in p["input_roots"]),
              "INPUT_PATH_ESCAPE", "Source outside device-approved input roots")
        _need(source.suffix.lower() == ext, "SOURCE_EXTENSION", "Source extension differs from task contract")
        raw = _read(source, p["max_file_bytes"])
        actual = hashlib.sha256(raw).hexdigest()
        total += len(raw)
        _need(actual == spec["expected_sha256"], "SOURCE_SHA_MISMATCH", "Source changed from task-bound SHA")
        _need(spec["asset_id"] not in ids and source not in sources and actual not in hashes,
              "DUPLICATE_FILE", "Duplicate asset, source path, or byte content")
        position = (sku, spec["role"], spec["sequence"])
        _need(position not in positions, "DUPLICATE_SEQUENCE", "Sequence collides within SKU/role")
        slot_key = (sku, spec["role"], spec["slot_id"].casefold())
        _need(slot_key not in slots, "DUPLICATE_SLOT", "Slot collides within SKU/role")
        ids.add(spec["asset_id"])
        sources.add(source)
        hashes.add(actual)
        positions.add(position)
        slots.add(slot_key)
        if spec["role"] == "DOCUMENT":
            grant = ctx.get("document_approvals", {}).get(spec["asset_id"], {})
            _need(grant.get("sha256") == actual and all(type(grant.get(k)) is str and grant[k].strip() for k in ("source_ref", "approval_ref")),
                  "DOCUMENT_NOT_APPROVED", "Documents need explicit SHA/source/approval references")
        values = {key: ctx[key] for key in ("task_id", "product_id", "production_line")}
        values.update(slot_id=spec["slot_id"], sku_id=sku or "NO-SKU", sequence=spec["sequence"],
                      version=ctx["delivery_version"], extension=ext)
        filename = _leaf(p["naming_templates"][line].format(**values))
        _need(Path(filename).suffix.lower() == ext, "DESTINATION_EXTENSION", "Template must retain approved extension")
        components = [p["line_directories"][line]] + ([sku] if sku else [])
        if p["sequence_directories"]:
            components.append(f'{spec["sequence"]:03d}')
        target = relative_name("/".join(components + [filename]))
        _need(target.casefold() not in targets, "TARGET_COLLISION", "Naming template produced duplicate paths")
        targets.add(target.casefold())
        records.append({"path": target, "sha256": actual, "bytes": len(raw),
                        **{k: spec[k] for k in ("asset_id", "slot_id", "sku_id", "sequence", "role")},
                        "source_path": str(source)})
        enriched.append({**item, "expected_sha256": actual, "source_path": str(source)})
    _need(total <= p["max_total_bytes"], "TOTAL_BYTE_LIMIT", "Task exceeds total source byte limit")
    image_order = [(skus.index(a["sku_id"]) if skus else 0, a["sequence"]) for a in assets if a["role"] == "IMAGE"]
    _need(image_order == sorted(image_order), "SEQUENCE_ORDER", "Images must follow SKU order then ascending sequence")
    if line == "SKU":
        _need({a["sku_id"] for a in assets if a["role"] == "IMAGE"} == set(skus), "SKU_IMAGE_MISSING", "Every approved SKU needs an image")
    summary, warnings = _qa(ctx, enriched, qa, p)
    relative = "/".join(ctx[k] for k in ("product_id", "task_id", "delivery_version"))
    destination = _contained(p["delivery_root"], relative)
    _need(not any(source == destination or source.is_relative_to(destination) for source in sources),
          "SOURCE_DESTINATION_OVERLAP", "Source cannot be inside this delivery destination")
    _need(not destination.exists(), "HISTORY_EXISTS", "Delivery version already exists; choose a new version")
    claim = _contained(p["delivery_root"], ".claims/" + hash_value([ctx[k].casefold() for k in ("product_id", "task_id", "delivery_version")]))
    _need(not claim.exists(), "VERSION_RESERVED", "Version has an unresolved or completed attempt; never reuse it automatically")
    return records, summary, warnings, str(destination), p


def _base(ctx):
    safe = ctx if isinstance(ctx, dict) else {}
    return {"engine_version": VERSION, "delivery_id": "DLV-" + uuid.uuid4().hex,
            **{k: safe.get(k) if type(safe.get(k)) is str else None for k in ("task_id", "product_id", "production_line", "delivery_version")},
            "sku_id": safe.get("sku_ids") if isinstance(safe.get("sku_ids"), list) and all(type(x) is str for x in safe["sku_ids"]) else [],
            "file_count": 0, "file_list": [], "sha256_manifest": {}, "qa_summary": [],
            "zip_path": None, "zip_sha256": None, "created_at": datetime.now(timezone.utc).isoformat(),
            "delivery_status": "BLOCKED", "errors": [], "warnings": [], "publication_authorized": False,
            "authorization": None, "inputs": None}


def prepare_delivery(task_context, assets, qa_results, delivery_profile):
    """Pure filesystem reads; returns a pinned plan and never calls commit."""
    plan = _base(task_context)
    try:
        ctx, items, qa = json.loads(canonical([task_context, assets, qa_results]))
        records, summary, warnings, target, profile = _build(ctx, items, qa, delivery_profile)
        plan.update(file_list=records, file_count=len(records), sha256_manifest={r["path"]: r["sha256"] for r in records},
                    qa_summary=summary, warnings=warnings, target_directory=target, delivery_status="PREPARED",
                    inputs={"context": ctx, "assets": items, "qa_results": qa, "profile": profile})
    except Exception as exc:
        plan["errors"].append({"code": getattr(exc, "code", type(exc).__name__), "reason": str(exc)})
    plan["plan_sha256"] = hash_value({k: v for k, v in plan.items() if k not in {"plan_sha256", "authorization"}})
    return plan


def _authorize(plan):
    _need(plan.get("engine_version") == VERSION and plan.get("delivery_status") == "PREPARED",
          "NOT_PREPARED", "Only this version's PREPARED plan can commit")
    _need(_sha(plan.get("plan_sha256")) and hash_value({k: v for k, v in plan.items() if k not in {"plan_sha256", "authorization"}}) == plan["plan_sha256"],
          "PLAN_CHANGED", "Prepared plan was modified")
    _need(re.fullmatch(r"DLV-[0-9a-f]{32}", plan["delivery_id"]) is not None, "DELIVERY_ID", "Invalid delivery identifier")
    grant = plan.get("authorization")
    _need(isinstance(grant, dict), "AUTHORIZATION_REQUIRED", "No explicit authorization; no files will be written")
    _need(grant.get("action") == "COMMIT_DELIVERY" and grant.get("authority_kind") == "EXPLICIT_TASK_APPROVAL",
          "AUTHORIZATION_SCOPE", "Explicit commit approval required")
    for key in ("delivery_id", "task_id", "product_id", "production_line", "delivery_version", "plan_sha256"):
        _need(grant.get(key) == plan[key], "AUTHORIZATION_BINDING", "Approval does not cover this exact plan")
    _need(all(type(grant.get(k)) is str and grant[k].strip() for k in ("approved_by", "approval_ref")),
          "AUTHORIZATION_SOURCE", "Approver and original approval reference required")


def _write_new(path, data):
    path = _guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _guard(path.parent)
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _record(attempt, phase, value):
    path = attempt / (phase + ".json")
    _write_new(path, canonical(value))
    return str(path)


def _verify_tree_exact(root, records):
    names, actual = {r["path"] for r in records}, set()
    for path in root.rglob("*"):
        _guard(path)
        if path.is_file():
            actual.add(path.relative_to(root).as_posix())
    _need(actual == names, "TREE_INVENTORY", "Unregistered or missing staged files")
    baseline = {"file_count": len(records), "files": [{**r, "sha256": r["sha256"].upper()} for r in records]}
    result = verify_tree(root, baseline)
    _need(result["status"] == "VERIFIED", "TREE_SHA_MISMATCH", "Staged bytes differ from manifest")


def _source_recheck(plan):
    profile = plan["inputs"]["profile"]
    for record in plan["file_list"]:
        raw = _read(record["source_path"], profile["max_file_bytes"])
        _need(len(raw) == record["bytes"] and hashlib.sha256(raw).hexdigest() == record["sha256"],
              "SOURCE_CHANGED", "Source changed during delivery; no new QA is inferred")


def _publish(candidate, target):
    _guard(target.parent)
    _need(not target.exists(), "HISTORY_EXISTS", "Existing version cannot be overwritten")
    os.rename(candidate, target)  # Same-volume directory promotion; never os.replace.


def _failure(plan, exc, status="BLOCKED", diagnostic=None):
    result = {k: deepcopy(v) for k, v in plan.items() if k not in {"inputs", "authorization"}}
    result.update(delivery_status=status, zip_path=None, zip_sha256=None,
                  errors=[{"code": getattr(exc, "code", type(exc).__name__), "reason": str(exc)}], diagnostic_path=diagnostic)
    return result


def _payload_spec(plan):
    """Deterministic archive closure anchored to the original authorized plan."""
    ctx = plan["inputs"]["context"]
    records = [{k: r[k] for k in ("path", "sha256", "bytes")} for r in plan["file_list"]]
    generated = {}

    def add(relative, value):
        raw = canonical(value)
        generated[relative] = raw
        records.append({"path": relative, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)})

    for report in plan["inputs"]["qa_results"]:
        add("QA/" + report["report_sha256"] + ".json", report)
    add("REPORT/package.json", {"delivery_id": plan["delivery_id"], "task_id": ctx["task_id"],
        "product_id": ctx["product_id"], "production_line": ctx["production_line"],
        "version": ctx["delivery_version"], "plan_sha256": plan["plan_sha256"],
        "warnings": plan["warnings"], "publication_authorized": False})
    add("MANIFEST/manifest.json", {"schema_version": 1, "delivery_id": plan["delivery_id"],
        "task_id": ctx["task_id"], "product_id": ctx["product_id"], "files": deepcopy(records),
        "production_line": ctx["production_line"], "delivery_version": ctx["delivery_version"], "sku_ids": ctx.get("sku_ids", []),
        "assets": deepcopy(plan["file_list"]), "asset_order": [r["asset_id"] for r in plan["file_list"]]})
    add("MANIFEST/sha256.json", {"algorithm": "SHA256", "files": deepcopy(records), "self_excluded": "MANIFEST/sha256.json"})
    return records, generated


def commit_delivery(delivery_plan):
    """Local file commit only; caller must authenticate the scoped task approval."""
    if not isinstance(delivery_plan, dict):
        return _failure(_base(None), DeliveryError("PLAN_REQUIRED", "Prepared plan object required"))
    plan = deepcopy(delivery_plan)
    attempt, target = None, None
    try:
        _authorize(plan)
        inp = plan["inputs"]
        p = _profile(DeliveryProfile(**inp["profile"]))
        ctx = inp["context"]
        for key in ("product_id", "task_id", "production_line", "delivery_version"):
            _need(ctx[key] == plan[key], "PLAN_IDENTITY", "Header differs from bound task")
        target = _contained(p["delivery_root"], "/".join(_leaf(ctx[k]) for k in ("product_id", "task_id", "delivery_version")))
        _need(str(target) == plan["target_directory"], "PLAN_DESTINATION", "Plan destination changed")
        _need(not target.exists(), "HISTORY_EXISTS", "Historical version exists; use a new version")
        attempt = _contained(p["delivery_root"], ".attempts/" + plan["delivery_id"])
        _need(not attempt.exists(), "ATTEMPT_EXISTS_RECONCILE", "Existing attempt needs reconciliation; never resend automatically")
        attempt.parent.mkdir(parents=True, exist_ok=True)
        _guard(attempt.parent)
        attempt.mkdir()
        _record(attempt, "000-start", {"delivery_status": "PREPARED", "phase": "COMMITTING",
                "delivery_id": plan["delivery_id"], "plan_sha256": plan["plan_sha256"], "authorization": plan["authorization"]})
        records, summary, warnings, destination, _ = _build(ctx, inp["assets"], inp["qa_results"], DeliveryProfile(**p))
        _need(records == plan["file_list"] and summary == plan["qa_summary"] and warnings == plan["warnings"],
              "PLAN_REVALIDATION", "Prepared file/QA plan no longer matches")
        claim = _contained(p["delivery_root"], ".claims/" + hash_value([ctx[k].casefold() for k in ("product_id", "task_id", "delivery_version")]))
        claim.parent.mkdir(parents=True, exist_ok=True)
        _guard(claim.parent)
        try:
            claim.mkdir()
        except FileExistsError as exc:
            raise DeliveryError("VERSION_RESERVED", "Version has an existing or unresolved attempt; choose a new version") from exc
        _write_new(claim / "owner.json", canonical({"delivery_id": plan["delivery_id"], "plan_sha256": plan["plan_sha256"]}))
        candidate = attempt / "candidate"
        candidate.mkdir()
        payload_records, generated = _payload_spec(plan)
        for record in records:
            raw = _read(record["source_path"], p["max_file_bytes"])
            _need(hashlib.sha256(raw).hexdigest() == record["sha256"], "SOURCE_CHANGED", "Source changed before copy")
            _write_new(_contained(str(candidate), record["path"]), raw)
        for relative, raw in generated.items():
            _need(len(raw) <= p["max_metadata_bytes"], "GENERATED_METADATA_LIMIT", "Generated metadata too large")
            _write_new(_contained(str(candidate), relative), raw)
        _verify_tree_exact(candidate, payload_records)
        _source_recheck(plan)
        archive = candidate / "package.zip"
        build_zip(archive, candidate, payload_records)
        verified = verify_zip(archive, payload_records)
        zip_sha = digest(archive).lower()
        receipt = {k: deepcopy(plan[k]) for k in ("delivery_id", "task_id", "product_id", "production_line",
                   "sku_id", "delivery_version", "created_at", "qa_summary", "warnings", "plan_sha256")}
        receipt.update(engine_version=VERSION, delivery_status="COMMITTED", committed_at=datetime.now(timezone.utc).isoformat(),
                       file_count=len(payload_records), asset_count=len(records), file_list=payload_records, asset_list=deepcopy(records),
                       sha256_manifest={r["path"]: r["sha256"] for r in payload_records},
                       zip_path=str(target / "package.zip"), zip_sha256=zip_sha, errors=[], publication_authorized=False,
                       authorization=deepcopy(plan["authorization"]), verification=verified,
                       archive_exclusions=["package.zip", "REPORT/delivery.json"], retry_of=ctx.get("retry_of"))
        receipt["report_sha256"] = hash_value(receipt)
        _write_new(candidate / "REPORT/delivery.json", canonical(receipt))
        outer = payload_records + [
            {"path": "package.zip", "sha256": zip_sha, "bytes": archive.stat().st_size},
            {"path": "REPORT/delivery.json", "sha256": digest(candidate / "REPORT/delivery.json").lower(),
             "bytes": (candidate / "REPORT/delivery.json").stat().st_size}]
        _verify_tree_exact(candidate, outer)
        _source_recheck(plan)
        _record(attempt, "010-ready-to-promote", {"phase": "READY_TO_PROMOTE", "delivery_id": plan["delivery_id"],
                "target_directory": str(target), "zip_sha256": zip_sha})
        target.parent.mkdir(parents=True, exist_ok=True)
        _guard(target.parent)
        _publish(candidate, target)
        return receipt
    except Exception as exc:
        # A lost local acknowledgement after rename is reconciled from final bytes.
        if target is not None and target.exists():
            observed = inspect_delivery(plan)
            if observed.get("delivery_status") == "COMMITTED":
                return observed
        diagnostic = None
        if attempt is not None and attempt.is_dir():
            try:
                diagnostic = _record(attempt, "error-" + uuid.uuid4().hex, {
                    "delivery_status": "BLOCKED" if isinstance(exc, DeliveryError) else "FAILED",
                    "delivery_id": plan.get("delivery_id"), "code": getattr(exc, "code", type(exc).__name__), "reason": str(exc)})
            except Exception:
                pass  # Failure still returned when diagnostics cannot be persisted.
        return _failure(plan, exc, "BLOCKED" if isinstance(exc, (DeliveryError, KeyError, TypeError, ValueError)) else "FAILED", diagnostic)


def inspect_delivery(delivery_plan):
    """Read-only recovery. Never retries, removes claims, or mutates receipts."""
    if not isinstance(delivery_plan, dict):
        return _failure(_base(None), DeliveryError("PLAN_REQUIRED", "Prepared plan object required"))
    plan = deepcopy(delivery_plan)
    try:
        _authorize(plan)
        p = _profile(DeliveryProfile(**plan["inputs"]["profile"]))
        ctx = plan["inputs"]["context"]
        target = _contained(p["delivery_root"], "/".join(_leaf(ctx[k]) for k in ("product_id", "task_id", "delivery_version")))
        _need(str(target) == plan["target_directory"], "PLAN_DESTINATION", "Unexpected target")
        _need(target.is_dir(), "INCOMPLETE_ATTEMPT", "No final delivery; retain attempt and separately approve a new version")
        receipt = json.loads(_read(target / "REPORT/delivery.json", p["max_metadata_bytes"]))
        _need(hash_value({k: v for k, v in receipt.items() if k != "report_sha256"}) == receipt["report_sha256"],
              "RECEIPT_SHA", "Final receipt changed")
        _need(receipt["delivery_status"] == "COMMITTED" and receipt["delivery_id"] == plan["delivery_id"] and receipt["plan_sha256"] == plan["plan_sha256"],
              "RECEIPT_IDENTITY", "Final receipt is another attempt")
        expected, _ = _payload_spec(plan)
        _need(all(receipt[k] == plan[k] for k in ("task_id", "product_id", "production_line", "sku_id", "delivery_version", "qa_summary", "warnings", "created_at"))
              and receipt["file_list"] == expected and receipt["sha256_manifest"] == {r["path"]: r["sha256"] for r in expected}
              and receipt["file_count"] == len(expected) and receipt["asset_count"] == len(plan["file_list"])
              and receipt["asset_list"] == plan["file_list"]
              and receipt["authorization"] == plan["authorization"] and receipt["publication_authorized"] is False
              and receipt["zip_path"] == str(target / "package.zip"),
              "RECEIPT_PLAN_BINDING", "Final receipt or member inventory differs from the approved plan")
        archive = _guard(target / "package.zip")
        _need(digest(archive).lower() == receipt["zip_sha256"], "ZIP_SHA", "Final archive changed")
        verify_zip(archive, receipt["file_list"])
        records = receipt["file_list"] + [
            {"path": "package.zip", "sha256": receipt["zip_sha256"], "bytes": archive.stat().st_size},
            {"path": "REPORT/delivery.json", "sha256": digest(target / "REPORT/delivery.json").lower(),
             "bytes": (target / "REPORT/delivery.json").stat().st_size}]
        _verify_tree_exact(target, records)
        return receipt
    except Exception as exc:
        return _failure(plan, exc, "BLOCKED")
