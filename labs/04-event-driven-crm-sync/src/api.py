"""FastAPI webhook ingestion service for Event-Driven CRM Sync."""

from __future__ import annotations

from fastapi import FastAPI, Header, HTTPException, status

from .models import CRMContactRecord, DeadLetterItem, EnrichedLeadEvent, ReplyEvent, SyncResult
from .storage import CRMRepository
from .worker import CRMSyncWorker


def create_app(db_path: str = ":memory:") -> FastAPI:
    """Create a configured FastAPI application backed by CRMRepository and CRMSyncWorker."""
    repo = CRMRepository(db_path=db_path)
    worker = CRMSyncWorker(repository=repo)

    application = FastAPI(
        title="Event-Driven CRM Sync Service",
        version="1.0.0",
        description="Idempotent webhook ingestion with optimistic locking and DLQ replay.",
    )
    application.state.repo = repo
    application.state.worker = worker

    @application.get("/health")
    def health() -> dict[str, object]:
        pending_dlq = len(repo.list_dlq(status="pending"))
        return {
            "status": "ok",
            "service": "event-driven-crm-sync",
            "pending_dlq_items": pending_dlq,
        }

    @application.post("/webhooks/enriched-lead", response_model=SyncResult)
    def ingest_enriched_lead(
        payload: EnrichedLeadEvent,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> SyncResult:
        resolved_key = (idempotency_key or payload.event_id or "").strip()
        if not resolved_key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing Idempotency-Key header or payload event_id.",
            )
        return worker.process_enriched_lead(payload, idempotency_key=resolved_key)

    @application.post("/webhooks/reply-event", response_model=SyncResult)
    def ingest_reply_event(
        payload: ReplyEvent,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> SyncResult:
        resolved_key = (idempotency_key or payload.event_id or "").strip()
        if not resolved_key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing Idempotency-Key header or payload event_id.",
            )
        return worker.process_reply_event(payload, idempotency_key=resolved_key)

    @application.get("/crm/contacts/{email}", response_model=CRMContactRecord)
    def get_contact(email: str) -> CRMContactRecord:
        contact = repo.get_contact_by_email(email)
        if contact is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Contact '{email}' not found.",
            )
        return contact

    @application.get("/dlq", response_model=list[DeadLetterItem])
    def list_dlq(status_filter: str | None = None) -> list[DeadLetterItem]:
        return repo.list_dlq(status=status_filter)

    @application.post("/dlq/{item_id}/replay", response_model=SyncResult)
    def replay_dlq(item_id: int) -> SyncResult:
        result = worker.replay_dlq_item(item_id)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"DLQ item {item_id} not found.",
            )
        return result

    return application


app = create_app()
