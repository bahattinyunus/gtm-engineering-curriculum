"""Pydantic v2 domain models for the Waterfall Enrichment Engine."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class VerificationStatus(str, Enum):
    """Email deliverability & hygiene verification state."""

    VALID = "valid"
    INVALID_SYNTAX = "invalid_syntax"
    DISPOSABLE = "disposable"
    ROLE_BASED = "role_based"
    UNVERIFIED = "unverified"
    RISKY = "risky"


class LeadInput(BaseModel):
    """Raw inbound lead submitted to the waterfall enrichment engine."""

    lead_id: str = Field(..., min_length=1)
    first_name: str = Field(..., min_length=1)
    last_name: str = Field(..., min_length=1)
    company_name: str = Field(..., min_length=1)
    company_domain: str = Field(..., min_length=1)
    title: str | None = None
    linkedin_url: str | None = None
    email: str | None = None


class ProviderResponse(BaseModel):
    """Standardized response returned by a single enrichment provider."""

    provider_name: str
    found: bool
    email: str | None = None
    phone: str | None = None
    title: str | None = None
    company_size: int | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    unit_cost_usd: float = Field(default=0.0, ge=0.0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    error: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class WaterfallTrace(BaseModel):
    """Audit step recorded for each provider attempted during waterfall execution."""

    provider_name: str
    status: str  # "hit", "miss", "low_confidence", "verification_failed", "error", "circuit_open", "budget_exceeded"
    unit_cost_usd: float = 0.0
    latency_ms: float = 0.0
    confidence: float = 0.0
    detail: str | None = None


class EnrichmentResult(BaseModel):
    """Final enriched lead output with provenance, verification status, and cost trace."""

    lead_id: str
    canonical_domain: str
    full_name: str
    email: str | None = None
    phone: str | None = None
    title: str | None = None
    company_size: int | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    winning_provider: str | None = None
    cache_hit: bool = False
    total_cost_usd: float = Field(default=0.0, ge=0.0)
    total_latency_ms: float = Field(default=0.0, ge=0.0)
    trace: list[WaterfallTrace] = Field(default_factory=list)
    enriched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
