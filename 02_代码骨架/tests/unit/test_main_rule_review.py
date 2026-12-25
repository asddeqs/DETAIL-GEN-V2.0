from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ecommerce_visual.product_constraints.main_rule_review import (
    VERSION, apply_main_rule_review, apply_product_only_scope, review_binding,
)
from ecommerce_visual.product_constraints.rule_coverage import RuleCoverageError
from ecommerce_visual.product_constraints.visual_prompt_bridge import checked_visual_request_reasons
from ecommerce_visual.production.main.prompt_r01.mapping import COPY, PERSON


class MainRuleReviewTests(TestCase):
    def setUp(self):
        self.order = dict(product_id="P", sku_id="S", production_line="MAIN", image_slot_id="MAIN-01",
                          task_id="TEST", run_id="RUN")
        self.scope = dict(mode="PRODUCT_ONLY", copy=dict(copy_content="类别", headline="主标题",
                          subheadline="规格", layer_requirements="底图不绘制营销文字，使用独立文字层"))
        self.plan = dict(work_order=self.order, main_scope=self.scope)
        self.visual = dict(roles={}, content_binding={}, requirements_digest="example")
        ids = ("V1-PERSON", "V1-SKIN", "V1-COPY", "V1-NEGATIVE")
        self.rules = dict(scene_inventory={"status": "NOT_APPLICABLE_WITH_REASON"}, compared_fields=[],
                          pending_document_review=list(ids), blockers=["VISUAL_DOCUMENT_REVIEW_REQUIRED"],
                          coverage_blockers=["VISUAL_RULE_EXECUTION_INCOMPLETE"],
                          rule_coverage=dict(rules=[dict(rule_id=rule, status="NOT_IMPLEMENTED",
                              pending=["EXECUTABLE_RULE_CHECK_REQUIRED"]) for rule in ids],
                              execution_status="INCOMPLETE", coverage_sha256="baseline"))

    def test_scope_and_independent_review_close_only_bound_rules(self):
        rules = apply_product_only_scope(self.scope, self.visual, self.rules)
        states = {row["rule_id"]: row["status"] for row in rules["rule_coverage"]["rules"]}
        self.assertEqual(states["V1-PERSON"], "NOT_APPLICABLE_WITH_REASON")
        self.assertEqual(states["V1-SKIN"], "NOT_APPLICABLE_WITH_REASON")
        self.assertEqual(states["V1-COPY"], "PARTIAL")
        findings = {"V1-COPY": {"COPY_CONTENT_REVIEW_REQUIRED": "Synthetic text reviewed"},
                    "V1-NEGATIVE": {"PRODUCT_ONLY_NEGATIVE_REVIEW_REQUIRED": "Synthetic limits reviewed"}}
        review = dict(version=VERSION, decision="APPROVED",
                      binding=review_binding(self.order, self.plan, self.visual, rules), findings=findings)
        with TemporaryDirectory() as directory:
            source = Path(directory) / "review.json"
            raw = json.dumps(review).encode()
            source.write_bytes(raw)
            pin = (source, sha256(raw).hexdigest())
            options = dict(pin=pin, order=self.order, visual=self.visual, rules=rules)
            result = apply_main_rule_review(**options, plan=self.plan)
            self.assertEqual(result["rule_coverage"]["execution_status"], "COMPLETE")
            self.assertEqual(result["blockers"], [])
            self.assertEqual(result["coverage_blockers"], [])
            with self.assertRaisesRegex(RuleCoverageError, "MAIN_RULE_REVIEW_BINDING_INVALID"):
                apply_main_rule_review(**options, plan=dict(self.plan, unexpected=True))
            findings["V1-COPY"]["STYLE_CURRENT_USE_PENDING"] = "Cannot be waived here"
            raw = json.dumps(review).encode()
            source.write_bytes(raw)
            with self.assertRaisesRegex(RuleCoverageError, "MAIN_RULE_REVIEW_SOURCE_CHANGED"):
                apply_main_rule_review(**options, plan=self.plan)
            options["pin"] = (source, sha256(raw).hexdigest())
            with self.assertRaisesRegex(RuleCoverageError, "MAIN_RULE_REVIEW_FINDING_INVALID"):
                apply_main_rule_review(**options, plan=self.plan)

    def test_person_reference_and_drift_are_rejected(self):
        with self.assertRaisesRegex(RuleCoverageError, "MAIN_PRODUCT_ONLY_SCOPE_INVALID"):
            apply_product_only_scope(self.scope, dict(self.visual, roles={"CHARACTER": {}}), self.rules)
        handoff = dict(status="CANDIDATE_FIELDS_MAPPED", work_order=self.order, fields={},
                       main_product_only_scope=self.scope)
        slots = {
            PERSON: dict(exchange=dict(slot_payload={"pose": "不出现人物"})),
            COPY: dict(exchange=dict(slot_payload=dict(self.scope["copy"]))),
        }
        request = dict(task_context=self.order, slot_inputs=slots)
        self.assertEqual(checked_visual_request_reasons(request, handoff), [])
        slots[PERSON]["exchange"]["slot_payload"]["pose"] = "站立"
        slots[COPY]["exchange"]["slot_payload"]["headline"] = "变更后标题"
        self.assertEqual(checked_visual_request_reasons(request, handoff),
                         ["MAIN_PRODUCT_ONLY_PROMPT_PERSON_MISMATCH", "MAIN_PRODUCT_ONLY_PROMPT_COPY_MISMATCH"])
