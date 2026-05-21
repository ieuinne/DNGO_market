import pytest
from unittest.mock import patch
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import llama_service as llm


SAMPLE_DISH = {
    "dish_id": "M0001",
    "dish_name": "Canh chua cá lóc",
    "calories": 250.0,
    "cooking_time": "30 phút",
    "level": "Dễ",
    "health_goal": "Dinh dưỡng cân bằng",
    "detail_path": "/dishes/M0001",
    "recipe": {
        "ingredients": ["cá lóc", "cà chua", "giá đỗ"],
        "steps": "Nấu nước dùng, cho cá vào, rồi thêm rau.",
    },
}

SAMPLE_SHOP = {
    "stall_name": "Gian hàng Tươi Ngon",
    "avr_rating": 4.5,
    "stall_location": "Quận 1",
    "goods": [{"ingredient_name": "Cá lóc"}, {"ingredient_name": "Cà chua"}],
}


class TestBuildContextBlock:
    def test_empty_dishes_returns_empty_string(self):
        """Khi không có món, trả về chuỗi rỗng — không phải 'không tìm thấy'."""
        result = llm.build_context_block([])
        assert result == ""

    def test_dishes_present_shows_name(self):
        result = llm.build_context_block([SAMPLE_DISH])
        assert "Canh chua cá lóc" in result

    def test_dishes_context_includes_steps_and_detail_path(self):
        result = llm.build_context_block([SAMPLE_DISH])
        assert "Nấu nước dùng, cho cá vào, rồi thêm rau." in result
        assert "/dishes/M0001" in result


class TestChatWithLlama:
    def test_shop_context_no_dish_block_in_prompt(self):
        """Khi chỉ có shops (dishes=[]), prompt không được chứa 'Không tìm thấy món'."""
        captured_messages = []

        def fake_chat(model, messages):
            captured_messages.extend(messages)
            return {"message": {"content": "Đây là gian hàng tốt."}}

        with patch("llama_service.ollama.chat", side_effect=fake_chat):
            llm.chat_with_llama(
                user_message="gian hàng bán cá",
                context_dishes=[],
                context_shops=[SAMPLE_SHOP],
            )

        user_msg = next(m for m in captured_messages if m["role"] == "user")
        assert "Không tìm thấy kết quả phù hợp" not in user_msg["content"]
        assert "Gian hàng Tươi Ngon" in user_msg["content"]

    def test_dishes_present_included_in_prompt(self):
        """Khi có dishes, prompt phải chứa tên món."""
        captured_messages = []

        def fake_chat(model, messages):
            captured_messages.extend(messages)
            return {"message": {"content": "Đây là món ngon."}}

        with patch("llama_service.ollama.chat", side_effect=fake_chat):
            llm.chat_with_llama(
                user_message="canh chua",
                context_dishes=[SAMPLE_DISH],
                context_shops=None,
            )

        user_msg = next(m for m in captured_messages if m["role"] == "user")
        assert "Canh chua cá lóc" in user_msg["content"]

    def test_no_context_shows_not_found(self):
        """Khi không có dishes và không có shops, prompt chứa 'Không tìm thấy'."""
        captured_messages = []

        def fake_chat(model, messages):
            captured_messages.extend(messages)
            return {"message": {"content": "Xin lỗi."}}

        with patch("llama_service.ollama.chat", side_effect=fake_chat):
            llm.chat_with_llama(
                user_message="ăn gì ngon",
                context_dishes=[],
                context_shops=None,
            )

        user_msg = next(m for m in captured_messages if m["role"] == "user")
        assert "Không tìm thấy kết quả phù hợp" in user_msg["content"]

    def test_exclude_terms_are_injected_into_prompt(self):
        captured_messages = []

        def fake_chat(model, messages):
            captured_messages.extend(messages)
            return {"message": {"content": "Đây là món an toàn."}}

        with patch("llama_service.ollama.chat", side_effect=fake_chat):
            llm.chat_with_llama(
                user_message="ăn chay nhưng dị ứng mật ong",
                context_dishes=[SAMPLE_DISH],
                context_shops=None,
                exclude_terms=["mật ong"],
            )

        user_msg = next(m for m in captured_messages if m["role"] == "user")
        assert "KHÔNG gợi ý món chứa: mật ong" in user_msg["content"]
