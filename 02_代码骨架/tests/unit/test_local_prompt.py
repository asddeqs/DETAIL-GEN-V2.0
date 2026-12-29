"""Synthetic slot integration. No production review or generation."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ecommerce_visual.entrypoints.local_prompt import (
    _request, _save, review_packet, reviewed_prompt_inputs, _compile,
)
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.production.main.prompt_r01.mapping import PERSON, STYLE, PRODUCT, VISUAL
from ecommerce_visual.repositories.product.sku_source import digest


class PromptTest(unittest.TestCase):
    def test_bound_sku(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            identity = dict(product_id="BAG7",task_id="TASK7",run_id="RUN7",sku_id="NAVY1")
            order = dict(identity,production_line="SKU",image_slot_id="SKU-01")
            file = root / "fixture"
            file.write_bytes(b"test fixture")
            photo = dict(asset_id="PHOTO7",product_id="BAG7",sha256=sha256(file.read_bytes()).hexdigest(),
                         file_path=str(file))
            style = dict(asset_id="STYLE7",version="R1",sha256="a"*64)
            template = dict(asset_id="LAYOUT7",version="R1",sha256="b"*64)
            roles = dict(PHOTO=dict(evidence=[photo]),STYLE=dict(reference=style,
                evidence=dict(uses=["tone"],tags=["冷灰"])),TEMPLATE=dict(reference=template,evidence=dict(
                template_id="LAYOUT7",production_line="SKU",module_scope="SKU-01",product_slot_count=1,
                canvas_ratio=dict(width=800,height=1000),inspection_status="DESCRIPTOR_INSPECTED")))
            selection = _save(root,"selection",dict(work_order=order,visual=dict(roles=roles),requirements={}))
            row = dict(identity=dict(identity,module="SKU",slot="SKU-01"),selection=selection,
                roles=dict(PHOTO=dict(selected=photo),STYLE=dict(selected=style),TEMPLATE=dict(selected=template),RULES={}),
                visual_plan=dict(requirements={}),catalogs={})
            record = dict(sku_input=dict(color="藏青",size="20 L",piece_count=1),
                          product_name="背包",presentation="product_only")
            request, proposal = _request(record,row,root,{})
            self.assertEqual(request["task_context"]["image_ratio"],"4:5")
            self.assertIsNone(request["slot_inputs"][PERSON]["exchange"])
            self.assertEqual(request["slot_inputs"][STYLE]["exchange"]["slot_payload"]["style_source"],"STYLE7")
            self.assertEqual(request["slot_inputs"][PRODUCT]["exchange"]["slot_payload"]["product_evidence_asset_ids"],["PHOTO7"])
            result, = _compile([request],False)
            self.assertEqual(result["compile_status"],"PASS",result["validation_errors"])
            self.assertIn("LAYOUT7",result["compiled_prompt"])
            visual = dict(task_context=order,roles=roles,visual_constraints_ready=True,
                all_requested_references_matched=True,pending_use={},visual_rule_report=dict(work_order=order,
                    comparison_status="NO_CONFLICT_IN_COMPARED_FIELDS",blockers=[]))
            with self.assertRaises(TaskError):
                review_packet(proposal_ref=proposal,visual=dict(visual,pending_use={"STYLE":["REVIEW_REQUIRED"]}))
            # Isolate the checked visual-parameter provider from the review adapter.
            with patch("ecommerce_visual.product_constraints.visual_prompt_bridge.build_visual_prompt_handoff",
                       return_value=dict(status="CANDIDATE_FIELDS_MAPPED",fields=dict(exposure="保留细节"),missing_fields=[])):
                args = dict(proposal_ref=proposal,visual=visual)
                packet = review_packet(**args)
                approval = dict(packet,decision="APPROVED",revoked=False)
                with self.assertRaises(TaskError):
                    reviewed_prompt_inputs(**args,approval_ref=_save(root,"bad",dict(approval,revoked=True)),work_root=root)
                ready = reviewed_prompt_inputs(**args,approval_ref=_save(root,"fixture",approval),work_root=root)
                self.assertEqual(digest(ready["reviewed_request"]),ready["expected_reviewed_request_digest"])
                self.assertEqual(ready["reviewed_request"]["slot_inputs"][VISUAL]["exchange"]["slot_payload"]["exposure"],
                                 "保留细节")
