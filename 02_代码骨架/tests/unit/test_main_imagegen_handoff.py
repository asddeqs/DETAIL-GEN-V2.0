"""Exercise Codex handoff and real QA with a synthetic MAIN compiler result."""

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from ecommerce_visual.entrypoints.main_imagegen_handoff import (
    ENGINE, SCOPE, main_imagegen_review_binding, prepare_main_imagegen, submit_main_imagegen_qa,
)
from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity
from ecommerce_visual.quality.engine_r01.main_imagegen_review import EvidencePin


def png(color, size=(5, 5)):
    stream = BytesIO()
    Image.new("RGB", size, color).save(stream, format="PNG")
    return stream.getvalue()


class MainImagegenHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.photo = png("black")
        cls.style = png("gray")
        cls.identity = TaskIdentity("P", "SIM-T1", "SIM-R1", "MAIN", "MAIN-01")
        prompt = "Synthetic product review in a neutral studio."
        cls.compiled = {
            "task": dict(product_id="P", task_id="SIM-T1", sku_id="S1", production_line="MAIN",
                         image_slot_id="MAIN-01", width=800, height=1000),
            "evidence": {"run_id": "SIM-R1"},
            "native": {"compile_status": "PASS"},
            "final_prompt": prompt,
            "prompt_fingerprint": sha256(prompt.encode("utf-8")).hexdigest(),
            "reference_rules": [
                dict(asset_id="SIM-PHOTO", sha256=sha256(cls.photo).hexdigest(), role="product", inherit=["structure"]),
                dict(asset_id="SYNTH-LIGHT", sha256=sha256(cls.style).hexdigest(), role="light", inherit=["lighting"]),
            ],
        }

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.files = {"SIM-PHOTO": self.root / "photo.png", "SYNTH-LIGHT": self.root / "style.png"}
        self.files["SIM-PHOTO"].write_bytes(self.photo)
        self.files["SYNTH-LIGHT"].write_bytes(self.style)
        self.approval_path = self.root / "approval.json"
        self.approval = dict(scope=SCOPE, decision="APPROVED",
                             binding=main_imagegen_review_binding(self.identity, self.compiled))
        self.write_approval()

    def write_approval(self):
        raw = json.dumps(self.approval, ensure_ascii=False).encode("utf-8")
        self.approval_path.write_bytes(raw)
        self.approval_sha = sha256(raw).hexdigest()

    def prepare(self, **changes):
        return prepare_main_imagegen(**dict(dict(identity=self.identity, compiled=self.compiled, files=self.files,
            approval_path=self.approval_path, approval_sha256=self.approval_sha, work_root=self.root), **changes))

    def tool_result(self, dispatch, size=(800, 1000)):
        # Represents a file supplied by the trusted Codex host, not a generation claim.
        path = self.root / "mock-tool-output.png"
        raw = png("gray", size)
        path.write_bytes(raw)
        return dict(dispatch["receipt_identity"], engine=ENGINE, output_path=str(path),
                    output_sha256=sha256(raw).hexdigest())

    def submit(self, dispatch, result):
        return submit_main_imagegen_qa(run_directory=dispatch["run_directory"], tool_result=result)

    def test_same_run_reaches_real_qa_without_automatic_visual_pass(self):
        dispatch = self.prepare()
        args = dispatch["imagegen_args"]
        self.assertIn(self.compiled["final_prompt"], args["prompt"])
        self.assertIn("SYNTH-LIGHT (light), only use: lighting", args["prompt"])
        self.files["SIM-PHOTO"].write_bytes(b"replace the original after reservation")
        self.assertEqual(Path(args["referenced_image_paths"][0]).read_bytes(), self.photo)
        result = self.tool_result(dispatch)
        submitted = self.submit(dispatch, result)
        self.assertEqual(submitted["status"], "RECEIVED_BY_QA")
        self.assertEqual(submitted["qa_status"], "BLOCKED")
        self.assertEqual(submitted["receipt"]["identity"], self.identity.to_dict())
        self.assertEqual(submitted["receipt"]["output_sha256"], result["output_sha256"])
        report = json.loads(Path(submitted["qa_report"]).read_bytes())
        rules = {rule["rule_id"]: rule for rule in report["assets"][0]["rule_results"]}
        self.assertEqual(rules["dimensions"]["status"], "PASS")
        self.assertEqual(rules["product_structure"]["status"], "BLOCKED")
        self.assertFalse(report["release_authorized"])

    def test_rejects_unapproved_scope_and_wrong_approval_digest(self):
        self.approval["scope"] = "C03_ONE_TIME_BACKGROUND_EDIT"
        self.write_approval()
        with self.assertRaisesRegex(TaskError, "MAIN_IMAGEGEN_APPROVAL_REQUIRED"):
            self.prepare()
        with self.assertRaisesRegex(TaskError, "MAIN_IMAGEGEN_APPROVAL_CHANGED"):
            self.prepare(approval_sha256="0" * 64)

    def test_changed_references_and_prompt_stop_before_reservation(self):
        self.files["SYNTH-LIGHT"].write_bytes(png("white"))
        with self.assertRaisesRegex(TaskError, "MAIN_IMAGEGEN_REFERENCE_CHANGED"):
            self.prepare()
        altered = dict(self.compiled, final_prompt="request replaced")
        with self.assertRaisesRegex(TaskError, "MAIN_IMAGEGEN_PROMPT_INVALID"):
            self.prepare(compiled=altered)
        self.assertEqual(list(self.root.glob("main-imagegen-*")), [])

    def test_cannot_reserve_same_run_twice(self):
        self.prepare()
        with self.assertRaisesRegex(TaskError, "MAIN_IMAGEGEN_ALREADY_RESERVED"):
            self.prepare()

    def test_cross_run_and_replaced_png_stop_before_qa(self):
        dispatch = self.prepare()
        result = self.tool_result(dispatch)
        foreign = deepcopy(result)
        foreign["identity"]["run_id"] = "OTHER"
        with self.assertRaisesRegex(TaskError, "RETURN_IDENTITY_MISMATCH"):
            self.submit(dispatch, foreign)
        Path(result["output_path"]).write_bytes(png("white"))
        with self.assertRaisesRegex(TaskError, "MAIN_IMAGEGEN_OUTPUT_CHANGED"):
            self.submit(dispatch, result)
        self.assertFalse((Path(dispatch["run_directory"]) / "qa").exists())

    def test_wrong_dimensions_report_failure_and_cannot_change_accepted_output(self):
        dispatch = self.prepare()
        first = self.tool_result(dispatch, size=(800, 800))
        self.assertEqual(self.submit(dispatch, first)["qa_status"], "FAIL")
        replacement = self.tool_result(dispatch)
        with self.assertRaisesRegex(TaskError, "MAIN_IMAGEGEN_RESULT_CONFLICT"):
            self.submit(dispatch, replacement)

    def test_windows_usable_cli_prepares_and_submits(self):
        cli = Path(__file__).resolve().parents[2] / "src/ecommerce_visual/entrypoints/cli/main_imagegen.py"
        request = self.root / "request.json"
        request.write_text(json.dumps(dict(identity=self.identity.to_dict(), compiled=self.compiled,
                                           files={key: str(path) for key, path in self.files.items()})), encoding="utf-8")
        command = [sys.executable, "-B", "-s"]
        if sys.flags.optimize:
            command.append("-O")

        def invoke(*arguments):
            return json.loads(subprocess.check_output([*command, str(cli), *map(str, arguments)]))

        dispatch = invoke("prepare", "--request", request, "--approval", self.approval_path,
                          "--approval-sha256", self.approval_sha, "--work-root", self.root)
        result = self.root / "tool-result.json"
        result.write_text(json.dumps(self.tool_result(dispatch)), encoding="utf-8")
        sent = invoke("submit", "--run-directory", dispatch["run_directory"], "--tool-result", result)
        self.assertEqual(sent["status"], "RECEIVED_BY_QA")
        self.assertEqual(sent["receipt"]["identity"], self.identity.to_dict())

    def test_structure_review_must_match_the_exact_codex_png(self):
        dispatch = self.prepare()
        result = self.tool_result(dispatch)

        def pin(name, document):
            path = self.root / (name + ".json")
            raw = json.dumps(document).encode("utf-8")
            path.write_bytes(raw)
            return EvidencePin(path, sha256(raw).hexdigest())

        facts = pin("facts", dict(schema="main-structure-facts/1", status="APPROVED",
            source_ref="fixture-facts", approval_ref="fixture-owner", record=dict(
                product_id="P", structure_requirements={"BODY": "one visible product"})))

        def run(review=None):
            return submit_main_imagegen_qa(run_directory=dispatch["run_directory"], tool_result=result,
                                           structure_facts=facts, structure_review=review)

        pending = run()
        self.assertEqual(pending["dimensions"]["status"], "PASS")
        self.assertEqual(pending["product_structure"]["code"], "STRUCTURE_REVIEW_REQUIRED")
        review = dict(schema="main-imagegen-structure-review/1", status="SIGNED_OFF",
                      binding=pending["product_structure"]["evidence"]["review_binding"],
                      reviewer="fixture-reviewer", review_authority_ref="fixture-sign-off",
                      findings={"BODY": dict(status="MATCH", observation="one visible product")})
        stale = dict(review, binding=dict(review["binding"], input_sha256="0" * 64))
        self.assertEqual(run(pin("stale", stale))["product_structure"]["code"], "STRUCTURE_REVIEW_MISMATCH")
        self.assertEqual(run(pin("signed", review))["qa_status"], "PASS")
        mismatch = dict(review, findings={"BODY": dict(status="MISMATCH", observation="extra item")})
        self.assertEqual(run(pin("mismatch", mismatch))["qa_status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
