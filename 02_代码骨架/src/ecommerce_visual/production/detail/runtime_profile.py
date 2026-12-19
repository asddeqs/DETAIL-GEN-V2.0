"""Read-only DETAIL runtime snapshots and TEST_ONLY native task plans.

No V1 module is imported. These are locating/structural checks, not a replacement
for V1 read(), task_context(), native contracts, PRE, POST or authorization.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import sys
from types import MappingProxyType

from ecommerce_visual.validators.asset.registry_validator import validate_registry


class RuntimeProfileError(ValueError):
    """Invalid/untrusted configuration or task reference; no execution occurred."""

    def __init__(self, code, location, message):
        self.code = code
        self.location = str(location)
        super().__init__(f"{code}: {self.location}: {message}")


def _require(condition, code, location, message):
    if not condition:
        raise RuntimeProfileError(code, location, message)


def _freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value


def _plain(value):
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    return value


def _digest(value):
    return hashlib.sha256(json.dumps(_plain(value), ensure_ascii=False,
                                     sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _sha(value, location):
    _require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value),
             "SHA_INVALID", location, "Expected lowercase SHA256")
    return value


def _anchor(value):
    p = Path(value)
    _require(p.is_absolute(), "ROOT_ABSOLUTE_REQUIRED", p, "Explicit local root required")
    _require(not PureWindowsPath(str(p)).anchor.startswith("\\\\"),
             "ROOT_NOT_LOCAL", p, "UNC roots are unsupported")
    if os.name == "nt":
        import ctypes
        _require(ctypes.windll.kernel32.GetDriveTypeW(str(p.anchor)) == 3,
                 "ROOT_NOT_LOCAL", p, "Use a local fixed drive")
    _require(p.is_dir(), "PREPARATION_ROOT_MISSING", p, "Declared root must exist")
    return p.resolve()


def _inside(root, value, *, native=False):
    _require(isinstance(value, str) and value and "\x00" not in value,
             "PATH_INVALID", value, "Expected a nonempty path")
    win = PureWindowsPath(value)
    parts = value.replace("\\", "/").split("/")
    _require(".." not in parts, "PATH_TRAVERSAL", value, "Parent traversal is forbidden")
    p = Path(value)
    _require(not win.drive or p.is_absolute(), "PATH_INVALID", value,
             "Drive-relative paths are forbidden")
    absolute = p.is_absolute() or bool(win.drive) or bool(win.root)
    _require(native or not absolute, "ABSOLUTE_PATH_FORBIDDEN", value,
             "Device configuration uses paths relative to explicit roots")
    _require(not win.anchor.startswith("\\\\") and not value.startswith("//"),
             "PATH_NOT_LOCAL", value, "Network references are unsupported")
    _require(not any(":" in part for part in parts[1:] if part),
             "PATH_INVALID", value, "Alternate streams are forbidden")
    resolved = (p if p.is_absolute() else root / p).resolve()
    _require(resolved.is_relative_to(root), "PATH_ESCAPE", value, "Path leaves declared root")
    return resolved


@dataclass(frozen=True)
class FileReference:
    root: Path
    relative_path: str
    sha256: str

    @property
    def path(self):
        return _inside(self.root, self.relative_path)

    def read_bytes(self):
        path = self.path  # Recheck canonical boundary on every use.
        raw = path.read_bytes()
        _require(hashlib.sha256(raw).hexdigest() == self.sha256,
                 "SHA_MISMATCH", path, "Pinned file changed")
        return raw

    def read_object(self):
        value = json.loads(self.read_bytes())
        _require(isinstance(value, dict), "OBJECT_REQUIRED", self.path, "JSON object required")
        return value


def _ref(root, value):
    _require(isinstance(value, Mapping) and "path" in value and "sha256" in value,
             "REFERENCE_INVALID", root, "Expected path and SHA256")
    p = _inside(root, value["path"])
    return FileReference(root, p.relative_to(root).as_posix(), _sha(value["sha256"], p))


@dataclass(frozen=True)
class Issue:
    code: str
    location: str
    message: str


def _issue(exc):
    return Issue(getattr(exc, "code", type(exc).__name__),
                 str(getattr(exc, "location", getattr(exc, "filename", ""))), str(exc))


@dataclass(frozen=True)
class RuntimeProfile:
    preparation_root: Path
    runtime_root: Path
    engine_root: Path
    fixture_root: Path
    output_root: Path
    template_root: Path
    config: FileReference
    routing: FileReference
    registry: FileReference
    schema: FileReference
    fixture_evidence: FileReference
    prdprefill: FileReference | None
    scene_gate: FileReference | None
    templates: Mapping
    files: Mapping
    dependencies: Mapping
    issues: tuple[Issue, ...]
    profile_sha256: str
    production_authorized: bool = field(default=False, init=False)
    test_only: bool = field(default=True, init=False)

    @property
    def config_status(self):
        return "BLOCKED" if self.issues else "CONFIG_VALID"

    def verify_integrity(self):
        """Recheck all declared input files; never silently refresh a snapshot."""
        _require(self.runtime_root.resolve().is_relative_to(self.preparation_root),
                 "PATH_ESCAPE", self.runtime_root, "Runtime root changed boundary")
        for path in (self.runtime_root, self.engine_root, self.fixture_root,
                     self.template_root, self.output_root):
            _require(path.resolve().is_relative_to(self.runtime_root),
                     "PATH_ESCAPE", path, "Runtime directory changed boundary")
            _require(path.is_dir(), "RUNTIME_DIRECTORY_MISSING", path, "Required directory changed")
        for ref in (self.config, self.routing, self.fixture_evidence, *self.files.values()):
            ref.read_bytes()


def load_runtime_profile(config_path, *, sha256, preparation_root, routing_root):
    """Load a pinned device-local test descriptor using two explicit anchors.

    The descriptor is not device.home.json. All descriptor paths are relative;
    absolute paths already present in V1 routing are allowed only within the
    independently declared runtime and must match an existing integrity pin.
    """
    prep, route_root = _anchor(preparation_root), _anchor(routing_root)
    config_path = Path(config_path)
    _require(config_path.is_absolute(), "CONFIG_ABSOLUTE_REQUIRED", config_path,
             "Do not depend on the working directory")
    config = FileReference(config_path.parent.resolve(), config_path.name,
                           _sha(sha256, config_path))
    cfg = config.read_object()
    _require(cfg.get("test_only") is True, "TEST_ONLY_REQUIRED", config_path,
             "This batch supports isolated test preparation only")
    required = {"runtime_root", "engine_root", "fixture_root", "template_root", "output_root",
                "routing", "registry", "schema", "fixture_evidence", "core_files",
                "fixture_files", "approval_policy", "approval_state", "python_executable"}
    _require(required <= cfg.keys(), "CONFIG_FIELDS_MISSING", config_path,
             str(sorted(required - cfg.keys())))
    runtime = _inside(prep, cfg["runtime_root"])
    engine = _inside(runtime, cfg["engine_root"])
    fixtures = _inside(runtime, cfg["fixture_root"])
    template_root = _inside(runtime, cfg["template_root"])
    output = _inside(runtime, cfg["output_root"])
    routing = _ref(route_root, cfg["routing"])
    registry, schema = _ref(runtime, cfg["registry"]), _ref(runtime, cfg["schema"])
    evidence = _ref(prep, cfg["fixture_evidence"])
    pins = {}
    for key in ("core_files", "fixture_files"):
        _require(isinstance(cfg[key], dict) and cfg[key], "PINS_REQUIRED", key, "Pinned files required")
        for name, pin in cfg[key].items():
            ref = _ref(runtime, {"path": name, "sha256": pin})
            previous = pins.get(ref.relative_path)
            _require(previous is None or previous == ref, "PIN_CONFLICT", name, "Conflicting pin")
            pins[ref.relative_path] = ref
    for ref in (registry, schema):
        _require(pins.get(ref.relative_path) == ref, "PIN_MISSING", ref.path, "Missing declared pin")
    for name in ("compile_task.py", "m02_m04_prepare.py", "m01_data_R02.py",
                 "m01_photography_R02.py", "m01_photography.py"):
        relative = (engine / name).relative_to(runtime).as_posix()
        _require(relative in cfg["core_files"], "CORE_PIN_MISSING", relative, "Core pin required")
    # Check exact declared test approval locations BEFORE reading their bytes.
    policy = _ref(runtime, cfg["approval_policy"])
    state = _ref(runtime, cfg["approval_state"])
    _require(policy.path == engine / "审批权限策略.json" and state.path == engine / "审批当前状态.json",
             "APPROVAL_PATH_FORBIDDEN", engine, "Only declared isolated V1 test store is supported")
    for ref in (policy, state):
        _require(ref.relative_path not in pins or pins[ref.relative_path] == ref,
                 "PIN_CONFLICT", ref.path, "Conflicting approval pin")
        pins[ref.relative_path] = ref
    # Establish pinned TEST_ONLY provenance before reading runtime/approval bytes.
    ev = evidence.read_object()
    _require(ev.get("status") == "TEST_ONLY" and ev.get("fixture_model", {}).get("mode") == "MOCK_TEST",
             "FIXTURE_EVIDENCE_INVALID", evidence.path, "Approved TEST_ONLY evidence required")
    declared = {x["path"].replace("\\", "/"): x["sha256"] for x in ev["files"]}
    _require(declared == cfg["fixture_files"], "FIXTURE_MANIFEST_MISMATCH", evidence.path,
             "Fixture pins must exactly match the supplied provenance manifest")
    issues = []
    for name, path in (("RUNTIME_ROOT", runtime), ("ENGINE_ROOT", engine),
                       ("FIXTURE_ROOT", fixtures), ("TEMPLATE_ROOT", template_root),
                       ("OUTPUT_ROOT", output)):
        if not path.is_dir():
            issues.append(Issue(name + "_MISSING", str(path), "Directory does not exist; not created"))
    for ref in pins.values():
        try:
            ref.read_bytes()
        except (OSError, RuntimeProfileError) as exc:
            issues.append(_issue(exc))
    route = routing.read_object()
    _require(route.get("TEST_ONLY") is True, "ROUTING_NOT_TEST_ONLY", routing.path, "Test routing required")

    def native_ref(value):
        _require(isinstance(value, Mapping) and "path" in value and "sha256" in value,
                 "REFERENCE_INVALID", routing.path, "Native path/SHA reference required")
        path = _inside(runtime, value["path"], native=True)
        ref = pins.get(path.relative_to(runtime).as_posix())
        _require(ref is not None and ref.sha256 == value["sha256"],
                 "REFERENCE_PIN_MISMATCH", path, "Native reference not in verified pins")
        return ref

    _require(native_ref(route["asset_source"]["registry_ref"]) == registry,
             "REGISTRY_REFERENCE_MISMATCH", routing.path, "Registry mismatch")
    _require(native_ref(route["asset_source"]["schema_ref"]) == schema,
             "SCHEMA_REFERENCE_MISMATCH", routing.path, "Schema mismatch")
    _require(_inside(runtime, route["asset_source"]["registry_path"], native=True) == registry.path,
             "REGISTRY_REFERENCE_MISMATCH", routing.path, "Registry path mismatch")
    _require(_inside(runtime, route["production_routing"]["output_root"], native=True) == output,
             "OUTPUT_REFERENCE_MISMATCH", routing.path, "Output path mismatch")
    approval = route["approval_management"]
    _require(approval.get("environment") == "ISOLATED_TECHNICAL"
             and approval.get("policy_file") == policy.path.name
             and approval.get("state_file") == state.path.name,
             "APPROVAL_ROUTING_FORBIDDEN", routing.path, "Approval routing is not isolated")
    templates = {}
    for module, item in route["production_routing"]["modules"].items():
        _require(re.fullmatch(r"M0[1-4](?:_[A-Za-z0-9]+)*", module),
                 "MODULE_NOT_DETAIL", module, "DETAIL module required")
        entry, template = native_ref(item["entry"]), native_ref(item["template"])
        _require(entry.path == engine / "compile_task.py" and template.path.is_relative_to(template_root),
                 "MODULE_REFERENCE_INVALID", module, "Unexpected entry/template boundary")
        _require(isinstance(item.get("template_version"), str) and item["template_version"],
                 "TEMPLATE_VERSION_MISSING", module, "Template version required")
        templates[module] = _freeze({"reference": template, "version": item["template_version"],
                                   "photo_objects": item.get("photo_objects", [])})
    _require(templates, "TEMPLATES_REQUIRED", routing.path, "Explicit templates required")
    try:
        policy_data, state_data = policy.read_object(), state.read_object()
        _require(policy_data.get("test_only") is True and policy_data.get("approvers") == {},
                 "APPROVAL_NOT_TEST_ONLY", policy.path, "Empty test authority required")
        _require(state_data.get("revision") == 0 and state_data.get("events") == [],
                 "APPROVAL_STATE_NOT_EMPTY", state.path, "This batch requires an unused test store")
    except OSError as exc:
        issues.append(_issue(exc))
    dependencies = {}
    try:
        result = validate_registry(registry.read_object())
        dependencies["v2_registry_schema"] = result
        if not result["valid"]:
            issues.append(Issue("V2_REGISTRY_INVALID", str(registry.path), str(result["errors"])))
    except (OSError, ValueError) as exc:
        dependencies["v2_registry_schema"] = {"valid": False, "error": str(exc)}
        issues.append(_issue(exc))
    python_path = Path(cfg["python_executable"])
    _require(python_path.is_absolute(), "PYTHON_PATH_INVALID", python_path, "Explicit interpreter required")
    try:
        pillow = importlib.metadata.version("Pillow")
    except importlib.metadata.PackageNotFoundError:
        pillow = None
    dependencies.update(python_executable=str(python_path), python_version=".".join(map(str, sys.version_info[:3])),
                        pillow_version=pillow, pwsh_path=shutil.which("pwsh"),
                        Json_Schema="UNVERIFIED", native_registry_contract="BLOCKED_UNVERIFIED",
                        task_plan_native_contract="BLOCKED_UNVERIFIED", output_write_test="NOT_EXECUTED",
                        PIL_Image_import="NOT_RETESTED", fixture_model=ev.get("fixture_model", {}),
                        product_facts="TEST_ONLY_NOT_AUTHORITATIVE",
                        image_status="SHA_VERIFIED_NOT_VISUALLY_VALIDATED",
                        native_task_context="NOT_EXECUTED")
    if python_path.resolve() != Path(sys.executable).resolve() or sys.version_info[:3] != (3, 14, 7):
        issues.append(Issue("PYTHON_ENVIRONMENT_MISMATCH", str(python_path), "Expected current Python 3.14.7"))
    if pillow != "12.3.0":
        issues.append(Issue("PILLOW_ENVIRONMENT_MISMATCH", "Pillow", "Expected existing Pillow 12.3.0"))
    optional = {}
    for name in ("prdprefill", "scene_gate"):
        optional[name] = _ref(runtime, cfg[name]) if cfg.get(name) is not None else None
        if optional[name] is not None:
            ref = optional[name]
            _require(pins.get(ref.relative_path) == ref, "PIN_MISSING", ref.path, "Dependency pin required")
        dependencies[name] = "BLOCKED_UNVERIFIED" if optional[name] else "BLOCKED_MISSING"
        issues.append(Issue(name.upper() + "_UNVERIFIED", name,
                            "Authoritative dependency not validated; test stubs are not authority"))
    issues.append(Issue("V1_REGISTRY_CONTRACT_UNVERIFIED", str(registry.path),
                        "V2 Schema is not the missing V1 contract; no native validator executed"))
    issues.append(Issue("OUTPUT_WRITABILITY_UNVERIFIED", str(output),
                        "Directory checked without writing; production write ability not proven"))
    snapshot = {"config": config.sha256, "routing": routing.sha256,
                "runtime_root": str(runtime), "files": {k: v.sha256 for k, v in pins.items()},
                "dependencies": dependencies, "issues": [vars(x) for x in issues]}
    return RuntimeProfile(prep, runtime, engine, fixtures, output, template_root, config,
                          routing, registry, schema, evidence, optional["prdprefill"],
                          optional["scene_gate"], _freeze(templates), _freeze(pins),
                          _freeze(dependencies), tuple(issues), _digest(snapshot))


@dataclass(frozen=True)
class TaskStep:
    input_ref: FileReference
    input_data: Mapping
    task: Mapping
    manifest: Mapping
    binding: Mapping
    task_data: Mapping
    request_bundle: Mapping
    references: tuple[FileReference, ...]
    template: FileReference
    template_version: str
    output_root: Path


@dataclass(frozen=True)
class TaskPlan:
    profile_sha256: str
    steps: tuple[TaskStep, ...]
    plan_sha256: str
    blockers: tuple[Issue, ...]
    structure_valid: bool = field(default=True, init=False)
    native_contract_status: str = field(default="BLOCKED_UNVERIFIED", init=False)
    status: str = field(default="BLOCKED", init=False)
    approval_status: str = field(default="NOT_AUTHORIZED", init=False)
    production_authorized: bool = field(default=False, init=False)


def _identity(value, location):
    _require(isinstance(value, str) and value.strip() == value and bool(value)
             and not any(c in value for c in "/\\:\x00\r\n"),
             "IDENTITY_INVALID", location, "Nonempty native identity required")


def build_task_plan(profile, input_paths):
    """Preserve V1 JSON trees and caller's explicit step order, with no execution.

    Local minimum checks can succeed while the native Task/Binding/Manifest
    contract remains BLOCKED_UNVERIFIED. No TaskEnvelope/production rules added.
    """
    _require(isinstance(input_paths, Sequence) and not isinstance(input_paths, (str, bytes))
             and bool(input_paths), "TASK_INPUTS_REQUIRED", "input_paths", "Ordered inputs required")
    profile.verify_integrity()
    steps, identities = [], set()
    for input_path in input_paths:
        path = _inside(profile.runtime_root, input_path)
        ref = profile.files.get(path.relative_to(profile.runtime_root).as_posix())
        _require(ref is not None and path.is_relative_to(profile.fixture_root),
                 "INPUT_NOT_DECLARED", path, "Input must be a pinned test fixture")
        data = ref.read_object()
        task = data.get("task")
        _require(isinstance(task, dict), "TASK_OBJECT_REQUIRED", path, "Native task object required")
        for key in ("product_id", "task_id", "run_id", "module_id", "photo_object_id"):
            _identity(task.get(key), key)
        _require(task.get("is_mock") is True and data.get("approval_instructions", []) == [],
                 "TASK_NOT_TEST_ONLY", path, "No real task or approval instruction in this batch")
        module = task["module_id"]
        _require(module in profile.templates, "MODULE_NOT_DETAIL", module, "Unconfigured DETAIL module")
        identity = tuple(task[k] for k in ("product_id", "task_id", "run_id", "module_id", "photo_object_id"))
        _require(identity not in identities, "TASK_DUPLICATE", identity, "Duplicate explicit step")
        identities.add(identity)
        used = {ref.relative_path: ref}

        def native_reference(value):
            _require(isinstance(value, dict) and "path" in value and "sha256" in value,
                     "REFERENCE_INVALID", path, "Native reference needs path/SHA")
            p = _inside(profile.runtime_root, value["path"], native=True)
            pinned = profile.files.get(p.relative_to(profile.runtime_root).as_posix())
            _require(pinned is not None and pinned.sha256 == value["sha256"],
                     "REFERENCE_PIN_MISMATCH", p, "Reference not in approved integrity set")
            pinned.read_bytes()
            used[pinned.relative_path] = pinned
            return pinned

        manifest_path = _inside(profile.runtime_root, data.get("manifest_path"), native=True)
        manifest_ref = profile.files.get(manifest_path.relative_to(profile.runtime_root).as_posix())
        _require(manifest_ref is not None and manifest_path.is_relative_to(profile.fixture_root),
                 "MANIFEST_NOT_DECLARED", manifest_path, "Pinned fixture manifest required")
        used[manifest_ref.relative_path] = manifest_ref
        manifest = manifest_ref.read_object()
        binding = native_reference(manifest.get("binding_ref")).read_object()
        _require(binding.get("mode") == "MOCK_TEST" and binding.get("test_only") is True,
                 "BINDING_NOT_TEST_ONLY", path, "Independent test binding required")
        _require(isinstance(binding.get("task_refs"), dict)
                 and isinstance(binding.get("asset_records"), list)
                 and isinstance(binding.get("asset_uses"), list)
                 and isinstance(binding.get("photo_uses"), dict),
                 "BINDING_STRUCTURE_INVALID", path, "Preserve native binding containers")
        _require(binding.get("product_id") == task["product_id"]
                 and binding.get("sku_id") == task.get("sku_id"),
                 "PRODUCT_ID_MISMATCH", path, "Native task/binding identity differs")
        try:
            task_ref = native_reference(binding["task_refs"][module][task["photo_object_id"]])
            bundle = binding["request_refs"][module][task["photo_object_id"]]
            template_ref = native_reference(manifest["templates"][module])
        except KeyError as exc:
            raise RuntimeProfileError("TASK_REFERENCE_MISSING", path, str(exc)) from exc
        _require(task_ref.read_object() == task, "TASK_REFERENCE_MISMATCH", task_ref.path,
                 "Input task differs from referenced native Task")
        template_info = profile.templates[module]
        _require(template_ref == template_info["reference"]
                 and manifest["templates"][module].get("version") == template_info["version"],
                 "TEMPLATE_REFERENCE_MISMATCH", path, "Template identity/version differs")
        slots = native_reference(bundle.get("slots")).read_object()
        _require(set(slots) == {"STYLE", "VISUAL", "PRODUCT", "CHARACTER", "COPY", "IMAGE", "TEXT", "FINAL"},
                 "PROMPT_SLOTS_INVALID", path, "Native eight slots required; no ninth slot")
        requests = [data.get("request"), native_reference(bundle.get("request")).read_object()]
        for request in requests:
            _require(isinstance(request, dict), "REQUEST_STRUCTURE_INVALID", path,
                     "Native request object required")
            images = request.get("referenced_image_paths", [])
            _require(isinstance(images, list), "REQUEST_STRUCTURE_INVALID", path,
                     "Image path list required")
            for image in images:
                image_path = _inside(profile.runtime_root, image, native=True)
                image_ref = profile.files.get(image_path.relative_to(profile.runtime_root).as_posix())
                _require(image_ref is not None, "IMAGE_NOT_DECLARED", image_path,
                         "Only independently pinned test image paths allowed")
                image_ref.read_bytes()
                used[image_ref.relative_path] = image_ref
        task_data = native_reference(manifest.get("task_data")).read_object()
        photos = task_data.get("photo_tasks")
        _require(isinstance(photos, list) and bool(photos), "TASK_DATA_INVALID", path,
                 "Native photo_tasks required")
        selected = [p for p in photos if isinstance(p, dict)
                    and isinstance(p.get("binding"), dict)
                    and p["binding"].get("photo_object_id") == task["photo_object_id"]
                    and p["binding"].get("template_id") == module]
        _require(len(selected) == 1, "TEMPLATE_REFERENCE_MISMATCH", path,
                 "Explicit photo task/template selection required")
        selected_photo = selected[0]
        _require(selected_photo.get("product_id") == task["product_id"]
                 and selected_photo.get("sku_id") == task.get("sku_id"),
                 "PRODUCT_ID_MISMATCH", path, "Photo task identity differs")
        _require(selected_photo["binding"].get("template_version") == template_info["version"]
                 and selected_photo["binding"].get("template_sha256") == template_ref.sha256
                 and native_reference(selected_photo["binding"].get("template_ref")) == template_ref,
                 "TEMPLATE_REFERENCE_MISMATCH", path, "Photo task template differs")

        def check_refs(value):
            if isinstance(value, dict):
                if "path" in value:
                    native_reference(value)
                for child in value.values():
                    check_refs(child)
            elif isinstance(value, list):
                for child in value:
                    check_refs(child)

        for value in (data, manifest, binding, task_data):
            check_refs(value)
        for key in ("project_root", "scene_root"):
            _inside(profile.runtime_root, binding.get(key), native=True)
        for key in ("product_master", "selector"):
            master = native_reference(binding.get(key)).read_object()
            _require(master.get("product_id") == task["product_id"],
                     "PRODUCT_ID_MISMATCH", key, "Native source identity differs")
        steps.append(TaskStep(ref, _freeze(data), _freeze(task), _freeze(manifest), _freeze(binding),
                              _freeze(task_data), _freeze(bundle), tuple(used.values()),
                              template_ref, template_info["version"], profile.output_root))
    profile.verify_integrity()
    fingerprint = _digest({"profile": profile.profile_sha256,
                           "ordered_inputs": [{"path": str(s.input_ref.path), "sha256": s.input_ref.sha256}
                                              for s in steps]})
    blockers = profile.issues + (Issue("TASKPLAN_NATIVE_CONTRACT_UNVERIFIED", "Task/Binding/Manifest",
                                       "No authoritative native TaskPlan Schema/Validator supplied or executed"),)
    return TaskPlan(profile.profile_sha256, tuple(steps), fingerprint, blockers)
