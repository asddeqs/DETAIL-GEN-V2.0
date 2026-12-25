"""Offline common tool protocol tests; no renderer or ImageGen invocation."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from ecommerce_visual.execution.image_generation.tool_contract import (
    prepare_imagegen_tool_call, prepare_sku_tool_call, tool_return_binding,
    normalize_tool_return, normalize_tool_batch,
)
from ecommerce_visual.product_constraints.work_order_manifest import generate_work_order_constraint_manifest
from ecommerce_visual.product_facts.content_binding import make_content_binding
from ecommerce_visual.production.candidates.constraint_manifest_binding import freeze_manifest_bound_task
from ecommerce_visual.production.candidates.constraint_receipt import execution_receipt_identity
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.repositories.product.content_fingerprint import VERSION as FP_VERSION
from ecommerce_visual.repositories.product.sku_source import canonical, digest


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "03_交付产物/WORK_ORDER_CONSTRAINT_MANIFEST_R01"))
from test_manifest import synthetic

LINES = ("MAIN", "CAROUSEL", "SKU")
SLOTS = {"MAIN": ("MAIN-01",), "CAROUSEL": ("CAR-01", "CAR-02", "CAR-03", "CAR-04"),
         "SKU": ("SKU-01", "SKU-02")}


def png_fixture(color="white"):
    stream = BytesIO()
    Image.new("RGB", (4, 4), color).save(stream, format="PNG")
    return stream.getvalue()


def fixture(root, line, slot, case="FIXTURE", with_template=False, with_character=False, with_style=False, scene=False):
    args = synthetic(line, slot)
    order = args["work_order"]
    order.update(task_id=case + "-" + slot, run_id=case + "-" + slot + "-RUN")
    if line == "SKU":
        order["sku_id"] = "HX57-M-" + str(int(slot[-2:])) + "PC"
    identity = TaskIdentity(order["product_id"], order["task_id"], order["run_id"], line, slot, order["sku_id"])
    content = make_content_binding({key: value for key, value in order.items() if key != "image_slot_id"},
        dict(version=FP_VERSION, product_sha256=digest(order["product_id"]),
             sku_sha256=digest(order["sku_id"]) if order["sku_id"] else None))
    args["content_binding"] = content
    args["evidence"]["product"].update(content_binding=content, checked_work_order=order)
    args["evidence"]["visual"].update(content_binding=content, task_context=order)
    args["evidence"]["admission"].update(content_binding=content, checked_work_order=order)
    args["evidence"]["prompt"]["reviewed_request_digest"] = digest(args["reviewed_prompt_request"])
    template, photo = b"synthetic SVG fixture", png_fixture()
    inputs = dict(scope="SYNTHETIC_TEST_ONLY", constraint_content_binding=content)
    if line == "MAIN":
        inputs["binding"] = dict(identity=identity.to_dict(), sales_sku_id=None,
                                 prompt_sha256=args["compiled_prompt"]["sha256"], tool_prompt_sha256=args["compiled_prompt"]["sha256"],
                                 references=[dict(asset_id="SYNTHETIC-PHOTO", role="product", inherit=["structure"], sha256=sha256(photo).hexdigest())])
    if line == "CAROUSEL":
        inputs["references"] = [dict(file_id="SYNTHETIC-PHOTO", sha256=sha256(photo).hexdigest())]
    if with_character:
        inputs["character"] = dict(reference=dict(asset_id="SYNTHETIC-CHARACTER", version="TEST", sha256=sha256(png_fixture("gray")).hexdigest()))
    if with_template:
        ref = dict(asset_id="SYNTHETIC-TEMPLATE", version="TEST", sha256=sha256(template).hexdigest())
        args["evidence"]["visual"]["roles"] = {"TEMPLATE": dict(reference=ref, requested_context=order,
            evidence=dict(source_ref=dict(root="TEMPLATE_ROOT", relative_path="fixture.svg", sha256=ref["sha256"])))}
        if scene:
            inputs["binding"]["scene_plan"] = dict(kind="FULL_SCENE_PHOTOGRAPHY", identity=identity.to_dict(), template_ref=ref)
    if line == "SKU":
        facts = dict(size_or_spec="M", pieces_per_sales_unit=int(slot[-2:]))
        args["evidence"]["product"]["expected_specification"] = facts
        inputs.update(facts=facts, template_id="SYNTHETIC-TEMPLATE", template_version="TEST",
                      template_sha256=sha256(template).hexdigest(), photo_sha256=sha256(photo).hexdigest(),
                      canvas=dict(width=4, height=4, view_box=[0, 0, 4, 4]))
        if with_style:
            path = root / case / (slot + "-style.png")
            path.parent.mkdir(parents=True, exist_ok=True)
            raw_style = png_fixture("gray")
            path.write_bytes(raw_style)
            ref = dict(asset_id="SYNTHETIC-STYLE", version="TEST", sha256=sha256(raw_style).hexdigest())
            inputs["style_reference"] = ref
            args["evidence"]["visual"].setdefault("roles", {})["STYLE"] = dict(
                reference=ref, requested_context=order, evidence=dict(file_path=str(path)))
    manifest = generate_work_order_constraint_manifest(**args)
    pins = dict(manifest=manifest, expected_reference=manifest.reference(), expected_content_binding=content)
    frozen = freeze_manifest_bound_task(identity=identity, inputs=inputs, **pins)
    folder = root / case / slot
    folder.mkdir(parents=True)
    manifests = folder / "manifests"
    manifests.mkdir()
    (manifests / (manifest.manifest_id + ".json")).write_bytes(manifest.payload)
    expected = execution_receipt_identity(frozen=frozen, expected_frozen_sha256=frozen.sha256, **pins)
    if line == "SKU":
        call = prepare_sku_tool_call(frozen=frozen, template_bytes=template, photo_bytes=photo, manifest_dir=manifests)
        return call, manifests, None
    reference = folder / "reference.png"
    reference.write_bytes(photo)
    references = [str(reference)]
    if with_character:
        character = folder / "character.png"
        character.write_bytes(png_fixture("gray"))
        references.append(str(character))
    native = dict(status="READY_FOR_CODEX_IMAGEGEN" if line == "MAIN" else "READY_FOR_HOST_HANDOFF",
                  receipt_identity=expected, imagegen_args=dict(prompt=args["compiled_prompt"]["text"], referenced_image_paths=references,
                                                                  transparent_background=False))
    if line == "MAIN":
        raw = canonical(dict(payload=frozen.payload.decode("utf8"), sha256=frozen.sha256))
        (folder / "dispatch.json").write_bytes(raw)
        native.update(run_directory=str(folder), request_sha256=sha256(raw).hexdigest())
    else:
        native["frozen"] = frozen
    return prepare_imagegen_tool_call(expected_identity=identity, native_result=native, manifest_dir=manifests), manifests, native


def mock_return(call, color="white"):
    png = png_fixture(color)
    return dict(tool_return_binding(call), status="SUCCEEDED", output_reference="mock-image.png",
                output_sha256=sha256(png).hexdigest()), png


def worker(lines, case):
    with TemporaryDirectory() as temp:
        root = Path(temp)
        calls = [fixture(root, line, slot, case)[0] for line in lines for slot in SLOTS[line]]
        results = normalize_tool_batch(calls, {call.read()["receipt_identity"]["identity"]["run_id"]: mock_return(call) for call in calls})
        return [dict(identity=row["identity"], adapter=row["adapter"], status=row["status"]) for row in results]


class ImageToolContractTests(unittest.TestCase):
    def test_three_native_receipt_formats_and_batch(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            calls = [fixture(root, line, slot)[0] for line in LINES for slot in SLOTS[line]]
            results = normalize_tool_batch(calls, {call.read()["receipt_identity"]["identity"]["run_id"]: mock_return(call) for call in calls})
            self.assertEqual(len(results), 7)
            for call, result in zip(calls, results, strict=True):
                self.assertEqual(result["status"], "RESULT_VERIFIED")
                self.assertFalse(result["production_authorized"])
                self.assertEqual(result["identity"], call.frozen.read()["identity"])
                receipt = result["native_receipt"]
                line = result["identity"]["module"]
                if line == "MAIN":
                    self.assertEqual(receipt["engine"], "CODEX_IMAGEGEN")
                    self.assertIn("output_path", receipt)
                elif line == "CAROUSEL":
                    self.assertEqual(receipt["render_status"], "SUCCEEDED")
                    self.assertIn("image", receipt)
                else:
                    self.assertEqual(receipt["png"], result["png_bytes"])
                    self.assertEqual(receipt["scope"], "SYNTHETIC_TEST_ONLY")

    def test_all_seven_combinations_in_separate_processes(self):
        jobs = [(f"CASE-{index}", lines) for index, lines in enumerate(
            [lines for count in range(1, 4) for lines in combinations(LINES, count)])]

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
                self.assertEqual(row["status"], "RESULT_VERIFIED")
                self.assertTrue(row["identity"]["run_id"].startswith(case + "-"))
                self.assertNotIn(row["identity"]["run_id"], runs)
                runs.add(row["identity"]["run_id"])
        self.assertEqual(len(runs), 28)

    def test_wrong_adapter_run_manifest_and_output_are_rejected(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            main = fixture(root, "MAIN", "MAIN-01")[0]
            carousel = fixture(root, "CAROUSEL", "CAR-01")[0]
            returned, png = mock_return(main)
            for key, value in (("adapter", "SKU_NATIVE_RENDERER"), ("call_sha256", "0" * 64),
                               ("identity", carousel.frozen.read()["identity"]), ("constraint_manifest", {})):
                with self.subTest(field=key), self.assertRaisesRegex(TaskError, "IMAGE_TOOL_RETURN_MISMATCH"):
                    normalize_tool_return(main, dict(returned, **{key: value}), png)
            with self.assertRaisesRegex(TaskError, "RECEIPT_OUTPUT_MISMATCH"):
                normalize_tool_return(main, returned, png_fixture("black"))
            with self.assertRaisesRegex(TaskError, "IMAGE_TOOL_RETURN_MISMATCH"):
                normalize_tool_return(carousel, returned, png)
            sku, manifest_dir, _ = fixture(root, "SKU", "SKU-01")
            with self.assertRaisesRegex(TaskError, "IMAGE_TOOL_SKU_INPUT_MISMATCH"):
                prepare_sku_tool_call(frozen=sku.frozen, template_bytes=b"changed", photo_bytes=sku.photo_bytes, manifest_dir=manifest_dir)
            with self.assertRaisesRegex(TaskError, "IMAGE_TOOL_SKU_INPUT_MISMATCH"):
                tool_return_binding(replace(sku, photo_bytes=b"changed"))

    def test_native_prompt_cannot_be_replaced_with_the_same_run(self):
        with TemporaryDirectory() as temp:
            for line in ("MAIN", "CAROUSEL"):
                call, manifest_dir, native = fixture(Path(temp), line, SLOTS[line][0])
                modified = dict(native, imagegen_args=dict(native["imagegen_args"], prompt="changed prompt"))
                with self.assertRaisesRegex(TaskError, "IMAGE_TOOL_PROMPT_MISMATCH"):
                    prepare_imagegen_tool_call(expected_identity=TaskIdentity(**call.frozen.read()["identity"]),
                                               native_result=modified, manifest_dir=manifest_dir)

    def test_partial_batch_failure_timeout_and_missing_result(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            calls = [fixture(root, line, SLOTS[line][0])[0] for line in LINES]
            main, carousel, sku = calls
            failure = dict(tool_return_binding(main), status="FAILED", error=dict(code="MOCK_FAILURE", message="Fixture failure"))
            timeout = dict(tool_return_binding(carousel), status="TIMED_OUT", error=dict(code="MOCK_TIMEOUT", message="Unknown outcome"))
            keys = [call.read()["receipt_identity"]["identity"]["run_id"] for call in calls]
            results = normalize_tool_batch(calls, {keys[0]: (failure, None), keys[1]: (timeout, None)})
            self.assertEqual([row["status"] for row in results], ["TOOL_FAILED", "RECONCILIATION_REQUIRED", "WAITING_TOOL_RESULT"])
            self.assertTrue(all(row["native_receipt"] is None for row in results))
            results = normalize_tool_batch(calls, {keys[0]: mock_return(carousel), keys[2]: mock_return(sku)})
            self.assertEqual([row["status"] for row in results], ["RESULT_REJECTED", "WAITING_TOOL_RESULT", "RESULT_VERIFIED"])
            damaged = [main, carousel, replace(sku, photo_bytes=b"changed")]
            results = normalize_tool_batch(damaged, {keys[0]: mock_return(main), keys[2]: mock_return(sku)})
            self.assertEqual([row["status"] for row in results], ["RESULT_VERIFIED", "WAITING_TOOL_RESULT", "RESULT_REJECTED"])
            with self.assertRaisesRegex(TaskError, "IDENTITY_DUPLICATE"):
                normalize_tool_batch([main, main], {})
            with self.assertRaisesRegex(TaskError, "IMAGE_TOOL_BATCH_INVALID"):
                normalize_tool_batch(calls, {"UNKNOWN-RUN": mock_return(main)})


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        print(json.dumps(worker(tuple(sys.argv[3:]), sys.argv[2]), ensure_ascii=True))
    else:
        unittest.main()
