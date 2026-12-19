from datetime import datetime, timezone

from backend.models.schemas import DonorSubmission, SafetyAssessment


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).astimezone().replace(tzinfo=None)


def _local_naive(value: datetime) -> datetime:
    return value.astimezone().replace(tzinfo=None) if value.tzinfo else value


def check_food_safety(submission: DonorSubmission, now: datetime | None = None) -> SafetyAssessment:
    """Conservative screen based on FDA consumer guidance; never certifies food as safe."""
    now = _local_naive(now or _now_naive())
    prepared_at = _local_naive(submission.prepared_at)
    pickup_deadline = _local_naive(submission.pickup_deadline)
    reasons: list[str] = []
    warnings: list[str] = []
    review = False

    if prepared_at > now:
        return SafetyAssessment(status="NOT_ELIGIBLE", reasons=["Preparation time is in the future."], required_action="Correct the preparation time.")
    if pickup_deadline <= now:
        return SafetyAssessment(status="NOT_ELIGIBLE", reasons=["The pickup deadline has passed."], required_action="Submit a future pickup deadline.")
    if submission.handling_continuous is False:
        return SafetyAssessment(status="NEEDS_REVIEW", reasons=["Continuous storage conditions were not maintained."], warnings=["A qualified human must review handling history before this donation can proceed."], required_action="Do not distribute until reviewed.")
    if submission.handling_continuous is None:
        review = True
        warnings.append("Continuous storage history has not been confirmed.")

    elapsed_hours = (now - prepared_at).total_seconds() / 3600
    if submission.storage_condition.value == "room_temperature":
        if submission.storage_temperature_c is None:
            review = True
            warnings.append("Ambient temperature is unknown; the shorter time limit for temperatures above 32.2°C cannot be ruled out.")
            limit = 2.0
        elif submission.storage_temperature_c > 32.2:
            limit = 1.0
            reasons.append("Reported ambient temperature exceeds 32.2°C (90°F); FDA guidance uses a one-hour limit for perishable food left out in this condition.")
        else:
            limit = 2.0
            reasons.append("FDA guidance advises refrigerating perishable food within two hours at ordinary room temperature.")
        if elapsed_hours > limit:
            return SafetyAssessment(status="NOT_ELIGIBLE", reasons=reasons + [f"Reported time since preparation ({elapsed_hours:.1f} hours) exceeds the applicable screening limit ({limit:g} hour(s))."], warnings=warnings, required_action="Do not distribute this donation.")
        if submission.storage_temperature_c is None or (submission.storage_temperature_c > 32.2 and elapsed_hours > 1):
            review = True

    elif submission.storage_condition.value in {"refrigerated", "kept_hot"}:
        if submission.storage_condition.value == "refrigerated" and elapsed_hours > 96:
            return SafetyAssessment(
                status="NOT_ELIGIBLE",
                reasons=["Reported refrigeration duration exceeds the four-day upper end of the FoodSafety.gov refrigerated-leftover guidance."],
                required_action="Do not distribute this donation.",
            )
        if submission.storage_temperature_c is None:
            review = True
            warnings.append("Current storage temperature is missing; the stated storage method cannot be verified.")
        elif submission.storage_condition.value == "refrigerated" and submission.storage_temperature_c > 4.4:
            review = True
            warnings.append("Reported refrigerator temperature is above the FDA 4.4°C (40°F) recommendation; duration of exposure is unknown.")
        elif submission.storage_condition.value == "kept_hot" and submission.storage_temperature_c < 60:
            review = True
            warnings.append("Reported hot-holding temperature is below the FDA 60°C (140°F) recommendation; duration of exposure is unknown.")
        else:
            reasons.append("Reported temperature is consistent with the FDA cold-holding or hot-holding guidance at the time checked.")
    else:
        review = True
        warnings.append("Storage method is unknown.")

    if submission.category == "unknown":
        review = True
        warnings.append("Food category has not been confirmed by the donor.")
    if pickup_deadline <= now:
        return SafetyAssessment(status="NOT_ELIGIBLE", reasons=reasons + ["Pickup deadline is no longer feasible."], warnings=warnings, required_action="Update the pickup deadline.")
    reasons.append("A photo is not evidence of safe handling; this screening is not a safety guarantee.")
    if review:
        return SafetyAssessment(status="NEEDS_REVIEW", reasons=reasons or ["Reported conditions need human review."], warnings=warnings, required_action="Obtain human handling review before confirming this donation.")
    return SafetyAssessment(status="ELIGIBLE_FOR_MATCHING", reasons=reasons, warnings=warnings)
