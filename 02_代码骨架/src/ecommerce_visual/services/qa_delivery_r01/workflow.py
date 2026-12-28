"""Task-bound orchestration using existing QA and Delivery public APIs only."""
from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
from threading import RLock
from time import monotonic
import traceback
import uuid

from ecommerce_visual.quality import engine_r01 as qa_api
from ecommerce_visual.quality.engine_r01.carousel_structure_review import CarouselStructureReview
from ecommerce_visual.delivery import engine_r01 as delivery_api
from ecommerce_visual.delivery.engine_r01.legacy_files import digest as file_digest

IDENTITY = ("task_id", "product_id", "production_line")
TECHNICAL = ("identity", "exists", "sha256", "format", "integrity", "dimensions",
             "aspect", "resolution", "dpi", "filename", "directory", "input_unchanged")
GROUP_CHECKS = ("quantity", "sequence", "asset_uniqueness", "report_persistence")


class IntegrationError(ValueError):
    def __init__(self, code, reason):
        self.code = code
        super().__init__(reason)


def require(condition, code, reason):
    if not condition:
        raise IntegrationError(code, reason)


def clone(value):
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def exception_diagnostic(exc):
    """Snapshot both exception links without copying, truncating or inventing causes.

    The returned graph is serializable; live objects remain owned by the session.
    Formatting failures are separate actual exceptions, never replacements for exc.
    """
    formatting_errors = []

    def render(value, formatter=str):
        try:
            return formatter(value)
        except Exception as formatting_error:
            formatting_errors.append(formatting_error)
            return "<unavailable: exception diagnostic formatting failed>"

    objects, references = [exc], {id(exc): "e0"}

    def reference(value):
        if value is None:
            return None
        key = id(value)
        if key not in references:
            references[key] = f"e{len(objects)}"
            objects.append(value)
        return references[key]

    nodes = []
    for current in objects:  # Iterative traversal also handles cycles and long chains.
        cause, context = reference(current.__cause__), reference(current.__context__)
        node = {"id": references[id(current)],
                "type": type(current).__module__ + "." + type(current).__qualname__,
                "message": render(current), "args": [render(v, repr) for v in current.args],
                "cause": cause, "context": context,
                "suppress_context": current.__suppress_context__, "traceback": []}
        if isinstance(current, OSError):
            node.update(errno=current.errno, filename=render(current.filename) if current.filename is not None else None,
                        filename2=render(current.filename2) if current.filename2 is not None else None)
        try:
            node["traceback"] = [{"filename": frame.filename, "line": frame.lineno,
                                  "function": frame.name, "source": frame.line}
                                 for frame in traceback.extract_tb(current.__traceback__)]
        except Exception as formatting_error:
            formatting_errors.append(formatting_error)
        nodes.append(node)
    chain, visited, current = [], set(), exc
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        chain.append(references[id(current)])
        current = current.__cause__
    return {"root": "e0", "nodes": nodes, "cause_chain": chain,
            "cause_cycle_at": references[id(current)] if current is not None else None}, formatting_errors


class QADeliverySession:
    """An issued ticket, not caller-supplied qa_passed, controls preparation/commit.

    Reports and native plans are retained internally; returned values are copies.
    No image decoding, hashing, ZIP or Manifest implementation exists here.
    """
    def __init__(self, task_context, qa_profiles, delivery_profile):
        self._task = clone(task_context)
        require(isinstance(self._task, dict) and all(
            isinstance(self._task.get(k), str) and self._task[k].strip() for k in IDENTITY),
            "TASK_IDENTITY_REQUIRED", "Explicit single task/product/line required")
        require(self._task["production_line"] in {"MAIN", "CAROUSEL", "SKU", "DETAIL"},
                "LINE_REQUIRED", "Unsupported production line")
        require(isinstance(self._task.get("expected_outputs"), list) and self._task["expected_outputs"],
                "EMPTY_TASK", "Approved ordered output whitelist must not be empty")
        require(self._task.get("delivery_version"), "VERSION_REQUIRED", "Explicit delivery version required")
        require(self._task.get("qa_scope_ref"), "QA_SCOPE_REQUIRED", "Explicit source of required QA scope required")
        self._max_age = self._task.get("qa_max_age_seconds", 300)
        require(type(self._max_age) is int and self._max_age > 0, "QA_AGE_POLICY", "Positive integer QA ticket age required")
        require(isinstance(delivery_profile, delivery_api.DeliveryProfile), "DELIVERY_PROFILE", "Use native DeliveryProfile")
        self._profiles = dict(qa_profiles)
        self._delivery_profile = delivery_api.DeliveryProfile(**clone(delivery_profile.descriptor()))
        self._tickets = {}
        self._lock = RLock()

    def _validate(self, artifacts):
        t = self._task
        specs = t["expected_outputs"]
        require(type(artifacts) is list and artifacts, "EMPTY_ARTIFACTS", "Nonempty standardized artifact list required")
        require(artifacts == specs, "ARTIFACT_WHITELIST_OR_IDENTITY",
                "Exact approved identity/path/SHA/count/order/SKU specification must match")
        require(len({a["asset_id"] for a in specs}) == len(specs), "DUPLICATE_ASSET", "Duplicate artifact identity")
        groups = {}
        for a in specs:
            require(all(a[k] == t[k] for k in IDENTITY), "CROSS_TASK_OR_PRODUCT", "Mixed task/product/line rejected")
            path = Path(a["output_path"])
            require(path.is_absolute() and path.name == a["output_filename"], "OUTPUT_PATH_OR_FILENAME",
                    "Absolute output path and exact filename required")
            require(any(path.resolve().is_relative_to(Path(root).resolve()) for root in self._delivery_profile.input_roots),
                    "INPUT_PATH_ESCAPE", "Artifact outside approved device input roots")
            require(a["role"] in {"IMAGE", "DOCUMENT"}, "ARTIFACT_ROLE", "Explicit IMAGE or approved DOCUMENT role")
            require(type(a["sequence"]) is int and a["sequence"] > 0, "SEQUENCE_REQUIRED", "Explicit positive sequence")
            if t["production_line"] == "SKU":
                sku = t.get("sku_specs", {}).get(a["sku_id"])
                require(isinstance(sku, dict) and all(type(sku.get(k)) is str and sku[k].strip()
                        for k in ("source_ref", "approval_ref", "color")),
                        "SKU_SOURCE_REQUIRED", "SKU facts need formal source and confirmation references")
                require(type(sku.get("pack_count")) is int and sku["pack_count"] > 0
                        and type(a.get("pack_count")) is int and a.get("color") == sku.get("color") and a["pack_count"] == sku["pack_count"],
                        "SKU_SPEC_MISMATCH", "SKU/color/pack count must match approved facts; no visual inference")
            else:
                require(a["sku_id"] == t.get("sku_id"), "BUSINESS_SKU_MISMATCH", "Business SKU identity mismatch")
            if a["role"] == "DOCUMENT":
                require(t["production_line"] == "DETAIL", "DOCUMENT_SCOPE", "Module files are an explicit DETAIL artifact")
                require(a["asset_id"] in t.get("document_approvals", {}), "DOCUMENT_NOT_APPROVED", "Module file needs explicit approval")
                continue
            key = a["qa_group"]
            require(key in self._profiles, "QA_PROFILE_REQUIRED", "Explicit per-group QAProfile required")
            p = self._profiles[key]
            require(isinstance(p, qa_api.QAProfile) and p.production_line == t["production_line"],
                    "QA_LINE_MISMATCH", "QA profile belongs to another line")
            allow_local_structure_review = (
                self._task.get("scope") == "LOCAL_CAROUSEL_STRUCTURE_QA"
                and t["production_line"] == "CAROUSEL" and p.detectors.keys() == {"product_structure"}
                and type(p.detectors["product_structure"]) is CarouselStructureReview
            )
            require(not p.detectors or allow_local_structure_review,
                    "DETECTOR_OUT_OF_SCOPE", "Only the scoped carousel structure review is supported here")
            dims = list(p.expected_size) if p.expected_size is not None else {
                "width": p.expected_width, "min_height": p.min_height, "max_height": p.max_height}
            require(a["expected_dimensions"] == dims, "DIMENSION_CONTRACT", "Artifact contract and QA configuration differ")
            ratio = p.aspect_ratio or p.expected_size
            require(ratio is not None and Fraction(*a["expected_ratio"]) == Fraction(*ratio),
                    "RATIO_CONTRACT", "Explicit artifact ratio and native QA ratio must agree")
            groups.setdefault(key, []).append(a)
        require(groups, "NO_IMAGES", "This image integration requires at least one image")
        for key, members in groups.items():
            require(tuple(a["slot_id"] for a in members) == self._profiles[key].expected_slots,
                    "QA_SLOT_ORDER", "Configured QA slots must exactly cover approved group order")
            require(len({a["sku_id"] for a in members}) == 1, "QA_GROUP_SKU_MIX", "One native QA group cannot mix SKUs")
        return groups

    def _view(self, ticket):
        view = {k: deepcopy(v) for k, v in ticket.items() if k not in {"groups", "native_plan", "authorized_plan", "qa_issued_monotonic", "exception_objects"}}
        plan = ticket.get("native_plan")
        for row in view["unified_contexts"]:
            row["delivery_plan_sha256"] = plan.get("plan_sha256") if plan else None
            row["delivery_status"] = ticket["delivery_status"]
        view["delivery_plan"] = deepcopy(plan)
        # A durable copy allows the existing read-only native inspect API after restart.
        # It cannot issue a new QA ticket or authorize a different plan.
        view["reconciliation_plan"] = deepcopy(ticket.get("authorized_plan"))
        return view

    def _fail(self, record, stage, exc):
        record["delivery_status"] = "BLOCKED"
        reference = uuid.uuid4().hex
        objects = record.setdefault("exception_objects", {})
        objects[reference] = exc  # Preserve exact object/type/traceback and its original links.
        diagnostic, formatting_errors = exception_diagnostic(exc)
        diagnostic_refs = []
        for i, formatting_error in enumerate(formatting_errors):
            diagnostic_ref = f"{reference}:diagnostic:{i}"
            objects[diagnostic_ref] = formatting_error
            diagnostic_refs.append(diagnostic_ref)
        record["errors"].append({"stage": stage, "code": getattr(exc, "code", type(exc).__name__),
                                 "reason": diagnostic["nodes"][0]["message"],
                                 "exception_ref": reference, "exception": diagnostic,
                                 "diagnostic_exception_refs": diagnostic_refs})
        return self._view(record)

    def exception_for(self, ticket_id, exception_ref):
        """Return the actual caught object within this session, never a reconstruction."""
        with self._lock:
            objects = self._record(ticket_id).get("exception_objects", {})
            require(exception_ref in objects, "EXCEPTION_REFERENCE_NOT_FOUND", "No original exception for this ticket/reference")
            return objects[exception_ref]

    def raise_exception(self, ticket_id, exception_ref):
        """Opt-in rethrow of the original object and existing cause/context chain."""
        raise self.exception_for(ticket_id, exception_ref)

    def _record(self, ticket_id):
        require(ticket_id in self._tickets, "UNISSUED_TICKET", "Only this session's actual QA execution can issue a ticket")
        return self._tickets[ticket_id]

    def _gate(self, record):
        require(record["groups"], "QA_NOT_EXECUTED", "No QA execution evidence")
        for group in record["groups"]:
            report, ctx, assets, profile = (group[k] for k in ("report", "context", "assets", "profile"))
            # The existing engine verifies its own checksum, exact task/profile and current image SHA.
            require(qa_api.is_report_current(report, ctx, assets, profile),
                    "QA_STALE_OR_CHANGED", "Native QA authenticity/freshness check failed; explicitly recheck changed images")
            require(report.get("report_path"), "QA_REPORT_NOT_PERSISTED", "Original QA report must be saved")
            require(file_digest(report["report_path"]).lower() == group["file_sha256"],
                    "QA_REPORT_FILE_CHANGED", "Original QA report bytes changed")
            persisted = json.loads(Path(report["report_path"]).read_bytes())
            require(persisted == report and qa_api.is_report_current(persisted, ctx, assets, profile),
                    "QA_REPORT_FILE_CHANGED", "On-disk original QA report no longer matches execution evidence")
            require(file_digest(report["report_path"]).lower() == group["file_sha256"],
                    "QA_REPORT_FILE_CHANGED", "Original report changed during verification")
            require(monotonic() - record["qa_issued_monotonic"] <= self._max_age,
                    "QA_TICKET_EXPIRED", "Integration QA ticket expired; run QA again without changing old evidence")
            require(report["overall_status"] == "PASS", "QA_NOT_PASS",
                    "Only actual native QA PASS can prepare; FAIL/BLOCKED/NOT_CHECKED/WARNING are not PASS")
            batch = {r["rule_id"]: r for r in report["rule_results"]}
            require(all(batch.get(k, {}).get("status") == "PASS" for k in GROUP_CHECKS),
                    "QA_GROUP_COVERAGE", "Quantity/order/uniqueness/report persistence must actually pass")
            for result in report["assets"]:
                rules = {r["rule_id"]: r for r in result["rule_results"]}
                require(all(rules.get(k, {}).get("status") == "PASS" for k in TECHNICAL),
                        "QA_REQUIRED_NOT_PASS", "Every required technical rule including DPI and ratio must pass")
                require(all(r["status"] == "PASS" for r in rules.values() if r["mode"] in {"required", "blocking"}),
                        "QA_REQUIRED_NOT_PASS", "NOT_CHECKED never satisfies a mandatory rule")

    def check(self, artifacts):
        with self._lock:
            record = {"ticket_id": uuid.uuid4().hex, "task_id": self._task["task_id"],
                      "product_id": self._task["product_id"], "production_line": self._task["production_line"],
                      "delivery_status": "BLOCKED", "unified_contexts": [], "qa_reports": [],
                      "errors": [], "delivery_attempts": [], "groups": [], "publication_authorized": False,
                      "qa_issued_monotonic": monotonic(), "qa_max_age_seconds": self._max_age}
            self._tickets[record["ticket_id"]] = record
            try:
                items = clone(artifacts)
                groups = self._validate(items)
                for a in items:
                    record["unified_contexts"].append({**deepcopy(a), "image_width": None, "image_height": None,
                        "image_format": None, "qa_report_ref": None, "qa_report_sha256": None, "qa_report_identity_sha256": None,
                        "delivery_plan_sha256": None, "delivery_status": "BLOCKED", "not_checked_rules": []})
                for key, members in groups.items():
                    profile = self._profiles[key]
                    ctx = {k: self._task[k] for k in IDENTITY}
                    ctx["integration_contract"] = deepcopy(self._task)
                    if profile.detectors:
                        ctx["facts"] = profile.detectors["product_structure"].task_facts(ctx["product_id"])
                    if self._task["production_line"] == "SKU":
                        ctx["sku_id"] = members[0]["sku_id"]
                    assets = []
                    for a in members:
                        item = {"asset_id": a["asset_id"], "slot_id": a["slot_id"], "product_id": a["product_id"],
                                "image_path": a["output_path"], "expected_sha256": a["output_sha256"],
                                "integration_artifact": deepcopy(a)}
                        if self._task["production_line"] == "SKU":
                            item["sku_id"] = a["sku_id"]
                        assets.append(item)
                    report = qa_api.run_qa(ctx, assets, profile)
                    record["qa_reports"].append(deepcopy(report))
                    file_sha = file_digest(report["report_path"]).lower() if report.get("report_path") else None
                    record["groups"].append({"context": ctx, "assets": assets, "profile": profile,
                                             "report": report, "file_sha256": file_sha})
                    for result in report["assets"]:
                        row = next(r for r in record["unified_contexts"] if r["asset_id"] == result["asset_id"])
                        rules = {r["rule_id"]: r for r in result["rule_results"]}
                        size = rules["dimensions"].get("evidence", {}).get("actual")
                        if size:
                            row["image_width"], row["image_height"] = size
                        row.update(image_format=rules["format"].get("evidence", {}).get("actual"),
                                   qa_report_ref=report["report_path"], qa_report_sha256=file_sha,
                                   qa_report_identity_sha256=report["report_sha256"],
                                   not_checked_rules=[r["rule_id"] for r in result["rule_results"] if r["status"] == "NOT_CHECKED"])
                self._gate(record)
                record["delivery_status"] = "QA_PASS"
                return self._view(record)
            except Exception as exc:
                return self._fail(record, "QA", exc)

    def prepare(self, ticket_id):
        with self._lock:
            r = self._record(ticket_id)
            try:
                require(self._task.get("scope") != "LOCAL_CAROUSEL_STRUCTURE_QA",
                        "LOCAL_REVIEW_ONLY", "This scoped structure review cannot prepare a delivery")
                self._gate(r)
                if r.get("native_plan"):
                    return self._view(r)
                t = self._task
                is_sku = t["production_line"] == "SKU"
                ctx = {k: t[k] for k in IDENTITY}
                ctx.update(delivery_version=t["delivery_version"], sku_ids=list(t.get("sku_specs", {})) if is_sku else [],
                           expected_assets=[], qa_bindings={}, document_approvals=t.get("document_approvals", {}),
                           integration_contract=deepcopy(t))
                assets = []
                for a in t["expected_outputs"]:
                    sku = a["sku_id"] if is_sku else None  # Native non-SKU protocol requires null; business SKU stays bound in QA.
                    ctx["expected_assets"].append({"asset_id": a["asset_id"], "slot_id": a["slot_id"], "sku_id": sku,
                        "sequence": a["sequence"], "role": a["role"], "extension": Path(a["output_path"]).suffix.lower(),
                        "expected_sha256": a["output_sha256"]})
                    assets.append({**{k: t[k] for k in IDENTITY}, "asset_id": a["asset_id"], "slot_id": a["slot_id"],
                        "sku_id": sku, "sequence": a["sequence"], "role": a["role"], "source_path": a["output_path"],
                        "integration_artifact": deepcopy(a)})
                for group in r["groups"]:
                    report = group["report"]
                    ctx["qa_bindings"][report["report_sha256"]] = {
                        "context": group["context"], "profile_sha256": report["qa_profile"]["sha256"]}
                plan = delivery_api.prepare_delivery(ctx, assets, r["qa_reports"], self._delivery_profile)
                r["native_plan"] = plan
                r["delivery_status"] = plan["delivery_status"]
                if plan["errors"]:
                    r["errors"].append({"stage": "PREPARE", "native_errors": deepcopy(plan["errors"]),
                                        "exception_object_available": False, "cause_availability": "NOT_PROVIDED_BY_NATIVE_API"})
                return self._view(r)
            except Exception as exc:
                return self._fail(r, "PREPARE", exc)

    def commit(self, ticket_id, authorization):
        with self._lock:
            r = self._record(ticket_id)
            try:
                if r["delivery_status"] == "COMMITTED":
                    return self.inspect(ticket_id)
                self._gate(r)
                require(r.get("native_plan", {}).get("delivery_status") == "PREPARED",
                        "PLAN_NOT_PREPARED", "Explicit prepare required before commit")
                plan = deepcopy(r["native_plan"])
                plan["authorization"] = clone(authorization)
                r["authorized_plan"] = plan
                result = delivery_api.commit_delivery(plan)  # Native plan hash, scope and authorization validation.
                r["delivery_attempts"].append(deepcopy(result))
                r["delivery_status"] = result["delivery_status"]
                if result["delivery_status"] == "COMMITTED":
                    return self.inspect(ticket_id)
                r["errors"].append({"stage": "COMMIT", "native_errors": deepcopy(result["errors"]),
                                    "exception_object_available": False, "cause_availability": "NOT_PROVIDED_BY_NATIVE_API"})
                return self._view(r)
            except Exception as exc:
                return self._fail(r, "COMMIT", exc)

    def inspect(self, ticket_id):
        with self._lock:
            r = self._record(ticket_id)
            try:
                require(r.get("authorized_plan"), "NO_AUTHORIZED_PLAN", "No exact authorized plan available for reconciliation")
                result = delivery_api.inspect_delivery(deepcopy(r["authorized_plan"]))
                r["inspection"] = result
                r["delivery_status"] = result["delivery_status"]
                if result["errors"]:
                    r["errors"].append({"stage": "INSPECT", "native_errors": deepcopy(result["errors"]),
                                        "exception_object_available": False, "cause_availability": "NOT_PROVIDED_BY_NATIVE_API"})
                return self._view(r)
            except Exception as exc:
                return self._fail(r, "INSPECT", exc)
