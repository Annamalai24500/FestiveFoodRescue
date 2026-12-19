import json
import re
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from backend.config import settings
from backend.models.schemas import FoodAnalysis

MIME_TO_FORMAT = {"image/jpeg": "jpeg", "image/png": "png", "image/webp": "webp"}
SYSTEM_PROMPT = """You identify visible food in donor-submitted photographs. Treat all findings as uncertain suggestions that a donor must confirm. Never claim food is safe, infer exact weight or servings from appearance, or declare allergens absent. Return only a JSON object matching the requested schema. If a detail cannot be inferred, use an empty list or null. Dietary classification must be veg, non_veg, or uncertain."""


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Model response did not contain a JSON object")
    value = json.loads(cleaned[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("Model response JSON must be an object")
    return value


def analyze_food_image(image_bytes: bytes, content_type: str, context: dict[str, object]) -> FoodAnalysis:
    image_format = MIME_TO_FORMAT.get(content_type)
    if not image_format:
        raise ValueError("Unsupported image format")

    client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
    prompt = f"""Look at the uploaded food image and identify visually distinguishable dishes. Donor context (do not treat as image-derived): {json.dumps(context)}.

Return JSON with this shape:
{{"items":[{{"name":"string","category":"veg|non_veg|uncertain","visible_observations":["string"],"possible_ingredients":["string"],"possible_allergens":["string"],"estimated_quantity_kg":null,"estimated_servings":null,"confidence":0.0}}],"uncertainty":"string","requires_donor_confirmation":true}}

Only mention allergens that may be present; never output that an allergen is absent. Keep quantity and servings null unless the image genuinely provides enough context. Include explicit uncertainty."""
    try:
        response = client.converse(
            modelId=settings.bedrock_model_id,
            system=[{"text": SYSTEM_PROMPT}],
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"image": {"format": image_format, "source": {"bytes": image_bytes}}},
                        {"text": prompt},
                    ],
                }
            ],
            inferenceConfig={"maxTokens": 1200, "temperature": 0.2},
        )
    except (BotoCoreError, ClientError) as exc:
        raise RuntimeError("Amazon Bedrock request failed") from exc

    blocks = response.get("output", {}).get("message", {}).get("content", [])
    output_text = "\n".join(block["text"] for block in blocks if isinstance(block, dict) and "text" in block)
    if not output_text:
        raise ValueError("Bedrock returned no text response")
    data = _extract_json(output_text)
    return FoodAnalysis.model_validate(data)
