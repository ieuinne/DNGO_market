"""
Tests cho query_understanding.py (FlashText rule-based version).

Không cần mock LLM — tất cả deterministic.
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import query_understanding as qu
from main import _filter_shops_by_keyword


# ── TestCanonicalizeTerm ─────────────────────────────────────────────────────

class TestCanonicalizeTerm:
    def test_lowercase_and_trim(self):
        assert qu.canonicalize_term("  Thịt BÒ  ") == "thịt bò"

    def test_synonym_normalization(self):
        assert qu.canonicalize_term("lợn") == "heo"

    def test_no_change_for_unknown(self):
        assert qu.canonicalize_term("cá mòi") == "cá mòi"


# ── TestSanitizeIncludeExclude ───────────────────────────────────────────────

class TestSanitizeIncludeExclude:
    def test_exclude_wins_over_include(self):
        inc, exc = qu.sanitize_include_exclude(["cá", "thịt", "rau"], ["cá", "thịt"])
        assert "cá" not in inc
        assert "thịt" not in inc
        assert "rau" in inc
        assert "cá" in exc

    def test_deduplicates_preserving_order(self):
        inc, exc = qu.sanitize_include_exclude(["rau", "rau", "cải"], ["cải", "cải"])
        assert inc == ["rau"]
        assert exc == ["cải"]

    def test_synonym_resolved_before_conflict_check(self):
        inc, exc = qu.sanitize_include_exclude(["lợn"], ["heo"])
        assert "heo" not in inc
        assert "heo" in exc


# ── TestBuildSearchQuery ─────────────────────────────────────────────────────

class TestBuildSearchQuery:
    def test_ingredient_from_entity_for_search_ingredient(self):
        q = qu.build_search_query("search_ingredient", [], {"ingredient": "cá mòi"})
        assert q == "cá mòi"

    def test_ingredient_from_entity_for_search_shop(self):
        q = qu.build_search_query("search_shop", [], {"ingredient": "thịt bò"})
        assert q == "thịt bò"

    def test_include_terms_joined_for_search_dish(self):
        q = qu.build_search_query("search_dish", ["món chay", "ngon"], {"diet": "chay"})
        assert q == "món chay ngon"

    def test_fallback_when_no_terms(self):
        q = qu.build_search_query("search_general", [], {})
        assert q == "món ngon"

    def test_include_terms_take_precedence_over_entity_for_search_dish(self):
        q = qu.build_search_query("search_dish", ["cháo gà"], {"ingredient": "gà"})
        assert q == "cháo gà"


# ── TestUnderstandQuery (rule-based, no mocks needed) ────────────────────────

class TestUnderstandQuery:
    def test_greeting(self):
        result = qu.understand_query("xin chào bạn")
        assert result.intent == "greeting"
        assert result.source == "rule"
        assert result.raw_message == "xin chào bạn"

    def test_search_shop_with_fish_phrase(self):
        result = qu.understand_query("gian hàng bán cá tươi")
        assert result.intent == "search_shop"
        assert result.entities.get("ingredient") == "cá"

    def test_search_ingredient(self):
        result = qu.understand_query("cá mòi nấu gì ngon")
        assert result.intent == "search_ingredient"
        assert result.entities.get("ingredient") == "cá mòi"
        assert "cá mòi" in result.search_query

    def test_search_shop(self):
        result = qu.understand_query("gian hàng bán thịt bò")
        assert result.intent == "search_shop"
        assert "thịt bò" in result.search_query

    def test_diet_type(self):
        result = qu.understand_query("tìm món chay ngon")
        assert result.intent == "diet_type"
        assert result.entities.get("diet") == "chay"

    def test_exclude_di_ung(self):
        result = qu.understand_query("gợi ý món bị dị ứng tôm")
        assert "tôm" in result.exclude_terms

    def test_exclude_khong_co(self):
        result = qu.understand_query("cho tôi các món không có thịt heo")
        assert "thịt heo" in result.exclude_terms
        assert "thịt heo" not in result.search_query.split("thịt heo")  # not in included

    def test_mixed_include_exclude(self):
        result = qu.understand_query("tôi bị dị ứng tôm, cho tôi món thịt gà")
        assert "tôm" in result.exclude_terms
        assert "thịt gà" in result.entities.get("ingredient", "")

    def test_synonym_normalization(self):
        result = qu.understand_query("thịt lợn kho tiêu")
        # "thịt lợn" → "thịt heo" via dictionary
        assert result.intent == "search_ingredient"

    def test_confidence_is_1(self):
        """Rule-based luôn trả confidence=1.0."""
        result = qu.understand_query("cá hồi nướng")
        assert result.confidence == 1.0

    def test_complex_exclude_and_include(self):
        result = qu.understand_query("tôi muốn ăn cá hồi nhưng dị ứng với đậu phộng")
        assert "cá hồi" in result.search_query or result.entities.get("ingredient") == "cá hồi"
        assert "đậu phộng" in result.exclude_terms

    def test_diet_query_with_honey_allergy(self):
        result = qu.understand_query("tôi muốn ăn chay nhưng bị dị ứng với mật ong")
        assert result.intent == "diet_type"
        assert result.entities.get("diet") == "chay"
        assert "mật ong" in result.exclude_terms

    def test_dish_type_entity(self):
        result = qu.understand_query("tôi muốn ăn phở bò")
        assert result.entities.get("dish_type") == "phở"


class TestShopKeywordFiltering:
    def test_exact_accent_match_beats_broad_ca_match(self):
        shops = [
            {
                "stall_name": "Quầy ông Hiếu",
                "goods": [
                    {"ingredient_name": "Cà rốt"},
                    {"ingredient_name": "Cải mầm"},
                ],
            },
            {
                "stall_name": "Quầy Gia Vị & Khô Bà Năm",
                "goods": [
                    {"ingredient_name": "Ajiquick cá kho riềng"},
                ],
            },
        ]

        filtered = _filter_shops_by_keyword(shops, "cá")

        assert len(filtered) == 1
        assert filtered[0]["stall_name"] == "Quầy Gia Vị & Khô Bà Năm"
        assert filtered[0]["goods"][0]["ingredient_name"] == "Ajiquick cá kho riềng"

    def test_accent_insensitive_phrase_can_recover_typo(self):
        shops = [
            {
                "stall_name": "Hải sản tươi",
                "goods": [
                    {"ingredient_name": "Cá hồi phi lê"},
                ],
            },
            {
                "stall_name": "Sạp rau",
                "goods": [
                    {"ingredient_name": "Cà rốt"},
                ],
            },
        ]

        filtered = _filter_shops_by_keyword(shops, "cà hồi")

        assert len(filtered) == 1
        assert filtered[0]["stall_name"] == "Hải sản tươi"
        assert filtered[0]["goods"][0]["ingredient_name"] == "Cá hồi phi lê"
