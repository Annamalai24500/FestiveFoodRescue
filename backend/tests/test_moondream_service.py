import json

import httpx
import pytest
from pydantic import SecretStr

from backend.config import settings
from backend.services import moondream_service
from backend.services.food_analysis_provider import get_food_analysis_provider, MoondreamFoodAnalysisProvider


def valid_analysis():
    return {
        "items": [{
            "name": "vegetable rice",
            "category": "veg",
            "visible_observations": ["rice with visible vegetables"],
            "possible_ingredients": [],
            "possible_allergens": [],
            "estimated_quantity_kg": None,
            "estimated_servings": None,
            "confidence": 0.7,
        }],
        "uncertainty": "Visual identification may be incomplete.",
        "requires_donor_confirmation": True,
    }


def test_moondream_provider_posts_image_and_validates_result(monkeypatch):
    monkeypatch.setattr(settings, "moondream_api_key", SecretStr("test-secret"))
    captured = {}

    def post(url, *, json, headers, timeout):
        captured.update(url=url, payload=json, headers=headers, timeout=timeout)
        return httpx.Response(
            200,
            json={"answer": json_module.dumps(valid_analysis())},
            request=httpx.Request("POST", url),
        )

    import json as json_module

    monkeypatch.setattr(moondream_service.httpx, "post", post)
    monkeypatch.setattr(settings, "food_ai_provider", "moondream")
    provider = get_food_analysis_provider()
    assert isinstance(provider, MoondreamFoodAnalysisProvider)
    result = provider.analyze(b"sample-image", "image/png", type("Submission", (), {"model_dump": lambda self, **_: {"category": "vegetarian"}})())
    assert result.items[0].name == "vegetable rice"
    assert captured["url"] == "https://api.moondream.ai/v1/query"
    assert captured["headers"]["X-Moondream-Auth"] == "test-secret"
    assert captured["payload"]["model"] == "moondream3.1-9B-A2B"
    assert captured["payload"]["image_url"].startswith("data:image/png;base64,")
    assert "category" in captured["payload"]["question"]


def test_moondream_requires_api_key(monkeypatch):
    monkeypatch.setattr(settings, "moondream_api_key", None)
    with pytest.raises(RuntimeError, match="MOONDREAM_API_KEY"):
        moondream_service.analyze_food_image(b"image", "image/png", {})


def test_moondream_normalizes_provider_field_variations():
    result = moondream_service._normalize_analysis({
        "items": [{
            "name": "Biryani",
            "category": "non_vegetarian",
            "visible_observations": "uncertain",
            "possible_ingredients": "rice, meat, spices",
            "possible_allergens": "unknown",
            "confidence": 0.72,
        }],
        "uncertainty": "Ingredients are visually uncertain.",
    })
    item = result.items[0]
    assert item.category == "non_veg"
    assert item.visible_observations == []
    assert item.possible_ingredients == ["rice", "meat", "spices"]
    assert item.possible_allergens == []


def test_moondream_provider_errors_are_not_silently_replaced(monkeypatch):
    monkeypatch.setattr(settings, "moondream_api_key", SecretStr("test-secret"))
    response = httpx.Response(401, text="invalid key", request=httpx.Request("POST", "https://api.moondream.ai/v1/query"))
    monkeypatch.setattr(moondream_service.httpx, "post", lambda *args, **kwargs: response)
    with pytest.raises(RuntimeError, match="Moondream returned HTTP 401"):
        moondream_service.analyze_food_image(b"image", "image/png", {})
