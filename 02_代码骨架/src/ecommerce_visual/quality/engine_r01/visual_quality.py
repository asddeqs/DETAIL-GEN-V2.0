"""Opt-in visual QA candidates: pinned observations plus measured image statistics."""

from io import BytesIO
import math
from pathlib import Path

from PIL import Image, ImageStat

from ecommerce_visual.product_constraints import scene_gate
from ecommerce_visual.product_constraints.scene_gate import SceneInventoryError, check_scene_inventory
from ecommerce_visual.product_verification.identity import _pinned_bytes
from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.services.asset_dispatcher import AssetSelection
from .core import canonical, sha
from .main_imagegen_review import EvidencePin


VERSION = "visual-quality/1-candidate"
OBSERVATION_SCHEMA = "visual-quality-observation/1-candidate"


class VisualQualityError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(f"{code}: {detail}")


def _require(ok, code, detail):
    if not ok:
        raise VisualQualityError(code, detail)


def _text(value):
    return type(value) is str and bool(value.strip())


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _review_checks(observed, required):
    _require(type(observed) is dict and set(observed) == set(required)
             and all(type(row) is dict and row.get("status") in ("MATCH", "MISMATCH", "NOT_VISIBLE")
                     and _text(row.get("observation")) for row in observed.values()),
             "VISUAL_QA_OBSERVATION_FIELDS", "Every planned observation needs an explicit finding")
    statuses = {row["status"] for row in observed.values()}
    return "FAIL" if "MISMATCH" in statuses else "BLOCKED" if "NOT_VISIBLE" in statuses else "PASS"


def _reference_rows(selection, roles):
    selected = selection.read()
    visual = selected.get("visual") or {}
    rows = visual.get("roles", {})
    _require(all(role in rows and role not in visual.get("role_blockers", {}) for role in roles),
             "VISUAL_QA_REFERENCE_MISSING", "Required dispatcher role is unavailable")
    order = selected["work_order"]
    _require(visual.get("task_context") == order and all(rows[role].get("requested_context") ==
             (dict(order, image_set_id=selected["image_set_id"]) if role == "CHARACTER" else order) for role in roles),
             "VISUAL_QA_ORDER_MISMATCH", "Reference selection is bound to a different visual order")
    return {role: rows[role] for role in roles}


def visual_observation_binding(*, rule_id, selection, plan, output_sha256):
    """Provide the precise identity a separate image reviewer must record."""
    _require(type(selection) is AssetSelection, "VISUAL_QA_SELECTION_REQUIRED", "Original immutable selection required")
    _require(type(plan.get("reference_roles")) is list and
             all(role in ("CHARACTER", "ACTION", "SCENE", "STYLE", "TEMPLATE") for role in plan["reference_roles"])
             and len(set(plan["reference_roles"])) == len(plan["reference_roles"]),
             "VISUAL_QA_PLAN_INVALID", "Explicit distinct reference roles required")
    rows = _reference_rows(selection, plan["reference_roles"])
    return dict(rule_id=rule_id, work_order=selection.read()["work_order"], selection_sha256=selection.sha256,
                plan_sha256=sha(canonical(plan)), output_sha256=output_sha256,
                references={role: row["reference"] for role, row in rows.items()})


class _VisualQualityDetector:
    """Bind all measurements to exact output bytes and the original work order."""

    def __init__(self, *, selection, plan, observation_pin=None):
        _require(type(selection) is AssetSelection and type(plan) is dict,
                 "VISUAL_QA_PLAN_INVALID", "Explicit immutable selection and plan required")
        self._selection = selection
        self._plan = canonical(plan)
        self._observation_pin = observation_pin

    @property
    def descriptor(self):
        return dict(id=self.rule_id, version=VERSION, code_sha256=sha(Path(__file__).read_bytes()),
                    selection_sha256=self._selection.sha256, plan_sha256=sha(self._plan),
                    observation_sha256=self._observation_pin.sha256 if self._observation_pin else None)

    def _read_reference(self, role, row):
        reference = row["reference"]
        return _pinned_bytes(EvidencePin(Path(row["evidence"]["file_path"]), reference["sha256"]),
                             32 * 1024 * 1024, "original visual reference")

    def check(self, rule_id, snapshot, task_context, binding):
        plan = strict_json(self._plan)
        selected = self._selection.read()
        order = selected["work_order"]

        def result(status, code, reason, evidence=None):
            return dict(status=status, code=code, reason=reason, evidence=evidence or {},
                        **{key:snapshot[key] for key in ("input_sha256", "asset_id", "slot_id")}, **binding)

        try:
            _require(rule_id == self.rule_id and task_context.get("visual_work_order") == order
                     and task_context.get("visual_selection_sha256") == self._selection.sha256
                     and all(task_context.get(key) == order[key] for key in ("product_id", "task_id", "run_id", "production_line"))
                     and snapshot["slot_id"] == order["image_slot_id"] and snapshot["product_id"] == order["product_id"]
                     and (order["production_line"] != "SKU" or snapshot["sku_id"] == order["sku_id"])
                     and sha(snapshot["image_bytes"]) == snapshot["input_sha256"],
                     "VISUAL_QA_ORDER_MISMATCH", "Visual detector must review this exact job and image")
            expected = visual_observation_binding(rule_id=rule_id, selection=self._selection, plan=plan,
                                                  output_sha256=snapshot["input_sha256"])
            if rule_id == "scene_quality" and plan.get("scene_mode") == "SCENE" and plan.get("product_visibility_required") is False:
                _require(task_context.get("scope") in ("STYLE_REFERENCE_ONLY", "CHARACTER_REFERENCE_ONLY"),
                         "VISUAL_QA_SCENE_PLAN_INVALID", "Only an explicit reference-only review may omit product visibility")
            rows = _reference_rows(self._selection, plan["reference_roles"])
            if rule_id == "lighting_quality" and "STYLE" in rows:
                uses = rows["STYLE"]["evidence"].get("uses", [])
                _require("lighting" in uses and (plan.get("reference_comparison") is None or "tone" in uses),
                         "VISUAL_QA_LIGHT_REFERENCE_INVALID", "Style reference lacks the requested lighting or tone scope")
            references = {}
            for role, row in rows.items():
                references[role] = self._read_reference(role, row)
            observed = None
            if self._observation_pin is not None:
                document = strict_json(_pinned_bytes(self._observation_pin, 1024 * 1024, "visual observation"))
                _require(type(document) is dict and document.get("schema") == OBSERVATION_SCHEMA
                         and document.get("binding") == expected,
                         "VISUAL_QA_OBSERVATION_MISMATCH", "Observation belongs to another image, plan or reference")
                _require(document.get("scope") in ("LOCAL_VISUAL_REVIEW", "SYNTHETIC_TEST_ONLY")
                         and document.get("method") in ("CODEX_VISUAL_REVIEW", "HUMAN_VISUAL_REVIEW", "SYNTHETIC_TEST_ONLY")
                         and _text(document.get("reviewer")) and type(document.get("observed")) is dict,
                         "VISUAL_QA_OBSERVATION_INVALID", "Attributed observation with explicit scope required")
                observed = document["observed"]
            status, code, reason, evidence = self._evaluate(plan, observed, snapshot["image_bytes"], references, order)
            evidence.update(binding=expected, pending_use={role: row["use_status"] for role,row in rows.items()},
                            review_scope="CANDIDATE_ONLY", production_authorized=False)
            return result(status, code, reason, evidence)
        except (VisualQualityError, SceneInventoryError) as exc:
            return result("BLOCKED", exc.code, str(exc))
        except (ValueError, OSError, KeyError, TypeError) as exc:
            return result("BLOCKED", getattr(exc, "code", "VISUAL_QA_EVIDENCE_INVALID"), str(exc))


class PersonQualityDetector(_VisualQualityDetector):
    """Check attributed visible person counts, posture and body/interaction findings."""
    rule_id = "person_quality"

    def __init__(self, *, person_rule_pin, **kwargs):
        super().__init__(**kwargs)
        self._person_rule_pin = person_rule_pin

    @property
    def descriptor(self):
        return dict(super().descriptor, person_rule_sha256=self._person_rule_pin.sha256)

    def _evaluate(self, plan, observed, image, references, order):
        rule = strict_json(_pinned_bytes(self._person_rule_pin, 1024 * 1024, "person visual rule"))
        _require(rule.get("rule_id") == "V1-PERSON", "VISUAL_QA_PERSON_RULE_INVALID", "Expected original person rule")
        count, posture, required = plan.get("depiction_count"), plan.get("posture"), plan.get("required_checks")
        _require(type(count) is int and count >= 0 and _text(posture) and type(required) is list
                 and all(_text(key) for key in required) and len(set(required)) == len(required)
                 and (count == 0 or ({"limb_continuity", "joint_geometry"} <= set(required)
                                    and bool(set(plan["reference_roles"]) & {"CHARACTER", "ACTION"})))
                 and ("identity_consistency" not in required or "CHARACTER" in references),
                 "VISUAL_QA_PERSON_PLAN_INVALID", "Explicit count, posture, anatomy and reference scope required")
        if observed is None:
            return "BLOCKED", "VISUAL_QA_OBSERVATION_REQUIRED", "Person semantics require an actual image observation", {}
        _require(type(observed.get("depiction_count")) is int and observed["depiction_count"] >= 0
                 and _text(observed.get("posture")), "VISUAL_QA_OBSERVATION_FIELDS", "Count and posture must be observed")
        state = _review_checks(observed.get("checks"), required)
        if (observed["depiction_count"], observed["posture"]) != (count, posture):
            state = "FAIL"
        return state, "PERSON_REVIEW_" + state, "Visible person observations compared with the task plan", dict(observed=observed)


class SceneQualityDetector(_VisualQualityDetector):
    """Apply the existing V1 scene inventory rule to attributed output observations."""
    rule_id = "scene_quality"

    def __init__(self, *, scene_rule_pin, **kwargs):
        super().__init__(**kwargs)
        self._scene_rule_pin = scene_rule_pin

    @property
    def descriptor(self):
        return dict(super().descriptor, scene_rule_sha256=self._scene_rule_pin.sha256,
                    scene_gate_sha256=sha(Path(scene_gate.__file__).read_bytes()))

    def _evaluate(self, plan, observed, image, references, order):
        mode = plan.get("scene_mode")
        _require(_text(mode) and (mode != "SCENE" or
                 ("SCENE" in references and _text(plan.get("place")) and _text(plan.get("activity")))),
                 "VISUAL_QA_SCENE_PLAN_INVALID", "Scene mode and lifestyle reference/intent required")
        required = plan.get("required_checks")
        visibility_required = plan.get("product_visibility_required", True)
        expected_checks = {"object_placement", "product_visibility"} if visibility_required else {"object_placement"}
        _require(type(required) is list and all(_text(key) for key in required) and len(set(required)) == len(required)
                 and type(visibility_required) is bool
                 and (mode != "SCENE" or expected_checks <= set(required)),
                 "VISUAL_QA_SCENE_PLAN_INVALID", "Explicit scene quality observations required")
        if observed is None:
            return "BLOCKED", "VISUAL_QA_OBSERVATION_REQUIRED", "Scene contents need an actual image observation", {}
        rule = strict_json(_pinned_bytes(self._scene_rule_pin, 1024 * 1024, "scene quality rule"))
        _require(rule.get("rule_id") == "V1-SCENE", "VISUAL_QA_SCENE_RULE_INVALID", "Expected original scene inventory rule")
        scene = observed.get("scene_binding")
        _require(type(scene) is dict and type(scene.get("applicable")) is bool,
                 "VISUAL_QA_OBSERVATION_FIELDS", "Explicit scene inventory or non-scene observation required")
        try:
            outcome = check_scene_inventory(work_order=order, scene_mode=mode, scene_binding=scene,
                                            rule=rule["rules"], rule_sha256=self._scene_rule_pin.sha256)
        except SceneInventoryError as exc:
            state = "FAIL" if exc.code in ("SCENE_OBJECT_LIMIT_EXCEEDED", "SCENE_IDENTITY_MARKER_REQUIRED",
                                           "SCENE_APPLICABILITY_CONFLICT", "SCENE_NA_INVENTORY_CONFLICT") else "BLOCKED"
            return state, exc.code, "Observed scene inventory violates the selected rule or is incomplete", dict(scene_binding=scene)
        if mode == "SCENE" and (scene.get("place"),scene.get("activity")) != (plan["place"],plan["activity"]):
            return "FAIL", "SCENE_INTENT_MISMATCH", "Observed scene differs from the planned place or activity", outcome
        state = _review_checks(observed.get("checks"), required)
        return state, "SCENE_REVIEW_" + state, "Observed scene inventory and visible quality compared with the plan", outcome


def _pixel_statistics(raw, region):
    with Image.open(BytesIO(raw)) as image:
        _require(image.width * image.height <= 40_000_000 and image.getexif().get(274,1) == 1,
                 "VISUAL_QA_LIGHT_IMAGE_INVALID", "Use bounded pixels with normalized orientation")
        _require(type(region) is list and len(region) == 4 and all(type(x) is int for x in region)
                 and 0 <= region[0] < region[2] <= image.width and 0 <= region[1] < region[3] <= image.height,
                 "VISUAL_QA_LIGHT_REGION_INVALID", "An explicit in-bounds measurement region is required")
        crop = image.crop(tuple(region)).convert("RGBA")
        _require(crop.getchannel("A").getextrema() == (255,255), "VISUAL_QA_LIGHT_TRANSPARENT_REGION",
                 "Luminance cannot be measured on a transparent region without its intended background")
        rgb = crop.convert("RGB")
        histogram = rgb.convert("L").histogram()
        total = sum(histogram)
        red, _, blue = ImageStat.Stat(rgb).mean
        return dict(mean_luminance=sum(value*count for value,count in enumerate(histogram))/total,
                    dark_fraction=sum(histogram[:6])/total, bright_fraction=sum(histogram[250:])/total,
                    red_blue_difference=red-blue, pixels=total)


class LightingQualityDetector(_VisualQualityDetector):
    """Measure exposure and a simple RGB tone proxy on explicit opaque regions."""
    rule_id = "lighting_quality"

    def _evaluate(self, plan, observed, image, references, order):
        bounds = plan.get("bounds")
        _require(type(bounds) is dict and set(bounds) == {"min_mean", "max_mean", "max_dark_fraction", "max_bright_fraction"}
                 and all(_number(value) for value in bounds.values())
                 and 0 <= bounds["min_mean"] <= bounds["max_mean"] <= 255
                 and all(0 <= bounds[key] <= 1 for key in ("max_dark_fraction", "max_bright_fraction")),
                 "VISUAL_QA_LIGHT_PLAN_INVALID", "Explicit task-specific exposure bounds required")
        required = plan.get("required_checks")
        _require(type(required) is list and all(_text(key) for key in required)
                 and {"light_direction", "shadow_quality"} <= set(required) and len(set(required)) == len(required)
                 and _text(plan.get("expected_light_direction")),
                 "VISUAL_QA_LIGHT_PLAN_INVALID", "Direction and shadow quality require visible review")
        measured = _pixel_statistics(image, plan.get("region"))
        evidence = dict(metrics=measured, bounds=bounds, measurement_region=plan["region"])
        failures = []
        if not bounds["min_mean"] <= measured["mean_luminance"] <= bounds["max_mean"]:
            failures.append("MEAN_LUMINANCE")
        for name in ("dark_fraction", "bright_fraction"):
            if measured[name] > bounds["max_"+name]:
                failures.append(name.upper())
        compare = plan.get("reference_comparison")
        if compare is not None:
            _require("STYLE" in references and type(compare) is dict and
                     all(_number(compare.get(key)) and compare[key] >= 0 for key in ("max_mean_delta", "max_red_blue_delta")),
                     "VISUAL_QA_LIGHT_REFERENCE_INVALID", "Explicit style reference and comparison tolerances required")
            reference = _pixel_statistics(references["STYLE"], compare.get("region"))
            evidence["reference_metrics"] = reference
            for metric, limit in (("mean_luminance", "max_mean_delta"), ("red_blue_difference", "max_red_blue_delta")):
                if abs(measured[metric]-reference[metric]) > compare[limit]:
                    failures.append("REFERENCE_"+metric.upper())
        if failures:
            return "FAIL", "LIGHTING_METRICS_OUT_OF_RANGE", "Measured exposure or RGB tone differs from the task bounds", dict(evidence, failures=failures)
        if observed is None:
            return "BLOCKED", "VISUAL_QA_OBSERVATION_REQUIRED", "Pixel statistics pass; direction and shadows still require observation", evidence
        state = _review_checks(observed.get("checks"), required)
        _require(_text(observed.get("light_direction")), "VISUAL_QA_OBSERVATION_FIELDS", "An observed light direction is required")
        if observed["light_direction"] != plan["expected_light_direction"]:
            state = "FAIL"
        return state, "LIGHTING_REVIEW_" + state, "Pixel measurements and attributed light/shadow review", dict(evidence, observed=observed)
