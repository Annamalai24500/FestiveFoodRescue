import base64
import json
import re
from typing import Any

import httpx

from backend.config import settings
from backend.models.schemas import FoodAnalysis

SUPPORTED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Moondream response did not contain a JSON object")
    value = json.loads(cleaned[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("Moondream response JSON must be an object")
    return value


def _as_string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        parts = [str(item).strip() for item in value if str(item).strip()]
    elif isinstance(value, str):
        parts = [part.strip() for part in value.split(",") if part.strip()]
    else:
        parts = []
    return [part for part in parts if part.casefold() not in {"unknown", "uncertain", "none", "n/a", "not sure"}]


def _normalize_analysis(value: dict[str, Any]) -> FoodAnalysis:
    items = value.get("items", [])
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        items = []

    normalized_items = []
    for item in items:
        if not isinstance(item, dict):
            continue
        category = str(item.get("category", "uncertain")).strip().casefold().replace("-", "_").replace(" ", "_")
        category = {
            "vegetarian": "veg",
            "nonvegetarian": "non_veg",
            "non_vegetarian": "non_veg",
            "meat": "non_veg",
        }.get(category, category)
        if category not in {"veg", "non_veg", "uncertain"}:
            category = "uncertain"

        confidence = item.get("confidence", 0.0)
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        name = item.get("name") or item.get("food_name") or item.get("food")
        if not isinstance(name, str) or not name.strip():
            name = "Unidentified food"

        normalized_items.append({
            "name": name.strip(),
            "category": category,
            "visible_observations": _as_string_list(item.get("visible_observations", item.get("description", []))),
            "possible_ingredients": _as_string_list(item.get("possible_ingredients", item.get("ingredients", []))),
            "possible_allergens": _as_string_list(item.get("possible_allergens", item.get("allergens", []))),
            "estimated_quantity_kg": item.get("estimated_quantity_kg"),
            "estimated_servings": item.get("estimated_servings"),
            "confidence": confidence,
        })

    return FoodAnalysis.model_validate({
        "items": normalized_items,
        "uncertainty": str(value.get("uncertainty") or "Image analysis is uncertain; donor confirmation is required."),
        "requires_donor_confirmation": True,
        "is_mock": False,
    })


def analyze_food_image(image_bytes: bytes, content_type: str, context: dict[str, object]) -> FoodAnalysis:
    if content_type not in SUPPORTED_IMAGE_TYPES:
        raise ValueError("Unsupported image format")
    if not settings.moondream_api_key or not settings.moondream_api_key.get_secret_value():
        raise RuntimeError("FOOD_AI_PROVIDER=moondream requires MOONDREAM_API_KEY in backend/.env.")

    prompt = f"""Examine this donor-submitted food photo and return only a JSON object with this exact shape:
{{"items":[{{"name":"string","category":"veg|non_veg|uncertain","visible_observations":["string"],"possible_ingredients":["string"],"possible_allergens":["string"],"estimated_quantity_kg":null,"estimated_servings":null,"confidence":0.0}}],"uncertainty":"string","requires_donor_confirmation":true}}

Donor-provided context (not image evidence): {json.dumps(context)}.
Identify only visually supported food observations. Use "uncertain" when dietary category is unclear. Never claim food is safe, never claim allergens are absent, and leave quantity and servings null unless the image gives a reliable basis. Treat all image findings as uncertain suggestions for donor confirmation."""
    encoded_image = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "model": settings.moondream_model_id,
        "image_url": f"data:{content_type};base64,{encoded_image}",
        "question": prompt,
    }
    headers = {
        "X-Moondream-Auth": settings.moondream_api_key.get_secret_value(),
        "Content-Type": "application/json",
    }
    try:
        response = httpx.post(settings.moondream_api_url, json=payload, headers=headers, timeout=120.0)
        response.raise_for_status()
    except httpx.ConnectError as exc:
        raise RuntimeError("Could not connect to Moondream Cloud.") from exc
    except httpx.TimeoutException as exc:
        raise RuntimeError("Moondream image analysis timed out.") from exc
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:500]
        raise RuntimeError(f"Moondream returned HTTP {exc.response.status_code}: {detail}") from exc

    answer = response.json().get("answer", "")
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("Moondream returned no analysis text")
    return _normalize_analysis(_extract_json(answer))
