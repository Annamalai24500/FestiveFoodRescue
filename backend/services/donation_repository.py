import json
import sqlite3
from datetime import datetime
from typing import Callable

from backend.services.database import session, transaction


class DonationRepository:
    """SQLite persistence adapter; API and workflow code operate on records, not SQL."""

    def get(self, donation_id: str):
        with session() as db:
            return db.execute("SELECT * FROM donations WHERE id=?", (donation_id,)).fetchone()

    def list_records(self):
        with session() as db:
            return db.execute("SELECT * FROM donations ORDER BY created_at DESC").fetchall()

    def insert(self, db: sqlite3.Connection, *, donation_id: str, reference: str, status: str, created_at: str, payload: dict, ngo_id: str) -> None:
        db.execute(
            "INSERT INTO donations(id,reference,status,created_at,updated_at,payload,ngo_id) VALUES(?,?,?,?,?,?,?)",
            (donation_id, reference, status, created_at, created_at, json.dumps(payload), ngo_id),
        )

    def create_reserved(self, donation_id: str, reference: str, created_at: str, record_factory: Callable[[], tuple[dict, str]]) -> None:
        """Serialize capacity check plus reservation insert to avoid overbooking an NGO."""
        with transaction() as db:
            payload, ngo_id = record_factory()
            self.insert(db, donation_id=donation_id, reference=reference, status="OPEN", created_at=created_at, payload=payload, ngo_id=ngo_id)

    def replace(self, donation_id: str, expected_status: str, status: str, payload: dict, updated_at: str, **fields) -> bool:
        allowed = {"picked_up_at", "delivered_at"}
        if set(fields) - allowed:
            raise ValueError("Unsupported donation update field")
        assignments = ["status=?", "updated_at=?", "payload=?", "version=version+1"]
        values = [status, updated_at, json.dumps(payload)]
        for key, value in fields.items():
            assignments.append(f"{key}=?")
            values.append(value)
        values.extend([donation_id, expected_status])
        with transaction() as db:
            cursor = db.execute(f"UPDATE donations SET {','.join(assignments)} WHERE id=? AND status=?", values)
            return cursor.rowcount == 1

    def claim(self, donation_id: str, volunteer_name: str, volunteer_contact: str | None, claimed_at: str, payload: dict) -> bool:
        with transaction() as db:
            cursor = db.execute(
                "UPDATE donations SET volunteer_name=?,volunteer_contact=?,volunteer_claimed_at=?,updated_at=?,payload=?,version=version+1 WHERE id=? AND status='ACCEPTED' AND volunteer_name IS NULL",
                (volunteer_name, volunteer_contact, claimed_at, claimed_at, json.dumps(payload), donation_id),
            )
            return cursor.rowcount == 1

    def expire_due(self, now: datetime, event_factory: Callable[[dict], dict]) -> None:
        now_text = now.isoformat()
        with transaction() as db:
            rows = db.execute("SELECT id,status,payload FROM donations WHERE status IN ('OPEN','ACCEPTED')").fetchall()
            for row in rows:
                payload = json.loads(row["payload"])
                deadline = datetime.fromisoformat(payload["submission"]["pickup_deadline"])
                if deadline.tzinfo:
                    deadline = deadline.astimezone().replace(tzinfo=None)
                if deadline <= now:
                    payload.setdefault("events", []).append(event_factory(payload))
                    db.execute("UPDATE donations SET status='EXPIRED',updated_at=?,payload=?,version=version+1 WHERE id=? AND status=?", (now_text, json.dumps(payload), row["id"], row["status"]))

    def capacity_reservations(self, ngo_id: str) -> list[dict]:
        with session() as db:
            rows = db.execute("SELECT id,payload FROM donations WHERE ngo_id=? AND status IN ('OPEN','ACCEPTED','PICKED_UP')", (ngo_id,)).fetchall()
        return [{"id": row["id"], **json.loads(row["payload"])["submission"]} for row in rows]

    def dashboard_rows(self):
        return self.list_records()


def create_donation_repository():
    from backend.config import settings

    provider = settings.database_provider.strip().lower()
    if provider == "sqlite":
        return DonationRepository()
    if provider == "dynamodb":
        from backend.services.dynamodb_repository import DynamoDBDonationRepository

        return DynamoDBDonationRepository()
    raise ValueError("DATABASE_PROVIDER must be 'sqlite' or 'dynamodb'.")


donation_repository = create_donation_repository()
