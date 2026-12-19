from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ecommerce_visual.entrypoints.visual_asset_search import search_visual_assets
from test_asset_repository import ROOT_NAMES, asset, fixture


class VisualAssetSearchTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        config = self.base / "device.json"
        config.write_text(json.dumps({"device_id": "TEST", "roots": dict.fromkeys(ROOT_NAMES, str(self.base))}),
                          encoding="utf-8")
        picture_sha = self.write_bytes("fixture.png", b"test picture")
        self.assets = [
            asset("A", category="STYLE", usage_permission="REVIEW_REQUIRED", product_id="P", sha256=picture_sha),
            asset("B", category="STYLE", usage_permission="REVIEW_REQUIRED", product_id="P", sha256=picture_sha),
            asset("C", category="STYLE", usage_permission="DENY", product_id="P", sha256=picture_sha),
        ]
        self.tags = {
            row["asset_id"]: {
                "legacy_identity": {"asset_id": row["asset_id"], "version": row["version"],
                                    "asset_sha256": row["sha256"]},
                "pilot_category": "STYLE", "image_sha256": row["sha256"],
                "pilot_tags_from_historical_scope": (
                    ["暖米色配色", "构图"] if row["asset_id"] == "B" else ["暖中性材质", "窗光"]
                ),
            } for row in self.assets
        }
        self.args = {
            "brief": "我要暖色窗光风格参考图。", "product_id": "P",
            "registry_file": self.base / "registry.json",
            "registry_ref": {"root": "PROJECT_ROOT", "relative_path": "registry.json"},
            "device_config": config, "expected_config_sha256": sha256(config.read_bytes()).hexdigest(),
            "expected_device_id": "TEST", "expected_registry_sha256": self.write_json("registry.json", fixture(*self.assets)),
            "evidence_file": self.base / "tags.json", "expected_evidence_sha256": self.write_json("tags.json", {"assets": self.tags}),
        }

    def write_bytes(self, relative, data):
        (self.base / relative).write_bytes(data)
        return sha256(data).hexdigest()

    def write_json(self, relative, value):
        return self.write_bytes(relative, json.dumps(value).encode())

    def search(self, **changes):
        return search_visual_assets(**(self.args | changes))

    def test_matches_all_terms_and_excludes_denied_row(self):
        result = self.search()
        self.assertEqual(result["status"], "OK")
        self.assertEqual([c["asset_id"] for c in result["candidates"]], ["A"])
        item = result["candidates"][0]
        self.assertEqual(item["current_usage"], "REVIEW_ONLY")
        self.assertEqual(item["matched_tags"], {"暖色": ["暖中性材质"], "窗光": ["窗光"]})

    def test_warm_color_only_lists_two(self):
        result = self.search(brief="暖色")
        self.assertEqual([c["asset_id"] for c in result["candidates"]], ["A", "B"])
        self.assertEqual(len(self.search(brief="暖色", limit=1)["candidates"]), 1)

    def test_no_fallback_for_empty_person_library_or_other_product(self):
        for changes in ({"brief": "居家人物"}, {"product_id": "OTHER"}):
            with self.subTest(changes=changes):
                result = self.search(**changes)
                self.assertEqual(result["status"], "NO_MATCH")
                self.assertEqual(result["candidates"], [])

    def test_unknown_language_and_unmatched_combination(self):
        self.assertEqual(self.search(brief="冷蓝科幻风格")["diagnostics"][0]["code"], "UNSUPPORTED_BRIEF_TERM")
        result = self.search(brief="构图和窗光")
        self.assertEqual(result["status"], "NO_MATCH")
        self.assertEqual(result["diagnostics"][0]["code"], "NO_TAG_MATCH")

    def test_evidence_pin_and_record_identity_checked(self):
        blocked = self.search(expected_evidence_sha256="0"*64)
        self.assertEqual(blocked["diagnostics"][0]["code"], "TAG_DOCUMENT_SHA_MISMATCH")
        self.tags["A"]["legacy_identity"]["version"] = "OTHER"
        pin = self.write_json("tags.json", {"assets": self.tags})
        result = self.search(expected_evidence_sha256=pin)
        self.assertEqual(result["status"], "NO_MATCH")
        self.assertEqual(result["diagnostics"][0]["code"], "TAG_EVIDENCE_MISMATCH")

    def test_modified_file_is_excluded(self):
        self.write_bytes("fixture.png", b"unexpected picture")
        result = self.search()
        self.assertEqual(result["status"], "NO_MATCH")
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["diagnostics"][0]["code"], "CANDIDATE_FILE_UNVERIFIED")
