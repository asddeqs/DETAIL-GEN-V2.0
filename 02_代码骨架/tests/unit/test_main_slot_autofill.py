from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ecommerce_visual.entrypoints.main_slot_autofill import (
    SECTIONS, prepare_eight_slots, compile_autofilled_preview, compile_autofilled_checked,
)
from ecommerce_visual.production.main.prompt_r01.mapping import FROZEN, STYLE, PRODUCT, IMAGE, TEXT, FINAL
from ecommerce_visual.repositories.product.reader import ProductSourceReader, SourceRef, SourceReadError, strict_json
from ecommerce_visual.repositories.product.sku_source import canonical


class AutofillTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.reader=ProductSourceReader(roots={"PROJECT_ROOT":str(self.root)})

    def source(self,order,section,fields,status="CONFIRMED"):
        doc=dict(work_order=order,section=section,fields=fields,status=status,mode="SYNTHETIC_ONLY")
        raw=canonical(doc)
        filename=sha256(raw).hexdigest()+".json"
        (self.root/filename).write_bytes(raw)
        return SourceRef("PROJECT_ROOT",filename,sha256(raw).hexdigest(),"test-source/1")

    def arguments(self,line="MAIN",suffix="A"):
        sample=strict_json((FROZEN/"examples"/(line+"_zh.json")).read_bytes())
        ctx=sample["task_context"]
        order={key:ctx[key] for key in ("product_id","task_id","production_line","image_slot_id","sku_id")}
        order.update(product_id="SIM-P-"+suffix,task_id="SIM-T-"+line+suffix,run_id="SIM-R-"+line+suffix)
        if line=="SKU":
            order["sku_id"]="SIM-SKU-"+suffix
        photo="SIM-PHOTO-"+suffix
        style="SIM-STYLE-"+suffix
        refs={}
        for sid in SECTIONS:
            payload=deepcopy(sample["slot_inputs"][sid]["exchange"]["slot_payload"])
            if sid==STYLE:
                payload.update(style_source=style)
            if sid==PRODUCT:
                payload["product_evidence_asset_ids"]=[photo]
                if "sku_specific_constraints" in payload:
                    payload["sku_specific_constraints"].update(product_id=order["product_id"],sku_id=order["sku_id"])
            refs[sid]=self.source(order,sid,payload)
        plan_fields=dict(image_ratio="1:1",purpose="SIM review")
        if line=="DETAIL":
            plan_fields.update(module_id=ctx["module_id"],screen_id=ctx["screen_id"])
        plan=self.source(order,IMAGE,plan_fields)
        visual=dict(task_context=order,all_requested_references_matched=True,pending_use={},
            visual_constraints_ready=True,roles={"PHOTO":{"evidence":[{"asset_id":photo}]},
            "STYLE":{"reference":{"asset_id":style,"version":"1.0"}}})
        conflict=dict(work_order=order,comparison_status="NO_CONFLICT_IN_COMPARED_FIELDS",blockers=[])
        return dict(reader=self.reader,work_order=order,section_refs=refs,plan_ref=plan,visual_report=visual,
                    conflict_report=conflict,mode="SYNTHETIC_ONLY")

    def test_four_lines_use_actual_frozen_compiler(self):
        for line in ("MAIN","CAROUSEL","SKU","DETAIL"):
            with self.subTest(line=line):
                args=self.arguments(line)
                result=compile_autofilled_preview(**args)
                self.assertEqual(result["status"],"COMPILED_LOCAL_PREVIEW",
                                 (result.get("compiler_result") or {}).get("validation_errors"))
                self.assertEqual(len(result["request"]["slot_inputs"]),8)
                self.assertEqual(len(result["filled_slots"]),6)
                self.assertIsNone(result["request"]["slot_inputs"][TEXT]["exchange"])
                self.assertIsNone(result["request"]["slot_inputs"][FINAL]["exchange"])
                self.assertIn(args["work_order"]["product_id"],result["compiler_result"]["compiled_prompt"])
                self.assertFalse(result["generation_authorized"])
                self.assertEqual(prepare_eight_slots(**args)["request_sha256"],result["request_sha256"])

    def test_concurrent_order_isolation(self):
        args=[self.arguments(line,str(i)) for i,line in enumerate(("MAIN","CAROUSEL","SKU","DETAIL"))]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda a:compile_autofilled_preview(**a),args))
        for arg,result in zip(args,results):
            self.assertEqual(result["status"],"COMPILED_LOCAL_PREVIEW")
            self.assertEqual(result["work_order"],arg["work_order"])
            ids=result["request"]["slot_inputs"][IMAGE]["exchange"]["slot_payload"]["source_asset_ids"]
            self.assertEqual(set(ids),{x["reference"]["asset_id"] if "reference" in x else x["evidence"][0]["asset_id"]
                                      for x in arg["visual_report"]["roles"].values()})
        self.assertEqual(len({r["request_sha256"] for r in results}),4)

    def test_missing_and_pending_slots_no_compiler(self):
        args=self.arguments()
        del args["section_refs"][PRODUCT]
        result=compile_autofilled_preview(**args)
        self.assertFalse(result["compiler_called"])
        self.assertIn("SLOT_SOURCE_MISSING:"+PRODUCT,result["block_reasons"])
        args=self.arguments()
        args["section_refs"][PRODUCT]=self.source(args["work_order"],PRODUCT,{},status="PENDING")
        self.assertFalse(compile_autofilled_preview(**args)["compiler_called"])

    def test_wrong_order_and_changed_source_rejected(self):
        args=self.arguments()
        args["section_refs"][STYLE]=self.arguments(suffix="B")["section_refs"][STYLE]
        with self.assertRaisesRegex(ValueError,"SLOT_SOURCE_IDENTITY_MISMATCH"):
            prepare_eight_slots(**args)
        args=self.arguments()
        ref=args["section_refs"][STYLE]
        (self.root/ref.relative_path).write_bytes(b"changed")
        with self.assertRaises(SourceReadError):
            prepare_eight_slots(**args)

    def test_wrong_style_and_photo_rejected(self):
        args=self.arguments()
        args["visual_report"]["roles"]["STYLE"]["reference"]["asset_id"]="OTHER"
        with self.assertRaisesRegex(ValueError,"SLOT_STYLE_REFERENCE_MISMATCH"):
            prepare_eight_slots(**args)
        args=self.arguments()
        args["visual_report"]["roles"]["PHOTO"]["evidence"][0]["asset_id"]="OTHER"
        with self.assertRaisesRegex(ValueError,"SLOT_PRODUCT_EVIDENCE_MISMATCH"):
            prepare_eight_slots(**args)

    def test_conflict_and_pending_visual_block_before_compiler(self):
        args=self.arguments()
        args["conflict_report"]["comparison_status"]="CONFLICT"
        self.assertIn("SLOT_RULE_CONFLICT",compile_autofilled_preview(**args)["block_reasons"])
        args=self.arguments()
        args["visual_report"]["visual_constraints_ready"]=False
        self.assertFalse(compile_autofilled_preview(**args)["compiler_called"])
        args=self.arguments()
        args["conflict_report"]["blockers"]=["PC03_PRODUCT_CONSTRAINTS_BLOCKED"]
        self.assertFalse(compile_autofilled_preview(**args)["compiler_called"])

    def test_real_work_order_cannot_use_synthetic_preview(self):
        args=self.arguments()
        args["work_order"]=dict(args["work_order"],product_id="HX28")
        with self.assertRaisesRegex(ValueError,"SYNTHETIC_IDENTITY_REQUIRED"):
            compile_autofilled_preview(**args)
        args.update(mode="REVIEW_ONLY",section_refs={},plan_ref=None,visual_report=None,conflict_report=None)
        result=compile_autofilled_checked(live_handoff={},**args)
        self.assertFalse(result["compiler_called"])
        self.assertFalse(result["generation_authorized"])

    def test_detail_missing_native_screen_identity_blocks(self):
        args=self.arguments("DETAIL")
        args["plan_ref"]=self.source(args["work_order"],IMAGE,dict(image_ratio="1:1",purpose="SIM review"))
        result=compile_autofilled_preview(**args)
        self.assertIn("SLOT_DETAIL_SCREEN_IDENTITY_REQUIRED",result["block_reasons"])
        self.assertFalse(result["compiler_called"])
