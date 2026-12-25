"""Adapt the pinned R03.1 parameter validators to an isolated current work order."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import ModuleType
from decimal import Decimal

from ecommerce_visual.repositories.product.reader import strict_json
from ecommerce_visual.repositories.product.sku_source import digest


_SOURCE = Path(__file__).resolve().parents[4] / "03_交付产物/VISUAL_SPECIFICATION_SYSTEM_R01_1_FINAL_CONVERGENCE_R03_1/source"
_PINS = {
    "param_rules.py": "b2bfa6b49bcdc261f3f07d27bd623ccf1a1b4fb8d81768a96496365180a3063d",
    "VISUAL_PARAMETER_SCHEMA_R01_1.json": "842efb025077fcc14ab8e0a6a32615ed50749f93bd7a509b31fbfcdf2b7ce3aa",
    "REFERENCE_INHERITANCE_MATRIX.json": "73cdb53fd57650281f3d1925f37acf14614d9ee39560949667c879e4e0b08495",
    "interface_routes.json": "a6909cd9a3615e7c328eaed7764eda9f90469b28354ee3b37e8f47d4a6b8b9fd",
    "BASE_VISUAL_SPECIFICATION.json": "7cf8339ecfb89a8bd90965eca68358fe5e616a6a536b6ca6bb6f51b364e409e9",
    "profiles/MAIN_VISUAL_PROFILE.json": "da8236729c603ab730cc0bf1fa7b684f2385acda56485b4ebc9a8373dc264d91",
    "profiles/CAROUSEL_VISUAL_PROFILE.json": "006e0c971e4b2028f4446b74782221ef9a7d4433e97e442d31d6a08286a0882e",
    "profiles/SKU_VISUAL_PROFILE.json": "03d678c74c28715a62fb1899603aaece8d05c15d1715cc8a03f79a8f5480d9ca",
    "profiles/DETAIL_VISUAL_PROFILE.json": "835f9e5504867d0dc702b1fa4fa2448bcb51b3e22d12059d3344c1cf3deaa3cb",
}


class VisualParameterError(ValueError):
    pass


def _require(ok, code):
    if not ok:
        raise VisualParameterError(code)


def _checked(name):
    raw = (_SOURCE / name).read_bytes()
    _require(sha256(raw).hexdigest() == _PINS[name], "VISUAL_PARAMETER_SOURCE_CHANGED:" + name)
    return raw


def load_parameter_validator(line):
    """Reuse the exact pure validator without changing the global module search path."""
    profile_name = "profiles/" + line + "_VISUAL_PROFILE.json"
    _require(profile_name in _PINS, "VISUAL_PARAMETER_PROFILE_INVALID")
    names = ("param_rules.py", "VISUAL_PARAMETER_SCHEMA_R01_1.json", "REFERENCE_INHERITANCE_MATRIX.json",
             "interface_routes.json", "BASE_VISUAL_SPECIFICATION.json", profile_name)
    raw = {name: _checked(name) for name in names}
    schema = strict_json(raw["VISUAL_PARAMETER_SCHEMA_R01_1.json"])
    matrix = strict_json(raw["REFERENCE_INHERITANCE_MATRIX.json"])
    routes = strict_json(raw["interface_routes.json"])["bindings"]
    profile = strict_json(raw[profile_name])
    base = strict_json(raw["BASE_VISUAL_SPECIFICATION.json"])
    module = ModuleType("_pinned_visual_parameter_rules_r031")
    module.__file__ = str(_SOURCE / "param_rules.py")
    # The pinned module only imports standard library code and reads the two
    # neighbouring definitions. Verify those actual definitions before/after.
    exec(compile(raw["param_rules.py"], module.__file__, "exec"), module.__dict__)
    definitions = {row["parameter_path"]: row for row in schema["parameters"]}
    _require(module.RULES == definitions and module._OBSERVABLE == {
        row["parameter_path"] for row in matrix["parameters"] if row["reobserve"]}
        and all(_checked(name) == raw[name] for name in names), "VISUAL_PARAMETER_DEFINITION_CHANGED")
    required, optional = set(profile["required_parameters"]), set(profile["optional_parameters"])
    _require(len(definitions) == 60 and set(definitions) == set(routes) == set(base["inherited_parameters"])
             == set(profile["inherited_parameters"]) == required | optional and not required & optional
             and profile["production_line"] == line and profile["base_sha256"] == _PINS["BASE_VISUAL_SPECIFICATION.json"],
             "VISUAL_PARAMETER_PROFILE_INVALID")
    return module, profile, routes, {name: _PINS[name] for name in names}


def _references(visual):
    refs = []
    for role, row in visual["roles"].items():
        if role == "PHOTO":
            refs.extend((role, {key: item[key] for key in ("asset_id", "version", "sha256")}) for item in row["evidence"])
        elif "reference" in row:
            refs.append((role, row["reference"]))
    return refs


def _equal_value(path, actual, planned):
    if path == "lighting.color_temperature":
        return type(planned) in (int, float) and Decimal(str(actual)) == Decimal(str(planned))
    return actual == planned


def check_visual_parameters(*, work_order, visual, parameter_plan, proposed, rule_sha256):
    """Validate a plan using existing field, scope, geometry and profile definitions.

    Candidate values are kept as review evidence. They never become a product
    fact, a confirmed observation, or an executable Prompt by passing this check.
    """
    _require(visual["task_context"] == work_order, "VISUAL_PARAMETER_ORDER_MISMATCH")
    _require(parameter_plan is not None, "VISUAL_PARAMETER_PLAN_REQUIRED")
    keys = {"work_order", "canvas", "target_kinds", "light_roles", "measurement_bases", "entries"}
    _require(type(parameter_plan) is dict and set(parameter_plan) == keys
             and parameter_plan["work_order"] == work_order, "VISUAL_PARAMETER_PLAN_MISMATCH")
    module, profile, routes, pins = load_parameter_validator(work_order["production_line"])
    plan = deepcopy(parameter_plan)
    entries = plan["entries"]
    _require(type(entries) is list and entries, "VISUAL_PARAMETER_ENTRIES_REQUIRED")
    canvas = plan["canvas"]
    _require(type(canvas) is dict and set(canvas) == {"width", "height"}
             and all(type(value) is int and value > 0 for value in canvas.values()), "VISUAL_PARAMETER_CANVAS_INVALID")
    template = visual["roles"].get("TEMPLATE")
    if template is not None:
        selected = template["evidence"]["canvas_ratio"]
        _require(all(canvas[key] == selected[key] for key in canvas), "VISUAL_PARAMETER_TEMPLATE_CANVAS_MISMATCH")
    targets = plan["target_kinds"]
    lights = plan["light_roles"]
    bases = plan["measurement_bases"]
    _require(type(targets) is dict and type(lights) is dict and type(bases) is dict
             and all(type(target) is str and type(kind) is str for target, kind in targets.items())
             and all(type(light) is str and type(role) is str for light, role in lights.items()),
             "VISUAL_PARAMETER_TARGET_PLAN_INVALID")
    _require(all(kind != "PRODUCT" or target == work_order["product_id"] for target, kind in targets.items())
             and all(kind != "PART" or target.startswith(work_order["product_id"] + "/")
                     for target, kind in targets.items()), "VISUAL_PARAMETER_PRODUCT_TARGET_MISMATCH")
    field_keys = {"path", "target", "light_id", "basis_ref", "value", "unit", "evidence_status", "applicable", "source_ref"}
    _require(all(type(entry) is dict and set(entry) == field_keys
                 and type(entry["path"]) is str and type(entry["target"]) is str
                 and (entry["light_id"] is None or type(entry["light_id"]) is str) for entry in entries),
             "VISUAL_PARAMETER_ENTRY_INVALID")
    identities = [(entry["path"], entry["target"], entry["light_id"]) for entry in entries]
    _require(len(set(identities)) == len(identities), "VISUAL_PARAMETER_DUPLICATE")
    refs = _references(visual)
    rim = {(entry["target"], entry["light_id"]): entry["value"] for entry in entries
           if entry["path"] == "lighting.rim_light_enabled" and entry["evidence_status"] in ("DECLARED", "OBSERVED")}
    scoped, candidate_paths, pending_paths, carriers = [], set(), set(), {}
    for entry in entries:
        path = entry["path"]
        _require(path in module.RULES and work_order["production_line"] in routes[path]["lines"],
                 "VISUAL_PARAMETER_UNKNOWN:" + path)
        _require(path not in profile["readonly"] and routes[path]["carrier"] is not None,
                 "VISUAL_PARAMETER_FACT_READ_ONLY:" + path)
        _require(entry["target"] in targets, "VISUAL_PARAMETER_TARGET_MISMATCH:" + path)
        state, source = entry["evidence_status"], entry["source_ref"]
        _require(state != "UNSPECIFIED" or source is None, "VISUAL_PARAMETER_UNSPECIFIED_SOURCE:" + path)
        if state == "OBSERVED" or source is not None:
            matched = [role for role, ref in refs if source == ref]
            _require(bool(matched), "VISUAL_PARAMETER_REFERENCE_MISMATCH:" + path)
            _require(not path.startswith(("lighting.", "color.")) or "STYLE" in matched,
                     "VISUAL_PARAMETER_STYLE_REFERENCE_REQUIRED:" + path)
            if path.startswith(("lighting.", "color.")):
                use = "lighting" if path.startswith("lighting.") else "tone"
                _require(use in visual["roles"]["STYLE"]["evidence"]["uses"], "VISUAL_PARAMETER_STYLE_USE_MISMATCH:" + path)
        if (state in ("DECLARED", "OBSERVED") and lights.get(entry["light_id"]) == "RIM"
                and path != "lighting.rim_light_enabled"):
            _require(rim.get((entry["target"], entry["light_id"])) is True, "VISUAL_PARAMETER_RIM_DISABLED:" + path)
        record = {key: entry[key] for key in ("path", "value", "unit", "evidence_status", "applicable")}
        record["confirmed"] = False  # This host supplies declarations/observations, not a formal review.
        try:
            module.check_input(record, required=False, rim_enabled=rim.get((entry["target"], entry["light_id"])))
        except (ValueError, TypeError) as error:
            raise VisualParameterError("VISUAL_PARAMETER_VALUE_INVALID:" + path + ":" + str(error)) from error
        if state == "UNSPECIFIED":
            pending_paths.add(path)
            continue
        scoped.append({key: entry[key] for key in ("path", "target", "light_id", "basis_ref", "value", "unit")})
        if state == "INFERRED":
            pending_paths.add(path)
            continue
        candidate_paths.add(path)
        carriers.setdefault(routes[path]["carrier"], []).append(deepcopy(entry))
    try:
        module.validate_scope(scoped, target_kinds=targets, light_roles=lights, canvas=canvas, references=bases)
    except (ValueError, TypeError) as error:
        raise VisualParameterError("VISUAL_PARAMETER_SCOPE_INVALID:" + str(error)) from error
    # A work-order scalar cannot silently disagree with the more detailed parameter plan.
    for path in ("lighting.color_temperature", "lighting.key_light_direction", "composition.aspect_ratio", "composition.subject_position"):
        if path in proposed:
            actual = [entry["value"] for entry in scoped if entry["path"] == path]
            _require(len(actual) == 1 and _equal_value(path, actual[0], proposed[path]),
                     "VISUAL_PARAMETER_DECLARATION_MISMATCH:" + path)
    missing = sorted(set(profile["required_parameters"]) - candidate_paths)
    return dict(work_order=work_order, rule_id="V1-VISUAL", source_sha256=rule_sha256,
                status="CANDIDATE_PARAMETER_CHECKED" if not missing else "BLOCKED",
                profile_id=profile["profile_id"], profile_approval=profile["approval_status"],
                validator_pins=pins, parameter_plan=plan, parameter_plan_sha256=digest(plan),
                checked_paths=sorted({entry["path"] for entry in scoped}), candidate_paths=sorted(candidate_paths),
                pending_paths=sorted(pending_paths), missing_required=missing,
                candidate_prompt_carriers=carriers, blockers=["VISUAL_PARAMETER_REQUIRED_MISSING"] if missing else [],
                generation_authorized=False)
