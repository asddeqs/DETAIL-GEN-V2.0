"""Receipt correlation against real intake orders and isolated synthetic executions."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from test_codex_order_product_query import ROOT, LINES, request
from test_codex_work_orders import invoke as create_order
from test_codex_order_style import bind
from test_codex_task_dispatch import paths, exercise
from ecommerce_visual.entrypoints.codex_order_receipts import (
    capture_dispatch_result, summarize_codex_order_receipts, submit_codex_execution_receipt,
)
from ecommerce_visual.entrypoints.main_imagegen_handoff import ENGINE
from ecommerce_visual.product_constraints.work_order_manifest import generate_work_order_constraint_manifest
from ecommerce_visual.product_facts.content_binding import make_content_binding
from ecommerce_visual.production.candidates.constraint_manifest_binding import freeze_manifest_bound_task
from ecommerce_visual.production.candidates.constraint_receipt import execution_receipt_identity
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity, TaskError
from ecommerce_visual.repositories.product.sku_source import canonical, digest


sys.path.insert(0, str(ROOT / "03_交付产物/WORK_ORDER_CONSTRAINT_MANIFEST_R01"))
from test_manifest import synthetic

CLI = ROOT / "02_代码骨架/src/ecommerce_visual/entrypoints/cli/codex_order_receipts.py"


def png_bytes(color):
    stream = BytesIO()
    Image.new("RGB", (5, 5), color).save(stream, format="PNG")
    return stream.getvalue()


def native_fixture(task, child, run_root, scene=False, native_binding=None, style_reference=None, tool_inputs=False, qa_task_type=None):
    """Use the existing isolated ready-manifest fixture with the new exact identity."""
    identity = TaskIdentity(**task["identity"])
    line = identity.module
    args = synthetic(line, identity.slot, product=identity.product_id)
    if qa_task_type is not None:
        args["product_plan"]["task_type"] = qa_task_type
        args["evidence"]["product"]["task_type"] = qa_task_type
    spec = task["specification_request"]
    order = {key: spec[key] for key in ("product_id", "task_id", "run_id", "production_line", "image_slot_id", "sku_id")}
    fingerprints = (task["sku_evidence"] if line == "SKU" else child["product_evidence"])["fingerprints"]
    content = make_content_binding({key: value for key, value in order.items() if key != "image_slot_id"}, fingerprints)
    args.update(work_order=order, content_binding=content)
    args["reviewed_prompt_request"]["task_context"] = order
    args["evidence"]["product"].update(content_binding=content, checked_work_order=order)
    args["evidence"]["visual"].update(content_binding=content, task_context=order)
    args["evidence"]["prompt"]["reviewed_request_digest"] = digest(args["reviewed_prompt_request"])
    args["evidence"]["admission"].update(checked_work_order=order, content_binding=content)
    inputs = dict(scope="SYNTHETIC_TEST_ONLY", constraint_content_binding=content)
    source_png = png_bytes("gray")
    template_bytes = b"synthetic SKU SVG fixture"
    if line == "MAIN":
        inputs["binding"] = dict(identity=identity.to_dict(), sales_sku_id=None,
                                 prompt_sha256=args["compiled_prompt"]["sha256"])
        if scene:
            inputs["binding"]["scene_plan"] = dict(kind="FULL_SCENE_PHOTOGRAPHY", identity=identity.to_dict())
    if line == "SKU":
        facts = {key: spec[key] for key in ("size_or_spec", "pieces_per_sales_unit")}
        args["evidence"]["product"]["expected_specification"] = facts
        inputs["facts"] = facts
    if tool_inputs:
        assert native_binding is None, "Tool receiver fixture uses isolated synthetic evidence"
        if line == "MAIN":
            inputs["binding"].update(expected_size=[5, 5], tool_prompt_sha256=args["compiled_prompt"]["sha256"],
                references=[dict(asset_id="SYNTHETIC-PHOTO", sha256=sha256(source_png).hexdigest(), role="product", inherit=["structure"])])
        elif line == "CAROUSEL":
            inputs["references"] = [dict(file_id="SYNTHETIC-PHOTO", sha256=sha256(source_png).hexdigest())]
        else:
            inputs.update(template_id="SYNTHETIC-TEMPLATE", template_version="TEST", template_sha256=sha256(template_bytes).hexdigest(),
                          photo_sha256=sha256(source_png).hexdigest(), canvas=dict(width=4, height=4))
    if native_binding is not None:
        # Synthetic native selection evidence explicitly isolated from the live
        # catalog permissions. It exercises the real manifest validators.
        assert native_binding["work_order"] == order and native_binding["content_binding"] == content
        use = "SYNTHETIC_TEST_ONLY"
        visual = args["evidence"]["visual"]
        visual["roles"] = {"STYLE": dict(reference=style_reference, use_status=use, requested_context=order,
            evidence=dict(reference=style_reference, uses=["tone"]))}
        visual["role_blockers"], visual["pending_use"] = {}, []
        common = dict(work_order=order, binding_sha256=digest(dict(work_order=order, content_binding=content)),
                      selection_sha256=native_binding["selection_sha256"])
        admission = args["evidence"]["admission"]
        if line == "MAIN":
            evidence = dict(common, reference=style_reference, uses=["tone"], use_status=use)
            admission.update(dispatcher_style=evidence, dispatcher_style_check=dict(status="PASS", reasons=[]))
            inputs["dispatcher_style"] = evidence
            inputs["binding"]["references"] = [dict(asset_id=style_reference["asset_id"], role="light",
                inherit=["tone"], sha256=style_reference["sha256"])]
        else:
            photo = dict(asset_id="SYNTHETIC-PHOTO", version="TEST", sha256="a" * 64)
            visual["roles"]["PHOTO"] = dict(evidence=[dict(photo, use_status=use)], requested_context=order, use_status=use)
            roles = dict(STYLE=dict(references=[style_reference], use_status=use, requested_context=order),
                         PHOTO=dict(references=[dict(photo, use_status=use)], use_status=use, requested_context=order))
            inputs.update(style_reference=style_reference)
            if line == "CAROUSEL":
                inputs["references"] = [dict(file_id=ref["asset_id"], sha256=ref["sha256"]) for ref in (photo, style_reference)]
            else:
                template = dict(asset_id="SYNTHETIC-TEMPLATE", version="TEST", sha256="b" * 64)
                visual["roles"]["TEMPLATE"] = dict(reference=template, use_status=use, requested_context=order)
                roles["TEMPLATE"] = dict(references=[template], use_status=use, requested_context=order)
                inputs.update(photo_sha256=photo["sha256"], template_id=template["asset_id"],
                              template_version=template["version"], template_sha256=template["sha256"])
            evidence = dict(common, requirements_digest=visual["requirements_digest"], image_set_id=None,
                            roles=roles, role_blockers={}, pending_use=[])
            admission.update(dispatcher_selection=evidence, dispatcher_selection_check=dict(status="PASS", reasons=[]))
            inputs["dispatcher_selection"] = evidence
    manifest = generate_work_order_constraint_manifest(**args)
    folder = run_root / "manifests"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (manifest.manifest_id + ".json")).write_bytes(manifest.payload)
    pins = dict(manifest=manifest, expected_reference=manifest.reference(), expected_content_binding=content)
    frozen = freeze_manifest_bound_task(identity=identity, inputs=inputs, **pins)
    expected = execution_receipt_identity(frozen=frozen, expected_frozen_sha256=frozen.sha256, **pins)
    raw = png_bytes("white")
    receipt = dict(expected)
    if line == "MAIN":
        receipt.update(engine=ENGINE, output_path="synthetic-main.png", output_sha256=sha256(raw).hexdigest())
        envelope = canonical(dict(payload=frozen.payload.decode("utf8"), sha256=frozen.sha256))
        (run_root / "dispatch.json").write_bytes(envelope)
        result = dict(status="READY_FOR_CODEX_IMAGEGEN", receipt_identity=expected,
                      run_directory=str(run_root), request_sha256=sha256(envelope).hexdigest())
    elif line == "CAROUSEL":
        receipt.update(render_status="SUCCEEDED", image="synthetic-carousel.png", png_sha256=sha256(raw).hexdigest())
        result = dict(status="READY_FOR_HOST_HANDOFF", receipt_identity=expected, frozen=frozen)
    else:
        receipt.update(render_status="SUCCEEDED", scope=inputs["scope"], png_sha256=sha256(raw).hexdigest(), png=raw)
        result = dict(status="RENDERED_LOCAL_REVIEW", frozen=frozen, receipt=receipt)
    if native_binding is not None:
        result["pc03"] = dict(identity=order, constraint_handoff_ready=True,
                              pc03=dict(constraint_manifest=dict(status="CREATED", reference=manifest.reference())))
    if tool_inputs:
        source = run_root / "fixture-reference.png"
        source.write_bytes(source_png)
        if line != "SKU":
            result["imagegen_args"] = dict(prompt=args["compiled_prompt"]["text"], referenced_image_paths=[str(source)],
                                           transparent_background=False)
    return identity, result, receipt, raw


def setup_orders(root, lines):
    order = create_order(request("HX57", lines), root)
    style = bind(order, root)
    return order, paths(order, style, root)


def capture(order, pins, root, child, task, scene=False):
    identity = TaskIdentity(**task["identity"])
    run_root = root / "dispatch-runs" / digest(identity.to_dict())
    identity, result, receipt, raw = native_fixture(task, child, run_root, scene)
    capture_dispatch_result(order=order, order_sha256=pins["order_sha256"], style_sha256=pins["style_sha256"],
                            child=child, identity=identity, root=run_root, result=result)
    files = run_root / "simulated"
    files.mkdir()
    receipt_path = files / "receipt.json"
    receipt_path.write_bytes(canonical({key: value for key, value in receipt.items() if key != "png"}))
    image_path = files / "image.png"
    image_path.write_bytes(raw)
    return dict(run_id=identity.run_id, receipt_path=receipt_path,
                receipt_sha256=sha256(receipt_path.read_bytes()).hexdigest(), image_path=image_path), identity.module


def submit_process(pins, args):
    command = [sys.executable, str(CLI), "submit", "--order", str(pins["order_path"]),
               "--order-sha256", pins["order_sha256"], "--style", str(pins["style_path"]),
               "--style-sha256", pins["style_sha256"], "--run-id", args["run_id"],
               "--receipt", str(args["receipt_path"]), "--receipt-sha256", args["receipt_sha256"],
               "--image", str(args["image_path"])]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


class CodexOrderReceiptTests(unittest.TestCase):
    def test_independent_and_joint_native_shapes(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            for lines in [(line,) for line in LINES] + [LINES]:
                with self.subTest(lines=lines):
                    root = base / "-".join(lines)
                    root.mkdir()
                    order, pins = setup_orders(root, lines)
                    pending = summarize_codex_order_receipts(**pins)
                    self.assertTrue(all(row["status"] == "WAITING_DISPATCH" for child in pending["child_orders"] for row in child["tasks"]))
                    jobs = [(child, task) for child in order["child_orders"] for task in child["tasks"]]
                    with ThreadPoolExecutor(max_workers=4) as executor:
                        receipts = list(executor.map(lambda job: capture(order, pins, root, *job), jobs))
                    partial = summarize_codex_order_receipts(**pins)
                    self.assertEqual(partial["counts"].get("EXECUTION_RECEIPT_VERIFIED", 0), 2 if "SKU" in lines else 0)
                    self.assertEqual(partial["counts"].get("WAITING_EXECUTION_RECEIPT", 0), sum(1 for _, line in receipts if line != "SKU"))
                    with ThreadPoolExecutor(max_workers=4) as executor:
                        returned = list(executor.map(lambda args: submit_process(pins, args), [args for args, line in receipts if line != "SKU"]))
                    self.assertTrue(all(row["status"] == "EXECUTION_RECEIPT_VERIFIED" for row in returned))
                    complete = summarize_codex_order_receipts(**pins)
                    self.assertEqual(complete["status"], "EXECUTION_RECEIPTS_VERIFIED")
                    self.assertEqual(complete["counts"], {"EXECUTION_RECEIPT_VERIFIED": len(jobs)})
                    self.assertFalse(complete["qa_passed"] or complete["production_authorized"])

    def test_wrong_run_wrong_png_and_tampered_record_are_isolated(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, LINES)
            receipts = [capture(order, pins, root, child, task)
                        for child in order["child_orders"] for task in child["tasks"]]
            first, second = receipts[0][0], receipts[1][0]
            with self.assertRaisesRegex(TaskError, "RETURN_IDENTITY_MISMATCH"):
                submit_codex_execution_receipt(**pins, **dict(second, run_id=first["run_id"]))
            changed = root / "changed.png"
            changed.write_bytes(png_bytes("black"))
            with self.assertRaisesRegex(TaskError, "RECEIPT_OUTPUT_MISMATCH"):
                submit_codex_execution_receipt(**pins, **dict(first, image_path=changed))
            valid = submit_codex_execution_receipt(**pins, **first)
            self.assertEqual(submit_codex_execution_receipt(**pins, **first), valid)
            alternate = json.loads(first["receipt_path"].read_bytes())
            alternate["output_sha256"] = sha256(changed.read_bytes()).hexdigest()
            alternate_path = root / "alternate-receipt.json"
            alternate_path.write_bytes(canonical(alternate))
            with self.assertRaisesRegex(TaskError, "CODEX_RECEIPT_CONFLICT"):
                submit_codex_execution_receipt(**pins, **dict(first, receipt_path=alternate_path,
                    receipt_sha256=sha256(alternate_path.read_bytes()).hexdigest(), image_path=changed))
            for args, line in receipts[1:]:
                if line != "SKU":
                    submit_codex_execution_receipt(**pins, **args)
            identity = order["child_orders"][0]["tasks"][0]["identity"]
            output = root / "dispatch-runs" / digest(identity) / "receipts" / ("output-" + valid["output_sha256"] + ".png")
            output.write_bytes(png_bytes("black"))
            summary = summarize_codex_order_receipts(**pins)
            self.assertEqual(summary["counts"], {"RECEIPT_INVALID": 1, "EXECUTION_RECEIPT_VERIFIED": 6})
            self.assertEqual(summary["child_orders"][0]["tasks"][0]["error"]["code"], "RECEIPT_OUTPUT_MISMATCH")

    def test_native_block_has_no_execution_receipt(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN", "SKU"))
            child = order["child_orders"][0]
            identity = TaskIdentity(**child["tasks"][0]["identity"])
            run_root = root / "dispatch-runs" / digest(identity.to_dict())
            capture_dispatch_result(order=order, order_sha256=pins["order_sha256"], style_sha256=pins["style_sha256"],
                child=child, identity=identity, root=run_root, result=dict(status="BLOCKED", identity=identity.to_dict(),
                constraint_handoff_ready=False, block_reasons=["FIXTURE_REVIEW_REQUIRED"]))
            result = summarize_codex_order_receipts(**pins)
            self.assertEqual(result["counts"], {"BLOCKED": 1, "WAITING_DISPATCH": 2})
            self.assertEqual(result["child_orders"][0]["tasks"][0]["attempts"][0]["block_reasons"], ["FIXTURE_REVIEW_REQUIRED"])

    def test_existing_dispatch_automatically_persists_native_block(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            _, _, pins, _, dispatched = exercise(root, ("MAIN",))
            task = dispatched["child_orders"][0]["tasks"][0]
            self.assertEqual(task["status"], "BLOCKED")
            self.assertEqual(task["dispatch_receipt"]["status"], "BLOCKED")
            self.assertTrue(task["dispatch_receipt"]["native_called"])
            result = summarize_codex_order_receipts(**pins)
            self.assertEqual(result["counts"], {"BLOCKED": 1})
            self.assertEqual(result["child_orders"][0]["tasks"][0]["attempts"], [task["dispatch_receipt"]])

    def test_main_scene_receipt_is_not_counted_as_final_image(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order, pins = setup_orders(root, ("MAIN",))
            child = order["child_orders"][0]
            args, _ = capture(order, pins, root, child, child["tasks"][0], scene=True)
            result = submit_codex_execution_receipt(**pins, **args)
            self.assertEqual(result["status"], "SCENE_RECEIPT_VERIFIED")
            summary = summarize_codex_order_receipts(**pins)
            self.assertEqual(summary["status"], "REQUIRES_ATTENTION")
            self.assertEqual(summary["counts"], {"SCENE_RECEIPT_VERIFIED": 1})


if __name__ == "__main__":
    unittest.main()
