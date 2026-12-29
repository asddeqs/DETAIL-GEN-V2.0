"""Clean local intake tests. All photos and grants are synthetic test fixtures."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from ecommerce_visual.entrypoints.local_intake import register_intake


def write(path, data):
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


class TestLookup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.config = self.root / "libraries.json"
        self.request = dict(product_id="MUG12", sku=dict(size_or_spec="350 ml", color="white", piece_count=2))

    def submit(self, **changes):
        return register_intake(dict(self.request, **changes), self.root)

    def test_supplement_and_replay(self):
        opened = self.submit()
        self.assertEqual(len(opened["asset_lookup"]["slots"]), 6)
        self.assertEqual(opened["asset_lookup"]["slots"][0]["roles"]["PHOTO"]["status"], "NO_MATCH")
        photo = self.root / "test.png"
        Image.new("RGB", (8, 8)).save(photo)
        after = self.submit(photos=[str(photo)])
        self.assertEqual(opened["tasks"], after["tasks"])
        self.assertEqual(after, self.submit())
        rows = after["asset_lookup"]["slots"]
        self.assertEqual(rows[0]["roles"]["PHOTO"]["status"], "REVIEW_REQUIRED")
        self.assertEqual(rows[-1]["roles"]["PHOTO"]["status"], "SKU_PHOTO_REQUIRED")
        self.assertFalse(any(row["selection"] for row in rows))
        self.assertFalse(after["generation_authorized"])

    def test_bad_pin_is_local_to_slot(self):
        write(self.root / "template.json", {})
        write(self.config, dict(catalogs=[dict(role="TEMPLATE", path="template.json",
                                             sha256="0"*64, slots=["CAR-03"])]))
        rows = self.submit()["asset_lookup"]["slots"]
        self.assertEqual([row["identity"]["slot"] for row in rows
                          if row["roles"]["TEMPLATE"]["status"] == "LIBRARY_INVALID"], ["CAR-03"])
        self.assertEqual(rows[3]["roles"]["TEMPLATE"]["issues"][0]["code"], "LIBRARY_HASH_MISMATCH")

    def test_photo_grant_is_slot_specific(self):
        result, original, item = self.grant("CAROUSEL", "CAR-02")
        self.assertEqual(result["order"],original["order"])
        rows = result["asset_lookup"]["slots"]
        self.assertEqual([row["identity"]["slot"] for row in rows if row["selection"]],["CAR-02"],
                         rows[2]["roles"]["PHOTO"])
        selected = rows[2]["selection"]
        self.assertEqual(sha256(Path(selected["path"]).read_bytes()).hexdigest(),selected["sha256"])
        self.assertEqual(rows[2]["visual_plan"]["requirements"]["PHOTO"]["asset_id"],item["asset_id"])
        self.assertFalse(result["production_authorized"])

    def grant(self,line,slot):
        photo = self.root / "sample.png"
        Image.new("RGB", (8, 8)).save(photo)
        original = self.submit(photos=[str(photo)])
        source = Path(original["photo_catalog"]["path"])
        catalog = json.loads(source.read_bytes())
        registry = json.loads((source.parent / catalog["registry_file"]).read_bytes())
        item = registry["assets"][0]
        approval = dict(version="product-material-use/1-candidate", decision="APPROVED",
            scope="REGISTERED_MATERIAL", assets=[dict(resource_id=item["asset_id"], version=item["version"],
            sha256=item["sha256"])], binding=dict(product_id="MUG12", production_line=line,
            image_slot_id=slot, sku_id=None, use="PRODUCT_REFERENCE"))
        if line == "SKU":
            item["sku_id"] = approval["binding"]["sku_id"] = original["product_catalog"]["sku_id"]
        pin = write(self.root / "test-only.json", approval)
        item.update(status="APPROVED_SCOPE", usage_permission="ALLOW_SCOPE", usage_restrictions=[],
                    usage_scope=["PRODUCT_REFERENCE","TASK_GENERATION"], approval_source="test-only.json",
                    source_refs=[dict(root="PROJECT_ROOT", relative_path="test-only.json", sha256=pin)])
        catalog.update(registry_file="test-registry.json",
                       registry_ref=dict(root="PROJECT_ROOT",relative_path="test-registry.json"),
                       expected_registry_sha256=write(self.root / "test-registry.json",registry))
        pin = write(self.root / "test-catalog.json",catalog)
        write(self.config,dict(catalogs=[dict(role="PHOTO",path="test-catalog.json",sha256=pin)]))
        return self.submit(), original, item

    def test_mug_prompt(self):
        self.request["product_name"] = "陶瓷杯"
        result, original, item = self.grant("SKU", "SKU-02")
        self.assertEqual(original["tasks"],result["tasks"])
        self.assertEqual(original["prompt_drafts"]["compiled"],5)
        rows = result["prompt_drafts"]["slots"]
        self.assertEqual(result["prompt_drafts"]["compiled"],6,[(r["slot"],r.get("detail")) for r in rows])
        for row in rows:
            receipt = json.loads(Path(row["receipt"]["path"]).read_bytes())
            prompt = Path(row["prompt"]["path"]).read_bytes()
            self.assertEqual(sha256(prompt).hexdigest(),row["prompt"]["sha256"])
            self.assertIn("陶瓷杯",prompt.decode())
            self.assertNotIn("穿戴部位",prompt.decode())
            self.assertFalse(receipt["generation_authorized"])
            self.assertEqual(len(row["slots"]),8)
            self.assertEqual(list(row["slots"].values()).count("DEFERRED"),2)
            if row["slot"].startswith("CAR"):
                self.assertEqual(receipt["compiler_result"]["content_independence_status"],"PASS")
        claim = receipt["request"]["slot_inputs"]["SLOT-PRODUCT_CONSTRAINT"]["exchange"]["slot_payload"]
        self.assertEqual(claim["sku_specific_constraints"],dict(product_id="MUG12",sku_id=item["sku_id"],
                         color="white",specification="350 ml",packaging_quantity=2))

    def test_worn_and_scope(self):
        from ecommerce_visual.entrypoints.local_prompt import draft_order
        photo = self.root / "item.png"
        Image.new("RGB",(12,12)).save(photo)
        result = self.submit(product_id="WRIST7", product_name="护腕", presentation="worn",
            sku=dict(color="蓝色",size="M",piece_count=1),photos=[str(photo)])
        self.assertEqual(result["prompt_drafts"]["compiled"],5)
        text = Path(result["prompt_drafts"]["slots"][0]["prompt"]["path"]).read_text(encoding="utf-8")
        self.assertIn("穿戴部位",text)
        self.assertNotIn("陶瓷杯",text)
        result["asset_lookup"]["slots"][0]["identity"]["run_id"]="other"
        self.assertEqual(draft_order(result,self.root)["status"],"BLOCKED")
