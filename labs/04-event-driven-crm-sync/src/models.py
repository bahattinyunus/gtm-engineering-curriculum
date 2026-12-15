"""Pydantic v2 schemas for Event-Driven CRM Sync."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SyncStatus(str, Enum):
    CREATED = "created"
    UPDATED = "updated"
    DUPLICATE_IGNORED = "duplicate_ignored"
    DEAD_LETTERED = "dead_lettered"
    SEQUENCE_HALTED = "sequence_halted"


class SequenceState(str, Enum):
    NOT_ENROLLED = "NOT_ENROLLED"
    IN_SEQUENCE = "IN_SEQUENCE"
    REPLIED = "REPLIED"
    UNSUBSCRIBED = "UNSUBSCRIBED"
    COMPLETED = "COMPLETED"


class EnrichedLeadEvent(BaseModel):
    """Inbound webhook payload carrying enriched lead attributes."""

    model_config = ConfigDict(extra="forbid")

    event_id: str | None = Field(default=None, description="Optional idempotency key in payload")
    email: str = Field(..., min_length=5)
    full_name: str | None = None
    company: str | None = None
    title: str | None = None
    lead_score: int = Field(default=0, ge=0, le=100)
    source: str = Field(default="enrichment_pipeline")
    enroll_sequence: bool = Field(default=False)
    pending_steps: int = Field(default=0, ge=0, le=20)
    attributes: dict[str, Any] = Field(default_factory=dict)
    simulate_permanent_error: bool = Field(
        default=False,
        description="Test/demo hook to trigger permanent failure and DLQ routing.",
    )

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("email must be a valid email address")
        return cleaned


class ReplyEvent(BaseModel):
    """Inbound multi-channel reply webhook event."""

    model_config = ConfigDict(extra="forbid")

    event_id: str | None = None
    email: str = Field(..., min_length=5)
    channel: str = Field(default="email")
    reply_snippet: str = Field(..., min_length=1)
    received_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("email must be a valid email address")
        return cleaned


class CRMContactRecord(BaseModel):
    """Golden Record stored in crm_contacts with optimistic locking version."""

    model_config = ConfigDict(extra="forbid")

    id: int
    email: str
    full_name: str | None = None
    company: str | None = None
    title: str | None = None
    lead_score: int = 0
    sequence_state: SequenceState = SequenceState.NOT_ENROLLED
    pending_steps: int = 0
    attributes: dict[str, Any] = Field(default_factory=dict)
    version: int = 1
    updated_at: str


class SyncResult(BaseModel):
    """Result returned by webhook ingestion and worker processing."""

    model_config = ConfigDict(extra="forbid")

    status: SyncStatus
    idempotency_key: str
    contact: CRMContactRecord | None = None
    attempts: int = 1
    dlq_item_id: int | None = None
    message: str


class DeadLetterItem(BaseModel):
    """A failed event persisted in the dead_letter_queue table."""

    model_config = ConfigDict(extra="forbid")

    id: int
    idempotency_key: str
    event_type: str
    payload: dict[str, Any]
    error_message: str
    retry_count: int = 0
    next_retry_at: str
    status: str = "pending"
    created_at: str
