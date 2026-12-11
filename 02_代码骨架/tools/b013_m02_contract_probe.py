"""B01.3 independent dependency probes, NOT a complete M02 fixture generator.

Only fields defined by pinned V1 Registry/scene Schemas are generated. The seven
native Task/Binding/Manifest-related files remain blocked by the missing full
contract. No RuntimeProfile flags are changed, no TaskPlan/PRE/POST is invoked.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess

PINS = {
    "schema": "07c9bbe55f97f9a47e3ba518c49025736f3c452609af8c554be019bca3fe9d25",
    "native_validator": "9394bd9b0c67259e782ea8ff71fa4f831517fd63dc81d181ef79e7ef4026cc61",
    "scene_gate": "d32361051731e052dd29afdd173dfb644c8a655abb3abe726e879415b04842e4",
    "scene_schema": "f1b161ae4dc3d0f0c66d4aac44a6e2261c0fef8035c7236eded0ccc025810f6b",
    "scene_policy": "41785ce5e021bbcdff3ae9be18984c22a8bf250ccd95963b3038d0e33161683a",
    "module_index": "402b2342f5633274d890001623fe399dd5ea86004d52f97ec3c051fbaf707f6f",
}
ORIGIN = "GENERATED_TEST_ONLY"
VERSION = "B01.3_R01"
POLICY = "11-全局前置约束/11_全局场景约束.json"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_pin(name, path):
    if sha(path) != PINS[name]:
        raise ValueError("AUTHORITY_SOURCE_SHA_MISMATCH: " + name)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def registry_data(image_sha):
    # Every native field below is present in the pinned V1 Schema. Origin/version
    # provenance is also kept in a separate manifest, not injected as a new slot.
    return {
        "schema_version": VERSION, "registry_id": ORIGIN + "_M02_REGISTRY_R01",
        "created_at": "2026-12-10T00:00:00+08:00", "root_relative_path": ".",
        "hash_manifest_path": "dataset_manifest.json",
        "assets": [{"asset_id": ORIGIN + "_IMAGE_R01", "asset_name": ORIGIN + " synthetic pixels",
                    "asset_type": "GENERATED_IMAGE", "product_id": ORIGIN + "_M02_R01", "sku_id": None,
                    "relative_path": "assets/test_product.png", "sha256": image_sha,
                    "source": ORIGIN + ": byte copy of existing TEST_ONLY synthetic pixels",
                    "provenance": VERSION + "; not a real product photo or fact; no inherited approvals",
                    "evidence_level": "UNVERIFIED", "usage_scope": [],
                    "usage_restrictions": [ORIGIN, "NO_PRODUCTION", "NO_APPROVAL_INHERITANCE"],
                    "usage_permission": "DENY", "version": VERSION, "status": "CANDIDATE",
                    "created_at": "2026-12-10T00:00:00+08:00"}],
    }


def scene_input():
    # Keys and enum values are defined by the pinned scene Schema/gate.
    # This synthetic scenario is not a business or human semantic-review approval.
    return {"task_id": ORIGIN + "_M02_B013_R01", "product_id": ORIGIN + "_M02_R01",
            "page_id": "M02_T01", "base_prompt": ORIGIN + ": unsent scene-gate dependency probe only.",
            "scene_binding": {"policy_path": POLICY, "policy_version": "1.0.0",
                "policy_sha256": PINS["scene_policy"], "applicable": True, "scene_kind": "LIFESTYLE",
                "scene_id": ORIGIN + "_SCENE", "audience_id": ORIGIN + "_AUDIENCE",
                "audience_description": "Synthetic test audience, not a commercial targeting decision",
                "place": "Synthetic room", "activity": "Synthetic sitting scenario",
                "identity_explanation": "Test chair supports the declared sitting scenario; no inferred occupation",
                "objects": [{"object_id": "TEST_CHAIR", "name": "Synthetic chair", "purpose": "Support sitting",
                             "placement": "Under the synthetic seated position", "category": "FURNITURE", "quantity": 1}],
                "marker_ids": ["TEST_CHAIR"]}}


def execution_gate(contracts):
    """User boundary: all five named contracts must have actual PASS evidence.

    This helper cannot authorize production. It refuses missing/unknown checks;
    it is not wired to native execution and does not override existing gates.
    """
    required = {"v1_registry", "prdprefill", "scene_task_adaptation", "native_task_contract", "fixture_integrity"}
    if set(contracts) != required or any(value != "PASS" for value in contracts.values()):
        raise ValueError("B013_ALL_NECESSARY_CONTRACTS_REQUIRED")
    return {"production_authorized": False, "native_execution": False,
            "status": "EVIDENCE_REVIEW_REQUIRED_NOT_EXECUTION_PERMISSION"}


def run(*, schema, native_validator, scene_gate, scene_schema, scene_root, powershell, test_image, output):
    output, scene_root = Path(output).resolve(), Path(scene_root).resolve()
    if output.exists():
        raise ValueError("NEW_DATASET_DIRECTORY_REQUIRED")
    paths = {"schema": Path(schema).resolve(), "native_validator": Path(native_validator).resolve(),
             "scene_gate": Path(scene_gate).resolve(), "scene_schema": Path(scene_schema).resolve(),
             "scene_policy": scene_root / POLICY, "module_index": scene_root / "11-全局前置约束/模块索引.json"}
    for name, path in paths.items():
        verify_pin(name, path)
    before = {name: sha(path) for name, path in paths.items()}
    image = Path(test_image).read_bytes()
    if hashlib.sha256(image).hexdigest() != "429a4a72692f37201bc9a0be4056a7f4e8bef757b6ea506a6fb170f49ac3d863":
        raise ValueError("TEST_IMAGE_SOURCE_SHA_MISMATCH")
    output.mkdir(parents=True)
    (output / "assets").mkdir()
    with (output / "assets/test_product.png").open("xb") as stream:
        stream.write(image)
    base = registry_data(hashlib.sha256(image).hexdigest())
    cases = {"valid_denied_registry": (base, True)}
    changed = copy.deepcopy(base); changed["assets"][0]["usage_permission"] = "NOT_AN_AUTHORITY_ENUM"
    cases["invalid_permission_enum"] = (changed, False)
    changed = copy.deepcopy(base); changed["assets"][0]["created_at"] = "2026-02-30"
    cases["invalid_real_calendar"] = (changed, False)
    changed = copy.deepcopy(base); changed["unregistered_native_field"] = True
    cases["unknown_root_field"] = (changed, False)
    rows = []
    for name, (data, expected) in cases.items():
        path = output / "registry_probes" / (name + ".json")
        save(path, data)
        process = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-File",
                                  str(paths["native_validator"]), "-RegistryPath", str(path),
                                  "-SchemaPath", str(paths["schema"])], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=60)
        result = json.loads(process.stdout.lstrip("\ufeff")) if process.returncode == 0 else None
        observed = result.get("valid") if result is not None else None
        strict = bool(result and result.get("require_format_validation") is True
                      and result.get("require_real_calendar_validation") is True)
        save(output / "results" / (name + ".json"), {"returncode": process.returncode,
             "stderr": process.stderr, "native_result": result})
        rows.append({"case": name, "expected_valid": expected, "observed_valid": observed,
                     "strict_flags": strict, "passed": process.returncode == 0 and observed is expected and strict})

    # Direct invocation of the unchanged pinned gate, not a copied algorithm.
    spec = importlib.util.spec_from_file_location("b013_pinned_scene_gate", paths["scene_gate"])
    gate = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate)
    payload = scene_input()
    save(output / "scene_probes/scene_input.json", payload)
    snapshot = gate.expand(scene_root, payload)
    gate.verify(scene_root, payload, snapshot)
    save(output / "scene_probes/scene_snapshot.json", snapshot)
    rows.append({"case": "native_scene_expand_verify", "passed": snapshot["generation_authorized"] is False})
    for name, mutate in (
        ("scene_policy_sha_mismatch", lambda p: p["scene_binding"].update(policy_sha256="0" * 64)),
        ("scene_inventory_overflow", lambda p: p["scene_binding"]["objects"][0].update(quantity=5)),
        ("scene_marker_missing", lambda p: p["scene_binding"].update(marker_ids=["NOT_IN_INVENTORY"])),
    ):
        altered = copy.deepcopy(payload); mutate(altered)
        save(output / "scene_probes" / (name + ".json"), altered)
        try:
            gate.expand(scene_root, altered)
        except ValueError as exc:
            rows.append({"case": name, "passed": True, "native_rejection": str(exc)})
        else:
            rows.append({"case": name, "passed": False})
    changed = copy.deepcopy(snapshot); changed["prompt"] += " unbound change"
    try:
        gate.verify(scene_root, payload, changed)
    except ValueError as exc:
        rows.append({"case": "scene_snapshot_tamper", "passed": True, "native_rejection": str(exc)})
    else:
        rows.append({"case": "scene_snapshot_tamper", "passed": False})
    helper = Path(__file__).with_name("b013_scene_schema_probe.ps1")
    process = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-File", str(helper),
                              "-SchemaPath", str(paths["scene_schema"]),
                              "-InputPath", str(output / "scene_probes/scene_input.json")],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    schema_result = json.loads(process.stdout.lstrip("\ufeff")) if process.returncode == 0 else None
    save(output / "results/scene_schema.json", {"returncode": process.returncode,
         "stderr": process.stderr, "native_result": schema_result})
    rows.append({"case": "scene_binding_schema", "passed": bool(schema_result and schema_result["valid"])})
    after = {name: sha(path) for name, path in paths.items()}
    rows.append({"case": "authority_sources_unchanged", "passed": before == after})
    manifest = {"data_origin": ORIGIN, "dataset_version": VERSION, "purpose": "DEPENDENCY_PROBES_ONLY",
                "native_seven_fixtures_created": False, "historical_originals_recovered": 0,
                "native_task_contract": "BLOCKED_UNVERIFIED", "production_authorized": False,
                "approval_inherited": False, "model_calls": 0, "PRE": "NOT_EXECUTED", "POST": "NOT_EXECUTED",
                "sources": before, "cases": rows,
                "files": [{"path": p.relative_to(output).as_posix(), "sha256": sha(p), "bytes": p.stat().st_size}
                          for p in sorted(output.rglob("*")) if p.is_file()]}
    save(output / "dataset_manifest.json", manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("schema", "native-validator", "scene-gate", "scene-schema", "scene-root", "powershell", "test-image", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    result = run(**vars(args))
    print(json.dumps({"cases": len(result["cases"]), "passed": sum(x["passed"] for x in result["cases"]),
                      "native_task_contract": result["native_task_contract"], "PRE": result["PRE"]}))
    raise SystemExit(0 if all(x["passed"] for x in result["cases"]) else 1)
