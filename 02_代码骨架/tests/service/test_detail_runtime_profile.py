"""Real files and approved TEST_ONLY data; no V1 execution and no Mock Reader."""
import copy
from dataclasses import FrozenInstanceError
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from ecommerce_visual.production.detail.runtime_profile import (
    RuntimeProfileError, build_task_plan, load_runtime_profile,
)


PROJECT = Path(__file__).resolve().parents[3]
DELIVERIES = PROJECT / "03_交付产物"
PREPARATION = DELIVERIES / "20261209_DETAIL_02D-3B前置环境准备_R01"
ROUTING = DELIVERIES / "20261209_DETAIL_02D-3B前置环境准备_R02/runtime_overlay"
SOURCE_ROOT = PREPARATION / "runtime_v1"
ROUTING_NAME = "engine/当前显式任务执行入口_GLOBAL_R01.json"
COPIES = DELIVERIES / "20261209_DETAIL_02D-3B前置环境准备_R03/06_运行副本SHA核验_R02.json"
MANIFEST_NAME = "05_测试Fixtures清单_R01.json"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def descriptor(prep, routing, runtime):
    manifest = read(prep / MANIFEST_NAME)
    core = {}
    for row in read(COPIES)["copies"]:
        relative = (PROJECT / row["copy"]).relative_to(SOURCE_ROOT).as_posix()
        # Code/template/Schema copies remain byte-identical even in negative tests.
        core[relative] = row["copy_sha256"]
    fixtures = {x["path"].replace("\\", "/"): x["sha256"] for x in manifest["files"]}
    ref = lambda path: {"path": path, "sha256": sha(runtime / path)}
    return {
        "test_only": True, "runtime_root": "runtime_v1", "engine_root": "engine",
        "fixture_root": "fixtures", "template_root": "templates", "output_root": "work",
        "routing": {"path": ROUTING_NAME, "sha256": sha(routing / ROUTING_NAME)},
        "registry": ref("registry/test_asset_registry.json"),
        "schema": ref("schema/registry.v2.schema.json"),
        "fixture_evidence": {"path": MANIFEST_NAME, "sha256": sha(prep / MANIFEST_NAME)},
        "core_files": core, "fixture_files": fixtures,
        "approval_policy": ref("engine/审批权限策略.json"),
        "approval_state": ref("engine/审批当前状态.json"),
        "python_executable": sys.executable, "prdprefill": None, "scene_gate": None,
    }


class RuntimeProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="detail_3b_")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.prep = self.base / "preparation"; self.prep.mkdir()
        self.root = self.prep / "runtime_v1"
        # Copy only the reviewed 16+18 files and two test approval files. Do not
        # traverse the historical Edge render_check browser profile/caches.
        self.root.mkdir()
        declared = {str((PROJECT / row["copy"]).relative_to(SOURCE_ROOT))
                    for row in read(COPIES)["copies"]}
        declared.update(row["path"] for row in read(PREPARATION / MANIFEST_NAME)["files"])
        declared.update({"engine/审批权限策略.json", "engine/审批当前状态.json"})
        for name in declared:
            target = self.root / name
            self.assertTrue(target.resolve().is_relative_to(self.root))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SOURCE_ROOT / name, target)
        (self.root / "work").mkdir()
        self.route = self.base / "routing"; (self.route / "engine").mkdir(parents=True)
        self.fixture_paths = [x["path"].replace("\\", "/") for x in read(PREPARATION / MANIFEST_NAME)["files"]]
        self.json_paths = [self.root / p for p in self.fixture_paths if p.endswith(".json")]
        old, new = str(SOURCE_ROOT.resolve()), str(self.root)

        def relocate(value):
            if isinstance(value, str):
                return new + value[len(old):] if value.startswith(old) else value
            if isinstance(value, dict):
                return {k: relocate(v) for k, v in value.items()}
            if isinstance(value, list):
                return [relocate(v) for v in value]
            return value

        for path in self.json_paths:
            value = read(path); updated = relocate(value)
            if updated != value:
                write(path, updated)
        write(self.route / ROUTING_NAME, relocate(read(ROUTING / ROUTING_NAME)))
        self.evidence = copy.deepcopy(read(PREPARATION / MANIFEST_NAME))
        self.refresh()

    def refresh(self):
        """Mechanical test-only relocation/ref rehashing, not a production parser."""
        def update(value):
            changed = False
            if isinstance(value, dict):
                if "path" in value and "sha256" in value:
                    path = Path(value["path"])
                    if path.is_absolute() and path.is_relative_to(self.root) and path.is_file():
                        h = sha(path)
                        if value["sha256"] != h:
                            value["sha256"] = h; changed = True
                for child in value.values():
                    changed = update(child) or changed
            elif isinstance(value, list):
                for child in value:
                    changed = update(child) or changed
            return changed
        for _ in range(12):
            changed = False
            for path in self.json_paths:
                value = read(path)
                if update(value):
                    write(path, value); changed = True
            if not changed:
                break
        else:
            self.fail("Test fixture reference graph did not stabilize")
        value = read(self.route / ROUTING_NAME)
        update(value); write(self.route / ROUTING_NAME, value)
        for row in self.evidence["files"]:
            path = self.root / row["path"]
            row["sha256"] = sha(path); row["bytes"] = path.stat().st_size
        write(self.prep / MANIFEST_NAME, self.evidence)
        self.cfg = descriptor(self.prep, self.route, self.root)
        self.config_path = self.base / "device.detail.test.json"
        write(self.config_path, self.cfg)

    def load(self, *, persist=True):
        if persist:
            write(self.config_path, self.cfg)
        return load_runtime_profile(self.config_path, sha256=sha(self.config_path),
                                    preparation_root=self.prep, routing_root=self.route)

    def change(self, name, fn):
        path = self.root / name
        value = read(path); fn(value); write(path, value)
        self.refresh()

    def error(self, code, fn):
        with self.assertRaises(RuntimeProfileError) as raised:
            fn()
        self.assertEqual(raised.exception.code, code)

    def test_approved_original_files_location_and_registry_validation(self):
        # This is the unmodified reviewed preparation, not the derived fixture.
        cfg = descriptor(PREPARATION, ROUTING, SOURCE_ROOT)
        config_path = self.base / "original-device.detail.test.json"; write(config_path, cfg)
        profile = load_runtime_profile(config_path, sha256=sha(config_path),
                                       preparation_root=PREPARATION, routing_root=ROUTING)
        self.assertEqual(profile.engine_root, (SOURCE_ROOT / "engine").resolve())
        self.assertTrue(profile.dependencies["v2_registry_schema"]["valid"])
        self.assertEqual(profile.config_status, "BLOCKED")
        self.assertFalse(profile.production_authorized)
        plan = build_task_plan(profile, ["fixtures/input.json"])
        self.assertTrue(plan.structure_valid)
        self.assertEqual(plan.native_contract_status, "BLOCKED_UNVERIFIED")
        self.assertEqual(plan.steps[0].task["product_id"], "TEST_PRODUCT_001")
        profile.verify_integrity()

    def test_valid_location_is_not_production_authorization(self):
        p = self.load()
        self.assertEqual(p.output_root, self.root / "work")
        self.assertFalse(p.production_authorized)
        self.assertEqual(p.dependencies["native_registry_contract"], "BLOCKED_UNVERIFIED")
        self.assertTrue(p.dependencies["v2_registry_schema"]["valid"])
        self.assertIn("V1_REGISTRY_CONTRACT_UNVERIFIED", [x.code for x in p.issues])

    def test_missing_runtime_is_reported_without_creation(self):
        shutil.rmtree(self.root)
        p = self.load()
        self.assertIn("RUNTIME_ROOT_MISSING", [i.code for i in p.issues])
        self.assertFalse(self.root.exists())

    def test_missing_routing(self):
        (self.route / ROUTING_NAME).unlink()
        with self.assertRaises(FileNotFoundError):
            self.load()

    def test_missing_registry(self):
        (self.root / "registry/test_asset_registry.json").unlink()
        self.assertFalse(self.load().dependencies["v2_registry_schema"]["valid"])

    def test_missing_schema(self):
        path = self.root / "schema/registry.v2.schema.json"; path.unlink()
        self.assertTrue(any(i.code == "FileNotFoundError" for i in self.load().issues))
        self.assertFalse(path.exists())

    def test_missing_prdprefill_and_scene_gate_remain_blocked(self):
        p = self.load()
        self.assertIsNone(p.prdprefill)
        self.assertIsNone(p.scene_gate)
        self.assertEqual(p.dependencies["prdprefill"], "BLOCKED_MISSING")
        self.assertEqual(p.dependencies["scene_gate"], "BLOCKED_MISSING")

    def test_missing_template(self):
        path = self.root / "templates/M02_T01_TEST_TEMPLATE.svg"; path.unlink()
        p = self.load()
        self.assertTrue(any(i.code == "FileNotFoundError" for i in p.issues))
        self.assertFalse(path.exists())

    def test_missing_output_directory(self):
        path = self.root / "work"; shutil.rmtree(path)
        self.assertIn("OUTPUT_ROOT_MISSING", [i.code for i in self.load().issues])
        self.assertFalse(path.exists())

    def test_output_root_is_file(self):
        path = self.root / "work"; shutil.rmtree(path); path.write_bytes(b"not a directory")
        self.assertIn("OUTPUT_ROOT_MISSING", [i.code for i in self.load().issues])

    def test_absolute_device_paths_rejected(self):
        self.cfg["output_root"] = str(self.root / "work")
        self.error("ABSOLUTE_PATH_FORBIDDEN", self.load)

    def test_parent_traversal_rejected(self):
        self.cfg["output_root"] = "../outside"
        self.error("PATH_TRAVERSAL", self.load)

    def test_source_sha_mismatch(self):
        (self.root / "engine/compile_task.py").write_bytes(b"replaced code must never execute")
        p = self.load()
        self.assertIn("SHA_MISMATCH", [i.code for i in p.issues])
        self.error("SHA_MISMATCH", p.verify_integrity)

    def test_configuration_sha_mismatch(self):
        self.error("SHA_MISMATCH", lambda: load_runtime_profile(
            self.config_path, sha256="0" * 64, preparation_root=self.prep, routing_root=self.route))

    def test_runtime_replacement_after_snapshot(self):
        p = self.load()
        (self.root / "engine/m01_data_R02.py").write_bytes(b"not imported")
        self.error("SHA_MISMATCH", lambda: build_task_plan(p, ["fixtures/input.json"]))

    def test_output_directory_removed_after_snapshot(self):
        p = self.load()
        shutil.rmtree(self.root / "work")
        self.error("RUNTIME_DIRECTORY_MISSING", p.verify_integrity)

    def test_frozen_registry_validator_rejects_bad_contract(self):
        self.change("registry/test_asset_registry.json", lambda x: x.update(schema_version="invalid"))
        p = self.load()
        self.assertFalse(p.dependencies["v2_registry_schema"]["valid"])
        self.assertIn("V2_REGISTRY_INVALID", [i.code for i in p.issues])

    def test_production_approval_path_rejected_before_read(self):
        self.cfg["approval_state"] = {"path": "../production/审批当前状态.json", "sha256": "0" * 64}
        self.error("PATH_TRAVERSAL", self.load)

    def test_undeclared_approval_file_rejected_before_read(self):
        self.cfg["approval_state"] = {"path": "engine/other-state.json", "sha256": "0" * 64}
        self.error("APPROVAL_PATH_FORBIDDEN", self.load)
        self.assertFalse((self.root / "engine/other-state.json").exists())

    def test_conflicting_approval_pin_is_rejected(self):
        self.cfg["core_files"]["engine/审批当前状态.json"] = "0" * 64
        self.error("PIN_CONFLICT", self.load)

    def test_nonempty_test_approval_is_rejected(self):
        path = self.root / "engine/审批当前状态.json"
        value = read(path); value["events"] = [{"test_only": True}]; write(path, value)
        self.cfg["approval_state"]["sha256"] = sha(path)
        self.error("APPROVAL_STATE_NOT_EMPTY", self.load)

    def test_test_only_and_evidence_required(self):
        self.cfg["test_only"] = False
        self.error("TEST_ONLY_REQUIRED", self.load)

    def test_fixture_manifest_pin_set_must_be_exact(self):
        self.cfg["fixture_files"].pop("fixtures/request.json")
        self.error("FIXTURE_MANIFEST_MISMATCH", self.load)

    def test_provenance_must_remain_test_only(self):
        evidence = self.prep / MANIFEST_NAME
        value = read(evidence); value["status"] = "PRODUCTION"; write(evidence, value)
        self.cfg["fixture_evidence"]["sha256"] = sha(evidence)
        self.error("FIXTURE_EVIDENCE_INVALID", self.load)

    def test_profile_and_nested_values_are_immutable(self):
        p = self.load()
        with self.assertRaises(FrozenInstanceError):
            p.production_authorized = True
        with self.assertRaises(TypeError):
            p.files["new"] = None
        with self.assertRaises(TypeError):
            p.dependencies["v2_registry_schema"]["valid"] = False

    def test_task_plan_preserves_native_trees_and_inputs(self):
        p = self.load()
        before = {path: sha(path) for path in self.json_paths}
        plan = build_task_plan(p, ["fixtures/input.json"])
        step = plan.steps[0]
        self.assertEqual(step.task["task_id"], "TEST_TASK_001")
        self.assertEqual(step.input_data["task"], step.task)
        self.assertIn("task_refs", step.binding)
        self.assertIn("asset_records", step.binding)
        self.assertIn("asset_uses", step.binding)
        self.assertIn("photo_uses", step.binding)
        self.assertEqual(step.template_version, "R04")
        self.assertEqual(plan.approval_status, "NOT_AUTHORIZED")
        self.assertEqual(plan.status, "BLOCKED")
        self.assertFalse(plan.production_authorized)
        self.assertEqual(before, {path: sha(path) for path in self.json_paths})
        with self.assertRaises(TypeError):
            step.task["product_id"] = "changed"

    def test_task_plan_repeated_generation_is_stable(self):
        p = self.load()
        a = build_task_plan(p, ["fixtures/input.json"])
        b = build_task_plan(p, ["fixtures/input.json"])
        self.assertEqual(a.plan_sha256, b.plan_sha256)
        self.assertEqual(a.steps, b.steps)

    def test_duplicate_step_rejected(self):
        p = self.load()
        self.error("TASK_DUPLICATE", lambda: build_task_plan(p, ["fixtures/input.json"] * 2))

    def test_missing_task_structure(self):
        self.change("fixtures/input.json", lambda x: x.pop("task"))
        self.error("TASK_OBJECT_REQUIRED", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_input_absolute_path_rejected(self):
        p = self.load()
        self.error("ABSOLUTE_PATH_FORBIDDEN", lambda: build_task_plan(p, [str(self.root / "fixtures/input.json")]))

    def test_non_object_task_rejected(self):
        self.change("fixtures/input.json", lambda x: x.update(task=[]))
        self.error("TASK_OBJECT_REQUIRED", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_missing_native_photo_task_container(self):
        self.change("fixtures/task_data.json", lambda x: x.pop("photo_tasks"))
        self.error("TASK_DATA_INVALID", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_invalid_product_identity(self):
        self.change("fixtures/input.json", lambda x: x["task"].update(product_id="../bad"))
        self.error("IDENTITY_INVALID", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_invalid_task_identity(self):
        self.change("fixtures/input.json", lambda x: x["task"].update(task_id=""))
        self.error("IDENTITY_INVALID", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_non_detail_module(self):
        self.change("fixtures/input.json", lambda x: x["task"].update(module_id="MAIN"))
        self.error("MODULE_NOT_DETAIL", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_missing_manifest_reference(self):
        self.change("fixtures/input.json", lambda x: x.update(manifest_path=str(self.root / "fixtures/absent.json")))
        self.error("MANIFEST_NOT_DECLARED", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_missing_binding_reference(self):
        self.change("fixtures/manifest.json", lambda x: x.pop("binding_ref"))
        self.error("REFERENCE_INVALID", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_bad_asset_reference(self):
        self.change("fixtures/binding.json", lambda x: x["asset_records"].append(
            {"path": str(self.root / "fixtures/unapproved.png"), "sha256": "0" * 64}))
        self.error("REFERENCE_PIN_MISMATCH", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_undeclared_raw_image_path(self):
        self.change("fixtures/input.json", lambda x: x["request"].update(
            referenced_image_paths=[str(self.root / "fixtures/unapproved.png")]))
        self.error("IMAGE_NOT_DECLARED", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_bad_template_version(self):
        self.change("fixtures/manifest.json", lambda x: x["templates"]["M02_T01"].update(version="unapproved"))
        self.error("TEMPLATE_REFERENCE_MISMATCH", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_native_contract_identity_mismatch(self):
        self.change("fixtures/binding.json", lambda x: x.update(product_id="OTHER_PRODUCT"))
        self.error("PRODUCT_ID_MISMATCH", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_no_ninth_prompt_slot(self):
        self.change("fixtures/requests/slots.json", lambda x: x.update(NINTH="not allowed"))
        self.error("PROMPT_SLOTS_INVALID", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_approval_instructions_are_never_consumed(self):
        self.change("fixtures/input.json", lambda x: x.update(approval_instructions=[{"action": "forbidden"}]))
        self.error("TASK_NOT_TEST_ONLY", lambda: build_task_plan(self.load(), ["fixtures/input.json"]))

    def test_two_device_roots_do_not_depend_on_cwd(self):
        first = self.load()
        location = Path.cwd()
        try:
            os.chdir(self.base)
            second = self.load()
        finally:
            os.chdir(location)
        self.assertEqual(first.profile_sha256, second.profile_sha256)
        original_cfg = descriptor(PREPARATION, ROUTING, SOURCE_ROOT)
        other = self.base / "other-device.json"; write(other, original_cfg)
        original = load_runtime_profile(other, sha256=sha(other),
                                        preparation_root=PREPARATION, routing_root=ROUTING)
        self.assertNotEqual(first.runtime_root, original.runtime_root)
        self.assertNotEqual(first.profile_sha256, original.profile_sha256)


if __name__ == "__main__":
    unittest.main(verbosity=2)
