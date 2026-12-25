"""Automatic output persistence tests with simulated native tools only."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_image_tool_contract import fixture, mock_return, png_fixture, LINES, SLOTS
from test_image_native_adapters import locked_fixture, mock_imagegen, mock_renderer
from test_image_execution_lock import FixtureTemplateReader, identity_of
from ecommerce_visual.adapters.image_generation.native_adapters import invoke_locked_image_tool, invoke_main_imagegen
from ecommerce_visual.execution.image_generation.execution_lock import lock_image_tool_execution, load_locked_image_execution
from ecommerce_visual.execution.image_generation.result_receiver import receive_image_tool_result, load_received_tool_result
from ecommerce_visual.execution.image_generation.tool_contract import normalize_tool_return, tool_return_binding
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


def worker(lines, case):
    with TemporaryDirectory() as temp:
        root = Path(temp)
        rows = []
        for line in lines:
            for slot in SLOTS[line]:
                locked, manifest_dir = locked_fixture(root, line, slot, case)
                backend = mock_renderer(manifest_dir) if line == "SKU" else mock_imagegen
                result = invoke_locked_image_tool(locked, backends={line: backend})
                saved = load_received_tool_result(locked)
                if saved != result["received"] or Path(saved["image_path"]).read_bytes() != result["png_bytes"]:
                    raise AssertionError("Persisted output differs from the adapter result")
                rows.append(dict(identity=saved["identity"], status=saved["status"]))
        return rows


class ImageResultReceiverTests(unittest.TestCase):
    def test_all_seven_combinations_auto_save_in_separate_processes(self):
        jobs = [(f"RECEIVE-{index}", lines) for index, lines in enumerate(
            [lines for size in range(1, 4) for lines in combinations(LINES, size)])]

        def run(job):
            case, lines = job
            command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(Path(__file__).resolve()), "--worker", case, *lines]
            result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
            return json.loads(result.stdout)

        with ThreadPoolExecutor(max_workers=4) as executor:
            reports = list(executor.map(run, jobs))
        runs = set()
        for (case, lines), report in zip(jobs, reports, strict=True):
            self.assertEqual([row["identity"]["module"] for row in report], [line for line in lines for _ in SLOTS[line]])
            for row in report:
                self.assertEqual(row["status"], "OUTPUT_SAVED")
                self.assertTrue(row["identity"]["run_id"].startswith(case + "-"))
                self.assertNotIn(row["identity"]["run_id"], runs)
                runs.add(row["identity"]["run_id"])
        self.assertEqual(len(runs), 28)

    def test_wrong_run_receipt_and_invalid_png_cannot_be_saved(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            main, _ = locked_fixture(root, "MAIN", "MAIN-01")
            carousel, _ = locked_fixture(root, "CAROUSEL", "CAR-01")
            test_result = normalize_tool_return(main.call, *mock_return(main.call))
            with self.assertRaisesRegex(TaskError, "IMAGE_RECEIVE_RUN_MISMATCH"):
                receive_image_tool_result(carousel, test_result)
            wrong = dict(test_result, native_receipt=dict(test_result["native_receipt"], identity=carousel.call.frozen.read()["identity"]))
            with self.assertRaisesRegex(TaskError, "IMAGE_RECEIVE_RESULT_MISMATCH"):
                receive_image_tool_result(main, wrong)
            png = b"\x89PNG\r\n\x1a\ninvalid-fixture"
            returned = dict(tool_return_binding(main.call), status="SUCCEEDED", output_reference="bad.png", output_sha256=sha256(png).hexdigest())
            malformed = normalize_tool_return(main.call, returned, png)
            with self.assertRaisesRegex(TaskError, "IMAGE_RECEIVE_PNG_INVALID"):
                receive_image_tool_result(main, malformed)
            self.assertFalse((main.run_directory / "tool-results" / "committed" / "received.json").exists())
            self.assertEqual(invoke_locked_image_tool(carousel, backends={"CAROUSEL": mock_imagegen})["received"]["status"], "OUTPUT_SAVED")

    def test_repeat_conflict_and_changed_saved_output(self):
        with TemporaryDirectory() as temp:
            locked, _ = locked_fixture(Path(temp), "MAIN", "MAIN-01")
            result = invoke_main_imagegen(locked, mock_imagegen)
            saved = result["received"]
            self.assertEqual(receive_image_tool_result(locked, result), saved)
            alternate = normalize_tool_return(locked.call, *mock_return(locked.call, "black"))
            with self.assertRaisesRegex(TaskError, "IMAGE_RECEIVE_CONFLICT"):
                receive_image_tool_result(locked, alternate)
            self.assertEqual(load_received_tool_result(locked), saved)
            self.assertEqual(len(list((locked.run_directory / "tool-results" / "committed").glob("output-*.png"))), 1)
            Path(saved["image_path"]).write_bytes(png_fixture("black"))
            with self.assertRaisesRegex(TaskError, "IMAGE_RECEIVE_OUTPUT_CHANGED"):
                load_received_tool_result(locked)

    def test_failure_and_timeout_have_no_completed_image(self):
        with TemporaryDirectory() as temp:
            locked, _ = locked_fixture(Path(temp), "MAIN", "MAIN-01")
            def failure(binding, args):
                return dict(binding, status="FAILED", error=dict(code="MOCK_FAILED", message="Fixture")), None
            def timeout(binding, args):
                raise TimeoutError("Fixture timeout")
            for backend, status in ((failure, "TOOL_FAILED"), (timeout, "RECONCILIATION_REQUIRED")):
                result = invoke_main_imagegen(locked, backend, retry_failed=False)
                self.assertEqual(result["received"]["status"], status)
                self.assertNotIn("image_path", result["received"])
            folder = locked.run_directory / "tool-results"
            self.assertEqual(len(list(folder.glob("attempt-*.json"))), 2)
            self.assertFalse(list(folder.glob("*.png")))
            self.assertFalse((folder / "committed").exists())
            with self.assertRaisesRegex(TaskError, "IMAGE_RECEIVE_PENDING"):
                load_received_tool_result(locked)

    def test_main_scene_remains_intermediate_output(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            call, _, _ = fixture(root, "MAIN", "MAIN-01", with_template=True, scene=True)
            locked = lock_image_tool_execution(call, work_root=root, template_reader=FixtureTemplateReader())
            result = invoke_main_imagegen(locked, mock_imagegen)["received"]
            self.assertEqual(result["status"], "SCENE_OUTPUT_SAVED")
            self.assertEqual(result["execution_stage"], "MAIN_SCENE")
            self.assertFalse(result["qa_passed"] or result["production_authorized"])

    def test_same_run_duplicate_and_independent_run_cross_process(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            main, _ = locked_fixture(root, "MAIN", "MAIN-01", "ONE")
            other, _ = locked_fixture(root, "MAIN", "MAIN-01", "TWO")
            def run(locked):
                command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(Path(__file__).resolve()), "--same-run",
                           str(root), json.dumps(identity_of(locked.call).to_dict()), locked.call.sha256]
                result = subprocess.run(command, capture_output=True, text=True, timeout=30)
                if result.returncode == 2 and json.loads(result.stdout)["code"] == "IMAGE_EXECUTION_BUSY":
                    return None
                result.check_returncode()
                return json.loads(result.stdout)
            with ThreadPoolExecutor(max_workers=3) as executor:
                first, second, third = executor.map(run, (main, main, other))
            first = first if first is not None else run(main)
            second = second if second is not None else run(main)
            self.assertEqual(first, second)
            self.assertNotEqual(first["identity"]["run_id"], third["identity"]["run_id"])
            self.assertEqual(first, load_received_tool_result(main))
            self.assertEqual(third, load_received_tool_result(other))
            self.assertEqual(len(list((root / "image-runs").glob("*/tool-results/committed/received.json"))), 2)
            self.assertFalse(list((root / "image-runs").rglob("*.tmp")))

    def test_conflicting_process_returns_publish_only_one_output(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            locked, _ = locked_fixture(root, "MAIN", "MAIN-01")

            def run(color):
                command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(Path(__file__).resolve()), "--color-run",
                           str(root), json.dumps(identity_of(locked.call).to_dict()), locked.call.sha256, color]
                result = subprocess.run(command, capture_output=True, text=True, timeout=30)
                return result.returncode, json.loads(result.stdout)

            with ThreadPoolExecutor(max_workers=2) as executor:
                returns = list(executor.map(run, ("white", "black")))
            self.assertIn(0, [code for code, _ in returns])
            accepted = next(record for code, record in returns if code == 0)
            for code, record in returns:
                if code == 0:
                    self.assertEqual(record, accepted)
                else:
                    self.assertEqual(record["code"], "IMAGE_EXECUTION_BUSY")
            self.assertEqual(load_received_tool_result(locked), accepted)
            folder = locked.run_directory / "tool-results"
            self.assertEqual(len(list(folder.rglob("output-*.png"))), 1)
            self.assertFalse(list(folder.glob("pending-*")))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        print(json.dumps(worker(tuple(sys.argv[3:]), sys.argv[2]), ensure_ascii=True))
    elif len(sys.argv) > 1 and sys.argv[1] == "--same-run":
        locked = load_locked_image_execution(work_root=Path(sys.argv[2]), identity=TaskIdentity(**json.loads(sys.argv[3])), call_sha256=sys.argv[4])
        try:
            print(json.dumps(invoke_main_imagegen(locked, mock_imagegen)["received"], ensure_ascii=True))
        except TaskError as error:
            print(json.dumps(dict(code=error.code)))
            raise SystemExit(2)
    elif len(sys.argv) > 1 and sys.argv[1] == "--color-run":
        locked = load_locked_image_execution(work_root=Path(sys.argv[2]), identity=TaskIdentity(**json.loads(sys.argv[3])), call_sha256=sys.argv[4])
        def backend(binding, args):
            png = png_fixture(sys.argv[5])
            return dict(binding, status="SUCCEEDED", output_reference="fixture.png", output_sha256=sha256(png).hexdigest()), png
        try:
            print(json.dumps(invoke_main_imagegen(locked, backend)["received"], ensure_ascii=True))
        except TaskError as error:
            print(json.dumps(dict(code=error.code), ensure_ascii=True))
            raise SystemExit(2)
    else:
        unittest.main()
