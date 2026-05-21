import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import rag_context_builder as builder  # noqa: E402


def test_is_vegetarian_dish_detects_animal_ingredients():
    assert builder.is_vegetarian_dish(["Bí đỏ", "Nấm", "Đậu hũ"]) is True
    assert builder.is_vegetarian_dish(["Rau", "Thịt heo"]) is False
    assert builder.is_vegetarian_dish(["Bí đỏ", "Cồi sò điệp"]) is False


def test_is_vegetarian_dish_checks_dish_name():
    # "giò" is in ANIMAL_INGREDIENT_TERMS — in dish name but not ingredients
    assert builder.is_vegetarian_dish(
        ["Hạt sen", "Hồng sâm", "Kỷ tử"],
        dish_name="Chân giò cuộn hầm sâm"
    ) is False
    # Pure vegetarian: no animal terms in name or ingredients
    assert builder.is_vegetarian_dish(
        ["Bí đỏ", "Đậu xanh"],
        dish_name="Canh bí đỏ đậu xanh"
    ) is True


def test_infer_dish_type_from_dish_name():
    assert builder.infer_dish_type("Canh bí đỏ đậu xanh") == "canh"
    assert builder.infer_dish_type("Đậu hũ xào rau") == "xào"
    assert builder.infer_dish_type("Món lạ") == "khác"


def test_build_rag_context_excludes_procedure_text():
    row = pd.Series({
        "dish_id": "M001",
        "dish_name": "Súp cồi điệp rau củ",
        "health_goal": "Giảm cân / Ăn nhẹ",
        "calories": 150,
        "cooking_time": "15 phút",
        "level": "Trung bình",
        "prep": "Sơ chế cũ",
        "steps": "Các bước cũ",
        "serve": "Cách dùng cũ",
    })

    result = builder.build_rag_context(
        row=row,
        ingredients=["Bí đỏ", "Cà rốt", "Cồi sò điệp"],
        is_vegetarian=False,
        dish_type="súp",
    )

    assert "Tên món: Súp cồi điệp rau củ." in result
    assert "Phân loại: Không chay." in result
    assert "Kiểu món: súp." in result
    assert "Nguyên liệu chính: Bí đỏ, Cà rốt, Cồi sò điệp." in result
    assert "Sơ chế" not in result
    assert "Các bước" not in result
    assert "Cách dùng" not in result


def test_build_rag_dataframe_uses_structured_ingredients():
    dishes = pd.DataFrame([
        {"dish_id": "M001", "dish_name": "Canh bí đỏ đậu xanh", "calories": 120, "cooking_time": 20, "level": "Dễ"},
        {"dish_id": "M002", "dish_name": "Canh chua cá lóc", "calories": 200, "cooking_time": 30, "level": "Dễ"},
    ])
    recipes = pd.DataFrame([
        {"dish_id": "M001", "ingredient_name": "Bí đỏ"},
        {"dish_id": "M001", "ingredient_name": "Đậu xanh"},
        {"dish_id": "M002", "ingredient_name": "Cá lóc"},
        {"dish_id": "M002", "ingredient_name": "Cà chua"},
    ])
    existing_rag = pd.DataFrame([
        {"dish_id": "M001", "health_goal": "Cân bằng", "calories": 120, "rag_context": "old Sơ chế"},
        {"dish_id": "M002", "health_goal": "Cân bằng", "calories": 200, "rag_context": "old Các bước"},
    ])

    result = builder.build_rag_dataframe(dishes, recipes, existing_rag)

    assert list(result.columns) == [
        "dish_id",
        "dish_name",
        "health_goal",
        "calories",
        "main_ingredients",
        "is_vegetarian",
        "dish_type",
        "rag_context",
    ]
    veg = result[result["dish_id"] == "M001"].iloc[0]
    fish = result[result["dish_id"] == "M002"].iloc[0]
    assert veg["main_ingredients"] == "Bí đỏ, Đậu xanh"
    assert veg["is_vegetarian"] == True  # noqa: E712
    assert fish["is_vegetarian"] == False  # noqa: E712
    assert "Sơ chế" not in veg["rag_context"]
    assert "Các bước" not in fish["rag_context"]


def test_build_csv_writes_output_and_backup(tmp_path):
    dishes_path = tmp_path / "dishes.csv"
    recipes_path = tmp_path / "recipes.csv"
    rag_path = tmp_path / "rag_menu_final.csv"

    pd.DataFrame([
        {"dish_id": "M001", "dish_name": "Canh bí đỏ đậu xanh", "calories": 120, "cooking_time": 20, "level": "Dễ"},
    ]).to_csv(dishes_path, index=False)
    pd.DataFrame([
        {"dish_id": "M001", "ingredient_name": "Bí đỏ"},
    ]).to_csv(recipes_path, index=False)
    pd.DataFrame([
        {"dish_id": "M001", "dish_name": "Canh bí đỏ đậu xanh", "health_goal": "Cân bằng", "calories": 120, "rag_context": "old"},
    ]).to_csv(rag_path, index=False)

    builder.build_csv(
        dishes_path=dishes_path,
        recipes_path=recipes_path,
        existing_rag_path=rag_path,
        output_path=rag_path,
    )

    backup_path = tmp_path / "rag_menu_final.backup.csv"
    result = pd.read_csv(rag_path)
    assert backup_path.exists()
    assert "main_ingredients" in result.columns
    assert result.loc[0, "rag_context"].startswith("Tên món:")
