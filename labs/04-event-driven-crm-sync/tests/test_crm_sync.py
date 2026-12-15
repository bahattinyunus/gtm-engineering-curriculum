"""Comprehensive pytest suite for Lab 04: Event-Driven CRM Sync."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.api import create_app
from src.models import EnrichedLeadEvent, SequenceState, SyncStatus
from src.storage import CRMRepository, ConcurrencyConflictError
from src.worker import CRMSyncWorker


@pytest.fixture()
def client() -> TestClient:
    app = create_app(db_path=":memory:")
    return TestClient(app)


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["pending_dlq_items"] == 0


def test_exact_once_idempotency_prevents_double_write(client: TestClient) -> None:
    payload = {
        "email": "ada.lovelace@acme.io",
        "full_name": "Ada Lovelace",
        "company": "Acme Corp",
        "title": "CTO",
        "lead_score": 88,
        "enroll_sequence": True,
        "pending_steps": 5,
    }

    first = client.post(
        "/webhooks/enriched-lead",
        json=payload,
        headers={"Idempotency-Key": "idem-key-100"},
    )
    assert first.status_code == 200
    first_data = first.json()
    assert first_data["status"] == SyncStatus.CREATED.value
    assert first_data["contact"]["version"] == 1

    # Replay exact same webhook with same Idempotency-Key
    second = client.post(
        "/webhooks/enriched-lead",
        json=payload,
        headers={"Idempotency-Key": "idem-key-100"},
    )
    assert second.status_code == 200
    second_data = second.json()
    assert second_data["status"] == SyncStatus.DUPLICATE_IGNORED.value
    assert second_data["contact"]["version"] == 1

    # Verify DB record was not double-updated
    contact = client.get("/crm/contacts/ada.lovelace@acme.io").json()
    assert contact["version"] == 1
    assert contact["sequence_state"] == SequenceState.IN_SEQUENCE.value
    assert contact["pending_steps"] == 5


def test_missing_idempotency_key_returns_400(client: TestClient) -> None:
    resp = client.post(
        "/webhooks/enriched-lead",
        json={"email": "no.key@acme.io", "lead_score": 10},
    )
    assert resp.status_code == 400


def test_optimistic_locking_detects_stale_version_and_worker_retries() -> None:
    repo = CRMRepository(db_path=":memory:")
    initial = repo.create_contact(
        email="race@acme.io",
        full_name="Race Test",
        company="Acme",
        title="VP Sales",
        lead_score=50,
        sequence_state=SequenceState.IN_SEQUENCE,
        pending_steps=3,
        attributes={"tier": "mid"},
    )
    assert initial.version == 1

    # Direct repository check: update with wrong expected_version must raise ConcurrencyConflictError
    with pytest.raises(ConcurrencyConflictError):
        repo.update_contact_optimistic(
            contact_id=initial.id,
            expected_version=99,
            full_name=initial.full_name,
            company=initial.company,
            title=initial.title,
            lead_score=60,
            sequence_state=initial.sequence_state,
            pending_steps=3,
            attributes=initial.attributes,
        )

    # Simulate a single optimistic-lock conflict intercepted on attempt 1, succeeding on attempt 2
    original_update = repo.update_contact_optimistic
    calls = {"count": 0}

    def flaky_update(**kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise ConcurrencyConflictError("Simulated concurrent writer bumped version.")
        return original_update(**kwargs)

    repo.update_contact_optimistic = flaky_update  # type: ignore[method-assign]

    sleep_delays: list[float] = []
    worker = CRMSyncWorker(
        repository=repo,
        max_retries=3,
        base_backoff_seconds=0.05,
        sleep_fn=sleep_delays.append,
    )
    result = worker.process_enriched_lead(
        EnrichedLeadEvent(email="race@acme.io", lead_score=91, attributes={"tier": "enterprise"}),
        idempotency_key="evt-race-1",
    )

    assert result.status == SyncStatus.UPDATED
    assert result.attempts == 2
    assert sleep_delays == [0.05]
    assert result.contact is not None
    assert result.contact.version == 2
    assert result.contact.lead_score == 91
    assert result.contact.attributes["tier"] == "enterprise"


def test_reply_event_cancels_active_sequence_and_prevents_reenrollment(client: TestClient) -> None:
    # 1. Enroll lead in sequence
    client.post(
        "/webhooks/enriched-lead",
        json={
            "event_id": "evt-enroll-1",
            "email": "prospect@finpulse.io",
            "full_name": "Deniz Arslan",
            "company": "FinPulse",
            "enroll_sequence": True,
            "pending_steps": 4,
        },
    )

    # 2. Inbound reply arrives
    reply_resp = client.post(
        "/webhooks/reply-event",
        json={
            "email": "prospect@finpulse.io",
            "channel": "linkedin",
            "reply_snippet": "Yes, let's talk on Thursday.",
        },
        headers={"Idempotency-Key": "reply-1"},
    )
    assert reply_resp.status_code == 200
    reply_data = reply_resp.json()
    assert reply_data["status"] == SyncStatus.SEQUENCE_HALTED.value
    assert reply_data["contact"]["sequence_state"] == SequenceState.REPLIED.value
    assert reply_data["contact"]["pending_steps"] == 0
    assert reply_data["contact"]["version"] == 2

    # 3. Late-arriving enrichment event trying to enroll_sequence=True must NOT override REPLIED
    late_resp = client.post(
        "/webhooks/enriched-lead",
        json={
            "event_id": "evt-late-2",
            "email": "prospect@finpulse.io",
            "lead_score": 95,
            "enroll_sequence": True,
            "pending_steps": 5,
        },
    )
    assert late_resp.status_code == 200
    late_contact = late_resp.json()["contact"]
    assert late_contact["sequence_state"] == SequenceState.REPLIED.value
    assert late_contact["pending_steps"] == 0
    assert late_contact["lead_score"] == 95
    assert late_contact["version"] == 3


def test_dlq_capture_and_replay(client: TestClient) -> None:
    fail_resp = client.post(
        "/webhooks/enriched-lead",
        json={
            "email": "dlq.lead@acme.io",
            "full_name": "Mert Demir",
            "company": "Acme",
            "lead_score": 77,
            "simulate_permanent_error": True,
        },
        headers={"Idempotency-Key": "evt-dlq-99"},
    )
    assert fail_resp.status_code == 200
    fail_data = fail_resp.json()
    assert fail_data["status"] == SyncStatus.DEAD_LETTERED.value
    dlq_item_id = fail_data["dlq_item_id"]
    assert dlq_item_id is not None

    # Contact should not exist yet
    assert client.get("/crm/contacts/dlq.lead@acme.io").status_code == 404

    # DLQ should list 1 pending item
    dlq_list = client.get("/dlq").json()
    assert len(dlq_list) == 1
    assert dlq_list[0]["id"] == dlq_item_id
    assert dlq_list[0]["status"] == "pending"

    # Replay the DLQ item
    replay_resp = client.post(f"/dlq/{dlq_item_id}/replay")
    assert replay_resp.status_code == 200
    replay_data = replay_resp.json()
    assert replay_data["status"] == SyncStatus.CREATED.value
    assert replay_data["contact"]["email"] == "dlq.lead@acme.io"

    # Verify contact now exists and DLQ item is marked replayed
    contact = client.get("/crm/contacts/dlq.lead@acme.io").json()
    assert contact["full_name"] == "Mert Demir"
    assert contact["version"] == 1

    dlq_after = client.get("/dlq").json()
    assert dlq_after[0]["status"] == "replayed"
