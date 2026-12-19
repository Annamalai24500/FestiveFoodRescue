import json
import math
from datetime import datetime
from pathlib import Path

from backend.models.schemas import DonorSubmission, Match
from backend.config import settings
from backend.services.donation_repository import donation_repository


NGO_DATA = Path(__file__).resolve().parents[1] / "data" / "ngos.json"


def load_ngos() -> list[dict]:
    if settings.database_provider.strip().lower() == "dynamodb":
        from backend.services.dynamodb_repository import dynamodb_ngo_repository

        return dynamodb_ngo_repository.list_all()
    return json.loads(NGO_DATA.read_text(encoding="utf-8"))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def _deadline_datetime(value: datetime) -> datetime:
    return value.astimezone().replace(tzinfo=None) if value.tzinfo else value


def _capacity_in_use(ngo_id: str, exclude_donation: str | None = None) -> float:
    total = 0.0
    for submission in donation_repository.capacity_reservations(ngo_id):
        if exclude_donation and submission["id"] == exclude_donation:
            continue
        if submission["unit"] == "kg":
            total += float(submission["quantity"])
        else:
            total += float(submission["quantity"]) * 0.4
    return total


def find_matching_ngos(submission: DonorSubmission, *, exclude_donation: str | None = None) -> list[Match]:
    category = submission.category
    if category == "unknown" or submission.pickup_location.latitude is None or submission.pickup_location.longitude is None:
        return []
    quantity_kg = submission.quantity if submission.unit == "kg" else submission.quantity * 0.4
    deadline = _deadline_datetime(submission.pickup_deadline)
    matches: list[Match] = []
    for ngo in load_ngos():
        if not ngo["active"]:
            continue
        if category not in ngo["accepted_categories"]:
            continue
        distance = haversine_km(submission.pickup_location.latitude, submission.pickup_location.longitude, ngo["latitude"], ngo["longitude"])
        if distance > ngo["pickup_radius_km"]:
            continue
        hours = ngo["operating_hours"]
        start = datetime.strptime(hours["start"], "%H:%M").time()
        end = datetime.strptime(hours["end"], "%H:%M").time()
        if not start <= deadline.time() <= end:
            continue
        capacity = max(0.0, float(ngo["available_capacity_kg"]) - _capacity_in_use(ngo["id"], exclude_donation))
        if capacity < quantity_kg:
            continue
        matches.append(Match(
            ngo_id=ngo["id"], ngo_name=ngo["name"], address=ngo["address"],
            distance_km=round(distance, 1), available_capacity_kg=round(capacity, 1),
            contact=ngo["contact"],
            reasons=[
                f"Accepts {category.replace('_', ' ')} food.",
                f"Has {capacity:.1f} kg of demo capacity available for {quantity_kg:.1f} kg requested.",
                f"Pickup deadline falls within demo operating hours ({hours['start']}–{hours['end']}).",
                f"Located {distance:.1f} km from the pickup point, within its {ngo['pickup_radius_km']} km demo radius.",
            ],
        ))
    return sorted(matches, key=lambda match: (match.distance_km, -match.available_capacity_kg))


def list_public_ngos() -> list[dict]:
    return [{key: value for key, value in ngo.items() if key != "contact"} | {"contact": "Demo contact available after matching"} for ngo in load_ngos()]
