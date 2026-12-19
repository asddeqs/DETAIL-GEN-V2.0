"""60 labeled task scenarios using temporary fixtures, never real materials."""
import copy
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from ecommerce_visual.infrastructure.paths import path_resolver as resolver
from ecommerce_visual.infrastructure.paths.path_resolver import (
    PathResolutionError, load_device_config, resolve_path,
)


class PathResolverTests(unittest.TestCase):
    @contextmanager
    def subTest(self, msg=None, **params):
        # Machine-readable diagnostics in stdout, not new runtime files.
        with super().subTest(msg=msg, **params):
            status = "PASS"
            reason = None
            try:
                yield
            except unittest.SkipTest as exc:
                status, reason = "SKIP", str(exc)
                raise
            except Exception as exc:
                status, reason = "FAIL_OR_ERROR", str(exc)
                raise
            finally:
                print("CASE_JSON " + json.dumps({"test": self.id(), "params": params,
                      "status": status, "reason": reason}, ensure_ascii=True), flush=True)

    def run(self, result=None):
        if result is None:
            result = self.defaultTestResult()
        before = (len(result.failures), len(result.errors), len(result.skipped))
        try:
            return super().run(result)
        finally:
            status = ("ERROR" if len(result.errors) > before[1] else
                      "FAIL" if len(result.failures) > before[0] else
                      "PASS_WITH_SKIPS" if len(result.skipped) > before[2] else "PASS")
            print("METHOD_JSON " + json.dumps({"test": self.id(), "status": status}), flush=True)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / "root"
        self.root.mkdir()
        (self.root / "file.bin").write_bytes(b"synthetic fixture only")
        self.allowed, _ = resolver._rules()
        self.roots = {key: str(self.root) for key in self.allowed}
        self.config = {"device_id": "home", "roots": self.roots}

    def write_config(self, data):
        p = self.base / "device.json"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return p

    def error(self, code, action):
        with self.assertRaises(PathResolutionError) as caught:
            action()
        self.assertEqual(caught.exception.code, code, str(caught.exception))
        self.assertTrue(caught.exception.location)

    def link(self, path, target, directory=True):
        try:
            path.symlink_to(target, target_is_directory=directory)
        except OSError as exc:
            if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in {1, 50, 1314}:
                self.skipTest("Real symlink environment restriction: " + str(exc))
            raise

    def test_config_complete_and_each_missing_root(self):
        with self.subTest(scenario=1):
            self.assertEqual(load_device_config(self.write_config(self.config)), self.config)
        for key in self.allowed:
            data = copy.deepcopy(self.config); del data["roots"][key]
            for number in (2, 3):
                with self.subTest(scenario=number, root=key):
                    self.error("CONFIG_INCOMPLETE", lambda: load_device_config(self.write_config(data)))

    def test_config_unknown_and_duplicate_keys(self):
        with self.subTest(scenario=4):
            self.error("CONFIG_UNKNOWN_KEY", lambda: load_device_config(self.write_config({**self.config, "extra": 1})))
        with self.subTest(scenario=5):
            self.error("CONFIG_UNKNOWN_KEY", lambda: load_device_config(self.write_config({**self.config, "roots": {**self.roots, "TENTH_ROOT": str(self.root)}})))
        for raw in ('{"device_id":"home","device_id":"company"}', '{"roots":{"RESOURCE_ROOT":"a","RESOURCE_ROOT":"b"}}'):
            with self.subTest(scenario=6, raw=raw):
                p = self.base / "duplicate.json"; p.write_text(raw, encoding="utf-8")
                self.error("CONFIG_DUPLICATE_KEY", lambda: load_device_config(p))

    def test_config_invalid_shapes(self):
        with self.subTest(scenario=7):
            p = self.base / "invalid.json"; p.write_text("{", encoding="utf-8")
            self.error("CONFIG_INVALID", lambda: load_device_config(p))
        with self.subTest(scenario=8):
            self.error("CONFIG_INVALID", lambda: load_device_config(self.write_config({**self.config, "device_id": " "})))
        with self.subTest(scenario=9):
            self.error("CONFIG_INVALID", lambda: load_device_config(self.write_config({**self.config, "roots": []})))
        for number, value in ((10, ""), (11, "relative/root")):
            with self.subTest(scenario=number):
                data = {**self.config, "roots": {**self.roots, "RESOURCE_ROOT": value}}
                self.error("CONFIG_ROOT_INVALID", lambda: load_device_config(self.write_config(data)))
        # Config loading does not stat/create all nine physical roots.
        data = {**self.config, "roots": {k: str(self.base / (k + "_absent")) for k in self.allowed}}
        self.assertEqual(load_device_config(self.write_config(data)), data)

    def test_templates_and_placeholders(self):
        project = Path(__file__).resolve().parents[3]
        for device, folder in (("company", "公司电脑"), ("home", "家庭电脑")):
            with self.subTest(scenario=12, device=device):
                p = project / "01_项目骨架/13_跨设备与运行环境" / folder / ("device." + device + ".example.json")
                data = json.loads(p.read_text(encoding="utf-8"))
                self.assertEqual(set(data["roots"]), set(self.allowed))
                self.assertEqual(data["device_id"], device)
                self.error("CONFIG_PLACEHOLDER", lambda: load_device_config(p))
        for value in ("<ABSOLUTE_LOCAL_DIRECTORY>", "${ROOT}", "%ROOT%"):
            data = {**self.config, "roots": {**self.roots, "RESOURCE_ROOT": value}}
            self.error("CONFIG_PLACEHOLDER", lambda: load_device_config(self.write_config(data)))
        # Do not reject a legitimate directory simply for containing example.
        example = {**self.config, "roots": {k: str(self.base / "example") for k in self.allowed}}
        self.assertEqual(load_device_config(self.write_config(example)), example)

    def test_config_has_no_cwd_or_environment_fallback(self):
        with self.subTest(scenario=13):
            before = dict(os.environ); load_device_config(self.write_config(self.config))
            self.assertEqual(dict(os.environ), before)
        with self.subTest(scenario=14):
            p = self.write_config(self.config)
            with patch("os.getcwd", side_effect=AssertionError("No cwd fallback")):
                self.assertEqual(load_device_config(p), self.config)
                self.error("CONFIG_INVALID", lambda: load_device_config("device.json"))

    def test_nine_roots_and_request_configuration(self):
        for root in self.allowed:
            with self.subTest(scenario=15, root=root):
                self.assertEqual(resolve_path(root, "file.bin", self.roots)["target_status"], "FILE")
        with self.subTest(scenario=16):
            self.error("UNKNOWN_LOGICAL_ROOT", lambda: resolve_path("TENTH_ROOT", "file.bin", self.roots))
        for number in (17, 18):
            with self.subTest(scenario=number):
                self.error("ROOT_NOT_CONFIGURED", lambda: resolve_path("RESOURCE_ROOT", "file.bin", {}))
        with self.subTest(scenario=19):
            self.error("ROOT_NOT_FOUND", lambda: resolve_path("RESOURCE_ROOT", "a", {"RESOURCE_ROOT": str(self.base / "absent")}))
        with self.subTest(scenario=20):
            self.error("ROOT_NOT_DIRECTORY", lambda: resolve_path("RESOURCE_ROOT", "a", {"RESOURCE_ROOT": str(self.root / "file.bin")}))

    def test_lexical_relative_path_scenarios(self):
        with self.subTest(scenario=21):
            p = self.root / "中文"; p.mkdir(); (p / "参考.png").write_bytes(b"fixture")
            self.assertEqual(resolve_path("RESOURCE_ROOT", "中文/参考.png", self.roots)["target_status"], "FILE")
        cases = [(22, ""), (23, None), (24, "/absolute/a"), (25, "C:/a"), (26, "C:a"),
                 (27, "//server/share/a"), (28, "\\rooted"), (29, "a/../file.bin"),
                 (30, "a//b"), (30, "NUL.png"), (30, "a/CON"), (30, "a\\b"), (30, "a?b")]
        for number, value in cases:
            with self.subTest(scenario=number, value=value):
                self.error("RELATIVE_PATH_INVALID", lambda: resolve_path("RESOURCE_ROOT", value, self.roots))

    def test_real_links_inside_and_outside(self):
        with self.subTest(scenario=31):
            inside = self.root / "inside"; inside.mkdir(); (inside / "a").write_bytes(b"fixture")
            link = self.root / "inside_link"; self.link(link, inside)
            self.assertEqual(resolve_path("RESOURCE_ROOT", "inside_link/a", self.roots)["target_status"], "FILE")
        outside = self.base / "outside"; outside.mkdir(); (outside / "a").write_bytes(b"fixture")
        for number in (32, 33):
            with self.subTest(scenario=number):
                link = self.root / ("out" + str(number)); self.link(link, outside)
                roots = {**self.roots, "PRODUCT_ROOT": str(outside)}
                self.error("PATH_ESCAPE", lambda: resolve_path("RESOURCE_ROOT", link.name + "/a", roots))

    def test_broken_link_loop_and_missing_parent(self):
        with self.subTest(scenario=34):
            link = self.root / "broken"; self.link(link, self.root / "no_target")
            self.error("BROKEN_SYMLINK", lambda: resolve_path("RESOURCE_ROOT", "broken/a", self.roots))
        with self.subTest(scenario=35):
            first = self.root / "loop1"; second = self.root / "loop2"
            self.link(first, second); self.link(second, first)
            self.error("PATH_LOOP", lambda: resolve_path("RESOURCE_ROOT", "loop1/a", self.roots))
        with self.subTest(scenario=36):
            self.assertEqual(resolve_path("RESOURCE_ROOT", "missing/child", self.roots)["target_status"], "MISSING")

    def test_missing_target_escape_and_sibling_prefix(self):
        for number, name in ((37, "outside"), (38, "root-other")):
            with self.subTest(scenario=number):
                outside = self.base / name; outside.mkdir()
                link = self.root / ("link" + str(number)); self.link(link, outside)
                self.error("PATH_ESCAPE", lambda: resolve_path("RESOURCE_ROOT", link.name + "/missing", self.roots))

    def test_target_states_and_injected_io_errors(self):
        for number, path, expected in ((39, "file.bin", "FILE"), (40, "folder", "DIRECTORY"), (41, "none", "MISSING")):
            with self.subTest(scenario=number):
                if expected == "DIRECTORY": (self.root / path).mkdir()
                self.assertEqual(resolve_path("RESOURCE_ROOT", path, self.roots)["target_status"], expected)
        native_stat = Path.stat; target = (self.root / "file.bin").resolve()
        for number, failure, code in ((42, PermissionError(errno.EACCES, "injected permission"), "PATH_UNREACHABLE"),
                                      (43, OSError(errno.EIO, "injected IO"), "PATH_IO_ERROR")):
            with self.subTest(scenario=number, evidence="INJECTED_BRANCH_NOT_REAL_ACL"):
                def stat_call(path, *args, **kwargs):
                    if path == target and kwargs.get("follow_symlinks", True): raise failure
                    return native_stat(path, *args, **kwargs)
                with patch.object(Path, "stat", stat_call):
                    result = resolve_path("RESOURCE_ROOT", "file.bin", self.roots)
                self.assertEqual(result["target_status"], "UNREACHABLE")
                self.assertEqual(result["target_error"]["code"], code)
        with self.subTest(scenario=44):
            result = resolve_path("RESOURCE_ROOT", "not_here", self.roots)
            self.assertEqual(result["resolution_status"], "RESOLVED")
            self.assertEqual(result["target_status"], "MISSING")
            self.assertEqual(result["sha_status"], "NOT_CHECKED")

    def test_two_device_simulation_no_registry_edits(self):
        a = self.base / "company"; b = self.base / "home"; a.mkdir(); b.mkdir()
        configs = []
        for number, device, folder in ((45, "company", a), (46, "home", b)):
            with self.subTest(scenario=number):
                data = {"device_id": device, "roots": {k: str(folder) for k in self.allowed}}
                configs.append(load_device_config(self.write_config(data)))
        record = {"asset_id": "STABLE_ID", "resource_root": "RESOURCE_ROOT", "relative_path": "People/model01.jpg"}
        before = copy.deepcopy(record)
        results = [resolve_path(record["resource_root"], record["relative_path"], x["roots"]) for x in configs]
        with self.subTest(scenario=47): self.assertNotEqual(results[0]["resolved_path"], results[1]["resolved_path"])
        with self.subTest(scenario=48): self.assertTrue(all(r["relative_path"] == record["relative_path"] for r in results))
        with self.subTest(scenario=49): self.assertEqual(record, before)
        with self.subTest(scenario=50): self.assertEqual(set(configs[0]["roots"]), set(configs[1]["roots"]))

    def test_input_and_side_effects(self):
        before = copy.deepcopy(self.roots); relative = "missing/file.bin"
        record = {"asset_id": "STABLE", "relative_path": relative}; original = copy.deepcopy(record)
        result = resolve_path("RESOURCE_ROOT", relative, self.roots)
        with self.subTest(scenario=51): self.assertEqual(self.roots, before)
        with self.subTest(scenario=52): self.assertEqual(relative, "missing/file.bin")
        with self.subTest(scenario=53): self.assertEqual(record, original)
        with self.subTest(scenario=54): self.assertFalse((self.root / relative).exists())
        with self.subTest(scenario=55):
            root = self.base / "absent_root"
            self.error("ROOT_NOT_FOUND", lambda: resolve_path("RESOURCE_ROOT", "a", {"RESOURCE_ROOT": str(root)}))
            self.assertFalse(root.exists())
        with self.subTest(scenario=56):
            native_read = Path.read_bytes; seen = []
            def tracked(path):
                seen.append(path); return native_read(path)
            with patch.object(Path, "read_bytes", tracked): resolve_path("RESOURCE_ROOT", "file.bin", self.roots)
            self.assertEqual(seen, [resolver._SCHEMA])
        with self.subTest(scenario=57): self.assertEqual(result["sha_status"], "NOT_CHECKED")
        environment = dict(os.environ); search_path = list(sys.path); listing = sorted(str(p) for p in self.base.rglob("*"))
        resolve_path("RESOURCE_ROOT", "file.bin", self.roots)
        with self.subTest(scenario=58): self.assertEqual(dict(os.environ), environment)
        with self.subTest(scenario=59): self.assertEqual(sys.path, search_path)
        with self.subTest(scenario=60): self.assertEqual(sorted(str(p) for p in self.base.rglob("*")), listing)

    def test_network_roots_rejected_without_probe(self):
        for root in ("//server/share", "\\\\server\\share"):
            self.error("CONFIG_ROOT_INVALID", lambda: load_device_config(self.write_config({**self.config, "roots": {**self.roots, "RESOURCE_ROOT": root}})))
        # Only the configured Z: root is simulated remote. Marking every drive
        # remote also rejects the config file's drive before root validation.
        data = {**self.config, "roots": {**self.roots, "RESOURCE_ROOT": "Z:/remote_fixture"}}
        with patch.object(resolver, "_remote_drive", side_effect=lambda anchor: str(anchor).upper().startswith("Z:")):
            self.error("CONFIG_ROOT_INVALID", lambda: load_device_config(self.write_config(data)))

    def test_p2_resolved_remote_drive_rejected_before_stat(self):
        with self.subTest(p2="P2-1", evidence="CONTROLLED_BRANCH_NO_NETWORK"):
            with (patch.object(resolver, "_remote_drive", side_effect=[False, True]) as remote,
                  patch.object(Path, "resolve", return_value=self.root) as canonical,
                  patch.object(Path, "stat", side_effect=AssertionError("No directory stat after rejection")),
                  patch.object(resolver, "_check_links", side_effect=AssertionError("No target work"))):
                self.error("ROOT_NOT_LOCAL", lambda: resolve_path("RESOURCE_ROOT", "file.bin", self.roots))
                self.assertEqual(remote.call_count, 2)
                self.assertEqual(remote.call_args.args, (self.root.anchor,))
                canonical.assert_called_once_with(strict=True)

    def test_p2_resolved_unc_rejected_before_stat(self):
        from pathlib import PureWindowsPath
        with self.subTest(p2="P2-2", evidence="CONTROLLED_ANCHOR_NO_NETWORK"):
            unc = PureWindowsPath("//p2-fixture.invalid/share/root")
            with (patch.object(Path, "resolve", return_value=unc) as canonical,
                  patch.object(resolver, "_remote_drive", return_value=False) as remote,
                  patch.object(Path, "stat", side_effect=AssertionError("No UNC stat")),
                  patch.object(resolver, "_check_links", side_effect=AssertionError("No UNC target work"))):
                self.error("ROOT_NOT_LOCAL", lambda: resolve_path("RESOURCE_ROOT", "file.bin", self.roots))
                canonical.assert_called_once_with(strict=True)
                self.assertEqual(remote.call_count, 1)  # lexical local root only; UNC short-circuits

    def test_p2_local_fixed_root_regression(self):
        with self.subTest(p2="P2-3", evidence="REAL_LOCAL_TEMP_DIRECTORY"):
            result = resolve_path("RESOURCE_ROOT", "file.bin", self.roots)
            self.assertEqual(result["resolution_status"], "RESOLVED")
            self.assertEqual(result["target_status"], "FILE")
            self.assertEqual(result["sha_status"], "NOT_CHECKED")

    def _p2_junction(self, link, target, *, loop_construction=False):
        import subprocess
        self.assertTrue(link.is_relative_to(self.base))
        self.assertTrue(target.is_relative_to(self.base))
        proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        print("JUNCTION_JSON " + json.dumps({"event": "create", "link": str(link),
              "target": str(target), "returncode": proc.returncode,
              "stdout": repr(proc.stdout), "stderr": repr(proc.stderr)}), flush=True)
        if proc.returncode and loop_construction:
            self.skipTest("J5 Windows rejected loop construction: " + repr(proc.stderr))
        self.assertEqual(proc.returncode, 0, repr(proc.stderr))
        self.assertEqual(link.lstat().st_reparse_tag, 0xA0000003)
        print("JUNCTION_JSON " + json.dumps({"event": "verified", "link": str(link),
              "tag": link.lstat().st_reparse_tag, "readlink": os.readlink(link)}), flush=True)
        def cleanup():
            # Remove only this verified junction entry, never recurse/follow it.
            self.assertTrue(link.is_relative_to(self.base))
            if os.path.lexists(link):
                self.assertEqual(link.lstat().st_reparse_tag, 0xA0000003)
                os.rmdir(link)
            print("JUNCTION_JSON " + json.dumps({"event": "cleanup", "link": str(link),
                  "absent": not os.path.lexists(link)}), flush=True)
        self.addCleanup(cleanup)

    def test_p2_real_local_junction_regression(self):
        # Direct mkdir inherits usable ACLs; TemporaryDirectory does not here.
        import shutil
        import uuid
        temp_root = Path(tempfile.gettempdir()).resolve(strict=True)
        parent = temp_root / ("path_resolver_fixture_" + uuid.uuid4().hex)
        parent.mkdir()
        def cleanup_parent():
            parent.rmdir()
            print("FIXTURE_JSON " + json.dumps({"event": "parent_cleanup",
                  "path": str(parent), "absent": not parent.exists()}), flush=True)
        self.addCleanup(cleanup_parent)
        workspace = parent / ("junction_r04_" + uuid.uuid4().hex)
        workspace.mkdir()
        self.assertTrue(workspace.resolve().is_relative_to(parent.resolve()))
        # unittest cleanups are LIFO: junction callbacks run before this one.
        def cleanup_workspace():
            resolved_parent = parent.resolve(strict=True)
            resolved_workspace = workspace.resolve(strict=True)
            if (resolved_parent.parent != temp_root or resolved_workspace.parent != resolved_parent
                    or workspace.is_symlink() or workspace.is_junction()):
                raise RuntimeError("Refuse recursive cleanup outside owned temporary fixture")
            shutil.rmtree(resolved_workspace)
            print("FIXTURE_JSON " + json.dumps({"event": "workspace_cleanup",
                  "path": str(workspace), "absent": not workspace.exists()}), flush=True)
        self.addCleanup(cleanup_workspace)
        print("FIXTURE_JSON " + json.dumps({"event": "prepared", "temp_root": str(temp_root),
              "parent": str(parent), "workspace": str(workspace)}), flush=True)
        self.base = workspace.resolve()
        self.root = self.base / "root"; self.root.mkdir()
        self.roots = {key: str(self.root) for key in self.allowed}
        with self.subTest(p2="P2-4", junction=1, evidence="REAL_WINDOWS_JUNCTION"):
            target = self.root / "j_inside_target"; target.mkdir(); (target / "a").write_bytes(b"fixture")
            link = self.root / "j_inside"; self._p2_junction(link, target)
            self.assertEqual(resolve_path("RESOURCE_ROOT", "j_inside/a", self.roots)["target_status"], "FILE")
            self.assertEqual(resolve_path("RESOURCE_ROOT", "a", {"RESOURCE_ROOT": str(link)})["target_status"], "FILE")
        outside = self.base / "j_outside"; outside.mkdir(); (outside / "a").write_bytes(b"fixture")
        for sid in (2, 3, 6):
            with self.subTest(p2="P2-4", junction=sid, evidence="REAL_WINDOWS_JUNCTION"):
                link = self.root / ("j_out" + str(sid)); self._p2_junction(link, outside)
                roots = {**self.roots, "PRODUCT_ROOT": str(outside)}
                tail = "/missing" if sid == 6 else "/a"
                self.error("PATH_ESCAPE", lambda: resolve_path("RESOURCE_ROOT", link.name + tail, roots))
        with self.subTest(p2="P2-4", junction=4, evidence="REAL_WINDOWS_JUNCTION"):
            gone = self.root / "j_gone"; gone.mkdir()
            link = self.root / "j_broken"; self._p2_junction(link, gone); gone.rmdir()
            self.error("BROKEN_SYMLINK", lambda: resolve_path("RESOURCE_ROOT", "j_broken/a", self.roots))
        with self.subTest(p2="P2-4", junction=5, evidence="REAL_WINDOWS_JUNCTION_CONSTRUCTION"):
            target = self.base / "j_loop_target"; target.mkdir()
            first = self.root / "j_loop1"; second = self.root / "j_loop2"
            self._p2_junction(first, target); self._p2_junction(second, first)
            try:
                target.rmdir()
            except PermissionError as exc:
                self.skipTest("J5 Windows rejected removal during loop construction: " + str(exc))
            self._p2_junction(target, second, loop_construction=True)
            self.error("PATH_LOOP", lambda: resolve_path("RESOURCE_ROOT", "j_loop1/a", self.roots))

    def test_p2_original_network_rejection_regression(self):
        with self.subTest(p2="P2-5", evidence="LEXICAL_REJECTION_NO_NETWORK"):
            self.error("CONFIG_ROOT_INVALID", lambda: load_device_config(self.write_config(
                {**self.config, "roots": {**self.roots, "RESOURCE_ROOT": "//p2-fixture.invalid/share"}})))
            with (patch.object(resolver, "_remote_drive", return_value=True),
                  patch.object(Path, "resolve", side_effect=AssertionError("Lexical remote must stop first"))):
                self.error("ROOT_INVALID", lambda: resolve_path("RESOURCE_ROOT", "a", self.roots))


if __name__ == "__main__":
    unittest.main()
