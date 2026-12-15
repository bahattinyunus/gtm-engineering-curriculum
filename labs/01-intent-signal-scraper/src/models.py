"""Pydantic v2 domain models for the Intent Signal Scraper."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, computed_field


class SignalSeverity(str, Enum):
    """Severity tier derived from the weighted intent score."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class TargetCompany(BaseModel):
    """Target account whose public web footprint is monitored for buying signals."""

    company_id: str = Field(..., min_length=1, description="Unique account identifier")
    name: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    careers_url: str = Field(..., min_length=1)
    industry: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class JobPosting(BaseModel):
    """Structured job posting extracted from a company's career page."""

    title: str = Field(..., min_length=1)
    department: str | None = None
    location: str | None = None
    url: str | None = None
    snippet: str = ""
    matched_keywords: list[str] = Field(default_factory=list)


class TechStackIndicator(BaseModel):
    """Technology or compliance indicator detected in HTML/scripts/copy."""

    technology: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    evidence: str = ""
    weight: float = Field(default=10.0, ge=0.0)


class IntentSignalEvent(BaseModel):
    """Canonical event emitted to the downstream GTM event bus when intent is detected."""

    company_id: str = Field(..., min_length=1)
    company_name: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    source_url: str = Field(..., min_length=1)
    content_hash: str = Field(..., min_length=16)
    signal_type: str = Field(default="career_and_tech_intent")
    detected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_score: float = Field(..., ge=0.0)
    decayed_score: float = Field(..., ge=0.0)
    severity: SignalSeverity
    matched_keywords: list[str] = Field(default_factory=list)
    job_postings: list[JobPosting] = Field(default_factory=list)
    tech_indicators: list[TechStackIndicator] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def idempotency_key(self) -> str:
        """Deterministic SHA-256 idempotency key for downstream exactly-once processing.

        Two events for the same company, source URL, signal type, and normalized
        content hash always produce the exact same key regardless of timestamps.
        """
        canonical = "|".join(
            [
                self.company_id.strip().lower(),
                self.domain.strip().lower(),
                self.source_url.strip().lower(),
                self.signal_type.strip().lower(),
                self.content_hash.strip().lower(),
            ]
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_stream_payload(self) -> dict[str, str]:
        """Serialize event into a flat string map suitable for Redis Streams XADD."""
        return {
            "idempotency_key": self.idempotency_key,
            "company_id": self.company_id,
            "company_name": self.company_name,
            "domain": self.domain,
            "signal_type": self.signal_type,
            "severity": self.severity.value,
            "raw_score": f"{self.raw_score:.2f}",
            "decayed_score": f"{self.decayed_score:.2f}",
            "content_hash": self.content_hash,
            "detected_at": self.detected_at.isoformat(),
            "payload_json": self.model_dump_json(),
        }
