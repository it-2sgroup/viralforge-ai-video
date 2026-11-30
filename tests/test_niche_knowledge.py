"""Niche knowledge is data (JSON files), not code: workspace entries win, examples ship with the toolkit, and brand
names do not live in the source."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from vforge.research import keywords as ke
from tests.parity import harness as H

EXAMPLE_DIR = H.REPO / "examples" / "niches"


def _entry(name: str, term: str) -> dict:
    example = json.loads((EXAMPLE_DIR / "demo-insulated-bottle.json").read_text(encoding="utf-8"))["demo_insulated_bottle"]
    entry = copy.deepcopy(example)
    entry["match_terms"] = [term]
    entry["product_name_vi"] = name
    return entry


class NicheKnowledgeTests(unittest.TestCase):
    def test_shipped_example_matches_its_idea(self) -> None:
        profile = ke.expand_idea("review bình giữ nhiệt", niche_dirs=[EXAMPLE_DIR])
        self.assertEqual("household-lifestyle", profile.category)
        self.assertIn("Bình giữ nhiệt Demo", profile.product_name_vi)
        self.assertTrue(profile.search_urls["tiktok_vi"])

    def test_unknown_idea_uses_the_generic_fallback(self) -> None:
        profile = ke.expand_idea("đồ chơi cho mèo", niche_dirs=[EXAMPLE_DIR])
        self.assertEqual("product-demo", profile.category)
        self.assertIn("đồ chơi cho mèo", profile.product_name_en)

    def test_fallback_only_searches_douyin_with_a_real_chinese_name(self) -> None:
        profile = ke.expand_idea("đồ chơi cho mèo", niche_dirs=[EXAMPLE_DIR])
        self.assertEqual(("", [], [], []), (profile.product_name_zh, profile.douyin_zh_queries, profile.hashtags_zh, profile.search_urls["douyin_zh"]))
        zh = ke.expand_idea("猫玩具", niche_dirs=[EXAMPLE_DIR])
        self.assertEqual("猫玩具", zh.product_name_zh)
        self.assertTrue(zh.douyin_zh_queries and all(q.startswith("猫玩具") for q in zh.douyin_zh_queries))

    def test_earlier_folder_wins_over_later_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mine = Path(tmp)
            (mine / "mine.json").write_text(json.dumps({"demo_insulated_bottle": _entry("MY BOTTLE", "bình giữ nhiệt")}), encoding="utf-8")
            profile = ke.expand_idea("bình giữ nhiệt", niche_dirs=[mine, EXAMPLE_DIR])
            self.assertEqual("MY BOTTLE", profile.product_name_vi)

    def test_custom_usps_override_the_default_ones(self) -> None:
        profile = ke.expand_idea("bình giữ nhiệt", custom_usps=["chỉ một USP"], niche_dirs=[EXAMPLE_DIR])
        self.assertEqual(["chỉ một USP"], profile.usps)

    def test_broken_files_and_incomplete_entries_are_skipped_not_fatal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "broken.json").write_text("{not json", encoding="utf-8")
            (folder / "incomplete.json").write_text(json.dumps({"x": {"match_terms": ["abc"]}}), encoding="utf-8")
            (folder / "list.json").write_text("[1,2]", encoding="utf-8")
            self.assertEqual({}, ke.load_niche_knowledge_base([folder]))
            profile = ke.expand_idea("abc", niche_dirs=[folder])
            self.assertEqual("product-demo", profile.category)

    def test_missing_folders_are_ignored(self) -> None:
        self.assertEqual({}, ke.load_niche_knowledge_base([Path("/definitely/not/here")]))

    def test_no_brand_data_is_hard_coded_in_the_source(self) -> None:
        source = (H.REPO / "vforge" / "research" / "keywords.py").read_text(encoding="utf-8").lower()
        for brand in ("saiza", "papacart", "max-kleen"):
            self.assertNotIn(brand, source)


if __name__ == "__main__":
    unittest.main()
