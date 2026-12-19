from backend.models.schemas import DonorSubmission, FoodAnalysis, Match, SafetyAssessment
from backend.services.food_analysis_provider import get_food_analysis_provider
from backend.services.food_safety import check_food_safety
from backend.services.ngo_matching import find_matching_ngos
from backend.services.pickup_generator import generate_pickup_brief


def analyze_provider(image: bytes, content_type: str, submission: DonorSubmission) -> FoodAnalysis:
    return get_food_analysis_provider().analyze(image, content_type, submission)


def orchestrate_preview(image: bytes, content_type: str, submission: DonorSubmission, now=None) -> tuple[FoodAnalysis, SafetyAssessment, list]:
    analysis = analyze_provider(image, content_type, submission)
    safety = check_food_safety(submission, now=now)
    matches = find_matching_ngos(submission) if safety.status == "ELIGIBLE_FOR_MATCHING" else []
    return analysis, safety, matches


def prepare_confirmed_pickup(submission: DonorSubmission, selected_ngo_id: str, analysis: FoodAnalysis, now=None) -> tuple[SafetyAssessment, Match, str]:
    safety = check_food_safety(submission, now=now)
    if safety.status != "ELIGIBLE_FOR_MATCHING":
        raise ValueError("Donation requires review or is not eligible.")
    matches = find_matching_ngos(submission)
    match = next((candidate for candidate in matches if candidate.ngo_id == selected_ngo_id), None)
    if match is None:
        raise LookupError("The selected NGO no longer meets the matching criteria.")
    return safety, match, generate_pickup_brief(submission, match, safety, analysis)
