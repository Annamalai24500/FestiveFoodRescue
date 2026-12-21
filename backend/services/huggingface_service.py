import base64
import json
import re
from typing import Any

import httpx

from backend.config import settings
from backend.models.schemas import FoodAnalysis

SUPPORTED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
SYSTEM_PROMPT = """You identify visible food in donor-submitted photographs. Treat all findings as uncertain suggestions that a donor must confirm. Never claim food is safe, infer exact weight or servings from appearance, or declare allergens absent. Return only a JSON object matching the requested schema. If a detail cannot be inferred, use an empty list or null. Dietary classification must be veg, non_veg, or uncertain."""


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Hugging Face model response did not contain a JSON object")
    value = json.loads(cleaned[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("Hugging Face model JSON response must be an object")
    return value


def analyze_food_image(image_bytes: bytes, content_type: str, context: dict[str, object]) -> FoodAnalysis:
    if content_type not in SUPPORTED_IMAGE_TYPES:
        raise ValueError("Unsupported image format")
    if not settings.hf_token or not settings.hf_token.get_secret_value():
        raise RuntimeError("FOOD_AI_PROVIDER=huggingface requires HF_TOKEN in backend/.env.")

    prompt = f"""Look at the uploaded food image and identify visually distinguishable dishes. Donor context (do not treat as image-derived): {json.dumps(context)}.

Return JSON with this shape:
{{"items":[{{"name":"string","category":"veg|non_veg|uncertain","visible_observations":["string"],"possible_ingredients":["string"],"possible_allergens":["string"],"estimated_quantity_kg":null,"estimated_servings":null,"confidence":0.0}}],"uncertainty":"string","requires_donor_confirmation":true}}

Only mention allergens that may be present; never output that an allergen is absent. Keep quantity and servings null unless the image genuinely provides enough context. Include explicit uncertainty."""
    encoded_image = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "model": settings.hf_model_id,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{content_type};base64,{encoded_image}"
                        },
                    },
                    {"type": "text", "text": prompt},
                ],
            },
        ],
        "max_tokens": 1200,
        "temperature": 0.2,
    }
    headers = {
        "Authorization": f"Bearer {settings.hf_token.get_secret_value()}",
        "Content-Type": "application/json",
    }

    try:
        response = httpx.post(
            settings.hf_router_url, json=payload, headers=headers, timeout=180.0
        )
        response.raise_for_status()
    except httpx.ConnectError as exc:
        raise RuntimeError("Could not connect to Hugging Face Inference Providers.") from exc
    except httpx.TimeoutException as exc:
        raise RuntimeError("The Hugging Face vision model timed out while analyzing the image.") from exc
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:500]
        raise RuntimeError(
            f"Hugging Face inference returned HTTP {exc.response.status_code}: {detail}"
        ) from exc

    result = response.json()
    choices = result.get("choices", [])
    output_text = choices[0].get("message", {}).get("content", "") if choices else ""
    if not isinstance(output_text, str) or not output_text:
        raise ValueError("Hugging Face returned no text response")
    return FoodAnalysis.model_validate(_extract_json(output_text))
