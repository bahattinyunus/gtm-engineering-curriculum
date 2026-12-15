"""SQLite-backed CRMRepository with PostgreSQL-compatible SQL, idempotency, optimistic locking, and DLQ."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from .models import CRMContactRecord, DeadLetterItem, SequenceState, SyncResult


class ConcurrencyConflictError(Exception):
    """Raised when an optimistic locking UPDATE fails due to a stale version."""


class CRMRepository:
    """Thread-safe repository managing contacts, idempotency keys, and dead-lettered events."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS idempotency_keys (
                    key TEXT PRIMARY KEY,
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS crm_contacts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE,
                    full_name TEXT,
                    company TEXT,
                    title TEXT,
                    lead_score INTEGER NOT NULL DEFAULT 0,
                    sequence_state TEXT NOT NULL DEFAULT 'NOT_ENROLLED',
                    pending_steps INTEGER NOT NULL DEFAULT 0,
                    attributes_json TEXT NOT NULL DEFAULT '{}',
                    version INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS dead_letter_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    error_message TEXT NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    next_retry_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _row_to_contact(row: sqlite3.Row) -> CRMContactRecord:
        return CRMContactRecord(
            id=int(row["id"]),
            email=str(row["email"]),
            full_name=row["full_name"],
            company=row["company"],
            title=row["title"],
            lead_score=int(row["lead_score"]),
            sequence_state=SequenceState(row["sequence_state"]),
            pending_steps=int(row["pending_steps"]),
            attributes=json.loads(row["attributes_json"]),
            version=int(row["version"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _row_to_dlq(row: sqlite3.Row) -> DeadLetterItem:
        return DeadLetterItem(
            id=int(row["id"]),
            idempotency_key=str(row["idempotency_key"]),
            event_type=str(row["event_type"]),
            payload=json.loads(row["payload_json"]),
            error_message=str(row["error_message"]),
            retry_count=int(row["retry_count"]),
            next_retry_at=str(row["next_retry_at"]),
            status=str(row["status"]),
            created_at=str(row["created_at"]),
        )

    # --- Idempotency Keys ---

    def get_idempotency_result(self, key: str) -> SyncResult | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT response_json FROM idempotency_keys WHERE key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return None
            return SyncResult.model_validate_json(row["response_json"])

    def save_idempotency_result(self, key: str, result: SyncResult) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO idempotency_keys (key, response_json, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET response_json = excluded.response_json
                """,
                (key, result.model_dump_json(), self._now_iso()),
            )
            self._conn.commit()

    # --- CRM Contacts (Optimistic Concurrency Control) ---

    def get_contact_by_email(self, email: str) -> CRMContactRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM crm_contacts WHERE email = ?",
                (email.strip().lower(),),
            ).fetchone()
            return self._row_to_contact(row) if row is not None else None

    def create_contact(
        self,
        *,
        email: str,
        full_name: str | None,
        company: str | None,
        title: str | None,
        lead_score: int,
        sequence_state: SequenceState,
        pending_steps: int,
        attributes: dict[str, Any],
    ) -> CRMContactRecord:
        now = self._now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO crm_contacts (
                    email, full_name, company, title, lead_score,
                    sequence_state, pending_steps, attributes_json, version, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    email.strip().lower(),
                    full_name,
                    company,
                    title,
                    lead_score,
                    sequence_state.value,
                    pending_steps,
                    json.dumps(attributes, sort_keys=True),
                    now,
                ),
            )
            self._conn.commit()
            contact_id = cur.lastrowid
            row = self._conn.execute(
                "SELECT * FROM crm_contacts WHERE id = ?", (contact_id,)
            ).fetchone()
            assert row is not None
            return self._row_to_contact(row)

    def update_contact_optimistic(
        self,
        *,
        contact_id: int,
        expected_version: int,
        full_name: str | None,
        company: str | None,
        title: str | None,
        lead_score: int,
        sequence_state: SequenceState,
        pending_steps: int,
        attributes: dict[str, Any],
    ) -> CRMContactRecord:
        """Update contact only if current DB version matches expected_version."""
        now = self._now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE crm_contacts
                SET full_name = ?,
                    company = ?,
                    title = ?,
                    lead_score = ?,
                    sequence_state = ?,
                    pending_steps = ?,
                    attributes_json = ?,
                    version = version + 1,
                    updated_at = ?
                WHERE id = ? AND version = ?
                """,
                (
                    full_name,
                    company,
                    title,
                    lead_score,
                    sequence_state.value,
                    pending_steps,
                    json.dumps(attributes, sort_keys=True),
                    now,
                    contact_id,
                    expected_version,
                ),
            )
            self._conn.commit()
            if cur.rowcount == 0:
                raise ConcurrencyConflictError(
                    f"Optimistic lock conflict on contact_id={contact_id} "
                    f"(expected_version={expected_version})."
                )
            row = self._conn.execute(
                "SELECT * FROM crm_contacts WHERE id = ?", (contact_id,)
            ).fetchone()
            assert row is not None
            return self._row_to_contact(row)

    # --- Dead Letter Queue (DLQ) ---

    def enqueue_dlq(
        self,
        *,
        idempotency_key: str,
        event_type: str,
        payload: dict[str, Any],
        error_message: str,
        retry_count: int = 0,
        backoff_seconds: float = 30.0,
    ) -> DeadLetterItem:
        now = datetime.now(timezone.utc)
        next_retry = (now + timedelta(seconds=backoff_seconds)).isoformat()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO dead_letter_queue (
                    idempotency_key, event_type, payload_json, error_message,
                    retry_count, next_retry_at, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    idempotency_key,
                    event_type,
                    json.dumps(payload, sort_keys=True),
                    error_message,
                    retry_count,
                    next_retry,
                    now.isoformat(),
                ),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM dead_letter_queue WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            assert row is not None
            return self._row_to_dlq(row)

    def list_dlq(self, status: str | None = None) -> list[DeadLetterItem]:
        with self._lock:
            if status is None:
                rows = self._conn.execute(
                    "SELECT * FROM dead_letter_queue ORDER BY id ASC"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM dead_letter_queue WHERE status = ? ORDER BY id ASC",
                    (status,),
                ).fetchall()
            return [self._row_to_dlq(r) for r in rows]

    def get_dlq_item(self, item_id: int) -> DeadLetterItem | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM dead_letter_queue WHERE id = ?",
                (item_id,),
            ).fetchone()
            return self._row_to_dlq(row) if row is not None else None

    def mark_dlq_replayed(self, item_id: int) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE dead_letter_queue
                SET status = 'replayed', retry_count = retry_count + 1
                WHERE id = ?
                """,
                (item_id,),
            )
            self._conn.commit()

    def increment_dlq_retry(self, item_id: int, error_message: str, backoff_seconds: float) -> None:
        next_retry = (datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds)).isoformat()
        with self._lock:
            self._conn.execute(
                """
                UPDATE dead_letter_queue
                SET retry_count = retry_count + 1,
                    error_message = ?,
                    next_retry_at = ?
                WHERE id = ?
                """,
                (error_message, next_retry, item_id),
            )
            self._conn.commit()
