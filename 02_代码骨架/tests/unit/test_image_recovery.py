"""Offline retry, reconciliation and crash tests through the normal adapters."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from test_image_native_adapters import locked_fixture, mock_imagegen, mock_renderer
from ecommerce_visual.adapters.image_generation.native_adapters import invoke_locked_image_tool, invoke_main_imagegen
from ecommerce_visual.execution.image_generation.execution_lock import load_locked_image_execution
from ecommerce_visual.execution.image_generation import recovery
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


def failed(binding, args):
    return dict(binding, status="FAILED", error=dict(code="MOCK_FAILED", message="Confirmed terminal failure")), None


class ImageRecoveryTests(unittest.TestCase):
    def test_saved_output_repairs_interrupted_success_journal_without_generation(self):
        with TemporaryDirectory() as temp:
            locked, _ = locked_fixture(Path(temp), "MAIN", "MAIN-01")
            original_save = recovery._save
            def interrupted_save(path, binding, attempts):
                if attempts[-1]["status"] == "RESULT_VERIFIED":
                    raise OSError("Simulated interruption after committed image")
                original_save(path, binding, attempts)
            with patch.object(recovery, "_save", side_effect=interrupted_save):
                with self.assertRaises(OSError):
                    invoke_main_imagegen(locked, mock_imagegen)
            self.assertEqual(recovery.inspect_image_execution(locked)["attempts"][-1]["status"], "PENDING")
            never_generate = Mock(side_effect=AssertionError("Saved image must be reused"))
            result = invoke_main_imagegen(locked, never_generate)
            never_generate.assert_not_called()
            self.assertEqual(result["status"], "RESULT_VERIFIED")
            self.assertEqual(recovery.inspect_image_execution(locked)["attempts"][-1]["status"], "RESULT_VERIFIED")

    def test_retry_cap_and_replay_all_lines(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for line, slot in (("MAIN", "MAIN-01"), ("CAROUSEL", "CAR-01"), ("SKU", "SKU-01")):
                locked, manifest = locked_fixture(root, line, slot)
                if line == "SKU":
                    backend = Mock(side_effect=[TaskError("SKU_RENDER_FAILED", "Local failure"),
                        mock_renderer(manifest)(locked.call.frozen, locked.call.template_bytes, locked.call.photo_bytes)])
                else:
                    backend = Mock(side_effect=lambda binding, args: failed(binding, args) if backend.call_count == 1 else mock_imagegen(binding, args))
                first = invoke_locked_image_tool(locked, backends={line: backend})
                self.assertEqual(first["status"], "RESULT_VERIFIED")
                second = invoke_locked_image_tool(locked, backends={line: backend})
                self.assertEqual(first, second)
                self.assertEqual(backend.call_count, 2)
            locked, _ = locked_fixture(root, "MAIN", "MAIN-01", "CAP")
            backend = Mock(side_effect=failed)
            for _ in range(2):
                self.assertEqual(invoke_main_imagegen(locked, backend)["status"], "TOOL_FAILED")
            self.assertEqual(backend.call_count, 3)

    def test_timeout_late_success_and_confirmed_failure(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for confirmed_failure in (False, True):
                locked, _ = locked_fixture(root, "MAIN", "MAIN-01", str(confirmed_failure))
                timeout = Mock(side_effect=TimeoutError("unknown"))
                self.assertEqual(invoke_main_imagegen(locked, timeout)["status"], "RECONCILIATION_REQUIRED")
                host = Mock(side_effect=mock_imagegen)
                self.assertEqual(invoke_main_imagegen(locked, host)["status"], "RECONCILIATION_REQUIRED")
                lookup_timeout = Mock(side_effect=TimeoutError("Lookup unavailable"))
                self.assertEqual(invoke_main_imagegen(locked, host, reconcile=lookup_timeout)["status"], "RECONCILIATION_REQUIRED")
                host.assert_not_called()
                lookup = Mock(side_effect=lambda binding, attempt: failed(binding, None) if confirmed_failure else mock_imagegen(binding, locked.invocation_arguments()))
                result = invoke_main_imagegen(locked, host, reconcile=lookup)
                self.assertEqual(result["status"], "RESULT_VERIFIED")
                self.assertEqual(host.call_count, int(confirmed_failure))
                self.assertEqual(lookup.call_args.args[1], 1)

    def test_same_run_busy_and_other_run_progresses(self):
        with TemporaryDirectory() as temp, ThreadPoolExecutor(max_workers=2) as pool:
            root = Path(temp)
            locked, _ = locked_fixture(root, "MAIN", "MAIN-01")
            other, _ = locked_fixture(root, "CAROUSEL", "CAR-01")
            entered, release = Event(), Event()
            def slow(binding, args):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("test deadline")
                return mock_imagegen(binding, args)
            running = pool.submit(invoke_main_imagegen, locked, slow)
            self.assertTrue(entered.wait(5))
            duplicate = Mock(side_effect=mock_imagegen)
            try:
                with self.assertRaisesRegex(TaskError, "IMAGE_EXECUTION_BUSY"):
                    invoke_main_imagegen(locked, duplicate)
                self.assertEqual(invoke_locked_image_tool(other, backends={"CAROUSEL": mock_imagegen})["status"], "RESULT_VERIFIED")
            finally:
                release.set()
            self.assertEqual(running.result(timeout=5), invoke_main_imagegen(locked, duplicate))
            duplicate.assert_not_called()

    def test_process_death_never_restarts_unknown_call(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            locked, _ = locked_fixture(root, "MAIN", "MAIN-01")
            identity = TaskIdentity(**locked.call.frozen.read()["identity"])
            command = [sys.executable, "-c", "import os, sys, json; from pathlib import Path; "
                "from ecommerce_visual.execution.image_generation.execution_lock import load_locked_image_execution; "
                "from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity; "
                "from ecommerce_visual.adapters.image_generation.native_adapters import invoke_main_imagegen; "
                "locked=load_locked_image_execution(work_root=Path(sys.argv[1]),identity=TaskIdentity(**json.loads(sys.argv[2])),call_sha256=sys.argv[3]); "
                "invoke_main_imagegen(locked,lambda *args: os._exit(77))", str(root), json.dumps(identity.to_dict()), locked.call.sha256]
            self.assertEqual(subprocess.run(command, timeout=15).returncode, 77)
            resumed = load_locked_image_execution(work_root=root, identity=identity, call_sha256=locked.call.sha256)
            host = Mock(side_effect=mock_imagegen)
            self.assertEqual(invoke_main_imagegen(resumed, host)["status"], "RECONCILIATION_REQUIRED")
            host.assert_not_called()
            def lookup(binding, attempt):
                return mock_imagegen(binding, resumed.invocation_arguments())
            self.assertEqual(invoke_main_imagegen(resumed, host, reconcile=lookup)["status"], "RESULT_VERIFIED")
            host.assert_not_called()


if __name__ == "__main__":
    unittest.main()
