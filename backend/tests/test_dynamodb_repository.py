import json
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from backend.config import settings
from backend.services.donation_repository import DonationRepository, create_donation_repository
from backend.services.dynamodb_repository import (
    DONATIONS_CAPACITY_INDEX,
    DONATIONS_LIST_INDEX,
    NGO_LIST_INDEX,
    DynamoDBDonationRepository,
    DynamoDBNGORepository,
)
import backend.services.dynamodb_repository as dynamodb_module
import backend.services.ngo_matching as matching_module


def error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "mocked"}}, "MockOperation")


def build_repo():
    table = Mock()
    ngo_table = Mock()
    client = Mock()
    repo = DynamoDBDonationRepository(table, client, ngo_table, table_name="Donations")
    return repo, table, ngo_table, client


def test_database_factory_preserves_sqlite_default(monkeypatch):
    monkeypatch.setattr(settings, "database_provider", "sqlite")
    assert isinstance(create_donation_repository(), DonationRepository)


def test_database_factory_selects_dynamodb_with_mocked_session(monkeypatch):
    monkeypatch.setattr(settings, "database_provider", "dynamodb")
    session = Mock()
    session.resource.return_value.Table.return_value = Mock()
    session.client.return_value = Mock()
    monkeypatch.setattr(dynamodb_module, "dynamodb_session", lambda: session)
    from backend.services.dynamodb_repository import DynamoDBDonationRepository
    assert isinstance(create_donation_repository(), DynamoDBDonationRepository)
    session.client.assert_called_once_with("dynamodb")


def test_dynamodb_repository_errors_are_not_hidden_as_sqlite_fallback():
    repo, table, _ngo_table, _client = build_repo()
    table.get_item.side_effect = error("ResourceNotFoundException")
    with pytest.raises(ClientError):
        repo.get("donation-a")


def test_dynamodb_mode_loads_ngo_catalog_from_repository(monkeypatch):
    monkeypatch.setattr(settings, "database_provider", "dynamodb")
    from backend.services.dynamodb_repository import dynamodb_ngo_repository
    monkeypatch.setattr(dynamodb_ngo_repository, "list_all", lambda: [{"id": "ngo-ddb", "active": True}])
    assert matching_module.load_ngos() == [{"id": "ngo-ddb", "active": True}]


def test_dynamodb_donation_create_is_transactional_and_persists_payload():
    repo, _table, ngo_table, client = build_repo()
    ngo_table.get_item.return_value = {"Item": {
        "ngo_id": "ngo-a", "active": True, "available_capacity_kg": 20,
        "reserved_capacity_kg": 3,
    }}
    payload = {"submission": {
        "quantity": 5, "unit": "kg", "image_key": "donations/image.png",
        "pickup_location": {"address": "Test Chennai", "latitude": 13.0, "longitude": 80.0},
    }}

    repo.create_reserved("donation-a", "FFR-test", "2026-01-01T12:00:00", lambda: (payload, "ngo-a"))

    ngo_table.get_item.assert_called_once_with(Key={"ngo_id": "ngo-a"}, ConsistentRead=True)
    transaction = client.transact_write_items.call_args.kwargs["TransactItems"]
    stored = transaction[0]["Put"]["Item"]
    assert stored["donation_id"] == {"S": "donation-a"}
    assert json.loads(stored["payload"]["S"])["submission"]["image_key"] == "donations/image.png"
    assert transaction[0]["Put"]["ConditionExpression"] == "attribute_not_exists(donation_id)"
    capacity = transaction[1]["Update"]
    assert capacity["ExpressionAttributeValues"][":quantity"] == {"N": "5.0"}
    assert capacity["ExpressionAttributeValues"][":max_reserved"] == {"N": "15.0"}


def test_dynamodb_create_reports_concurrent_capacity_or_duplicate():
    repo, _table, ngo_table, client = build_repo()
    ngo_table.get_item.return_value = {"Item": {"ngo_id": "ngo-a", "active": True, "available_capacity_kg": 10, "reserved_capacity_kg": 0}}
    client.transact_write_items.side_effect = error("TransactionCanceledException")
    with pytest.raises(ValueError, match="capacity changed"):
        repo.create_reserved("donation-a", "ref", "2026-01-01T12:00:00", lambda: ({"submission": {"quantity": 2, "unit": "kg"}}, "ngo-a"))


def test_dynamodb_status_transition_uses_conditional_update():
    repo, table, _ngo_table, client = build_repo()
    table.get_item.return_value = {"Item": {"donation_id": "donation-a", "status": "OPEN", "payload": json.dumps({"submission": {"quantity": 2, "unit": "kg"}}), "ngo_id": "ngo-a"}}
    assert repo.replace("donation-a", "OPEN", "ACCEPTED", {"events": []}, "now") is True
    update = client.transact_write_items.call_args.kwargs["TransactItems"][0]["Update"]
    assert update["ConditionExpression"] == "#status = :expected"
    assert update["ExpressionAttributeValues"][":status"] == {"S": "ACCEPTED"}


def test_dynamodb_status_transition_releases_capacity_atomically():
    repo, table, _ngo_table, client = build_repo()
    table.get_item.return_value = {"Item": {"donation_id": "donation-a", "status": "PICKED_UP", "payload": json.dumps({"submission": {"quantity": 4, "unit": "servings"}}), "ngo_id": "ngo-a"}}
    assert repo.replace("donation-a", "PICKED_UP", "DELIVERED", {"events": []}, "now", delivered_at="now") is True
    updates = client.transact_write_items.call_args.kwargs["TransactItems"]
    assert len(updates) == 2
    assert "REMOVE capacity_status" in updates[0]["Update"]["UpdateExpression"]
    assert updates[1]["Update"]["ExpressionAttributeValues"][":quantity"] == {"N": "1.6"}


def test_dynamodb_claim_is_guarded_against_duplicate_claims():
    repo, table, _ngo_table, _client = build_repo()
    assert repo.claim("donation-a", "Volunteer", None, "now", {"events": []}) is True
    assert "attribute_not_exists(volunteer_name)" in table.update_item.call_args.kwargs["ConditionExpression"]
    table.update_item.side_effect = error("ConditionalCheckFailedException")
    assert repo.claim("donation-a", "Second Volunteer", None, "later", {}) is False


def test_dynamodb_donation_queries_use_indexes_without_scanning():
    repo, table, _ngo_table, _client = build_repo()
    table.query.side_effect = [{"Items": [{"donation_id": "a"}], "LastEvaluatedKey": {"donation_id": "a"}}, {"Items": [{"donation_id": "b"}]}]
    assert [row["donation_id"] for row in repo.list_records()] == ["a", "b"]
    assert table.query.call_args_list[0].kwargs["IndexName"] == DONATIONS_LIST_INDEX
    table.reset_mock()
    table.query.side_effect = None
    table.query.return_value = {"Items": [{"donation_id": "a", "payload": json.dumps({"submission": {"quantity": 1}})}]}
    assert repo.capacity_reservations("ngo-a")[0]["id"] == "a"
    assert table.query.call_args.kwargs["IndexName"] == DONATIONS_CAPACITY_INDEX
    table.scan.assert_not_called()


def test_dynamodb_donation_rows_keep_existing_repository_id_interface():
    repo, table, _ngo_table, _client = build_repo()
    table.get_item.return_value = {"Item": {"donation_id": "donation-a", "status": "OPEN"}}
    assert repo.get("donation-a")["id"] == "donation-a"
    table.query.return_value = {"Items": [{"donation_id": "donation-a", "status": "OPEN"}]}
    assert repo.list_records()[0]["id"] == "donation-a"


def test_dynamodb_ngo_repository_create_get_and_list():
    table = Mock()
    repo = DynamoDBNGORepository(table, table_name="NGOs")
    demo = {"id": "ngo-a", "name": "Demo A", "latitude": 13.1, "longitude": 80.2, "active": True, "available_capacity_kg": 12}
    assert repo.create(demo) is True
    item = table.put_item.call_args.kwargs["Item"]
    assert item["ngo_id"] == "ngo-a" and item["reserved_capacity_kg"] == 0
    table.get_item.return_value = {"Item": {"ngo_id": "ngo-a", "latitude": 13.1}}
    assert repo.get("ngo-a")["latitude"] == 13.1
    table.query.return_value = {"Items": [{"ngo_id": "ngo-a", "latitude": 13.1}]}
    assert repo.list_all()[0]["ngo_id"] == "ngo-a"
    assert table.query.call_args.kwargs["IndexName"] == NGO_LIST_INDEX
    table.scan.assert_not_called()


def test_dynamodb_ngo_save_does_not_overwrite_atomic_capacity_counter():
    table = Mock()
    repo = DynamoDBNGORepository(table, table_name="NGOs")
    repo.save({"id": "ngo-a", "active": False, "available_capacity_kg": 9})
    update = table.update_item.call_args.kwargs
    assert update["Key"] == {"ngo_id": "ngo-a"}
    assert "if_not_exists(#reserved, :zero)" in update["UpdateExpression"]
    assert update["ExpressionAttributeNames"]["#reserved"] == "reserved_capacity_kg"
