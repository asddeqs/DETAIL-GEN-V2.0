from copy import deepcopy
from pathlib import Path
import unittest

from ecommerce_visual.entrypoints.codex_visual_slots import prepare_codex_rule_packet,accept_codex_slot_draft
from ecommerce_visual.production.main.prompt_r01.mapping import STYLE
from ecommerce_visual.repositories.product.reader import SourceRef
from ecommerce_visual.repositories.visual_rule_repository import VisualRuleRepository


class CodexDraftTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[3]
        center=root/"01_项目骨架/07_视觉生产知识与规则中心"
        self.repo=VisualRuleRepository(roots={"PROJECT_ROOT":str(root),"RULE_ROOT":str(center)})
        self.catalog=SourceRef("RULE_ROOT","rule_catalog_R02.json",
            "4863e1bfa1e75c201552af484368e500394125d02e636597cf5216dc09780620","visual-rule-catalog/1-candidate")
        self.order=dict(product_id="SIM-P",sku_id=None,production_line="MAIN",image_slot_id="MAIN-01",
                        task_id="SIM-T",run_id="SIM-R")
        self.visual=dict(task_context=self.order,roles={"STYLE":{"reference":{"asset_id":"SIM-STYLE"}}})
        self.facts=dict(task=self.order,status="BLOCKED")
        self.conflict=dict(work_order=self.order,catalog_sha256=self.catalog.sha256,
                           comparison_status="NO_CONFLICT_IN_COMPARED_FIELDS",blockers=["REVIEW_REQUIRED"])
        self.request=self.prepare()
        self.packet=self.request["packet"]
        self.response=dict(work_order=self.order,packet_sha256=self.request["packet_sha256"],
                           sections={sid:{} for sid in self.packet["fields"]})
        self.response["sections"][STYLE]["style_name"]=dict(value="warm",status="AI_SUGGESTION",
                                                           evidence_ids=["VISUAL:STYLE"])

    def prepare(self):
        return prepare_codex_rule_packet(repository=self.repo,catalog_ref=self.catalog,work_order=self.order,
            visual_report=self.visual,product_facts=self.facts,conflict_report=self.conflict)

    def accept(self,response=None):
        return accept_codex_slot_draft(self.packet,expected_packet_sha256=self.request["packet_sha256"],
            response=self.response if response is None else response)

    def test_reads_real_rule_documents_and_keeps_model_values_pending(self):
        self.assertIn("RULE:V1-PERSON",self.packet["evidence"])
        self.assertNotIn("RULE:V1-DETAIL-M02",self.packet["evidence"])
        self.assertIn("document",self.packet["evidence"]["RULE:V1-PERSON"])
        result=self.accept()
        self.assertEqual(result["documents"][STYLE]["fields"]["style_name"],"warm")
        self.assertEqual(result["documents"][STYLE]["status"],"PENDING")
        self.assertIn("style_source",result["missing_fields"][STYLE])
        self.assertFalse(result["generation_authorized"])

    def test_wrong_run_and_changed_packet_blocked(self):
        wrong=deepcopy(self.response)
        wrong["work_order"]["run_id"]="SIM-OTHER"
        with self.assertRaisesRegex(ValueError,"CODEX_DRAFT_IDENTITY_MISMATCH"):
            self.accept(wrong)
        self.packet["work_order"]["run_id"]="SIM-TAMPERED"
        with self.assertRaisesRegex(ValueError,"CODEX_RULE_PACKET_CHANGED"):
            self.accept()

    def test_unregistered_evidence_and_model_self_approval_blocked(self):
        for data in (dict(value="warm",status="CONFIRMED",evidence_ids=["VISUAL:STYLE"]),
                     dict(value="warm",status="AI_SUGGESTION",evidence_ids=["OTHER"])):
            wrong=deepcopy(self.response)
            wrong["sections"][STYLE]["style_name"]=data
            with self.assertRaisesRegex(ValueError,"CODEX_DRAFT_EVIDENCE_INVALID"):
                self.accept(wrong)

    def test_unknown_is_not_silently_filled(self):
        response=deepcopy(self.response)
        response["sections"][STYLE]["style_name"]=dict(value=None,status="UNKNOWN",evidence_ids=[])
        result=self.accept(response)
        self.assertNotIn("style_name",result["documents"][STYLE]["fields"])
        response["sections"][STYLE]["style_name"]["value"]="invented"
        with self.assertRaisesRegex(ValueError,"CODEX_DRAFT_UNKNOWN_HAS_VALUE"):
            self.accept(response)

    def test_other_product_visual_report_blocked(self):
        self.visual["task_context"]=dict(self.order,product_id="OTHER")
        with self.assertRaisesRegex(ValueError,"CODEX_RULE_PACKET_IDENTITY_MISMATCH"):
            self.prepare()
