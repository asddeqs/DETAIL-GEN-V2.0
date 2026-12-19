"""Real file/factory integration for two explicitly synthetic devices."""
import copy
from dataclasses import FrozenInstanceError
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from ecommerce_visual.repositories.asset import registry as core
from ecommerce_visual.repositories.asset.reader import ReaderFactory, RegistryReader, CONFIG_VERSION
from test_asset_repository import ROOT_NAMES, REGISTRY_REF, asset, fixture


class ReaderBindingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.devices = {}
        for name in ("DEVICE_A", "DEVICE_B"):
            base = self.base / name; base.mkdir()
            project = base / "project"; project.mkdir()
            resource = base / "assets"; resource.mkdir()
            payload = name.encode("ascii")
            (resource / "asset.bin").write_bytes(payload)
            config = dict(device_id=name, roots={key: str(project) for key in ROOT_NAMES})
            config["roots"]["RESOURCE_ROOT"] = str(resource)
            config_path = base / "device.json"
            config_path.write_bytes(json.dumps(config).encode("utf-8"))
            registry = project / "registry.json"
            registry.write_bytes(json.dumps(fixture(asset(asset_name=name, relative_path="asset.bin",
                sha256=hashlib.sha256(payload).hexdigest()))).encode("utf-8"))
            self.devices[name] = dict(base=base, project=project, resource=resource,
                path=config_path, config=config, registry=registry)

    def factory(self, name="DEVICE_A", **changes):
        device = self.devices[name]
        args = dict(device_config=device["path"], registry_ref=copy.deepcopy(REGISTRY_REF),
                    expected_config_sha256=hashlib.sha256(device["path"].read_bytes()).hexdigest(),
                    expected_device_id=device["config"]["device_id"])
        args.update(changes)
        return ReaderFactory.create(**args)

    def open(self, bound_reader, **changes):
        args = dict(device_config=bound_reader.device_config, reader=bound_reader)
        args.update(changes)
        return core.JsonAssetRepository.open(args.pop("registry_ref", REGISTRY_REF), **args)

    def error(self, code, call, stage=None):
        with self.assertRaises(core.RepositoryError) as caught:call()
        self.assertEqual(caught.exception.code, code)
        self.assertIsNotNone(caught.exception.__cause__)
        if stage is not None:self.assertEqual(caught.exception.stage, stage)
        return caught.exception

    def rewrite(self, name, mutate):
        device = self.devices[name]; config = copy.deepcopy(device["config"])
        mutate(config)
        device["path"].write_bytes(json.dumps(config).encode("utf-8"))

    def test_C01_A_and_B_real_registry_and_asset_reads(self):
        for name in self.devices:
            reader = self.factory(name); repo = self.open(reader)
            self.assertEqual(repo.get("A")["records"][0]["asset_name"], name)
            self.assertEqual(repo.query()["records"][0]["asset_name"], name)
            self.assertEqual(repo.inspect_file("A", verify_sha=True)["integrity"]["status"], "MATCH")
            self.assertEqual(len(reader.calls), 1)
            self.assertEqual(reader.device_config.describe()["device_id"], name)

    def test_C02_cross_reader_both_directions(self):
        a, b = self.factory(), self.factory("DEVICE_B")
        for config, reader in [(a.device_config, b), (b.device_config, a)]:
            self.error("CONFIG_IDENTITY_MISMATCH", lambda: self.open(reader, device_config=config), "bind")
            self.assertEqual(len(reader.calls), 0)

    def test_C03_same_device_id_different_sha(self):
        a = self.factory()
        self.rewrite("DEVICE_B", lambda c:c.update(device_id="DEVICE_A"))
        self.devices["DEVICE_B"]["config"]["device_id"] = "DEVICE_A"
        b = self.factory("DEVICE_B")
        self.assertEqual(a.device_config.device_id, b.device_config.device_id)
        self.assertNotEqual(a.device_config.config_sha256, b.device_config.config_sha256)
        self.error("CONFIG_IDENTITY_MISMATCH", lambda:self.open(b, device_config=a.device_config))

    def test_C04_same_device_other_project_root(self):
        a = self.factory(); original = self.devices["DEVICE_A"]
        other = original["base"] / "other_project"; other.mkdir()
        (other / "registry.json").write_bytes(original["registry"].read_bytes())
        self.rewrite("DEVICE_A", lambda c:c["roots"].update(PROJECT_ROOT=str(other)))
        b = self.factory()
        self.error("CONFIG_IDENTITY_MISMATCH", lambda:self.open(b, device_config=a.device_config))
        self.error("CONFIG_CHANGED", lambda:self.open(a))

    def test_C05_same_project_other_resource_root(self):
        a = self.factory(); other = self.devices["DEVICE_A"]["base"] / "other_assets"; other.mkdir()
        self.rewrite("DEVICE_A", lambda c:c["roots"].update(RESOURCE_ROOT=str(other)))
        b = self.factory()
        self.error("CONFIG_IDENTITY_MISMATCH", lambda:self.open(b, device_config=a.device_config))

    def test_C06_registry_reference_mismatch(self):
        reader = self.factory()
        self.error("REGISTRY_REF_MISMATCH", lambda:self.open(reader,
            registry_ref=dict(root="PROJECT_ROOT", relative_path="other.json")))
        self.assertEqual(len(reader.calls), 0)

    def test_C07_forged_reader_and_closure_rejected(self):
        a, b = self.factory(), self.factory("DEVICE_B")
        class Fake:
            validated = True
            device_config = a.device_config
            def __call__(self, ref):return b(ref)
        for fake in [Fake(), lambda ref:b(ref), object.__new__(RegistryReader)]:
            self.error("READER_NOT_VALIDATED", lambda:self.open(a, reader=fake))
        self.assertEqual(len(b.calls), 0)
        with self.assertRaises(TypeError):RegistryReader()

    def test_C08_mapping_and_validated_flag_are_not_credentials(self):
        reader = self.factory()
        for value in [dict(reader.device_config), dict(reader.device_config, validated=True)]:
            self.error("CONFIG_NOT_VALIDATED", lambda:self.open(reader, device_config=value))
        forged = copy.copy(reader.device_config)
        self.error("CONFIG_IDENTITY_MISMATCH", lambda:self.open(reader, device_config=forged))

    def test_C09_pinned_sha_mismatch(self):
        self.error("CONFIG_SHA_MISMATCH", lambda:self.factory(expected_config_sha256="0" * 64))

    def test_C10_wrong_current_device(self):
        self.error("DEVICE_ID_MISMATCH", lambda:self.factory(expected_device_id="DEVICE_B"))

    def test_C11_old_reader_invalidates_all_three_operations(self):
        reader = self.factory(); repo = self.open(reader)
        self.rewrite("DEVICE_A", lambda c:c.update(device_id="CHANGED"))
        for op in [lambda:reader(REGISTRY_REF), lambda:self.open(reader), lambda:repo.get("A"),
                   lambda:repo.query(), lambda:repo.inspect_file("A", verify_sha=True)]:
            self.error("CONFIG_CHANGED", op, "config")

    def test_C12_restore_does_not_revive_invalidated_reader(self):
        reader = self.factory(); source = self.devices["DEVICE_A"]["path"]; original = source.read_bytes()
        source.write_bytes(original + b" ")
        self.error("CONFIG_CHANGED", lambda:self.open(reader))
        source.write_bytes(original)
        self.error("CONFIG_CHANGED", lambda:self.open(reader))
        self.assertEqual(self.open(self.factory()).get("A")["status"], "OK")

    def test_C13_relative_escape_uses_original_resolver_error(self):
        err = self.error("PATH_RESOLUTION_FAILED", lambda:self.factory(
            registry_ref=dict(root="PROJECT_ROOT", relative_path="../DEVICE_B/registry.json")), "resolve")
        self.assertEqual(err.upstream["code"], "RELATIVE_PATH_INVALID")
        self.assertIsInstance(err.__cause__, core.PathResolutionError)

    def test_C14_absolute_escape_and_other_device_registry(self):
        target = self.devices["DEVICE_B"]["registry"]
        err = self.error("PATH_RESOLUTION_FAILED", lambda:self.factory(registry_ref=target), "resolve")
        self.assertEqual(err.upstream["code"], "PATH_ESCAPE")
        self.assertEqual(err.__cause__.code, "PATH_ESCAPE")

    def test_C15_unknown_logical_root(self):
        err = self.error("PATH_RESOLUTION_FAILED", lambda:self.factory(
            registry_ref=dict(root="UNKNOWN_ROOT", relative_path="registry.json")))
        self.assertEqual(err.upstream["code"], "UNKNOWN_LOGICAL_ROOT")

    def test_C16_missing_required_roots(self):
        for key in ("PROJECT_ROOT", "RESOURCE_ROOT"):
            with self.subTest(root=key):
                self.rewrite("DEVICE_A", lambda c:c["roots"].pop(key))
                err = self.error("CONFIG_INVALID", lambda:self.factory(), "config")
                self.assertEqual(err.upstream["code"], "CONFIG_INCOMPLETE")

    def test_C17_empty_roots(self):
        self.rewrite("DEVICE_A", lambda c:c.update(roots={}))
        err = self.error("CONFIG_INVALID", lambda:self.factory())
        self.assertEqual(err.upstream["code"], "CONFIG_INCOMPLETE")

    def test_C18_missing_device_id(self):
        self.rewrite("DEVICE_A", lambda c:c.pop("device_id"))
        self.error("CONFIG_INVALID", lambda:self.factory())

    def test_C19_placeholder_template_rejected(self):
        self.rewrite("DEVICE_A", lambda c:c["roots"].update(RESOURCE_ROOT="<ABSOLUTE_LOCAL_DIRECTORY>"))
        err = self.error("CONFIG_INVALID", lambda:self.factory())
        self.assertEqual(err.upstream["code"], "CONFIG_PLACEHOLDER")

    def test_C20_snapshot_and_detached_views_immutable(self):
        reader = self.factory(); snap = reader.device_config
        with self.assertRaises(FrozenInstanceError):snap.device_id = "DEVICE_B"
        snap["roots"]["RESOURCE_ROOT"] = str(self.devices["DEVICE_B"]["resource"])
        view = snap.describe(); view["resource_roots"]["RESOURCE_ROOT"] = "changed"
        view["registry_ref"]["relative_path"] = "changed"
        self.assertEqual(self.open(reader).inspect_file("A", verify_sha=True)["integrity"]["status"], "MATCH")

    def test_C21_device_changes_do_not_pollute_B(self):
        a, b = self.factory(), self.factory("DEVICE_B")
        repo_a, repo_b = self.open(a), self.open(b)
        self.rewrite("DEVICE_A", lambda c:c.update(device_id="CHANGED"))
        self.error("CONFIG_CHANGED", lambda:repo_a.query())
        self.assertEqual(repo_b.get("A")["records"][0]["asset_name"], "DEVICE_B")
        self.assertEqual(repo_b.inspect_file("A", verify_sha=True)["integrity"]["status"], "MATCH")

    def test_C22_new_reader_explicitly_rebinds(self):
        old = self.factory(); old_repo = self.open(old)
        self.rewrite("DEVICE_A", lambda c:c.update(device_id="DEVICE_A_V2"))
        self.error("CONFIG_CHANGED", lambda:old_repo.get("A"))
        new = self.factory(expected_device_id="DEVICE_A_V2")
        self.assertEqual(new.device_config.device_id, "DEVICE_A_V2")
        self.assertEqual(self.open(new).get("A")["status"], "OK")
        self.error("CONFIG_CHANGED", lambda:self.open(old))

    def test_C23_absolute_reference_within_project(self):
        reader = self.factory(registry_ref=self.devices["DEVICE_A"]["registry"])
        repo = self.open(reader, registry_ref=str(self.devices["DEVICE_A"]["registry"]))
        self.assertEqual(repo.get("A")["status"], "OK")

    def test_C24_invalid_registry_reference_types(self):
        for ref in ["explicit-fixture-ref", "registry.json", {}, [], None, True,
                    dict(root="RESOURCE_ROOT", relative_path="registry.json"),
                    dict(REGISTRY_REF, extra=True)]:
            with self.subTest(ref=ref):self.error("REGISTRY_REF_INVALID", lambda:self.factory(registry_ref=ref))

    def test_C25_config_version_and_sha_syntax(self):
        self.error("CONFIG_VERSION_INVALID", lambda:self.factory(config_version="unsupported"))
        for value in [None, "", "a" * 63, "g" * 64]:
            self.error("CONFIG_SHA_INVALID", lambda:self.factory(expected_config_sha256=value))
        self.assertEqual(self.factory().device_config.config_version, CONFIG_VERSION)

    def test_C26_registry_strict_json_and_original_causes(self):
        for raw in [b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":Infinity}', b'{"a":1e9999}', b'\xff']:
            with self.subTest(raw=raw):
                reader = self.factory(); self.devices["DEVICE_A"]["registry"].write_bytes(raw)
                err = self.error("REGISTRY_READ_FAILED", lambda:self.open(reader), "read")
                self.assertIsInstance(err.__cause__, (ValueError, UnicodeError))
                self.assertEqual(err.upstream["type"], type(err.__cause__).__name__)

    def test_C27_config_duplicate_keys_and_new_fields_rejected(self):
        source = self.devices["DEVICE_A"]["path"]
        source.write_bytes(b'{"device_id":"A","device_id":"B","roots":{}}')
        err = self.error("CONFIG_INVALID", lambda:self.factory())
        self.assertEqual(err.upstream["code"], "CONFIG_DUPLICATE_KEY")
        self.rewrite("DEVICE_A", lambda c:c.update(config_version="fake"))
        err = self.error("CONFIG_INVALID", lambda:self.factory())
        self.assertEqual(err.upstream["code"], "CONFIG_UNKNOWN_KEY")

    def test_C28_registry_missing_after_factory_preserves_original_error(self):
        reader = self.factory(); self.devices["DEVICE_A"]["registry"].unlink()
        err = self.error("REGISTRY_MISSING", lambda:self.open(reader), "read")
        self.assertIsInstance(err.__cause__, FileNotFoundError)

    def test_C29_source_path_identity_even_with_equal_bytes(self):
        a = self.factory(); source = self.devices["DEVICE_A"]["path"]
        duplicate = source.with_name("same_bytes.json"); duplicate.write_bytes(source.read_bytes())
        b = self.factory(device_config=duplicate)
        self.assertEqual(a.device_config.config_sha256, b.device_config.config_sha256)
        self.assertNotEqual(a.device_config.config_source, b.device_config.config_source)
        self.error("CONFIG_IDENTITY_MISMATCH", lambda:self.open(b, device_config=a.device_config))

    def test_C30_other_device_asset_via_relative_path_denied(self):
        device = self.devices["DEVICE_A"]
        device["registry"].write_bytes(json.dumps(fixture(asset(relative_path="../DEVICE_B/assets/asset.bin"))).encode())
        self.error("REGISTRY_INVALID", lambda:self.open(self.factory()))

    def test_C31_direct_reader_cannot_switch_references(self):
        reader = self.factory()
        self.error("REGISTRY_REF_MISMATCH", lambda:reader(dict(root="PROJECT_ROOT", relative_path="other.json")))
        self.assertEqual(len(reader.calls), 0)

    def test_C32_config_source_deletion_invalidates_snapshot(self):
        reader = self.factory(); repo = self.open(reader)
        self.devices["DEVICE_A"]["path"].unlink()
        err = self.error("CONFIG_CHANGED", lambda:repo.get("A"))
        self.assertIsInstance(err.__cause__, FileNotFoundError)

    def test_C33_context_and_permissions_preserved(self):
        repo = self.open(self.factory())
        for kwargs, code in [(dict(expected_product_id="P"), "PRODUCT_ID_MISMATCH"),
                             (dict(expected_sku_id="S"), "SKU_ID_MISMATCH")]:
            self.error(code, lambda:repo.inspect_file("A", **kwargs), "context")
        result = repo.inspect_file("A", verify_sha=True)
        self.assertEqual(result["authorization"], "NOT_EVALUATED")
        self.assertEqual(result["records"][0]["usage_permission"], "DENY")


if __name__ == "__main__":
    unittest.main()
