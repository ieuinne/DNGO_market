"""
test_main_routing.py — TDD cho tích hợp query_understanding vào main.py

Test 2 luồng quan trọng:
  1. diet_type → dùng exclude_terms để lọc món chay
  2. entity["ingredient"] → exact search món ăn theo nguyên liệu LLM extract
"""
import sys
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
import pytest

# Stub out dependencies that main.py imports
for _mod in ("fastapi", "fastapi.middleware", "fastapi.middleware.cors",
             "fastapi.responses", "pydantic", "psycopg2", "psycopg2.extras",
             "db_config", "sqlalchemy", "sqlalchemy.orm"):
    if _mod not in sys.modules:
        sys.modules[_mod] = MagicMock()

# Provide required mock classes/functions
sys.modules["fastapi"].FastAPI = MagicMock()
sys.modules["fastapi"].HTTPException = Exception
sys.modules["fastapi"].Query = MagicMock()
sys.modules["fastapi.responses"].JSONResponse = MagicMock()
sys.modules["fastapi.middleware.cors"].CORSMiddleware = MagicMock()
sys.modules["pydantic"].BaseModel = object
sys.modules["db_config"].get_engine = MagicMock()

import main
import query_understanding as qu


class TestQueryUnderstandingIntegration:
    """Test main.py sử dụng QueryResult từ query_understanding."""

    @patch('main.dl.search_dishes')
    def test_diet_type_vegetarian_uses_is_vegetarian_flag(self, mock_search):
        """diet_type with 'chay' → is_vegetarian=True filter (not text search for 'chay')."""
        qr = qu.QueryResult(
            intent="diet_type",
            search_query="chay",
            exclude_terms=[],
            entities={},
            raw_message="tìm món chay"
        )
        mock_search.return_value = [
            {"dish_id": "MA001", "dish_name": "Đậu hũ sốt cà chua"},
        ]

        dishes = main._get_dishes_for_message("tìm món chay", qr)

        mock_search.assert_called_once_with(is_vegetarian=True, limit=8)
        assert len(dishes) == 1

    @patch('main.dl.search_dishes')
    def test_diet_type_non_vegetarian_uses_exclude_terms(self, mock_search):
        """diet_type without 'chay' → kết quả được lọc theo exclude_terms."""
        qr = qu.QueryResult(
            intent="diet_type",
            search_query="ít đường",
            exclude_terms=["đường"],
            entities={"diet": "ít đường"},
            raw_message="tìm món ít đường"
        )

        mock_search.return_value = [
            {"dish_id": "MA001", "dish_name": "Bánh ngọt đường", "rag_context": "nhiều đường"},
            {"dish_id": "MA002", "dish_name": "Canh rau củ", "rag_context": "rau tươi"},
        ]

        dishes = main._get_dishes_for_message("tìm món ít đường", qr)

        names = [d["dish_name"] for d in dishes]
        assert "Bánh ngọt đường" not in names   # filtered by exclude_terms post-filter
        assert "Canh rau củ" in names

    @patch('main.dl.get_data')
    @patch('main.dl.build_dish_response')
    def test_entity_ingredient_triggers_exact_search(self, mock_build, mock_get_data):
        """Test entities["ingredient"] → exact string match trên dish_name."""
        import pandas as pd

        # Setup: LLM extract được ingredient cụ thể
        qr = qu.QueryResult(
            intent="search_dish",
            search_query="cá mồi",
            exclude_terms=[],
            entities={"ingredient": "cá mồi"},
            raw_message="cá mồi nấu gì ngon"
        )

        # Mock data: có món "Cá mồi kho tiêu"
        mock_df = pd.DataFrame([
            {"dish_id": "MA100", "dish_name": "Cá mồi kho tiêu", "health_goal": "Tăng cơ"},
            {"dish_id": "MA101", "dish_name": "Cá thu chiên", "health_goal": "Dinh dưỡng"}
        ])
        mock_get_data.return_value = {"dishes": mock_df}
        mock_build.return_value = {
            "dish_id": "MA100",
            "dish_name": "Cá mồi kho tiêu",
            "health_goal": "Tăng cơ"
        }

        # Execute
        dishes = main._get_dishes_for_message("cá mồi nấu gì ngon", qr)

        # Verify: exact search tìm thấy món chứa "cá mồi"
        assert mock_build.called
        assert len(dishes) == 1
        assert "cá mồi" in dishes[0]["dish_name"].lower()

    @patch('main.dl.search_dishes')
    def test_exclude_terms_applied_for_search_dish_intent(self, mock_search):
        """search_dish intent + exclude_terms → filter applied on results."""
        qr = qu.QueryResult(
            intent="search_dish",
            search_query="món ngon",
            exclude_terms=["cá"],
            entities={},
            raw_message="tìm món ngon không có cá"
        )
        mock_search.return_value = [
            {"dish_id": "MA001", "dish_name": "Canh chua cá lóc", "rag_context": "món cá ngon"},
            {"dish_id": "MA002", "dish_name": "Đậu hũ xào rau", "rag_context": "món chay thanh đạm"},
        ]

        dishes = main._get_dishes_for_message("tìm món ngon không có cá", qr)

        names = [d["dish_name"] for d in dishes]
        assert "Canh chua cá lóc" not in names
        assert "Đậu hũ xào rau" in names

    @patch('main.dl.get_data')
    @patch('main.dl.build_dish_response')
    def test_ingredient_search_also_honors_dish_type(self, mock_build, mock_get_data):
        """ingredient + dish_type phải lọc đúng kiểu món như hấp/xào/kho."""
        import pandas as pd

        qr = qu.QueryResult(
            intent="search_ingredient",
            search_query="cá nục",
            exclude_terms=[],
            entities={"ingredient": "cá nục", "dish_type": "hấp"},
            raw_message="có món cá nục hấp nào không"
        )

        mock_df = pd.DataFrame([
            {"dish_id": "MA100", "dish_name": "Cá nục sốt", "dish_type": "kho", "rag_context": ""},
            {"dish_id": "MA101", "dish_name": "Cá nục sốt gừng", "dish_type": "hấp", "rag_context": ""},
        ])
        mock_get_data.return_value = {"dishes": mock_df}
        mock_build.side_effect = [
            {"dish_id": "MA101", "dish_name": "Cá nục sốt gừng", "dish_type": "hấp", "rag_context": ""},
        ]

        dishes = main._get_dishes_for_message("có món cá nục hấp nào không", qr)

        assert len(dishes) == 1
        assert dishes[0]["dish_type"] == "hấp"

    @patch('main._rag_dishes')
    def test_exclude_terms_applied_after_rag_search(self, mock_rag):
        """RAG path + exclude_terms → filter applied on RAG results."""
        qr = qu.QueryResult(
            intent="search_general",
            search_query="món ngon",
            exclude_terms=["thịt heo"],
            entities={},
            raw_message="gợi ý món ngon không có thịt heo"
        )
        mock_rag.return_value = [
            {"dish_id": "MA001", "dish_name": "Thịt kho tàu", "rag_context": "thịt heo kho trứng"},
            {"dish_id": "MA002", "dish_name": "Canh bí đỏ", "rag_context": "canh rau củ ngon"},
        ]

        dishes = main._get_dishes_for_message("gợi ý món ngon không có thịt heo", qr)

        names = [d["dish_name"] for d in dishes]
        assert "Thịt kho tàu" not in names
        assert "Canh bí đỏ" in names

    def test_exclude_terms_also_filter_recipe_fields(self):
        """Món có nguyên liệu dị ứng trong recipe cũng phải bị loại dù tên món không chứa từ đó."""
        dishes = [
            {
                "dish_id": "MA001",
                "dish_name": "Sườn chay nấu đậu",
                "rag_context": "món chay ngon",
                "recipe": {"ingredients": ["mật ong", "đậu trắng"], "steps": "rim với mật ong"},
            },
            {
                "dish_id": "MA002",
                "dish_name": "Canh nấm rau củ",
                "rag_context": "món chay thanh đạm",
                "recipe": {"ingredients": ["nấm", "cà rốt"], "steps": "nấu với nước dùng"},
            },
        ]

        filtered = main._apply_exclude_terms(dishes, ["mật ong"])

        assert [d["dish_name"] for d in filtered] == ["Canh nấm rau củ"]

    def test_prepare_history_clears_stale_messages_for_exclusion_queries(self):
        """Khi có exclude_terms, không truyền lại history cũ để tránh LLM bị nhiễu."""
        class FakeHistoryItem:
            def model_dump(self):
                return {"role": "assistant", "content": "Bạn hãy ăn sườn nướng mật ong."}

        safe_history = main._prepare_history_for_llm([FakeHistoryItem()], ["mật ong"])
        normal_history = main._prepare_history_for_llm([FakeHistoryItem()], [])

        assert safe_history == []
        assert normal_history == [{"role": "assistant", "content": "Bạn hãy ăn sườn nướng mật ong."}]

    def test_followup_cooking_question_reuses_cached_dish(self):
        """Khi user hỏi 'món đó nấu sao', helper phải dùng lại món vừa lưu trong session cache."""
        dish = {
            "dish_id": "M0002",
            "dish_name": "Cá hồi chiên xốt xoài",
            "detail_path": "/dishes/M0002",
            "recipe": {"steps": "Áp chảo cá hồi rồi rưới sốt xoài."},
        }
        qr = qu.QueryResult(
            intent="cooking_instruction",
            search_query="món đó",
            exclude_terms=[],
            entities={},
            raw_message="cách chế biến món đó"
        )

        main._SESSION_CACHE["session-1"] = {"recent_dishes": [dish], "last_dish": dish}
        dishes = main._reuse_session_dishes("session-1", "cách chế biến món đó", qr, [])

        assert dishes == [dish]
