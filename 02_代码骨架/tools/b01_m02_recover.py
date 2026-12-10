"""Restore verified M02 preparation copies into a NEW local directory only.

Run with -B. Does not execute archive code, install dependencies, alter pins,
restore redacted files into runtime, or overwrite historical materials.
"""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import sys
import zipfile


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def member(z, name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
        raise ValueError("UNSAFE_ARCHIVE_MEMBER")
    return z.read(name)


def write_new(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)


def save(path, value):
    write_new(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def recover(package, target):
    target = Path(target).resolve()
    if target.exists():
        raise ValueError("NEW_RECOVERY_DIRECTORY_REQUIRED")
    with zipfile.ZipFile(package) as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            raise ValueError("DUPLICATE_ARCHIVE_MEMBERS")
        manifest = json.loads(member(z, "PACKAGE_SHA256.json"))
        pins = {row["relative_path"]: row for row in manifest}
        if len(pins) != len(manifest):
            raise ValueError("DUPLICATE_MANIFEST_MEMBERS")
        # Verify the entire declared priority package before writing anything.
        for name, row in pins.items():
            raw = member(z, name)
            if len(raw) != row["bytes"] or sha(raw) != row["sha256"]:
                raise ValueError("PACKAGE_SHA_MISMATCH: " + name)
        rows = list(csv.DictReader(io.StringIO(member(z,
            "manifests/05_16运行副本及18Fixtures逐项核验_R01.csv").decode("utf-8-sig"))))
        report = {"test_only": True, "production_authorized": False,
                  "package_sha256": sha(Path(package).read_bytes()),
                  "verified_package_files": len(pins), "copies": [], "blockers": []}
        target.mkdir(parents=True)
        for row in rows:
            original = row["relative_path"].split("/runtime_v1/", 1)[1]
            raw = member(z, row["package_relative_path"])
            exact = row["package_exact_original"] == "True"
            if sha(raw) != row["package_sha256"]:
                raise ValueError("COPY_SHA_MISMATCH")
            destination = target / ("runtime_v1" if exact else "review_only") / original
            if not destination.resolve().is_relative_to(target):
                raise ValueError("RESTORE_PATH_ESCAPE")
            if exact and sha(raw) != row["expected_sha256"]:
                raise ValueError("AUTHORITY_SHA_MISMATCH")
            write_new(destination, raw)
            report["copies"].append({"member": row["package_relative_path"],
                "destination": destination.relative_to(target).as_posix(),
                "expected_original_sha256": row["expected_sha256"], "copy_sha256": sha(raw),
                "status": "EXACT_COPY" if exact else "REVIEW_ONLY_NOT_RUNTIME"})
            if not exact:
                report["blockers"].append({"path": original, "code": "EXACT_SOURCE_MISSING"})
        # Retain provided test approval files, never create approvals.
        for name in names:
            if name.startswith("assets/V2/") and name.endswith(("/审批权限策略.json", "/审批当前状态.json")):
                relative = name.split("/runtime_v1/", 1)[1]
                raw = member(z, name)
                if sha(raw) != pins[name]["sha256"]:
                    raise ValueError("APPROVAL_COPY_SHA_MISMATCH")
                write_new(target / "runtime_v1" / relative, raw)
        (target / "runtime_v1/work").mkdir()
        for name in ("README.md", "PACKAGE_SHA256.json"):
            write_new(target / "source_manifest" / name, member(z, name))
        # New descriptor, not a recovered historical approval or profile.
        originals = {row["relative_path"].split("/runtime_v1/", 1)[1]: row["expected_sha256"] for row in rows}
        ref = lambda path: {"path": path, "sha256": originals[path]}
        fixture_pins = {k: v for k, v in originals.items() if k.startswith("fixtures/")}
        evidence = {"status": "TEST_ONLY", "fixture_model": {"mode": "MOCK_TEST"},
                    "provenance": "B01 recovery inventory; missing exact copies remain missing",
                    "files": [{"path": k, "sha256": v} for k, v in fixture_pins.items()]}
        save(target / "fixture_inventory.B01.json", evidence)
        def native_ref(path):
            return {"path": str(target / "runtime_v1" / path), "sha256": originals[path]}

        route = {"TEST_ONLY": True, "generation_enabled": False, "production_authorized": False,
                 "status": "BLOCKED_ROUTING_REQUIRES_EXACT_DEPENDENCIES",
                 "asset_source": {"registry_ref": native_ref("registry/test_asset_registry.json"),
                                  "schema_ref": native_ref("schema/registry.v2.schema.json"),
                                  "registry_path": str(target / "runtime_v1/registry/test_asset_registry.json")},
                 "production_routing": {"output_root": str(target / "runtime_v1/work"),
                     "modules": {"M02_T01": {"entry": native_ref("engine/compile_task.py"),
                         "template": native_ref("templates/M02_T01_TEST_TEMPLATE.svg"),
                         "template_version": "R04", "photo_objects": ["scene-photo-1"]}}},
                 "approval_management": {"environment": "ISOLATED_TECHNICAL",
                     "policy_file": "审批权限策略.json", "state_file": "审批当前状态.json"}}
        save(target / "routing.B01.json", route)
        cfg = {"test_only": True, "runtime_root": "runtime_v1", "engine_root": "engine",
               "fixture_root": "fixtures", "template_root": "templates", "output_root": "work",
               "routing": {"path": "routing.B01.json", "sha256": sha((target / "routing.B01.json").read_bytes())},
               "registry": ref("registry/test_asset_registry.json"), "schema": ref("schema/registry.v2.schema.json"),
               "fixture_evidence": {"path": "fixture_inventory.B01.json", "sha256": sha((target / "fixture_inventory.B01.json").read_bytes())},
               "core_files": {k: v for k, v in originals.items() if k not in fixture_pins},
               "fixture_files": fixture_pins, "python_executable": sys.executable,
               "prdprefill": None, "scene_gate": None}
        for field, name in (("approval_policy", "审批权限策略.json"), ("approval_state", "审批当前状态.json")):
            path = "engine/" + name
            cfg[field] = {"path": path, "sha256": sha((target / "runtime_v1" / path).read_bytes())}
        save(target / "device.company.json", cfg)
        save(target / "recovery.json", report)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--target", required=True, type=Path)
    args = parser.parse_args()
    report = recover(args.package, args.target)
    print(json.dumps({"verified": report["verified_package_files"],
                      "exact": sum(r["status"] == "EXACT_COPY" for r in report["copies"]),
                      "missing_exact": len(report["blockers"]), "production_authorized": False}))
