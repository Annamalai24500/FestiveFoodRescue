from uuid import uuid4

from backend.models.schemas import DonorSubmission, FoodAnalysis, Match, SafetyAssessment


def new_reference() -> tuple[str, str]:
    token = uuid4().hex.upper()
    return token, f"FFR-{token[:8]}"


def generate_pickup_brief(submission: DonorSubmission, match: Match, safety: SafetyAssessment, analysis: FoodAnalysis | None = None) -> str:
    quantity = f"{submission.quantity:g} {submission.unit}"
    food = submission.food_name or (", ".join(item.name for item in analysis.items) if analysis and analysis.items else "Donor-confirmed food")
    if not submission.food_name and analysis:
        source = "simulated mock suggestion" if analysis.is_mock else "AI suggestion"
        food += f" ({source}; donor confirmation required)"
    temperature = f"{submission.storage_temperature_c:g}°C" if submission.storage_temperature_c is not None else "not reported"
    continuity = "yes" if submission.handling_continuous is True else "no" if submission.handling_continuous is False else "unknown"
    return "\n".join([
        f"Pickup request for {submission.donor_name} ({submission.donor_contact})",
        f"Food: {food} — {submission.category.replace('_', ' ')} — {quantity}",
        f"Prepared: {submission.prepared_at.isoformat()} | Storage: {submission.storage_condition.value} at {temperature}",
        f"Reported continuous storage: {continuity}",
        f"Pickup: {submission.pickup_location.address} by {submission.pickup_deadline.isoformat()}",
        f"Recommended NGO: {match.ngo_name} ({match.address}; {match.distance_km} km)",
        f"Screening: {safety.status}. " + "; ".join(safety.warnings or safety.reasons),
        f"Handling notes: {submission.handling_notes or 'None provided'}",
        "Demo organization and availability data; human confirmation required.",
    ])
