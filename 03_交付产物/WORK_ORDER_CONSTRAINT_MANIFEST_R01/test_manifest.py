"""Step-one tests: manifest creation only; no production calls."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

HERE=Path(__file__).resolve().parent
ART=HERE.parent
sys.path[:0]=[str(ART.parent/"02_代码骨架/src"),str(ART/"MULTI_LIBRARY_JOINT_CHECK_R01")]
import verify_joint as library
from ecommerce_visual.product_facts.content_binding import make_content_binding
from ecommerce_visual.repositories.product.content_fingerprint import VERSION as FP_VERSION
from ecommerce_visual.repositories.product.sku_source import digest
from ecommerce_visual.product_constraints.work_order_manifest import generate_work_order_constraint_manifest

GATES=("PRODUCT_IDENTITY","PRODUCT_CONSTRAINTS","VISUAL_REFERENCES","VISUAL_CONSTRAINTS","PROMPT_CONSTRAINTS")


def actual_args():
    source=json.loads((ART/"PC01_PC04_CONTENT_BINDING_R03/daily-normal.json").read_text(encoding="utf8"))
    report=source["pc03"]
    prior=report["upstream"]["prior"]
    visual=deepcopy(prior["visual"])
    visual["visual_plan_digest"]=prior["visual_plan_digest"]
    plan=dict(image_set_id=None,requirements={"PHOTO":dict(asset_id=library.SQUARE),
        "STYLE":dict(tags=library.style_tags("HX57"),uses=["lighting","tone"]),
        "TEMPLATE":dict(canvas_ratio=library.canvas(800,800))})
    return dict(work_order=report["checked_work_order"],content_binding=report["content_binding"],
        product_plan=dict(task_type="MAIN",proposal=dict(structure={},materials={},colors={}),variations=None),
        visual_plan=plan,reviewed_prompt_request=None,compiled_prompt=None,
        evidence=dict(product=prior["product_identity"],visual=visual,prompt=None,
                      admission={k:v for k,v in report.items() if k!="upstream"}))


def synthetic(line,slot,product="HX57"):
    sku="HX57-M-1PC" if line=="SKU" else None
    order=dict(product_id=product,sku_id=sku,production_line=line,image_slot_id=slot,
               task_id="TEST-"+product+"-"+slot,run_id="RUN-"+product+"-"+slot)
    binding=make_content_binding({k:v for k,v in order.items() if k!="image_slot_id"},
        dict(version=FP_VERSION,product_sha256=digest(product),sku_sha256=digest(sku) if sku else None))
    proposal={"fixture":"synthetic structure check"}
    plan=dict(requirements={"PHOTO":{"asset_id":"TEST"}},image_set_id=None)
    request=dict(task_context=order,slot_inputs={})
    text="Synthetic test prompt"
    compiled=dict(text=text,sha256=sha256(text.encode()).hexdigest())
    product_plan=dict(task_type="SKU_SINGLE" if line=="SKU" else "MAIN",proposal=proposal,variations=None)
    evidence=dict(product=dict(content_binding=binding,checked_work_order=order,task_type=product_plan["task_type"],
                       proposal_digest=digest(dict(proposal=proposal,variations=None)),pc02_handoff_ready=True),
                  visual=dict(task_context=order,content_binding=binding,requirements_digest=digest(plan["requirements"]),
                              visual_plan_digest=digest(plan),visual_constraints_ready=True),
                  prompt=dict(reviewed_request_digest=digest(request),expected_prompt_sha256=compiled["sha256"],
                              prompt_constraints_ready=True),
                  admission=dict(checked_work_order=order,content_binding=binding,
                      checks=[dict(gate=g,status="PASS",reasons=[]) for g in GATES],
                      constraint_decision="READY_FOR_HOST_HANDOFF",constraint_handoff_ready=True,
                      constraint_block_reasons=[],generation_authorized=False,submission_authorized=False))
    return dict(work_order=order,content_binding=binding,product_plan=product_plan,visual_plan=plan,
                reviewed_prompt_request=request,compiled_prompt=compiled,evidence=evidence)


class ManifestTests(unittest.TestCase):
    def test_actual_blocked_pc03_result(self):
        inputs=actual_args()
        manifest=generate_work_order_constraint_manifest(**inputs)
        body=manifest.read()
        self.assertEqual(body["evidence"]["admission"]["constraint_decision"],"BLOCKED")
        self.assertIsNone(body["requirements"]["compiled_prompt"])
        self.assertEqual(body["scope"],"EVIDENCE_ONLY")
        prefix="optimized" if sys.flags.optimize else "normal"
        (HERE/(prefix+"-HX57-blocked-manifest.json")).write_bytes(manifest.payload)
        (HERE/(prefix+"-HX57-reference.json")).write_text(json.dumps(manifest.reference(),indent=2),encoding="utf8")

    def test_three_lines_and_repeat(self):
        values=[]
        for line,slot in (("MAIN","MAIN-01"),("CAROUSEL","CAR-01"),("SKU","SKU-01")):
            args=synthetic(line,slot)
            first=generate_work_order_constraint_manifest(**args)
            second=generate_work_order_constraint_manifest(**deepcopy(args))
            self.assertEqual(first,second)
            self.assertEqual(first.read()["scope"],"EVIDENCE_ONLY")
            self.assertEqual(first.reference()["sha256"],first.sha256)
            values.append(first.manifest_id)
        self.assertEqual(len(set(values)),3)

    def test_mutation_and_different_product(self):
        args=synthetic("MAIN","MAIN-01")
        manifest=generate_work_order_constraint_manifest(**args)
        args["work_order"]["product_id"]="HX28"
        copy=manifest.read();copy["work_order"]["product_id"]="HX28"
        self.assertEqual(manifest.read()["work_order"]["product_id"],"HX57")
        self.assertNotEqual(manifest.manifest_id,generate_work_order_constraint_manifest(**synthetic("MAIN","MAIN-01","HX28")).manifest_id)
        with self.assertRaisesRegex(ValueError,"MANIFEST_DIGEST_MISMATCH"):
            replace(manifest,payload=manifest.payload+b" ").read()

    def test_wrong_order_content_and_slot(self):
        args=synthetic("SKU","SKU-01")
        for key,value,code in (("run_id","WRONG","MANIFEST_CONTENT_ORDER_MISMATCH"),
                               ("sku_id","WRONG","MANIFEST_CONTENT_ORDER_MISMATCH"),
                               ("image_slot_id","CAR-01","MANIFEST_SLOT_INVALID")):
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,code):
                generate_work_order_constraint_manifest(**dict(args,work_order=dict(args["work_order"],**{key:value})))

    def test_changed_plans_prompt_and_mixed_evidence(self):
        args=synthetic("MAIN","MAIN-01")
        cases=(
            (dict(product_plan=dict(args["product_plan"],proposal={"changed":True})),"MANIFEST_PRODUCT_EVIDENCE_MISMATCH"),
            (dict(visual_plan=dict(args["visual_plan"],image_set_id="OTHER")),"MANIFEST_VISUAL_EVIDENCE_MISMATCH"),
            (dict(compiled_prompt=dict(args["compiled_prompt"],text="changed")),"MANIFEST_PROMPT_DIGEST_MISMATCH"),
            (dict(reviewed_prompt_request=dict(task_context=dict(args["work_order"],product_id="HX28"))),"MANIFEST_PROMPT_ORDER_MISMATCH"),
            (dict(evidence=dict(args["evidence"],product=synthetic("MAIN","MAIN-01","HX28")["evidence"]["product"])),"MANIFEST_PRODUCT_EVIDENCE_MISMATCH"),
        )
        for change,code in cases:
            with self.subTest(code=code),self.assertRaisesRegex(ValueError,code):
                generate_work_order_constraint_manifest(**dict(args,**change))

    def test_missing_gate_or_evidence_cannot_record_ready(self):
        args=synthetic("MAIN","MAIN-01")
        for field in ("product","visual","prompt"):
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,"MANIFEST_ADMISSION_INCOMPLETE"):
                generate_work_order_constraint_manifest(**dict(args,evidence=dict(args["evidence"],**{field:None})))
        bad=deepcopy(args);bad["evidence"]["admission"]["checks"].pop()
        with self.assertRaisesRegex(ValueError,"MANIFEST_ADMISSION_INVALID"):
            generate_work_order_constraint_manifest(**bad)


if __name__=="__main__":
    unittest.main(verbosity=2)
