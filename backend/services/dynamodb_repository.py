"""DynamoDB persistence adapters for donations and demo NGOs."""

import json
from datetime import datetime
from decimal import Decimal
from typing import Callable

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from backend.config import settings


DONATIONS_LIST_INDEX = "record-type-created-index"
DONATIONS_CAPACITY_INDEX = "ngo-capacity-status-index"
NGO_LIST_INDEX = "record-type-ngo-index"


def dynamodb_session(profile_name: str | None = None, region_name: str | None = None):
    return boto3.Session(
        profile_name=settings.aws_profile if profile_name is None else profile_name,
        region_name=region_name or settings.aws_region,
    )


def _number(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, list):
        return [_number(item) for item in value]
    if isinstance(value, dict):
        return {key: _number(item) for key, item in value.items()}
    return value


def _donation_row(item: dict) -> dict:
    row = _number(item)
    row.setdefault("id", row["donation_id"])
    return row


def _ddb_item(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [_ddb_item(item) for item in value]
    if isinstance(value, dict):
        return {key: _ddb_item(item) for key, item in value.items()}
    return value


def _is_conditional_failure(exc: ClientError) -> bool:
    code = exc.response.get("Error", {}).get("Code")
    return code in {"ConditionalCheckFailedException", "TransactionCanceledException"}


class DynamoDBDonationRepository:
    """Implements the SQLite donation repository interface using DynamoDB."""

    def __init__(self, table=None, client=None, ngo_table=None, *, table_name: str | None = None):
        if table is None or client is None or ngo_table is None:
            session = dynamodb_session()
            table = table or session.resource("dynamodb").Table(table_name or settings.dynamodb_donations_table)
            client = client or session.client("dynamodb")
            ngo_table = ngo_table or session.resource("dynamodb").Table(settings.dynamodb_ngos_table)
        self.table = table
        self.client = client
        self.ngo_table = ngo_table
        self.table_name = table_name or settings.dynamodb_donations_table

    def get(self, donation_id: str):
        response = self.table.get_item(Key={"donation_id": donation_id}, ConsistentRead=True)
        return _donation_row(response["Item"]) if "Item" in response else None

    def list_records(self):
        rows = []
        request = {
            "IndexName": DONATIONS_LIST_INDEX,
            "KeyConditionExpression": Key("record_type").eq("DONATION"),
            "ScanIndexForward": False,
        }
        while True:
            response = self.table.query(**request)
            rows.extend(_donation_row(item) for item in response.get("Items", []))
            if "LastEvaluatedKey" not in response:
                return rows
            request["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    def insert(self, *_args, **_kwargs):
        raise NotImplementedError("Use create_reserved so NGO capacity and donation creation stay atomic.")

    def create_reserved(self, donation_id: str, reference: str, created_at: str, record_factory: Callable[[], tuple[dict, str]]) -> None:
        payload, ngo_id = record_factory()
        ngo_table_name = settings.dynamodb_ngos_table
        ngo_response = self.ngo_table.get_item(
            Key={"ngo_id": ngo_id}, ConsistentRead=True,
        )
        ngo = ngo_response.get("Item")
        if not ngo or not ngo.get("active", False):
            raise ValueError("The selected NGO is no longer available.")

        submission = payload["submission"]
        quantity = float(submission["quantity"])
        if submission["unit"] == "servings":
            quantity *= 0.4
        capacity = float(ngo["available_capacity_kg"])
        item = {
            "donation_id": donation_id,
            "reference": reference,
            "status": "OPEN",
            "created_at": created_at,
            "updated_at": created_at,
            "created_at_index": f"{created_at}#{donation_id}",
            "record_type": "DONATION",
            "payload": json.dumps(payload),
            "ngo_id": ngo_id,
            "capacity_status": f"ACTIVE#OPEN#{created_at}#{donation_id}",
            "volunteer_name": None,
            "volunteer_contact": None,
            "volunteer_claimed_at": None,
            "picked_up_at": None,
            "delivered_at": None,
            "version": 1,
        }
        try:
            self.client.transact_write_items(TransactItems=[
                {"Put": {
                    "TableName": self.table_name,
                    "Item": _serialize_item(item),
                    "ConditionExpression": "attribute_not_exists(donation_id)",
                }},
                {"Update": {
                    "TableName": ngo_table_name,
                    "Key": _serialize_item({"ngo_id": ngo_id}),
                    "UpdateExpression": "SET reserved_capacity_kg = reserved_capacity_kg + :quantity",
                    "ConditionExpression": "active = :active AND available_capacity_kg = :capacity AND reserved_capacity_kg <= :max_reserved",
                    "ExpressionAttributeValues": _serialize_item({
                        ":quantity": quantity, ":active": True, ":capacity": capacity,
                        ":max_reserved": capacity - quantity,
                    }),
                }},
            ])
        except ClientError as exc:
            if _is_conditional_failure(exc):
                raise ValueError("Donation already exists or NGO capacity changed; review the matches and try again.") from exc
            raise

    def replace(self, donation_id: str, expected_status: str, status: str, payload: dict, updated_at: str, **fields) -> bool:
        allowed = {"picked_up_at", "delivered_at"}
        if set(fields) - allowed:
            raise ValueError("Unsupported donation update field")
        existing = self.get(donation_id)
        if not existing:
            return False
        releases_capacity = expected_status in {"OPEN", "ACCEPTED", "PICKED_UP"} and status in {"REJECTED", "EXPIRED", "DELIVERED"}
        names = {"#status": "status", "#payload": "payload", "#updated": "updated_at"}
        values = {":expected": expected_status, ":status": status, ":payload": json.dumps(payload), ":updated": updated_at, ":one": 1}
        assignments = ["#status = :status", "#payload = :payload", "#updated = :updated", "version = version + :one"]
        for index, (field, value) in enumerate(fields.items()):
            alias = f"#field{index}"
            token = f":value{index}"
            names[alias] = field
            values[token] = value
            assignments.append(f"{alias} = {token}")
        update = {
            "TableName": self.table_name,
            "Key": _serialize_item({"donation_id": donation_id}),
            "UpdateExpression": "SET " + ", ".join(assignments),
            "ConditionExpression": "#status = :expected",
            "ExpressionAttributeNames": names,
            "ExpressionAttributeValues": _serialize_item(values),
        }
        if not releases_capacity:
            try:
                self.client.transact_write_items(TransactItems=[{"Update": update}])
                return True
            except ClientError as exc:
                if _is_conditional_failure(exc):
                    return False
                raise

        submission = json.loads(existing["payload"])["submission"]
        quantity = float(submission["quantity"])
        if submission["unit"] == "servings":
            quantity *= 0.4
        update["UpdateExpression"] += " REMOVE capacity_status"
        ngo_update = {
            "TableName": settings.dynamodb_ngos_table,
            "Key": _serialize_item({"ngo_id": existing["ngo_id"]}),
            "UpdateExpression": "SET reserved_capacity_kg = reserved_capacity_kg - :quantity",
            "ConditionExpression": "reserved_capacity_kg >= :quantity",
            "ExpressionAttributeValues": _serialize_item({":quantity": quantity}),
        }
        try:
            self.client.transact_write_items(TransactItems=[{"Update": update}, {"Update": ngo_update}])
            return True
        except ClientError as exc:
            if _is_conditional_failure(exc):
                return False
            raise

    def claim(self, donation_id: str, volunteer_name: str, volunteer_contact: str | None, claimed_at: str, payload: dict) -> bool:
        try:
            self.table.update_item(
                Key={"donation_id": donation_id},
                UpdateExpression="SET volunteer_name = :name, volunteer_contact = :contact, volunteer_claimed_at = :claimed, updated_at = :claimed, #payload = :payload, version = version + :one",
                ConditionExpression="#status = :accepted AND (attribute_not_exists(volunteer_name) OR attribute_type(volunteer_name, :nulltype))",
                ExpressionAttributeNames={"#status": "status", "#payload": "payload"},
                ExpressionAttributeValues={
                    ":name": volunteer_name, ":contact": volunteer_contact, ":claimed": claimed_at,
                    ":payload": json.dumps(payload), ":one": 1, ":accepted": "ACCEPTED", ":nulltype": "NULL",
                },
            )
            return True
        except ClientError as exc:
            if _is_conditional_failure(exc):
                return False
            raise

    def expire_due(self, now: datetime, event_factory: Callable[[dict], dict]) -> None:
        for row in self.list_records():
            if row["status"] not in {"OPEN", "ACCEPTED"}:
                continue
            payload = json.loads(row["payload"])
            deadline = datetime.fromisoformat(payload["submission"]["pickup_deadline"])
            if deadline.tzinfo:
                deadline = deadline.astimezone().replace(tzinfo=None)
            if deadline <= now:
                payload.setdefault("events", []).append(event_factory(payload))
                self.replace(row["donation_id"], row["status"], "EXPIRED", payload, now.isoformat())

    def capacity_reservations(self, ngo_id: str) -> list[dict]:
        rows = []
        request = {
            "IndexName": DONATIONS_CAPACITY_INDEX,
            "KeyConditionExpression": Key("ngo_id").eq(ngo_id) & Key("capacity_status").begins_with("ACTIVE#"),
        }
        while True:
            response = self.table.query(**request)
            rows.extend(response.get("Items", []))
            if "LastEvaluatedKey" not in response:
                break
            request["ExclusiveStartKey"] = response["LastEvaluatedKey"]
        return [{"id": row["donation_id"], **json.loads(row["payload"])["submission"]} for row in rows]

    def dashboard_rows(self):
        return self.list_records()


class DynamoDBNGORepository:
    """NGO catalog repository. Its table is keyed by the NGO's stable ID."""

    def __init__(self, table=None, *, table_name: str | None = None):
        if table is None:
            table = dynamodb_session().resource("dynamodb").Table(table_name or settings.dynamodb_ngos_table)
        self.table = table
        self.table_name = table_name or settings.dynamodb_ngos_table

    def get(self, ngo_id: str):
        response = self.table.get_item(Key={"ngo_id": ngo_id}, ConsistentRead=True)
        return _number(response["Item"]) if "Item" in response else None

    def list_all(self) -> list[dict]:
        rows = []
        request = {
            "IndexName": NGO_LIST_INDEX,
            "KeyConditionExpression": Key("record_type").eq("NGO"),
        }
        while True:
            response = self.table.query(**request)
            rows.extend(_number(item) for item in response.get("Items", []))
            if "LastEvaluatedKey" not in response:
                return rows
            request["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    def create(self, ngo: dict) -> bool:
        item = {**ngo, "ngo_id": ngo["id"], "record_type": "NGO", "reserved_capacity_kg": 0.0}
        try:
            self.table.put_item(Item=_ddb_item(item), ConditionExpression="attribute_not_exists(ngo_id)")
            return True
        except ClientError as exc:
            if _is_conditional_failure(exc):
                return False
            raise

    def save(self, ngo: dict) -> None:
        """Create or update NGO fields without racing capacity-counter changes."""
        values = {key: value for key, value in ngo.items() if key not in {"ngo_id", "reserved_capacity_kg"}}
        values["record_type"] = "NGO"
        names = {"#reserved": "reserved_capacity_kg"}
        expression_values = {":zero": Decimal("0")}
        updates = ["#reserved = if_not_exists(#reserved, :zero)"]
        for index, (key, value) in enumerate(values.items()):
            name, token = f"#field{index}", f":value{index}"
            names[name] = key
            expression_values[token] = value
            updates.append(f"{name} = {token}")
        self.table.update_item(
            Key={"ngo_id": ngo.get("ngo_id") or ngo["id"]},
            UpdateExpression="SET " + ", ".join(updates),
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=_ddb_item(expression_values),
        )

    def seed_if_missing(self, ngos: list[dict]) -> None:
        for ngo in ngos:
            if not self.create(ngo):
                existing = self.get(ngo["id"])
                if existing:
                    # Add catalog/index attributes to older items without replacing NGO edits.
                    self.save({**ngo, **existing})


def _serialize_item(value: dict) -> dict:
    from boto3.dynamodb.types import TypeSerializer

    serializer = TypeSerializer()
    return {key: serializer.serialize(_ddb_item(item)) for key, item in value.items()}


dynamodb_ngo_repository = DynamoDBNGORepository()
