import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


DB_PATH = Path(__file__).resolve().parents[1] / "data" / "rescue.sqlite3"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    db = connect()
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def session() -> Iterator[sqlite3.Connection]:
    db = connect()
    try:
        yield db
    finally:
        db.close()


def initialize() -> None:
    with session() as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("""CREATE TABLE IF NOT EXISTS donations (
            id TEXT PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            ngo_id TEXT NOT NULL,
            volunteer_name TEXT,
            volunteer_contact TEXT,
            volunteer_claimed_at TEXT,
            picked_up_at TEXT,
            delivered_at TEXT,
            version INTEGER NOT NULL DEFAULT 1
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS donations_status_idx ON donations(status)")


def row_payload(row: sqlite3.Row) -> dict:
    return json.loads(row["payload"])
