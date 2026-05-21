import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import intent_detector as id_mod


class TestExtractExcludeTerms:
    def test_không_có_single_term(self):
        result = id_mod.extract_exclude_terms("tìm món không có cá")
        assert "cá" in result

    def test_không_có_multiple_terms(self):
        result = id_mod.extract_exclude_terms("tìm món không có cá không có thịt heo")
        assert "cá" in result
        assert "thịt heo" in result

    def test_bị_dị_ứng(self):
        result = id_mod.extract_exclude_terms("bị dị ứng cá")
        assert "cá" in result

    def test_dị_ứng_với(self):
        result = id_mod.extract_exclude_terms("dị ứng với đậu phộng")
        assert "đậu phộng" in result

    def test_không_ăn_được(self):
        result = id_mod.extract_exclude_terms("không ăn được thịt bò")
        assert "thịt bò" in result

    def test_không_ăn(self):
        result = id_mod.extract_exclude_terms("không ăn tôm")
        assert "tôm" in result

    def test_no_trigger_returns_empty(self):
        result = id_mod.extract_exclude_terms("tìm món ngon nhanh")
        assert result == []

    def test_deduplicates_terms(self):
        result = id_mod.extract_exclude_terms("không có cá, không ăn cá")
        assert result.count("cá") == 1

    def test_complex_sentence(self):
        """Câu hỏi hỗn hợp: vừa tìm món vừa loại trừ."""
        result = id_mod.extract_exclude_terms("gợi ý món chay không có đậu và không có trứng")
        assert "đậu" in result
        assert "trứng" in result

    def test_splits_multiple_standalone_animal_terms(self):
        """'không có thịt cá' → ['thịt', 'cá'] chứ không phải ['thịt cá']."""
        result = id_mod.extract_exclude_terms("tìm món không có thịt cá")
        assert "thịt" in result
        assert "cá" in result
        assert "thịt cá" not in result  # must NOT be a single compound term

    def test_keeps_compound_non_animal_ingredients(self):
        """'đậu phộng' giữ nguyên vì 'đậu','phộng' không phải standalone animal terms."""
        result = id_mod.extract_exclude_terms("dị ứng với đậu phộng")
        assert "đậu phộng" in result

    def test_splits_tôm_cua_mực(self):
        """Ba standalone animal terms liệt kê cùng nhau."""
        result = id_mod.extract_exclude_terms("không có tôm cua mực")
        assert "tôm" in result
        assert "cua" in result
        assert "mực" in result


class TestDetectIntent:
    def test_chay_returns_diet_type_despite_ingredient_keywords(self):
        """'chay' là tín hiệu mạnh hơn ingredient keywords như 'thịt','cá'."""
        assert id_mod.detect_intent("Tìm món chay ngon không có thịt cá") == "diet_type"

    def test_chay_with_no_ingredient_returns_diet_type(self):
        assert id_mod.detect_intent("tìm món chay") == "diet_type"

    def test_shop_with_chay_still_returns_search_shop(self):
        """search_shop được check trước, 'chay' không override nó."""
        assert id_mod.detect_intent("gian hàng bán đồ chay") == "search_shop"

