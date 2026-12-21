from typing import Protocol

from backend.config import settings
from backend.models.schemas import DonorSubmission, FoodAnalysis
from backend.services.bedrock_service import analyze_food_image
from backend.services.huggingface_service import analyze_food_image as analyze_food_image_with_huggingface
from backend.services.moondream_service import analyze_food_image as analyze_food_image_with_moondream
from backend.services.mock_analysis import mock_analysis


class FoodAnalysisProvider(Protocol):
    def analyze(self, image: bytes, content_type: str, submission: DonorSubmission) -> FoodAnalysis: ...


class MockFoodAnalysisProvider:
    def analyze(self, image: bytes, content_type: str, submission: DonorSubmission) -> FoodAnalysis:
        # Deliberately identifies itself as simulated and makes no claim to inspect pixels.
        return mock_analysis(submission.model_dump(mode="json"))


class BedrockFoodAnalysisProvider:
    def analyze(self, image: bytes, content_type: str, submission: DonorSubmission) -> FoodAnalysis:
        if not settings.bedrock_model_id:
            raise RuntimeError("FOOD_AI_PROVIDER=bedrock requires BEDROCK_MODEL_ID.")
        return analyze_food_image(image, content_type, submission.model_dump(mode="json"))


class HuggingFaceFoodAnalysisProvider:
    def analyze(self, image: bytes, content_type: str, submission: DonorSubmission) -> FoodAnalysis:
        return analyze_food_image_with_huggingface(
            image, content_type, submission.model_dump(mode="json")
        )


class MoondreamFoodAnalysisProvider:
    def analyze(self, image: bytes, content_type: str, submission: DonorSubmission) -> FoodAnalysis:
        return analyze_food_image_with_moondream(
            image, content_type, submission.model_dump(mode="json")
        )


def get_food_analysis_provider() -> FoodAnalysisProvider:
    if settings.food_ai_provider == "mock":
        return MockFoodAnalysisProvider()
    if settings.food_ai_provider == "bedrock":
        return BedrockFoodAnalysisProvider()
    if settings.food_ai_provider == "huggingface":
        return HuggingFaceFoodAnalysisProvider()
    if settings.food_ai_provider == "moondream":
        return MoondreamFoodAnalysisProvider()
    raise RuntimeError("FOOD_AI_PROVIDER must be 'mock', 'bedrock', 'huggingface', or 'moondream'.")
