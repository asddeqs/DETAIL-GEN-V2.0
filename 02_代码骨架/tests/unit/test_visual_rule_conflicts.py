from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import unittest

from ecommerce_visual.product_constraints.visual_rule_conflicts import (
    RuleAssertion, RuleConflictError, check_visual_rule_conflicts,
)
from ecommerce_visual.repositories.product.reader import SourceRef
from ecommerce_visual.repositories.visual_rule_repository import VisualRuleRepository


class VisualConflictTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[3]
        center=root/"01_项目骨架/07_视觉生产知识与规则中心"
        self.repo=VisualRuleRepository(roots={"PROJECT_ROOT":str(root),"RULE_ROOT":str(center)})
        self.catalog=SourceRef("RULE_ROOT","rule_catalog_R02.json",
            "4863e1bfa1e75c201552af484368e500394125d02e636597cf5216dc09780620","visual-rule-catalog/1-candidate")
        self.order=dict(product_id="HX28", sku_id=None, production_line="MAIN",
                        image_slot_id="MAIN-01", task_id="T",run_id="R")
        self.rows={r.reference.rule_id:r for r in self.repo.read(self.catalog,line="MAIN",product_id="HX28")}

    def claim(self, rule, field, operator, values, unit=None):
        return RuleAssertion(rule,self.rows[rule].sha256,field,operator,values,unit)

    def check(self, claims=(), **kwargs):
        settings=dict(repository=self.repo,catalog_ref=self.catalog,work_order=self.order,assertions=claims,
                      assertion_work_order=self.order,scene_mode="WHITE_BACKGROUND")
        settings.update(kwargs)
        return check_visual_rule_conflicts(**settings)

    def test_real_scene_limits_and_approved_scope_not_invented(self):
        result=self.check(scene_mode="SCENE",proposed={"scene.object_count":4,"scene.identity_marker_count":1})
        self.assertEqual(result["comparison_status"],"NO_CONFLICT_IN_COMPARED_FIELDS")
        self.assertFalse(result["generation_authorized"])
        self.assertIn("VISUAL_DOCUMENT_REVIEW_REQUIRED",result["blockers"])
        result=self.check(scene_mode="SCENE",proposed={"scene.object_count":5,"scene.identity_marker_count":0})
        self.assertEqual({row["field"] for row in result["issues"]},{"scene.object_count","scene.identity_marker_count"})

    def test_scene_marker_cannot_exceed_objects_and_unknown_blocks(self):
        result=self.check(scene_mode="SCENE",proposed={"scene.object_count":1,"scene.identity_marker_count":2})
        self.assertEqual(result["issues"][0]["reason"],"MARKERS_EXCEED_SCENE_OBJECTS")
        self.assertIn("SCENE_COUNTS_REQUIRED",self.check(scene_mode="SCENE")["blockers"])
        self.assertIn("SCENE_APPLICABILITY_UNKNOWN",self.check(scene_mode=None)["blockers"])
        self.assertEqual(self.check(proposed={"scene.object_count":1})["comparison_status"],"CONFLICT")

    def test_disjoint_numeric_ranges_and_exact_boundary(self):
        lower=self.claim("V1-VISUAL","lighting.color_temperature","min",(4500,),"K")
        upper=self.claim("V1-STYLE","lighting.color_temperature","max",(4000,),"K")
        self.assertEqual(self.check([lower,upper])["comparison_status"],"CONFLICT")
        self.assertEqual(self.check([lower,replace(upper,values=(4500,))])["comparison_status"],
                         "NO_CONFLICT_IN_COMPARED_FIELDS")

    def test_required_forbidden_and_three_way_intersection(self):
        first=self.claim("V1-STYLE","lighting.key_light_direction","one_of",("left","right"))
        second=self.claim("V1-VISUAL","lighting.key_light_direction","one_of",("right","front"))
        third=self.claim("VR-MAIN-STYLE","lighting.key_light_direction","not_one_of",("right",))
        self.assertEqual(self.check([first,second,third])["comparison_status"],"CONFLICT")
        none=self.claim("V1-COPY","copy.base_text","eq",(False,))
        self.assertEqual(self.check([none],proposed={"copy.base_text":True})["comparison_status"],"CONFLICT")

    def test_bad_unit_wrong_rule_pin_and_order_rejected(self):
        sample=self.claim("V1-VISUAL","lighting.color_temperature","min",(3500,),"K")
        for claim in (replace(sample,unit="C"),replace(sample,source_sha256="0"*64),
                      replace(sample,field="unknown.path"),replace(sample,values=(True,))):
            with self.subTest(claim=claim),self.assertRaises(RuleConflictError):
                self.check([claim])
        with self.assertRaisesRegex(RuleConflictError,"another order"):
            self.check([sample],assertion_work_order=dict(self.order,run_id="OTHER"))

    def test_pc03_rejection_remains_and_cross_run_blocked(self):
        prior=dict(checked_work_order=self.order,constraint_handoff_ready=False,
                   constraint_block_reasons=["PC03_PRODUCT_CONSTRAINTS_BLOCKED"],
                   generation_authorized=False)
        result=self.check(pc03_result=prior)
        self.assertIn("PC03_PRODUCT_CONSTRAINTS_BLOCKED",result["blockers"])
        self.assertFalse(result["generation_authorized"])
        with self.assertRaisesRegex(RuleConflictError,"another order"):
            self.check(pc03_result=dict(prior,checked_work_order=dict(self.order,run_id="OTHER")))

    def test_parallel_conflict_isolated_across_line_and_product(self):
        cases=[("MAIN","HX28",5),("CAROUSEL","HX57",3),("DETAIL","WR01",4),("SKU","WB01",2)]*8
        def execute(case):
            line,product,count=case
            order=dict(self.order,production_line=line,product_id=product,
                sku_id="SKU-1" if line=="SKU" else None,task_id=line+product,run_id=line+product)
            return self.check(work_order=order,scene_mode="SCENE",
                proposed={"scene.object_count":count,"scene.identity_marker_count":1})
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(execute,cases))
        for case,result in zip(cases,results):
            self.assertEqual(result["work_order"]["product_id"],case[1])
            self.assertEqual(result["comparison_status"],"CONFLICT" if case[2]>4 else "NO_CONFLICT_IN_COMPARED_FIELDS")

    def test_missing_or_foreign_line_claim_rejected(self):
        main=self.claim("VR-MAIN-PERSON","character.pose","eq",("standing",))
        order=dict(self.order,production_line="DETAIL")
        with self.assertRaisesRegex(RuleConflictError,"another, missing"):
            self.check([main],work_order=order,assertion_work_order=order)
