import base64
import binascii
import json
from datetime import datetime, timezone

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import RedirectResponse

from backend.models.schemas import (
    ActionRequest, AnalysisPreview, DashboardStats, DonationCreate, DonationRecord,
    DonorSubmission, NGOAction, StatusAction,
)
from backend.config import settings
from backend.services.dispatcher import orchestrate_preview
from backend.services.dispatcher import prepare_confirmed_pickup
from backend.services.food_safety import check_food_safety
from backend.services.ngo_matching import find_matching_ngos, list_public_ngos
from backend.services.donation_repository import donation_repository
from backend.services.pickup_generator import generate_pickup_brief, new_reference
from backend.services.storage import ImageStorageError, image_storage
from backend.services.geocoding import AddressNotFound, GeocodingUnavailable, resolve_address
from backend.services.notifications import notification_service

router = APIRouter()
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_BYTES = settings.max_image_size_mb * 1024 * 1024


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone().replace(tzinfo=None)


def _valid_image(content_type: str | None, data: bytes) -> bool:
    signatures = {
        "image/jpeg": lambda value: value.startswith(b"\xff\xd8\xff"),
        "image/png": lambda value: value.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": lambda value: len(value) >= 12 and value[:4] == b"RIFF" and value[8:12] == b"WEBP",
    }
    return bool(content_type in ALLOWED_TYPES and signatures[content_type](data))


async def _read_upload(image: UploadFile) -> bytes:
    if image.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="Upload a JPG, PNG, or WebP image.")
    data = await image.read(MAX_IMAGE_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="The uploaded image is empty.")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail=f"Image must be {settings.max_image_size_mb} MB or smaller.")
    if not _valid_image(image.content_type, data):
        raise HTTPException(status_code=415, detail="Image contents do not match the selected format.")
    return data


def _parse_submission(raw: str) -> DonorSubmission:
    try:
        return DonorSubmission.model_validate_json(raw)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _resolve_submission_location(submission: DonorSubmission) -> DonorSubmission:
    try:
        latitude, longitude = await resolve_address(submission.pickup_location.address)
    except AddressNotFound as exc:
        raise HTTPException(status_code=422, detail="We couldn't locate that pickup address. Check it and try again.") from exc
    except GeocodingUnavailable as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    location = submission.pickup_location.model_copy(update={"latitude": latitude, "longitude": longitude})
    return submission.model_copy(update={"pickup_location": location})


def _event(status: str, actor: str, detail: str | None = None) -> dict:
    result = {"status": status, "actor": actor, "at": _now().isoformat()}
    if detail:
        result["detail"] = detail
    return result


def _publish_notification(event_type: str, donation_id: str, status: str, category: str, timestamp: str) -> None:
    notification_service.publish_event(
        event_type=event_type,
        donation_id=donation_id,
        current_status=status,
        food_category=category,
        timestamp=timestamp,
    )


def _record(row) -> DonationRecord:
    payload = json.loads(row["payload"])
    volunteer = None
    if row["volunteer_name"]:
        volunteer = {"name": row["volunteer_name"], "contact": row["volunteer_contact"], "claimed_at": row["volunteer_claimed_at"], "simulated": True}
    return DonationRecord(
        id=row["id"], reference=row["reference"], status=row["status"],
        created_at=row["created_at"], updated_at=row["updated_at"],
        submission=payload["submission"],
        image_url=f"/api/rescue/donations/{row['id']}/image" if payload.get("submission", {}).get("image_key") else None,
        analysis=payload["analysis"], safety=payload["safety"],
        matched_ngo=payload["matched_ngo"], volunteer=volunteer,
        pickup_brief=payload["pickup_brief"], events=payload.get("events", []),
    )


def _expire_due() -> None:
    donation_repository.expire_due(_now(), lambda _payload: _event("EXPIRED", "System", "Pickup deadline passed."))


@router.post("/analyze", response_model=AnalysisPreview)
async def analyze(image: UploadFile = File(...), submission_json: str = Form(...)) -> AnalysisPreview:
    data = await _read_upload(image)
    submission = _parse_submission(submission_json)
    submission = await _resolve_submission_location(submission)
    try:
        analysis, safety, matches = orchestrate_preview(data, image.content_type, submission)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    brief = generate_pickup_brief(submission, matches[0], safety, analysis) if matches else None
    return AnalysisPreview(analysis=analysis, safety=safety, matches=matches, resolved_pickup_location=submission.pickup_location, pickup_brief=brief)


@router.post("/donations", response_model=DonationRecord, status_code=201)
async def create_donation(body: DonationCreate) -> DonationRecord:
    try:
        image_bytes = base64.b64decode(body.image_data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Image data is not valid base64.") from exc
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail=f"Image must be {settings.max_image_size_mb} MB or smaller.")
    if not _valid_image(body.image_content_type, image_bytes):
        raise HTTPException(status_code=415, detail="Image contents do not match the selected format.")

    resolved_submission = await _resolve_submission_location(body.submission)
    body = body.model_copy(update={"submission": resolved_submission})
    donation_id, reference = new_reference()
    now = _now().isoformat()

    def build_record():
        analysis = body.analysis.model_copy(update={"is_mock": settings.food_ai_provider == "mock"})
        safety, selected, pickup_brief = prepare_confirmed_pickup(body.submission, body.selected_ngo_id, analysis)
        image_key = image_storage.save(image_bytes, body.image_content_type)
        submission = body.submission.model_copy(update={"image_key": image_key})
        payload = {
            "submission": submission.model_dump(mode="json"),
            "analysis": analysis.model_dump(mode="json"),
            "safety": safety.model_dump(mode="json"),
            "matched_ngo": selected.model_dump(mode="json"),
            "pickup_brief": pickup_brief,
            "events": [_event("OPEN", "Donor", "Donor reviewed and confirmed the pickup request."), _event("OPEN", "System", "Listed for the selected demo NGO.")],
        }
        return payload, selected.ngo_id

    try:
        donation_repository.create_reserved(donation_id, reference, now, build_record)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "safety": check_food_safety(body.submission).model_dump(mode="json")}) from exc
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ImageStorageError as exc:
        raise HTTPException(status_code=502, detail="Image storage is temporarily unavailable. Please try again.") from exc
    row = donation_repository.get(donation_id)
    record = _record(row)
    _publish_notification("DONATION_CONFIRMED", donation_id, record.status, record.submission.category, now)
    return record


@router.get("/donations", response_model=list[DonationRecord])
def list_donations(status: str | None = Query(default=None)) -> list[DonationRecord]:
    _expire_due()
    rows = donation_repository.list_records()
    records = [_record(row) for row in rows]
    return [record for record in records if record.status == status] if status else records


@router.get("/donations/{donation_id}", response_model=DonationRecord)
def get_donation(donation_id: str) -> DonationRecord:
    _expire_due()
    row = donation_repository.get(donation_id)
    if not row:
        raise HTTPException(status_code=404, detail="Donation not found.")
    return _record(row)


@router.get("/donations/{donation_id}/image", include_in_schema=True)
def get_donation_image(donation_id: str):
    row = donation_repository.get(donation_id)
    if not row:
        raise HTTPException(status_code=404, detail="Donation not found.")
    payload = json.loads(row["payload"])
    image_key = payload.get("submission", {}).get("image_key")
    if not image_key:
        raise HTTPException(status_code=404, detail="Donation image not found.")
    try:
        url = image_storage.get_url(image_key)
    except ImageStorageError as exc:
        raise HTTPException(status_code=502, detail="Image retrieval is temporarily unavailable. Please try again.") from exc
    return RedirectResponse(url, status_code=307, headers={"Cache-Control": "no-store"})


@router.get("/donations/{donation_id}/matches")
def donation_matches(donation_id: str):
    record = get_donation(donation_id)
    if record.status != "OPEN":
        return [record.matched_ngo]
    return find_matching_ngos(record.submission, exclude_donation=donation_id)


@router.post("/donations/{donation_id}/accept", response_model=DonationRecord)
def accept_donation(donation_id: str, body: NGOAction):
    _expire_due()
    row = donation_repository.get(donation_id)
    if not row:
        raise HTTPException(status_code=404, detail="Donation not found.")
    if row["status"] != "OPEN":
        raise HTTPException(status_code=409, detail=f"Cannot accept donation in {row['status']} status.")
    if body.ngo_id != row["ngo_id"]:
        raise HTTPException(status_code=403, detail="Only the recommended NGO can accept this demo request.")
    payload = json.loads(row["payload"])
    payload.setdefault("events", []).append(_event("ACCEPTED", body.actor_name, "Accepted by simulated NGO."))
    timestamp = _now().isoformat()
    if not donation_repository.replace(donation_id, "OPEN", "ACCEPTED", payload, timestamp):
        raise HTTPException(status_code=409, detail="Donation was already accepted or changed.")
    record = _record(donation_repository.get(donation_id))
    _publish_notification("NGO_ACCEPTED_DONATION", donation_id, record.status, record.submission.category, timestamp)
    return record


@router.post("/donations/{donation_id}/reject", response_model=DonationRecord)
def reject_donation(donation_id: str, body: NGOAction, reason: str = Query(default="NGO unavailable", max_length=500)):
    _expire_due()
    row = donation_repository.get(donation_id)
    if not row:
        raise HTTPException(status_code=404, detail="Donation not found.")
    if row["status"] != "OPEN":
        raise HTTPException(status_code=409, detail=f"Cannot reject donation in {row['status']} status.")
    if body.ngo_id != row["ngo_id"]:
        raise HTTPException(status_code=403, detail="Only the recommended NGO can reject this demo request.")
    payload = json.loads(row["payload"])
    payload.setdefault("events", []).append(_event("REJECTED", body.actor_name, reason))
    if not donation_repository.replace(donation_id, "OPEN", "REJECTED", payload, _now().isoformat()):
        raise HTTPException(status_code=409, detail="Donation was already changed.")
    return _record(donation_repository.get(donation_id))


@router.post("/donations/{donation_id}/claim", response_model=DonationRecord)
def claim_donation(donation_id: str, body: ActionRequest):
    _expire_due()
    row = donation_repository.get(donation_id)
    if not row:
        raise HTTPException(status_code=404, detail="Donation not found.")
    if row["status"] != "ACCEPTED":
        raise HTTPException(status_code=409, detail=f"Only accepted donations can be claimed; current status is {row['status']}.")
    if row["volunteer_name"]:
        raise HTTPException(status_code=409, detail="A volunteer has already claimed this pickup.")
    payload = json.loads(row["payload"])
    payload.setdefault("events", []).append(_event("ACCEPTED", body.actor_name, "Claimed by simulated volunteer."))
    timestamp = _now().isoformat()
    if not donation_repository.claim(donation_id, body.actor_name, body.actor_contact, timestamp, payload):
        raise HTTPException(status_code=409, detail="Another volunteer already claimed this pickup.")
    record = _record(donation_repository.get(donation_id))
    _publish_notification("VOLUNTEER_CLAIMED_PICKUP", donation_id, record.status, record.submission.category, timestamp)
    return record


@router.post("/donations/{donation_id}/status", response_model=DonationRecord)
def update_status(donation_id: str, body: StatusAction):
    _expire_due()
    row = donation_repository.get(donation_id)
    if not row:
        raise HTTPException(status_code=404, detail="Donation not found.")
    required = "ACCEPTED" if body.target_status == "PICKED_UP" else "PICKED_UP"
    if row["status"] != required:
        raise HTTPException(status_code=409, detail=f"Cannot transition {row['status']} to {body.target_status}.")
    if not row["volunteer_name"]:
        raise HTTPException(status_code=409, detail="A simulated volunteer must claim this pickup first.")
    if row["volunteer_name"] != body.actor_name:
        raise HTTPException(status_code=403, detail="Only the volunteer who claimed this pickup can update its delivery status.")
    payload = json.loads(row["payload"])
    payload.setdefault("events", []).append(_event(body.target_status, body.actor_name))
    timestamp = _now().isoformat()
    column = "picked_up_at" if body.target_status == "PICKED_UP" else "delivered_at"
    if not donation_repository.replace(donation_id, required, body.target_status, payload, timestamp, **{column: timestamp}):
        raise HTTPException(status_code=409, detail="Donation status changed concurrently.")
    record = _record(donation_repository.get(donation_id))
    event_type = "FOOD_PICKED_UP" if body.target_status == "PICKED_UP" else "FOOD_DELIVERED"
    _publish_notification(event_type, donation_id, record.status, record.submission.category, timestamp)
    return record


@router.get("/ngos")
def ngos():
    return list_public_ngos()


@router.get("/dashboard/stats", response_model=DashboardStats)
def dashboard_stats() -> DashboardStats:
    _expire_due()
    rows = donation_repository.dashboard_rows()
    records = [_record(row) for row in rows]
    activity: dict[str, int] = {}
    meals = 0
    for record in records:
        activity[record.matched_ngo.ngo_name] = activity.get(record.matched_ngo.ngo_name, 0) + 1
        quantity = record.submission.quantity
        if record.status == "DELIVERED":
            meals += int(quantity if record.submission.unit == "servings" else quantity * 2.5)
    recent = [{"reference": r.reference, "status": r.status, "food_name": r.submission.food_name, "quantity": r.submission.quantity, "unit": r.submission.unit, "ngo_name": r.matched_ngo.ngo_name, "created_at": r.created_at.isoformat()} for r in records[:8]]
    return DashboardStats(
        total_donations=len(records),
        awaiting_acceptance=sum(r.status == "OPEN" for r in records),
        active_pickups=sum(r.status in {"ACCEPTED", "PICKED_UP"} for r in records),
        completed_deliveries=sum(r.status == "DELIVERED" for r in records),
        estimated_meals_rescued=meals,
        ngo_activity=[{"ngo_name": name, "donations": count} for name, count in sorted(activity.items(), key=lambda item: -item[1])],
        recent_activity=recent,
    )


