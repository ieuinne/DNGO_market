import pytest
import pandas as pd
from unittest.mock import patch, MagicMock
import sys, os

# Stub out DB-level modules that are unavailable in test environment
# Must happen before data_loader is imported anywhere.
for _mod in ("psycopg2", "psycopg2.extras", "db_config", "sqlalchemy", "sqlalchemy.orm",
             "tqdm"):
    if _mod not in sys.modules:
        sys.modules[_mod] = MagicMock()

# Provide get_engine via the db_config stub
sys.modules["db_config"].get_engine = MagicMock()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


MOCK_DISHES = pd.DataFrame([
    {"dish_id": "M001", "dish_name": "Canh chua cá lóc", "rag_context": "món cá ngon", "health_goal": "Cân bằng", "kcal": 200, "cooking_time": "30 phút", "level": "Dễ", "servings": "2", "steps": "", "prep": "", "serve": "", "is_vegetarian": False},
    {"dish_id": "M002", "dish_name": "Đậu hũ xào rau", "rag_context": "món chay thanh đạm", "health_goal": "Giảm cân", "kcal": 150, "cooking_time": "15 phút", "level": "Dễ", "servings": "2", "steps": "", "prep": "", "serve": "", "is_vegetarian": True},
    {"dish_id": "M003", "dish_name": "Thịt kho tàu", "rag_context": "thịt heo kho trứng", "health_goal": "Tăng cân", "kcal": 400, "cooking_time": "45 phút", "level": "Trung bình", "servings": "4", "steps": "", "prep": "", "serve": "", "is_vegetarian": False},
    {"dish_id": "M004", "dish_name": "Canh bí đỏ đậu xanh", "rag_context": "canh chay bí đỏ", "health_goal": "Cân bằng", "kcal": 120, "cooking_time": "20 phút", "level": "Dễ", "servings": "2", "steps": "", "prep": "", "serve": "", "is_vegetarian": True},
])

MOCK_DATA = {
    "dishes": MOCK_DISHES.copy(),
    "rag": pd.DataFrame(),
    "recipes": {},
    "ingredients": pd.DataFrame(),
    "groups": pd.DataFrame(),
}

import data_loader as dl  # noqa: E402 — imported after stubs are in place


class TestSearchDishesExcludeTerms:
    def test_exclude_removes_matching_dishes(self):
        """exclude_terms=["cá"] phải loại Canh chua cá lóc."""
        with patch("data_loader.get_data", return_value=MOCK_DATA):
            results = dl.search_dishes(exclude_terms=["cá"], limit=10)
        names = [r["dish_name"] for r in results]
        assert "Canh chua cá lóc" not in names

    def test_exclude_keeps_non_matching_dishes(self):
        """Các món không chứa term loại trừ vẫn được giữ lại."""
        with patch("data_loader.get_data", return_value=MOCK_DATA):
            results = dl.search_dishes(exclude_terms=["cá", "thịt"], limit=10)
        names = [r["dish_name"] for r in results]
        assert "Đậu hũ xào rau" in names
        assert "Canh bí đỏ đậu xanh" in names

    def test_exclude_multiple_terms(self):
        """Loại trừ nhiều terms cùng lúc."""
        with patch("data_loader.get_data", return_value=MOCK_DATA):
            results = dl.search_dishes(exclude_terms=["cá", "thịt"], limit=10)
        names = [r["dish_name"] for r in results]
        assert "Canh chua cá lóc" not in names
        assert "Thịt kho tàu" not in names

    def test_empty_exclude_returns_all(self):
        """exclude_terms=[] không lọc gì cả."""
        with patch("data_loader.get_data", return_value=MOCK_DATA):
            results = dl.search_dishes(exclude_terms=[], limit=10)
        assert len(results) == 4

    def test_exclude_empty_string_excluded_all_dishes_not_happens(self):
        """Empty string in exclude_terms should not exclude all dishes."""
        with patch("data_loader.get_data", return_value=MOCK_DATA):
            import data_loader as dl
            results = dl.search_dishes(exclude_terms=[""], limit=10)
        assert len(results) == 4

    def test_exclude_case_insensitive(self):
        """exclude_terms matching is case-insensitive."""
        with patch("data_loader.get_data", return_value=MOCK_DATA):
            import data_loader as dl
            results = dl.search_dishes(exclude_terms=["CÁ"], limit=10)
        names = [r["dish_name"] for r in results]
        assert "Canh chua cá lóc" not in names


class TestSearchDishesVegetarianFilter:
    def test_is_vegetarian_true_returns_only_veg_dishes(self):
        """is_vegetarian=True must return only vegetarian dishes."""
        with patch("data_loader.get_data", return_value=MOCK_DATA):
            results = dl.search_dishes(is_vegetarian=True, limit=10)
        names = [r["dish_name"] for r in results]
        assert "Đậu hũ xào rau" in names
        assert "Canh bí đỏ đậu xanh" in names
        assert "Canh chua cá lóc" not in names
        assert "Thịt kho tàu" not in names

    def test_is_vegetarian_none_returns_all_dishes(self):
        """is_vegetarian=None (default) must not filter anything."""
        with patch("data_loader.get_data", return_value=MOCK_DATA):
            results = dl.search_dishes(is_vegetarian=None, limit=10)
        assert len(results) == 4


class TestSuggestMenuVegetarianNotes:
    @patch("data_loader.get_engine")
    @patch("data_loader.build_dish_response")
    def test_mon_chay_note_does_not_fallback_to_meat_dishes(self, mock_build, _mock_engine):
        """Chọn note Món chay thì fallback cũng không được trả món mặn."""
        meat_df = pd.DataFrame([
            {
                "dish_id": "M003",
                "dish_name": "Thịt kho tàu",
                "dish_image": "",
                "cooking_time": "45 phút",
                "level": "Trung bình",
                "servings": "4",
                "steps": "",
                "prep": "",
                "serve": "",
                "calories": 400,
            }
        ])

        def fake_read_sql(query, engine, params=None):
            query_text = str(query)
            if "dc2.group_id IN ('DM30')" in query_text:
                return pd.DataFrame(columns=meat_df.columns)
            return meat_df.copy()

        mock_build.side_effect = lambda row: {
            "dish_id": row["dish_id"],
            "dish_name": row["dish_name"],
        }

        with patch("data_loader.pd.read_sql", side_effect=fake_read_sql):
            result = dl.suggest_menu(days=1, note_ids=["DM30"], meals_per_day=1)

        meals = result["menu"][0]["meals"]
        names = [meal["dish"]["dish_name"] for meal in meals]
        assert "Thịt kho tàu" not in names
