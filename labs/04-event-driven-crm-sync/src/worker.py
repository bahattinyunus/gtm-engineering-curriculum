"""CRMSyncWorker implementing exact-once processing, optimistic-lock retry, and DLQ routing."""

from __future__ import annotations

import sqlite3
import time
from typing import Callable

from .models import (
    CRMContactRecord,
    EnrichedLeadEvent,
    ReplyEvent,
    SequenceState,
    SyncResult,
    SyncStatus,
)
from .storage import CRMRepository, ConcurrencyConflictError


class PermanentSyncError(Exception):
    """Raised when an event cannot be synced and must be routed to the DLQ."""


class CRMSyncWorker:
    """Processes enriched lead and reply webhooks with conflict resolution and DLQ fallback."""

    def __init__(
        self,
        repository: CRMRepository,
        *,
        max_retries: int = 3,
        base_backoff_seconds: float = 0.01,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.repo = repository
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds
        self._sleep = sleep_fn

    def _compute_backoff(self, attempt: int) -> float:
        return self.base_backoff_seconds * (2 ** (attempt - 1))

    @staticmethod
    def _resolve_sequence_transition(
        current_state: SequenceState,
        current_pending: int,
        event: EnrichedLeadEvent,
    ) -> tuple[SequenceState, int]:
        """Deterministic conflict resolution: REPLIED/UNSUBSCRIBED cannot be re-enrolled."""
        if current_state in (SequenceState.REPLIED, SequenceState.UNSUBSCRIBED):
            return current_state, 0
        if event.enroll_sequence:
            steps = event.pending_steps if event.pending_steps > 0 else max(current_pending, 3)
            return SequenceState.IN_SEQUENCE, steps
        return current_state, current_pending

    def process_enriched_lead(
        self,
        event: EnrichedLeadEvent,
        idempotency_key: str,
        *,
        bypass_idempotency_cache: bool = False,
    ) -> SyncResult:
        """Idempotently upsert an enriched lead into the CRM with optimistic concurrency control."""
        if not bypass_idempotency_cache:
            cached = self.repo.get_idempotency_result(idempotency_key)
            if cached is not None:
                return cached.model_copy(
                    update={
                        "status": SyncStatus.DUPLICATE_IGNORED,
                        "message": f"Duplicate event ignored via idempotency_key='{idempotency_key}'.",
                    }
                )

        if event.simulate_permanent_error:
            dlq_item = self.repo.enqueue_dlq(
                idempotency_key=idempotency_key,
                event_type="enriched_lead",
                payload=event.model_dump(),
                error_message="Simulated downstream CRM permanent validation failure.",
                retry_count=1,
                backoff_seconds=self._compute_backoff(1),
            )
            return SyncResult(
                status=SyncStatus.DEAD_LETTERED,
                idempotency_key=idempotency_key,
                contact=None,
                attempts=1,
                dlq_item_id=dlq_item.id,
                message=f"Event routed to DLQ (item_id={dlq_item.id}).",
            )

        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                existing = self.repo.get_contact_by_email(event.email)
                if existing is None:
                    seq_state = (
                        SequenceState.IN_SEQUENCE
                        if event.enroll_sequence
                        else SequenceState.NOT_ENROLLED
                    )
                    pending = event.pending_steps if event.enroll_sequence else 0
                    contact = self.repo.create_contact(
                        email=event.email,
                        full_name=event.full_name,
                        company=event.company,
                        title=event.title,
                        lead_score=event.lead_score,
                        sequence_state=seq_state,
                        pending_steps=pending,
                        attributes=dict(event.attributes),
                    )
                    result = SyncResult(
                        status=SyncStatus.CREATED,
                        idempotency_key=idempotency_key,
                        contact=contact,
                        attempts=attempt,
                        message=f"Created Golden Record for {contact.email} (version={contact.version}).",
                    )
                else:
                    # Deterministic field merge: non-empty incoming fields win, lead_score keeps max,
                    # attributes merge shallowly, and REPLIED state is never overwritten.
                    merged_attrs = {**existing.attributes, **event.attributes}
                    next_state, next_pending = self._resolve_sequence_transition(
                        existing.sequence_state,
                        existing.pending_steps,
                        event,
                    )
                    contact = self.repo.update_contact_optimistic(
                        contact_id=existing.id,
                        expected_version=existing.version,
                        full_name=event.full_name or existing.full_name,
                        company=event.company or existing.company,
                        title=event.title or existing.title,
                        lead_score=max(existing.lead_score, event.lead_score),
                        sequence_state=next_state,
                        pending_steps=next_pending,
                        attributes=merged_attrs,
                    )
                    result = SyncResult(
                        status=SyncStatus.UPDATED,
                        idempotency_key=idempotency_key,
                        contact=contact,
                        attempts=attempt,
                        message=f"Updated Golden Record for {contact.email} (version={contact.version}).",
                    )

                self.repo.save_idempotency_result(idempotency_key, result)
                return result

            except (ConcurrencyConflictError, sqlite3.IntegrityError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    self._sleep(self._compute_backoff(attempt))
                continue
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                break

        dlq_item = self.repo.enqueue_dlq(
            idempotency_key=idempotency_key,
            event_type="enriched_lead",
            payload=event.model_dump(),
            error_message=str(last_error),
            retry_count=self.max_retries,
            backoff_seconds=self._compute_backoff(self.max_retries),
        )
        return SyncResult(
            status=SyncStatus.DEAD_LETTERED,
            idempotency_key=idempotency_key,
            contact=None,
            attempts=self.max_retries,
            dlq_item_id=dlq_item.id,
            message=f"Sync failed after {self.max_retries} attempt(s); routed to DLQ (item_id={dlq_item.id}).",
        )

    def process_reply_event(self, event: ReplyEvent, idempotency_key: str) -> SyncResult:
        """Immediately halt active multi-channel sequences upon receiving a prospect reply."""
        cached = self.repo.get_idempotency_result(idempotency_key)
        if cached is not None:
            return cached.model_copy(
                update={
                    "status": SyncStatus.DUPLICATE_IGNORED,
                    "message": f"Duplicate reply ignored via idempotency_key='{idempotency_key}'.",
                }
            )

        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                existing = self.repo.get_contact_by_email(event.email)
                if existing is None:
                    contact = self.repo.create_contact(
                        email=event.email,
                        full_name=None,
                        company=None,
                        title=None,
                        lead_score=50,
                        sequence_state=SequenceState.REPLIED,
                        pending_steps=0,
                        attributes={
                            "last_reply_channel": event.channel,
                            "last_reply_snippet": event.reply_snippet,
                            "last_reply_at": event.received_at,
                        },
                    )
                else:
                    merged_attrs = {
                        **existing.attributes,
                        "last_reply_channel": event.channel,
                        "last_reply_snippet": event.reply_snippet,
                        "last_reply_at": event.received_at,
                    }
                    contact = self.repo.update_contact_optimistic(
                        contact_id=existing.id,
                        expected_version=existing.version,
                        full_name=existing.full_name,
                        company=existing.company,
                        title=existing.title,
                        lead_score=existing.lead_score,
                        sequence_state=SequenceState.REPLIED,
                        pending_steps=0,
                        attributes=merged_attrs,
                    )

                result = SyncResult(
                    status=SyncStatus.SEQUENCE_HALTED,
                    idempotency_key=idempotency_key,
                    contact=contact,
                    attempts=attempt,
                    message=(
                        f"Inbound reply on {event.channel} halted active sequence for "
                        f"{contact.email} (pending_steps=0, version={contact.version})."
                    ),
                )
                self.repo.save_idempotency_result(idempotency_key, result)
                return result
            except ConcurrencyConflictError as exc:
                last_error = exc
                if attempt < self.max_retries:
                    self._sleep(self._compute_backoff(attempt))
                continue

        dlq_item = self.repo.enqueue_dlq(
            idempotency_key=idempotency_key,
            event_type="reply_event",
            payload=event.model_dump(),
            error_message=str(last_error),
            retry_count=self.max_retries,
            backoff_seconds=self._compute_backoff(self.max_retries),
        )
        return SyncResult(
            status=SyncStatus.DEAD_LETTERED,
            idempotency_key=idempotency_key,
            contact=None,
            attempts=self.max_retries,
            dlq_item_id=dlq_item.id,
            message=f"Reply sync failed; routed to DLQ (item_id={dlq_item.id}).",
        )

    def replay_dlq_item(self, item_id: int) -> SyncResult | None:
        """Replay a dead-lettered event after clearing transient/simulated failure flags."""
        item = self.repo.get_dlq_item(item_id)
        if item is None:
            return None

        payload = dict(item.payload)
        # Clear simulated failure flag on replay so demo/recovery succeeds cleanly
        payload["simulate_permanent_error"] = False

        if item.event_type == "enriched_lead":
            event = EnrichedLeadEvent.model_validate(payload)
            result = self.process_enriched_lead(
                event,
                idempotency_key=item.idempotency_key,
                bypass_idempotency_cache=True,
            )
        elif item.event_type == "reply_event":
            event = ReplyEvent.model_validate(payload)
            result = self.process_reply_event(event, idempotency_key=item.idempotency_key)
        else:
            raise ValueError(f"Unsupported DLQ event_type: {item.event_type}")

        if result.status != SyncStatus.DEAD_LETTERED:
            self.repo.mark_dlq_replayed(item_id)
        else:
            self.repo.increment_dlq_retry(
                item_id,
                error_message=result.message,
                backoff_seconds=self._compute_backoff(item.retry_count + 1),
            )
        return result
