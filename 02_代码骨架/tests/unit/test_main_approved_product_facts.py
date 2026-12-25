from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import asdict
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from ecommerce_visual.entrypoints import main_approved_product_facts as approved
from ecommerce_visual.entrypoints.cli.main_product_facts import main
from ecommerce_visual.infrastructure.paths.path_resolver import PathResolutionError
from test_asset_repository import ROOT_NAMES
import test_product_repository

CODE_ROOT = Path(__file__).resolve().parents[2]
DELIVERY = CODE_ROOT.parent / "03_交付产物" / "MAIN_M02_FORMAL_INPUT_R01"


class MainApprovedProductFactsTests(test_product_repository.ProductFixture):
    def setUp(self):
        super().setUp()
        self.build()
        self.task = {"product_id": "P", "task_id": "MAIN-P", "run_id": "RUN-P",
                     "production_line": "MAIN", "image_slot_id": "MAIN-01", "sku_id": None}
        self.source = {"descriptor_ref": asdict(self.descriptor_ref), "index_ref": asdict(self.index_ref),
                       "master_ref": asdict(self.master_refs["master_0.json"])}
        values = {"structure": {"body": "fixture structure"}, "materials": "fixture fibre",
                  "appearance": "woven", "color": "black", "proportion": "fixture proportions",
                  "logo_position": "no logo", "key_structures": ["body"], "sku_spec": None}
        self.review = {"version": approved.REVIEW_VERSION, "status": "SIGNED_OFF",
                       "task": dict(self.task), "product_source": self.source,
                       "reviewer": "fixture reviewer", "approval_ref": "fixture decision R1",
                       "facts": {key: {"value": value, "status": "VERIFIED", "evidence_ref": f"fixture/{key}"}
                                 for key, value in values.items()}}

    def open_intake(self, trusted_reviews=()):
        return approved.MainApprovedProductFacts(
            roots=self.binding["roots"], descriptor_ref=self.descriptor_ref, trusted_reviews=trusted_reviews,
        )

    def sign(self):
        return self.ref("review.json", self.review, approved.REVIEW_VERSION)

    def accept(self, **task_changes):
        ref = self.sign()
        return self.open_intake([ref]).accept(task=self.task | task_changes, review_ref=ref)

    def blocked(self, result, code):
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], code)
        self.assertEqual(result["facts"], {})
        self.assertFalse(result["production_authorized"])

    def test_one_device_config_serves_two_products_without_mixing_reviews(self):
        self.build([{"id": "P", "color": "black"}, {"id": "Q", "color": "blue"}])
        second_task = self.task | {"product_id": "Q", "task_id": "MAIN-Q", "run_id": "RUN-Q"}
        catalog = {"descriptor_ref": asdict(self.descriptor_ref), "index_ref": asdict(self.index_ref)}
        self.review["product_source"] = catalog | {"master_ref": asdict(self.master_refs["master_0.json"])}
        second_review = deepcopy(self.review)
        second_review["task"] = second_task
        second_review["product_source"] = catalog | {"master_ref": asdict(self.master_refs["master_1.json"])}
        second_review["facts"]["color"]["value"] = "blue"
        first_ref = self.sign()
        second_ref = self.ref("second_review.json", second_review, approved.REVIEW_VERSION)
        config = self.ref("device.json", {"device_id": "TEST_COMPANY", "roots": dict.fromkeys(ROOT_NAMES, str(self.root))})
        intake = approved.MainApprovedProductFacts.from_device_config(
            device_config=self.root / config.relative_path, descriptor_ref=self.descriptor_ref,
            trusted_reviews=[first_ref, second_ref],
        )
        first = intake.accept(task=self.task, review_ref=first_ref)
        second = intake.accept(task=second_task, review_ref=second_ref)
        for result, color in ((first, "black"), (second, "blue")):
            self.assertEqual(result["status"], "M02_PRODUCT_FACTS_ACCEPTED_CANDIDATE", result)
            self.assertEqual(result["facts"]["color"], color)
        self.assertNotEqual(first["evidence"]["master"], second["evidence"]["master"])
        self.blocked(intake.accept(task=second_task, review_ref=first_ref), "PRODUCT_FACT_REVIEW_MISMATCH")
        self.blocked(intake.accept(task=second_task), "PRODUCT_FACT_REVIEW_REQUIRED")
        self.assertEqual(intake.accept(task=self.task, review_ref=first_ref), first)

        host = self.ref("host.json", {
            "device_config": config.relative_path, "descriptor_ref": asdict(self.descriptor_ref),
            "trusted_reviews": [asdict(first_ref), asdict(second_ref)],
        })
        requests = [
            {"task": self.task, "review_ref": asdict(first_ref)},
            {"task": second_task, "review_ref": asdict(first_ref)},
            {"task": second_task, "review_ref": asdict(second_ref)},
        ]
        args = ["--host", str(self.root / host.relative_path)]
        for index, request in enumerate(requests):
            request_ref = self.ref(f"request_{index}.json", request)
            args.extend(("--task", str(self.root / request_ref.relative_path)))
        stdout = StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(main(args), 2)
        receipts = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual(receipts[0], first)
        self.blocked(receipts[1], "PRODUCT_FACT_REVIEW_MISMATCH")
        self.assertEqual(receipts[2], second)

    def test_device_settings_without_product_root_stop(self):
        roots = dict.fromkeys(ROOT_NAMES, str(self.root))
        del roots["PRODUCT_ROOT"]
        config = self.ref("device.json", {"device_id": "TEST_COMPANY", "roots": roots})
        with self.assertRaises(PathResolutionError) as exc:
            approved.MainApprovedProductFacts.from_device_config(
                device_config=self.root / config.relative_path, descriptor_ref=self.descriptor_ref,
            )
        self.assertEqual(exc.exception.code, "CONFIG_INCOMPLETE")

    def test_signed_source_passes_candidate_main_intake(self):
        result = self.accept()
        self.assertEqual(result["status"], "M02_PRODUCT_FACTS_ACCEPTED_CANDIDATE")
        self.assertEqual(result["task"], self.task)
        self.assertEqual(set(result["facts"]), set(approved.REQUIRED_FACTS))
        self.assertEqual(result["facts"]["structure"], '{"body":"fixture structure"}')
        self.assertEqual(result["evidence"]["master"], self.source["master_ref"]["sha256"])
        self.assertEqual(result["evidence"]["run_id"], self.task["run_id"])
        self.assertEqual(result["evidence"]["fact_sources"]["structure"], "fixture/structure")
        self.assertFalse(result["production_authorized"])
        self.assertEqual(self.accept(), result)

    def test_missing_descriptor_or_review_stops(self):
        self.blocked(approved.MainApprovedProductFacts(roots=self.binding["roots"]).accept(task=self.task),
                     "PRODUCT_DESCRIPTOR_REQUIRED")
        self.blocked(self.open_intake().accept(task=self.task), "PRODUCT_FACT_REVIEW_REQUIRED")

    def test_caller_supplied_digest_does_not_establish_trust(self):
        self.blocked(self.open_intake().accept(task=self.task, review_ref=self.sign()),
                     "PRODUCT_FACT_REVIEW_UNTRUSTED")

    def test_wrong_run_and_wrong_slot_stop(self):
        self.blocked(self.accept(run_id="OTHER"), "PRODUCT_FACT_REVIEW_MISMATCH")
        self.blocked(self.accept(image_slot_id="MAIN-02"), "MAIN_PRODUCT_TASK_INVALID")

    def test_wrong_master_after_update_stops(self):
        self.build([{"id": "P", "color": "blue"}])
        self.blocked(self.accept(), "PRODUCT_FACT_REVIEW_MISMATCH")

    def test_duplicate_product_id_stops(self):
        self.build([{"id": "P", "color": "black"}, {"id": "P", "color": "blue"}])
        self.blocked(self.accept(), "AMBIGUOUS_PRODUCT_MASTER")

    def test_missing_fact_evidence_stops(self):
        del self.review["facts"]["materials"]["evidence_ref"]
        result = self.accept()
        self.blocked(result, "PRODUCT_FACT_UNVERIFIED")
        self.assertEqual(result["blockers"][0]["field"], "materials")

    def test_optional_materials_returns_question_and_omits_claim(self):
        del self.review["facts"]["materials"]
        ref = self.sign()
        intake = self.open_intake([ref])
        result = intake.accept(task=self.task, review_ref=ref, allow_missing_materials=True)
        self.assertEqual(result["status"], "M02_PRODUCT_FACTS_ACCEPTED_CANDIDATE")
        self.assertNotIn("materials", result["facts"])
        self.assertNotIn("materials", result["evidence"]["fact_hashes"])
        self.assertEqual(result["warnings"][0]["code"], "PRODUCT_MATERIALS_PENDING")
        self.assertIn(self.task["product_id"], result["warnings"][0]["question"])

    def test_review_in_conflict_with_master_stops(self):
        self.review["facts"]["color"]["value"] = "blue"
        self.blocked(self.accept(), "PRODUCT_FACT_SOURCE_CONFLICT")

    def test_pending_approval_stops(self):
        self.review["status"] = "PENDING"
        self.blocked(self.accept(), "PRODUCT_FACT_SIGNOFF_REQUIRED")

    def test_review_replaced_during_read_stops(self):
        original = approved.verified_object

        def read_then_replace(reader, ref):
            result = original(reader, ref)
            (self.root / ref.relative_path).write_bytes(b"{}")
            return result

        with patch.object(approved, "verified_object", side_effect=read_then_replace):
            result = self.accept()
        self.blocked(result, "SOURCE_SHA_MISMATCH")
        self.assertEqual(result["blockers"][0]["stage"], "source_recheck")

    def test_published_r01_contract_examples_match_receipts(self):
        samples = json.loads((DELIVERY / "M02验收样例_R01.json").read_bytes())
        self.assertEqual(samples["catalog"], self.source)
        for example in samples["examples"]:
            with self.subTest(case=example["case"]):
                request = example["request"]
                ref = approved.SourceRef(**request["review_ref"])
                review = example.get("review_document", self.review)
                self.assertEqual(self.ref(ref.relative_path, review, ref.version), ref)
                result = self.open_intake([ref]).accept(task=request["task"], review_ref=ref)
                self.assertEqual(result, example["observed"])

    def run_cli_process(self, host, *requests):
        command = [sys.executable, "-B", "-s"]
        if sys.flags.optimize:
            command.append("-O")
        # The embedded Windows interpreter omits the working directory from sys.path.
        command.extend(("-c", "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                        "runpy.run_module('ecommerce_visual.entrypoints.cli.main_product_facts', "
                        "run_name='__main__', alter_sys=True)", str(CODE_ROOT / "src"),
                        "--host", str(self.root / host.relative_path)))
        for request in requests:
            command.extend(("--task", str(self.root / request.relative_path)))
        return subprocess.run(command, cwd=CODE_ROOT / "src", capture_output=True, text=True, timeout=30)

    def test_cli_process_rechecks_master_bytes_between_calls(self):
        review = self.sign()
        self.ref("device.json", {"device_id": "TEST_COMPANY", "roots": dict.fromkeys(ROOT_NAMES, str(self.root))})
        host = self.ref("host.json", {"device_config": "device.json", "descriptor_ref": asdict(self.descriptor_ref),
                                      "trusted_reviews": [asdict(review)]})
        request = self.ref("request.json", {"task": self.task, "review_ref": asdict(review)})
        first = self.run_cli_process(host, request)
        self.assertEqual(first.returncode, 0, first.stderr)
        first_receipt = json.loads(first.stdout)
        self.assertEqual(first_receipt["status"], "M02_PRODUCT_FACTS_ACCEPTED_CANDIDATE")
        self.assertEqual(first_receipt["evidence"]["run_id"], self.task["run_id"])

        master = self.root / self.master_refs["master_0.json"].relative_path
        original = master.read_bytes()
        master.write_bytes(original + b" ")
        second = self.run_cli_process(host, request)
        self.assertEqual(second.returncode, 2, second.stderr)
        refused = json.loads(second.stdout)
        self.blocked(refused, "SOURCE_SHA_MISMATCH")
        self.assertEqual(refused["blockers"][0]["stage"], "product_source")

        master.write_bytes(original)
        restored = self.run_cli_process(host, request)
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(json.loads(restored.stdout), first_receipt)

    def test_cli_process_rejects_placeholder_config_before_task(self):
        self.ref("device.json", {"device_id": "TEST_COMPANY", "roots": dict.fromkeys(ROOT_NAMES, "<LOCAL_ROOT>")})
        host = self.ref("host.json", {"device_config": "device.json", "descriptor_ref": asdict(self.descriptor_ref),
                                      "trusted_reviews": []})
        request = self.ref("request.json", {"task": self.task})
        result = self.run_cli_process(host, request)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(json.loads(result.stderr)["code"], "CONFIG_PLACEHOLDER")
