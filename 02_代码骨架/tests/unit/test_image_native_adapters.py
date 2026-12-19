"""Invoke existing native tool signatures through injected offline backends."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from test_image_tool_contract import fixture, png_fixture, LINES, SLOTS
from ecommerce_visual.adapters.image_generation.native_adapters import (
    invoke_locked_image_tool, invoke_main_imagegen, invoke_carousel_imagegen, invoke_sku_renderer,
    locked_sku_render_callback, prepare_locked_imagegen_handoff,
)
from ecommerce_visual.execution.image_generation.execution_lock import lock_image_tool_execution
from ecommerce_visual.entrypoints.daily_manifest_order import load_daily_manifest
from ecommerce_visual.production.candidates.constraint_receipt import execution_receipt_identity
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


def mock_imagegen(binding, args):
    if not args["prompt"] or not all(Path(path).is_file() and "snapshot-" in path for path in args["referenced_image_paths"]):
        raise AssertionError("Expected only locked references")
    png = png_fixture()
    return dict(binding, status="SUCCEEDED", output_reference="mock-image.png", output_sha256=sha256(png).hexdigest()), png


def mock_renderer(manifest_dir):
    def render(frozen, template, photo):
        inputs = frozen.read()["inputs"]
        if sha256(template).hexdigest() != inputs["template_sha256"] or sha256(photo).hexdigest() != inputs["photo_sha256"]:
            raise AssertionError("SKU renderer received changed inputs")
        return dict(execution_receipt_identity(frozen=frozen, expected_frozen_sha256=frozen.sha256,
                                               **load_daily_manifest(frozen, manifest_dir)), png=png_fixture())
    return render


def locked_fixture(root, line, slot, case="ADAPTER"):
    call, manifest_dir, native = fixture(root, line, slot, case)
    if line == "SKU":
        locked = lock_image_tool_execution(call, work_root=root)
    else:
        identity = TaskIdentity(**call.frozen.read()["identity"])
        locked = prepare_locked_imagegen_handoff(expected_identity=identity, native_result=native,
                                                 manifest_dir=manifest_dir, work_root=root)
    return locked, manifest_dir


def worker(lines, case):
    with TemporaryDirectory() as temp:
        root = Path(temp)
        rows = []
        for line in lines:
            for slot in SLOTS[line]:
                locked, manifest_dir = locked_fixture(root, line, slot, case)
                backend = mock_renderer(manifest_dir) if line == "SKU" else mock_imagegen
                result = invoke_locked_image_tool(locked, backends={line: backend})
                rows.append(dict(identity=result["identity"], adapter=result["adapter"], status=result["status"]))
        return rows


class ImageNativeAdapterTests(unittest.TestCase):
    def test_all_seven_combinations_in_isolated_processes(self):
        jobs = [(f"ADAPTER-{index}", lines) for index, lines in enumerate(
            [lines for size in range(1, 4) for lines in combinations(LINES, size)])]

        def run(job):
            case, lines = job
            command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(Path(__file__).resolve()), "--worker", case, *lines]
            result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
            return json.loads(result.stdout)

        with ThreadPoolExecutor(max_workers=4) as executor:
            reports = list(executor.map(run, jobs))
        runs = set()
        for (case, lines), rows in zip(jobs, reports, strict=True):
            self.assertEqual([row["identity"]["module"] for row in rows], [line for line in lines for _ in SLOTS[line]])
            for row in rows:
                self.assertEqual(row["status"], "RESULT_VERIFIED")
                self.assertTrue(row["identity"]["run_id"].startswith(case + "-"))
                self.assertNotIn(row["identity"]["run_id"], runs)
                runs.add(row["identity"]["run_id"])
        self.assertEqual(len(runs), 28)

    def test_no_cross_line_fallback_and_locked_input_check(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            main, _ = locked_fixture(root, "MAIN", "MAIN-01")
            carousel, _ = locked_fixture(root, "CAROUSEL", "CAR-01")
            main_host, carousel_host = Mock(side_effect=mock_imagegen), Mock(side_effect=mock_imagegen)
            with self.assertRaisesRegex(TaskError, "IMAGE_ADAPTER_LINE_MISMATCH"):
                invoke_carousel_imagegen(main, carousel_host)
            with self.assertRaisesRegex(TaskError, "IMAGE_ADAPTER_UNAVAILABLE"):
                invoke_locked_image_tool(main, backends={"CAROUSEL": carousel_host})
            carousel_host.assert_not_called()
            Path(main.invocation_arguments()["referenced_image_paths"][0]).write_bytes(png_fixture("black"))
            with self.assertRaisesRegex(TaskError, "IMAGE_LOCK_SOURCE_CHANGED"):
                invoke_main_imagegen(main, main_host)
            main_host.assert_not_called()
            self.assertEqual(invoke_carousel_imagegen(carousel, carousel_host)["status"], "RESULT_VERIFIED")

    def test_imagegen_wrong_run_and_timeouts(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            main, _ = locked_fixture(root, "MAIN", "MAIN-01")
            carousel, _ = locked_fixture(root, "CAROUSEL", "CAR-01")
            sku, _ = locked_fixture(root, "SKU", "SKU-01")
            def wrong_run(binding, args):
                returned, png = mock_imagegen(binding, args)
                return dict(returned, identity=carousel.call.frozen.read()["identity"]), png
            with self.assertRaisesRegex(TaskError, "IMAGE_TOOL_RETURN_MISMATCH"):
                invoke_main_imagegen(main, wrong_run)
            main, _ = locked_fixture(root, "MAIN", "MAIN-01", "TIMEOUT")
            main_timeout = Mock(side_effect=TimeoutError("simulated host timeout"))
            sku_timeout = Mock(side_effect=TaskError("SKU_RENDER_TIMEOUT", "simulated native timeout"))
            for result in (invoke_main_imagegen(main, main_timeout), invoke_sku_renderer(sku, sku_timeout)):
                self.assertEqual(result["status"], "RECONCILIATION_REQUIRED")
                self.assertIsNone(result["native_receipt"])
            main_timeout.assert_called_once()
            sku_timeout.assert_called_once()
            self.assertEqual(invoke_carousel_imagegen(carousel, mock_imagegen)["status"], "RESULT_VERIFIED")

    def test_sku_renderer_wrong_manifest_and_dimensions(self):
        with TemporaryDirectory() as temp:
            locked, manifest_dir = locked_fixture(Path(temp), "SKU", "SKU-01")
            render = mock_renderer(manifest_dir)
            def wrong_manifest(*args):
                return dict(render(*args), constraint_manifest={})
            with self.assertRaisesRegex(TaskError, "RECEIPT_MANIFEST_MISMATCH"):
                invoke_sku_renderer(locked, wrong_manifest)
            locked, manifest_dir = locked_fixture(Path(temp), "SKU", "SKU-01", "DIMENSIONS")
            render = mock_renderer(manifest_dir)
            # A PNG from another canvas must be rejected by the existing SKU check.
            from io import BytesIO
            from PIL import Image
            stream = BytesIO()
            Image.new("RGB", (3, 3), "white").save(stream, format="PNG")
            with self.assertRaisesRegex(TaskError, "SKU_PNG_SIZE_MISMATCH"):
                invoke_sku_renderer(locked, lambda *args: dict(render(*args), png=stream.getvalue()))

    def test_existing_dispatch_sku_callback_uses_adapter(self):
        from ecommerce_visual.entrypoints.codex_task_dispatch import _call_native

        with TemporaryDirectory() as temp:
            work = Path(temp)
            call, manifest_dir, _ = fixture(work, "SKU", "SKU-01")
            identity = TaskIdentity(**call.frozen.read()["identity"])
            root = work / "dispatch-runs" / "fixture"
            root.mkdir(parents=True)
            shutil.copytree(manifest_dir, root / "manifests")
            renderer = Mock(side_effect=mock_renderer(root / "manifests"))
            binding = dict(color_style=dict(style_reference=dict(asset_id="STYLE", version="TEST", sha256="a" * 64)))
            def native(**args):
                self.assertEqual(args["identity"], identity)
                self.assertIsNot(args["render"], renderer)
                return args["render"](call.frozen, call.template_bytes, call.photo_bytes)
            with patch("ecommerce_visual.entrypoints.sku_work_order.render_daily_sku_work_order", side_effect=native) as wrapped:
                receipt = _call_native(identity, dict(render=renderer), binding, root)
            wrapped.assert_called_once()
            renderer.assert_called_once()
            self.assertEqual(receipt["identity"], identity.to_dict())
            self.assertEqual(receipt["render_status"], "SUCCEEDED")
            self.assertEqual(len(list((work / "image-runs").glob("*/execution.json"))), 1)
            records = list((work / "image-runs").glob("*/tool-results/committed/received.json"))
            self.assertEqual(len(records), 1)
            saved = json.loads(records[0].read_bytes())
            self.assertEqual(saved["identity"], identity.to_dict())
            self.assertEqual((records[0].parent / ("output-" + saved["output_sha256"] + ".png")).read_bytes(), receipt["png"])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        print(json.dumps(worker(tuple(sys.argv[3:]), sys.argv[2]), ensure_ascii=True))
    else:
        unittest.main()
