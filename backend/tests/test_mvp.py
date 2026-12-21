import base64
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from unittest.mock import Mock
from botocore.exceptions import ClientError
import httpx

from backend.main import app
from backend.models.schemas import DonorSubmission
from backend.services import database
from backend.services.food_safety import check_food_safety
from backend.services.ngo_matching import find_matching_ngos, haversine_km, load_ngos
import backend.services.ngo_matching as ngo_matching
from backend.services.storage import ImageStorageError, LocalImageStorage, S3ImageStorage
from backend.services.geocoding import AddressNotFound, clear_geocoding_cache, resolve_address
from backend.services.notifications import SNSNotificationService
import backend.services.storage as storage_module
from backend.services.donation_repository import donation_repository
import backend.routes.rescue as rescue_routes

PNG = b"\x89PNG\r\n\x1a\n" + b"demo-image"


def submission(**overrides):
    now = datetime.now(timezone.utc)
    result = {
        "food_name": "Vegetable pulao", "category": "vegetarian", "quantity": 4, "unit": "kg",
        "prepared_at": (now - timedelta(minutes=30)).isoformat(), "storage_condition": "refrigerated",
        "storage_temperature_c": 4, "handling_continuous": True,
        "pickup_location": {"address": "Demo address, Chennai", "latitude": 13.0827, "longitude": 80.2707},
        "pickup_deadline": (now.astimezone().replace(hour=18, minute=0, second=0, microsecond=0) + timedelta(days=1)).isoformat(), "donor_name": "Priya Demo",
        "donor_contact": "priya@example.invalid", "handling_notes": "Covered container",
    }
    result.update(overrides)
    return result


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "rescue.sqlite3")
    monkeypatch.setattr(rescue_routes, "image_storage", LocalImageStorage(tmp_path / "uploads"))
    async def geocode_saidapet(_address):
        return 13.0213, 80.2231
    monkeypatch.setattr(rescue_routes, "resolve_address", geocode_saidapet)
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client


def test_mock_analysis_and_matching(client):
    response = client.post("/api/rescue/analyze", data={"submission_json": json.dumps(submission())}, files={"image": ("food.png", PNG, "image/png")})
    assert response.status_code == 200
    result = response.json()
    assert result["analysis"]["is_mock"] is True
    assert result["safety"]["status"] == "ELIGIBLE_FOR_MATCHING"
    assert result["matches"]
    assert result["resolved_pickup_location"]["latitude"] == 13.0213
    assert result["resolved_pickup_location"]["longitude"] == 80.2231
    assert result["matches"][0]["ngo_id"] == "ngo-saidapet"


def test_address_geocoding_success_and_cache():
    clear_geocoding_cache()
    calls = []
    async def run():
        async def handler(request):
            calls.append(request)
            assert request.headers["user-agent"] == "FestiveFoodRescue/1.0 (food rescue donation matching app)"
            return httpx.Response(200, json=[{"lat": "13.0213", "lon": "80.2231"}])
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            assert await resolve_address("Demo Saidapet Address", client=http) == (13.0213, 80.2231)
            assert await resolve_address(" demo saidapet   address ", client=http) == (13.0213, 80.2231)
    asyncio.run(run())
    assert len(calls) == 1


def test_address_geocoding_not_found():
    clear_geocoding_cache()
    async def run():
        async def handler(_request):
            return httpx.Response(200, json=[])
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(AddressNotFound):
                await resolve_address("Unlocatable demo address", client=http)
    asyncio.run(run())


def test_address_geocoding_failure_is_reported_to_donor(client, monkeypatch):
    async def not_found(_address):
        raise AddressNotFound("unknown")
    monkeypatch.setattr(rescue_routes, "resolve_address", not_found)
    response = client.post("/api/rescue/analyze", data={"submission_json": json.dumps(submission())}, files={"image": ("food.png", PNG, "image/png")})
    assert response.status_code == 422
    assert "couldn't locate" in response.json()["detail"]


def test_no_suitable_ngo_for_resolved_coordinates(client, monkeypatch):
    async def geocode_far_location(_address):
        return 0.0, 0.0
    monkeypatch.setattr(rescue_routes, "resolve_address", geocode_far_location)
    response = client.post("/api/rescue/analyze", data={"submission_json": json.dumps(submission())}, files={"image": ("food.png", PNG, "image/png")})
    assert response.status_code == 200
    assert response.json()["matches"] == []
    assert response.json()["resolved_pickup_location"]["latitude"] == 0.0


def test_upload_rejects_mismatched_signature(client):
    response = client.post("/api/rescue/analyze", data={"submission_json": json.dumps(submission())}, files={"image": ("food.png", b"not a png", "image/png")})
    assert response.status_code == 415


def test_submission_validation_rejects_nonpositive_quantity(client):
    response = client.post("/api/rescue/analyze", data={"submission_json": json.dumps(submission(quantity=0))}, files={"image": ("food.png", PNG, "image/png")})
    assert response.status_code == 422


def test_safety_rejects_room_temperature_food_over_two_hours():
    raw = submission(storage_condition="room_temperature", storage_temperature_c=24, prepared_at=(datetime.now(timezone.utc) - timedelta(hours=3)).isoformat())
    assert check_food_safety(DonorSubmission.model_validate(raw)).status == "NOT_ELIGIBLE"


def test_safety_flags_missing_critical_information():
    raw = submission(storage_temperature_c=None, handling_continuous=None)
    result = check_food_safety(DonorSubmission.model_validate(raw))
    assert result.status == "NEEDS_REVIEW" and result.warnings


def test_safety_uses_one_hour_at_high_ambient_temperature():
    raw = submission(storage_condition="room_temperature", storage_temperature_c=33, prepared_at=(datetime.now(timezone.utc) - timedelta(hours=1, minutes=30)).isoformat())
    assert check_food_safety(DonorSubmission.model_validate(raw)).status == "NOT_ELIGIBLE"


def test_safety_rejects_refrigerated_leftovers_older_than_four_days():
    raw = submission(prepared_at=(datetime.now(timezone.utc) - timedelta(days=5)).isoformat())
    assert check_food_safety(DonorSubmission.model_validate(raw)).status == "NOT_ELIGIBLE"


def test_seeded_data_and_haversine_matching_filters(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "empty.sqlite3")
    database.initialize()
    ngos = load_ngos()
    assert len(ngos) >= 5
    assert haversine_km(13.0827, 80.2707, 13.0827, 80.2707) == 0
    donor = DonorSubmission.model_validate(submission())
    matches = find_matching_ngos(donor)
    assert matches and matches[0].distance_km <= matches[-1].distance_km
    far = donor.model_copy(update={"pickup_location": donor.pickup_location.model_copy(update={"latitude": 0, "longitude": 0})})
    assert find_matching_ngos(far) == []
    over_capacity = donor.model_copy(update={"quantity": 9000})
    assert find_matching_ngos(over_capacity) == []
    closed = donor.model_copy(update={"pickup_deadline": datetime.now().astimezone().replace(hour=5, minute=0, second=0, microsecond=0) + timedelta(days=1)})
    assert find_matching_ngos(closed) == []


def test_koramangala_demo_ngo_matches_bengaluru_pickup(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "bengaluru.sqlite3")
    database.initialize()
    monkeypatch.setattr(ngo_matching.settings, "database_provider", "sqlite")
    monkeypatch.setattr(donation_repository, "capacity_reservations", lambda _ngo_id: [])
    donor = DonorSubmission.model_validate(submission(
        category="non_vegetarian",
        quantity=1,
        pickup_location={
            "address": "Koramangala, Bengaluru, Karnataka, India",
            "latitude": 12.9357366,
            "longitude": 77.624081,
        },
    ))
    matches = find_matching_ngos(donor)
    assert matches
    assert matches[0].ngo_id == "ngo-koramangala"
    assert matches[0].distance_km == 0


def create_open_donation(client):
    raw = submission()
    preview = client.post("/api/rescue/analyze", data={"submission_json": json.dumps(raw)}, files={"image": ("food.png", PNG, "image/png")})
    assert preview.status_code == 200
    result = preview.json()
    response = client.post("/api/rescue/donations", json={
        "submission": raw, "image_data": base64.b64encode(PNG).decode("ascii"), "image_content_type": "image/png",
        "selected_ngo_id": result["matches"][0]["ngo_id"], "analysis": result["analysis"], "safety": result["safety"],
    })
    assert response.status_code == 201
    return response.json()


def test_state_machine_duplicate_accept_claim_and_delivery(client):
    donation = create_open_donation(client)
    donation_id = donation["id"]
    accept = {"ngo_id": donation["matched_ngo"]["ngo_id"], "actor_name": "Demo NGO"}
    assert client.post(f"/api/rescue/donations/{donation_id}/accept", json=accept).status_code == 200
    assert client.post(f"/api/rescue/donations/{donation_id}/accept", json=accept).status_code == 409
    volunteer = {"actor_name": "Demo Volunteer", "actor_contact": "demo@example.invalid"}
    assert client.post(f"/api/rescue/donations/{donation_id}/claim", json=volunteer).status_code == 200
    assert client.post(f"/api/rescue/donations/{donation_id}/claim", json=volunteer).status_code == 409
    assert client.post(f"/api/rescue/donations/{donation_id}/status", json={"actor_name": "Other", "target_status": "PICKED_UP"}).status_code == 403
    assert client.post(f"/api/rescue/donations/{donation_id}/status", json={"actor_name": "Demo Volunteer", "target_status": "PICKED_UP"}).status_code == 200
    result = client.post(f"/api/rescue/donations/{donation_id}/status", json={"actor_name": "Demo Volunteer", "target_status": "DELIVERED"})
    assert result.status_code == 200 and result.json()["status"] == "DELIVERED"
    assert client.post(f"/api/rescue/donations/{donation_id}/status", json={"actor_name": "Demo Volunteer", "target_status": "PICKED_UP"}).status_code == 409
    stats = client.get("/api/rescue/dashboard/stats").json()
    assert stats["completed_deliveries"] == 1 and stats["estimated_meals_rescued"] == 10


def test_all_successful_donation_transitions_publish_one_event(client, monkeypatch):
    publisher = Mock()
    monkeypatch.setattr(rescue_routes, "notification_service", publisher)
    donation = create_open_donation(client)
    donation_id = donation["id"]
    assert publisher.publish_event.call_args.kwargs["event_type"] == "DONATION_CONFIRMED"

    accept_body = {"ngo_id": donation["matched_ngo"]["ngo_id"], "actor_name": "Demo NGO"}
    accept_url = f"/api/rescue/donations/{donation_id}/accept"
    assert client.post(accept_url, json=accept_body).status_code == 200
    assert client.post(accept_url, json=accept_body).status_code == 409
    claim_url = f"/api/rescue/donations/{donation_id}/claim"
    claim_body = {"actor_name": "Demo Volunteer", "actor_contact": "private@example.invalid"}
    assert client.post(claim_url, json=claim_body).status_code == 200
    assert client.post(claim_url, json=claim_body).status_code == 409
    status_url = f"/api/rescue/donations/{donation_id}/status"
    picked = {"actor_name": "Demo Volunteer", "target_status": "PICKED_UP"}
    delivered = {"actor_name": "Demo Volunteer", "target_status": "DELIVERED"}
    assert client.post(status_url, json=picked).status_code == 200
    assert client.post(status_url, json=picked).status_code == 409
    assert client.post(status_url, json=delivered).status_code == 200
    assert client.post(status_url, json=delivered).status_code == 409

    calls = publisher.publish_event.call_args_list
    assert [call.kwargs["event_type"] for call in calls] == [
        "DONATION_CONFIRMED", "NGO_ACCEPTED_DONATION", "VOLUNTEER_CLAIMED_PICKUP", "FOOD_PICKED_UP", "FOOD_DELIVERED",
    ]
    assert [call.kwargs["current_status"] for call in calls] == ["OPEN", "ACCEPTED", "ACCEPTED", "PICKED_UP", "DELIVERED"]
    for call in calls:
        assert set(call.kwargs) == {"event_type", "donation_id", "current_status", "food_category", "timestamp"}
        assert "donor_contact" not in call.kwargs and "actor_contact" not in call.kwargs


def test_sns_failure_does_not_fail_confirmation_or_ngo_acceptance(client, monkeypatch):
    sns = Mock()
    sns.publish.side_effect = ClientError(
        {"Error": {"Code": "AuthorizationError", "Message": "not authorized"}}, "Publish",
    )
    monkeypatch.setattr(rescue_routes, "notification_service", SNSNotificationService(
        enabled=True, topic_arn="arn:aws:sns:us-east-1:123456789012:demo", client=sns,
    ))
    donation = create_open_donation(client)
    assert donation["status"] == "OPEN"
    accepted = client.post(
        f"/api/rescue/donations/{donation['id']}/accept",
        json={"ngo_id": donation["matched_ngo"]["ngo_id"], "actor_name": "Demo NGO"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "ACCEPTED"
    assert sns.publish.call_count == 2


def test_dashboard_uses_saved_database_records(client):
    create_open_donation(client)
    result = client.get("/api/rescue/dashboard/stats").json()
    assert result["total_donations"] == 1
    assert result["awaiting_acceptance"] == 1
    assert result["estimated_meals_rescued"] == 0


def test_missing_donation_returns_404(client):
    assert client.get("/api/rescue/donations/missing").status_code == 404


def test_expired_accepted_donation_cannot_be_claimed(client, monkeypatch):
    donation = create_open_donation(client)
    donation_id = donation["id"]
    client.post(f"/api/rescue/donations/{donation_id}/accept", json={"ngo_id": donation["matched_ngo"]["ngo_id"], "actor_name": "Demo NGO"})
    deadline = datetime.fromisoformat(donation["submission"]["pickup_deadline"])
    future = deadline.astimezone().replace(tzinfo=None) + timedelta(minutes=1)
    monkeypatch.setattr(rescue_routes, "_now", lambda: future)
    response = client.post(f"/api/rescue/donations/{donation_id}/claim", json={"actor_name": "Demo Volunteer"})
    assert response.status_code == 409
    assert client.get(f"/api/rescue/donations/{donation_id}").json()["status"] == "EXPIRED"


def test_non_recommended_ngo_cannot_accept(client):
    donation = create_open_donation(client)
    response = client.post(f"/api/rescue/donations/{donation['id']}/accept", json={"ngo_id": "another-ngo", "actor_name": "Other NGO"})
    assert response.status_code == 403


def test_capacity_is_reserved_by_open_donations(client):
    raw = submission(quantity=65)
    preview = client.post("/api/rescue/analyze", data={"submission_json": json.dumps(raw)}, files={"image": ("food.png", PNG, "image/png")}).json()
    assert any(match["ngo_id"] == "ngo-t-nagar" for match in preview["matches"])
    created = client.post("/api/rescue/donations", json={
        "submission": raw, "image_data": base64.b64encode(PNG).decode("ascii"), "image_content_type": "image/png",
        "selected_ngo_id": "ngo-t-nagar", "analysis": preview["analysis"], "safety": preview["safety"],
    })
    assert created.status_code == 201
    next_donor = DonorSubmission.model_validate(submission(quantity=10))
    assert "ngo-t-nagar" not in {match.ngo_id for match in find_matching_ngos(next_donor)}


def test_local_image_storage_remains_available(tmp_path):
    storage = LocalImageStorage(tmp_path / "local-images")
    key = storage.save(PNG, "image/png")
    assert (tmp_path / "local-images" / key).read_bytes() == PNG
    assert storage.get_url(key) == f"/uploads/{key}"


def test_storage_factory_selects_local_or_s3(monkeypatch):
    monkeypatch.setattr(storage_module.settings, "storage_provider", "local")
    assert isinstance(storage_module.create_image_storage(), LocalImageStorage)
    monkeypatch.setattr(storage_module.settings, "storage_provider", "s3")
    monkeypatch.setattr(storage_module.settings, "s3_bucket_name", "private-demo-bucket")
    selected = storage_module.create_image_storage()
    assert isinstance(selected, S3ImageStorage)
    assert selected.bucket_name == "private-demo-bucket"


def test_s3_storage_uploads_and_generates_short_lived_get_url():
    client = Mock()
    client.generate_presigned_url.return_value = "https://s3.example.invalid/object?signature=test"
    storage = S3ImageStorage("demo-private-bucket", "us-east-1", "festive-food-rescue", client=client)

    key = storage.save(PNG, "image/png")
    assert key.startswith("donations/") and key.endswith(".png")
    client.put_object.assert_called_once_with(
        Bucket="demo-private-bucket", Key=key, Body=PNG, ContentType="image/png", CacheControl="private, no-store",
    )
    assert storage.get_url(key) == "https://s3.example.invalid/object?signature=test"
    client.head_object.assert_called_once_with(Bucket="demo-private-bucket", Key=key)
    client.generate_presigned_url.assert_called_once_with(
        "get_object", Params={"Bucket": "demo-private-bucket", "Key": key}, ExpiresIn=300,
    )


def _donation_body_for_test(client):
    raw = submission()
    preview = client.post("/api/rescue/analyze", data={"submission_json": json.dumps(raw)}, files={"image": ("food.png", PNG, "image/png")}).json()
    return {
        "submission": raw, "image_data": base64.b64encode(PNG).decode("ascii"), "image_content_type": "image/png",
        "selected_ngo_id": preview["matches"][0]["ngo_id"], "analysis": preview["analysis"], "safety": preview["safety"],
    }


def test_s3_confirmation_persists_only_object_key_and_uses_redirect(client, monkeypatch):
    s3 = Mock()
    s3.generate_presigned_url.return_value = "https://s3.example.invalid/private-image?signature=test"
    monkeypatch.setattr(rescue_routes, "image_storage", S3ImageStorage("demo-private-bucket", "us-east-1", client=s3))
    created = client.post("/api/rescue/donations", json=_donation_body_for_test(client))
    assert created.status_code == 201
    donation = created.json()
    image_key = donation["submission"]["image_key"]
    assert image_key.startswith("donations/")
    assert donation["image_url"] == f"/api/rescue/donations/{donation['id']}/image"

    stored = donation_repository.get(donation["id"])
    payload = json.loads(stored["payload"])
    assert payload["submission"]["image_key"] == image_key
    assert "image_url" not in payload

    response = client.get(donation["image_url"])
    assert response.status_code == 307
    assert response.headers["location"] == "https://s3.example.invalid/private-image?signature=test"


def test_s3_failures_return_api_errors_without_creating_donation(client, monkeypatch):
    s3 = Mock()
    s3.put_object.side_effect = ClientError({"Error": {"Code": "AccessDenied", "Message": "denied"}}, "PutObject")
    monkeypatch.setattr(rescue_routes, "image_storage", S3ImageStorage("demo-private-bucket", "us-east-1", client=s3))
    response = client.post("/api/rescue/donations", json=_donation_body_for_test(client))
    assert response.status_code == 502
    assert response.json()["detail"] == "Image storage is temporarily unavailable. Please try again."
    assert client.get("/api/rescue/donations").json() == []


def test_s3_presign_failure_returns_api_error(client, monkeypatch):
    s3 = Mock()
    monkeypatch.setattr(rescue_routes, "image_storage", S3ImageStorage("demo-private-bucket", "us-east-1", client=s3))
    donation = client.post("/api/rescue/donations", json=_donation_body_for_test(client)).json()
    s3.generate_presigned_url.side_effect = ClientError({"Error": {"Code": "AccessDenied", "Message": "denied"}}, "GetObject")
    response = client.get(donation["image_url"])
    assert response.status_code == 502
    assert response.json()["detail"] == "Image retrieval is temporarily unavailable. Please try again."
