"""Offline immutable input snapshots and independent Run isolation."""

from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_image_tool_contract import fixture, mock_return, png_fixture, LINES, SLOTS
from ecommerce_visual.execution.image_generation.execution_lock import lock_image_tool_execution, load_locked_image_execution
from ecommerce_visual.execution.image_generation.tool_contract import prepare_imagegen_tool_call, normalize_tool_return
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity


class FixtureTemplateReader:
    def read_template_bytes(self, template_ref, *, expected_sha256, max_bytes):
        if template_ref != dict(root="TEMPLATE_ROOT", relative_path="fixture.svg"):
            raise AssertionError("Unexpected logical template source")
        return dict(bytes=b"synthetic SVG fixture")


def identity_of(call):
    return TaskIdentity(**call.frozen.read()["identity"])


def worker(lines, case):
    with TemporaryDirectory() as temp:
        root = Path(temp)
        work = root / "work"
        work.mkdir()
        out = []
        for line in lines:
            for slot in SLOTS[line]:
                call = fixture(root, line, slot, case)[0]
                locked = lock_image_tool_execution(call, work_root=work)
                result = normalize_tool_return(locked.call, *mock_return(locked.call))
                out.append(dict(identity=locked.read()["identity"], status=locked.read()["status"],
                                result=result["status"]))
        return out


class ImageExecutionLockTests(unittest.TestCase):
    def test_all_seven_combinations_in_separate_processes(self):
        jobs = [(f"LOCK-{index}", lines) for index, lines in enumerate(
            [lines for count in range(1, 4) for lines in combinations(LINES, count)])]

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
                self.assertEqual(row["status"], "INPUTS_LOCKED")
                self.assertEqual(row["result"], "RESULT_VERIFIED")
                self.assertTrue(row["identity"]["run_id"].startswith(case + "-"))
                self.assertNotIn(row["identity"]["run_id"], runs)
                runs.add(row["identity"]["run_id"])
        self.assertEqual(len(runs), 28)

    def test_locked_bytes_and_original_call_survive_source_changes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for line in ("MAIN", "CAROUSEL"):
                call, _, _ = fixture(root, line, SLOTS[line][0], with_template=True, with_character=line == "CAROUSEL")
                locked = lock_image_tool_execution(call, work_root=root, template_reader=FixtureTemplateReader())
                record = locked.read()
                self.assertEqual(record["template"]["asset_id"], "SYNTHETIC-TEMPLATE")
                self.assertEqual(len(record["references"]), 2 if line == "CAROUSEL" else 1)
                self.assertTrue(all(Path(path).is_relative_to(locked.run_directory) for path in locked.invocation_arguments()["referenced_image_paths"]))
                for original in call.read()["arguments"]["referenced_image_paths"]:
                    Path(original).write_bytes(png_fixture("black"))
                reopened = load_locked_image_execution(work_root=root, identity=identity_of(call), call_sha256=call.sha256)
                self.assertEqual(reopened.read(), record)
                self.assertEqual(reopened.call.sha256, call.sha256)
                self.assertEqual(lock_image_tool_execution(call, work_root=root).read(), record)
                self.assertEqual(reopened.invocation_arguments()["prompt"], call.read()["arguments"]["prompt"])

    def test_changed_input_before_lock_and_locked_tampering_stay_isolated(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            main, _, _ = fixture(root, "MAIN", "MAIN-01")
            carousel, _, _ = fixture(root, "CAROUSEL", "CAR-01")
            sku, _, _ = fixture(root, "SKU", "SKU-01")
            Path(main.read()["arguments"]["referenced_image_paths"][0]).write_bytes(png_fixture("black"))
            with self.assertRaisesRegex(TaskError, "IMAGE_LOCK_SOURCE_CHANGED"):
                lock_image_tool_execution(main, work_root=root)
            self.assertFalse(list((root / "image-runs").glob("*/execution.json")))
            car_locked = lock_image_tool_execution(carousel, work_root=root)
            sku_locked = lock_image_tool_execution(sku, work_root=root)
            self.assertEqual(sku_locked.invocation_arguments()["template_bytes"], sku.template_bytes)
            Path(car_locked.invocation_arguments()["referenced_image_paths"][0]).write_bytes(png_fixture("black"))
            with self.assertRaisesRegex(TaskError, "IMAGE_LOCK_SOURCE_CHANGED"):
                car_locked.invocation_arguments()
            self.assertEqual(sku_locked.invocation_arguments()["photo_bytes"], sku.photo_bytes)
            self.assertEqual(normalize_tool_return(sku_locked.call, *mock_return(sku_locked.call))["status"], "RESULT_VERIFIED")

    def test_sku_style_is_locked_separately_from_native_renderer_arguments(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            call, _, _ = fixture(root, "SKU", "SKU-02", with_style=True, with_template=True)
            locked = lock_image_tool_execution(call, work_root=root)
            style = locked.read()["sku_style"]
            self.assertEqual(style["asset_id"], "SYNTHETIC-STYLE")
            source = Path(call.manifest.read()["evidence"]["visual"]["roles"]["STYLE"]["evidence"]["file_path"])
            source.write_bytes(png_fixture("black"))
            self.assertEqual(locked.invocation_arguments(), dict(template_bytes=call.template_bytes, photo_bytes=call.photo_bytes))
            snapshot = locked.run_directory / ("snapshot-" + call.sha256)
            (snapshot / style["relative_path"]).write_bytes(png_fixture("white"))
            with self.assertRaisesRegex(TaskError, "IMAGE_LOCK_SOURCE_CHANGED"):
                locked.invocation_arguments()

    def test_conflicting_call_same_run_cannot_replace_snapshot(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            call, manifest_dir, native = fixture(root, "MAIN", "MAIN-01")
            first = lock_image_tool_execution(call, work_root=root)
            alternate = root / "same-bytes.png"
            alternate.write_bytes(Path(native["imagegen_args"]["referenced_image_paths"][0]).read_bytes())
            changed = dict(native, imagegen_args=dict(native["imagegen_args"], referenced_image_paths=[str(alternate)]))
            other = prepare_imagegen_tool_call(expected_identity=identity_of(call), native_result=changed, manifest_dir=manifest_dir)
            self.assertNotEqual(other.sha256, call.sha256)
            with self.assertRaisesRegex(TaskError, "IMAGE_LOCK_CONFLICT"):
                lock_image_tool_execution(other, work_root=root)
            foreign = TaskIdentity("HX28", identity_of(call).task_id, identity_of(call).run_id, "MAIN", "MAIN-01")
            with self.assertRaisesRegex(TaskError, "IMAGE_LOCK_CONFLICT"):
                load_locked_image_execution(work_root=root, identity=foreign, call_sha256=call.sha256)
            self.assertEqual(load_locked_image_execution(work_root=root, identity=identity_of(call), call_sha256=call.sha256).read(), first.read())

    def test_shared_directory_concurrent_processes_publish_one_record_per_run(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            call, manifest_dir, native = fixture(root, "MAIN", "MAIN-01")
            packet = root / "native.json"
            packet.write_text(json.dumps(dict(native=native, identity=identity_of(call).to_dict())), encoding="utf8")
            other, other_dir, other_native = fixture(root, "MAIN", "MAIN-01", case="OTHER-ORDER")
            other_packet = root / "other-native.json"
            other_packet.write_text(json.dumps(dict(native=other_native, identity=identity_of(other).to_dict())), encoding="utf8")

            def run(args):
                command = [sys.executable, *(["-O"] if sys.flags.optimize else []), str(Path(__file__).resolve()),
                           "--same-run", str(root), str(args[0]), str(args[1])]
                result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
                return json.loads(result.stdout)

            with ThreadPoolExecutor(max_workers=3) as executor:
                first, second, third = executor.map(run, [(packet, manifest_dir), (packet, manifest_dir), (other_packet, other_dir)])
            self.assertEqual(first, second)
            self.assertNotEqual(first["identity"]["run_id"], third["identity"]["run_id"])
            self.assertEqual(third["identity"], identity_of(other).to_dict())
            self.assertEqual(len(list((root / "image-runs").glob("*/execution.json"))), 2)
            self.assertFalse(list((root / "image-runs").rglob("*.tmp")))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        print(json.dumps(worker(tuple(sys.argv[3:]), sys.argv[2]), ensure_ascii=True))
    elif len(sys.argv) > 1 and sys.argv[1] == "--same-run":
        root, packet, manifest_dir = map(Path, sys.argv[2:])
        value = json.loads(packet.read_bytes())
        call = prepare_imagegen_tool_call(expected_identity=TaskIdentity(**value["identity"]),
                                          native_result=value["native"], manifest_dir=manifest_dir)
        print(json.dumps(lock_image_tool_execution(call, work_root=root).read(), ensure_ascii=True))
    else:
        unittest.main()
