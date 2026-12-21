from backend.models.schemas import FoodAnalysis


def mock_analysis(context: dict[str, object]) -> FoodAnalysis:
    """Clearly labeled local response for frontend wiring before Bedrock is configured."""
    category = str(context.get("category", "unknown"))
    model_category = {"vegetarian": "veg", "non_vegetarian": "non_veg", "mixed": "uncertain"}.get(category, "uncertain")
    name = str(context.get("food_name") or "Festive leftovers (simulated identification)")
    return FoodAnalysis(
        is_mock=True,
        uncertainty=(
            "This is illustrative demo data, not an analysis of your photo. "
            "Use FOOD_AI_PROVIDER=moondream for hosted Moondream vision analysis, huggingface for hosted Qwen, or bedrock for Amazon Bedrock."
        ),
        items=[
            {
                "name": name,
                "category": model_category,
                "visible_observations": ["Mock provider did not visually inspect the uploaded image."],
                "possible_ingredients": [],
                "possible_allergens": [],
                "estimated_quantity_kg": None,
                "estimated_servings": None,
                "confidence": 0.0,
            }
        ],
    )
