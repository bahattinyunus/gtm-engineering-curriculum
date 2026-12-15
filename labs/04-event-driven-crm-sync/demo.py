"""Standalone CLI demo for Lab 04: Event-Driven CRM Sync via FastAPI TestClient."""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.api import create_app


def main() -> None:
    app = create_app(db_path=":memory:")
    client = TestClient(app)

    print("1. Health check:")
    print("  ", client.get("/health").json())

    lead_payload = {
        "email": "selin.kaya@acmecloud.example",
        "full_name": "Selin Kaya",
        "company": "Acme Cloud",
        "title": "VP of Revenue Operations",
        "lead_score": 82,
        "enroll_sequence": True,
        "pending_steps": 4,
        "attributes": {"crm": "Salesforce", "region": "EMEA"},
    }

    print("\n2. Initial enriched-lead webhook (Idempotency-Key: evt-001):")
    r1 = client.post(
        "/webhooks/enriched-lead",
        json=lead_payload,
        headers={"Idempotency-Key": "evt-001"},
    )
    print("  ", r1.json()["status"], "version=", r1.json()["contact"]["version"])

    print("\n3. Duplicate webhook replay (same Idempotency-Key: evt-001):")
    r2 = client.post(
        "/webhooks/enriched-lead",
        json=lead_payload,
        headers={"Idempotency-Key": "evt-001"},
    )
    print("  ", r2.json()["status"], "version=", r2.json()["contact"]["version"])

    print("\n4. Versioned enrichment update (Idempotency-Key: evt-002):")
    r3 = client.post(
        "/webhooks/enriched-lead",
        json={
            "email": "selin.kaya@acmecloud.example",
            "lead_score": 94,
            "attributes": {"funding_stage": "Series C"},
        },
        headers={"Idempotency-Key": "evt-002"},
    )
    print("  ", r3.json()["status"], "version=", r3.json()["contact"]["version"])

    print("\n5. Inbound reply event halting active sequence (Idempotency-Key: reply-001):")
    r4 = client.post(
        "/webhooks/reply-event",
        json={
            "email": "selin.kaya@acmecloud.example",
            "channel": "email",
            "reply_snippet": "Happy to chat next Tuesday at 2pm.",
        },
        headers={"Idempotency-Key": "reply-001"},
    )
    contact_after_reply = r4.json()["contact"]
    print(
        "  ",
        r4.json()["status"],
        "sequence_state=",
        contact_after_reply["sequence_state"],
        "pending_steps=",
        contact_after_reply["pending_steps"],
        "version=",
        contact_after_reply["version"],
    )

    print("\n6. Permanent failure -> DLQ capture & replay:")
    r_fail = client.post(
        "/webhooks/enriched-lead",
        json={
            "email": "emre.yilmaz@finpulse.example",
            "full_name": "Emre Yilmaz",
            "company": "FinPulse",
            "lead_score": 76,
            "simulate_permanent_error": True,
        },
        headers={"Idempotency-Key": "evt-dlq-001"},
    )
    dlq_id = r_fail.json()["dlq_item_id"]
    print("   Captured in DLQ:", r_fail.json()["status"], "dlq_item_id=", dlq_id)

    dlq_items = client.get("/dlq").json()
    print("   DLQ length:", len(dlq_items))

    r_replay = client.post(f"/dlq/{dlq_id}/replay")
    print(
        "   Replayed DLQ item:",
        r_replay.json()["status"],
        "contact=",
        r_replay.json()["contact"]["email"],
    )

    print("\n7. Golden Record lookup for selin.kaya@acmecloud.example:")
    print("  ", client.get("/crm/contacts/selin.kaya@acmecloud.example").json())


if __name__ == "__main__":
    main()
