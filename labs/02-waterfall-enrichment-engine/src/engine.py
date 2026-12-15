"""Async Waterfall Enrichment Engine with caching, circuit breakers, rate limiting, and cost telemetry."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from .cache import CacheBackend, TTLCache
from .entity_resolution import canonicalize_domain
from .models import (
    EnrichmentResult,
    LeadInput,
    VerificationStatus,
    WaterfallTrace,
)
from .providers import EnrichmentProvider
from .rate_limiter import CircuitBreaker, TokenBucketRateLimiter
from .verifier import EmailVerifier, HygieneEmailVerifier


@dataclass
class BatchTelemetry:
    """Aggregated cost, hit-rate, and latency telemetry for a batch of enriched leads."""

    total_leads: int = 0
    enriched_count: int = 0
    cache_hits: int = 0
    total_cost_usd: float = 0.0
    baseline_single_provider_cost_usd: float = 0.0
    savings_usd: float = 0.0
    savings_pct: float = 0.0
    avg_latency_ms: float = 0.0
    provider_wins: dict[str, int] = field(default_factory=dict)
    results: list[EnrichmentResult] = field(default_factory=list)


class WaterfallEnrichmentEngine:
    """Cost-optimized waterfall enrichment orchestrator.

    Executes providers in ascending `unit_cost_usd` order and short-circuits as soon as
    a provider returns a verified email meeting `confidence_threshold`.
    """

    def __init__(
        self,
        providers: list[EnrichmentProvider],
        cache: CacheBackend | None = None,
        verifier: EmailVerifier | None = None,
        confidence_threshold: float = 0.80,
        max_budget_per_lead_usd: float = 0.10,
        circuit_breakers: dict[str, CircuitBreaker] | None = None,
        rate_limiters: dict[str, TokenBucketRateLimiter] | None = None,
        cache_ttl_seconds: float = 3600.0,
    ) -> None:
        if not providers:
            raise ValueError("At least one enrichment provider is required")
        # Always sort providers by unit_cost_usd ascending to guarantee cost-optimal waterfall
        self.providers = sorted(providers, key=lambda p: p.unit_cost_usd)
        self.cache: CacheBackend = cache if cache is not None else TTLCache(default_ttl_seconds=cache_ttl_seconds)
        self.verifier: EmailVerifier = verifier if verifier is not None else HygieneEmailVerifier()
        self.confidence_threshold = confidence_threshold
        self.max_budget_per_lead_usd = max_budget_per_lead_usd
        self.cache_ttl_seconds = cache_ttl_seconds
        self.circuit_breakers: dict[str, CircuitBreaker] = (
            dict(circuit_breakers)
            if circuit_breakers is not None
            else {p.name: CircuitBreaker(failure_threshold=3, recovery_timeout_seconds=30.0) for p in self.providers}
        )
        self.rate_limiters: dict[str, TokenBucketRateLimiter] = (
            dict(rate_limiters) if rate_limiters is not None else {}
        )

    @staticmethod
    def build_cache_key(lead: LeadInput, canonical_domain: str) -> str:
        return (
            f"{lead.first_name.strip().lower()}:"
            f"{lead.last_name.strip().lower()}:"
            f"{canonical_domain}"
        )

    async def enrich_lead(self, lead: LeadInput) -> EnrichmentResult:
        """Enrich a single lead through cache -> cost-ordered providers -> email verification."""
        start = time.perf_counter()
        canonical_domain = canonicalize_domain(lead.company_domain)
        full_name = f"{lead.first_name.strip()} {lead.last_name.strip()}"
        cache_key = self.build_cache_key(lead, canonical_domain)

        # 1. Cache lookup ($0 cost)
        cached = await self.cache.get(cache_key)
        if cached is not None:
            latency = round((time.perf_counter() - start) * 1000.0, 3)
            return EnrichmentResult(
                lead_id=lead.lead_id,
                canonical_domain=canonical_domain,
                full_name=full_name,
                email=cached.get("email"),
                phone=cached.get("phone"),
                title=cached.get("title"),
                company_size=cached.get("company_size"),
                confidence=float(cached.get("confidence", 0.0)),
                verification_status=VerificationStatus(
                    cached.get("verification_status", VerificationStatus.UNVERIFIED.value)
                ),
                winning_provider=cached.get("winning_provider"),
                cache_hit=True,
                total_cost_usd=0.0,
                total_latency_ms=latency,
                trace=[
                    WaterfallTrace(
                        provider_name="cache",
                        status="hit",
                        unit_cost_usd=0.0,
                        latency_ms=latency,
                        confidence=float(cached.get("confidence", 0.0)),
                    )
                ],
            )

        # 2. Cost-ordered waterfall execution
        trace: list[WaterfallTrace] = []
        total_cost = 0.0

        for provider in self.providers:
            breaker = self.circuit_breakers.setdefault(provider.name, CircuitBreaker())
            if not breaker.allow_request():
                trace.append(
                    WaterfallTrace(
                        provider_name=provider.name,
                        status="circuit_open",
                        detail="Skipped because circuit breaker is OPEN",
                    )
                )
                continue

            if round(total_cost + provider.unit_cost_usd, 6) > self.max_budget_per_lead_usd:
                trace.append(
                    WaterfallTrace(
                        provider_name=provider.name,
                        status="budget_exceeded",
                        detail=f"Would exceed max_budget_per_lead_usd={self.max_budget_per_lead_usd}",
                    )
                )
                continue

            limiter = self.rate_limiters.get(provider.name)
            if limiter is not None:
                await limiter.acquire()

            try:
                resp = await provider.enrich(lead, canonical_domain)
                breaker.record_success()
            except Exception as exc:  # noqa: BLE001
                breaker.record_failure()
                trace.append(
                    WaterfallTrace(
                        provider_name=provider.name,
                        status="error",
                        detail=str(exc),
                    )
                )
                continue

            total_cost = round(total_cost + resp.unit_cost_usd, 6)

            if not resp.found or not resp.email:
                trace.append(
                    WaterfallTrace(
                        provider_name=provider.name,
                        status="miss",
                        unit_cost_usd=resp.unit_cost_usd,
                        latency_ms=resp.latency_ms,
                    )
                )
                continue

            if resp.confidence < self.confidence_threshold:
                trace.append(
                    WaterfallTrace(
                        provider_name=provider.name,
                        status="low_confidence",
                        unit_cost_usd=resp.unit_cost_usd,
                        latency_ms=resp.latency_ms,
                        confidence=resp.confidence,
                        detail=f"Confidence {resp.confidence:.2f} < {self.confidence_threshold:.2f}",
                    )
                )
                continue

            verification = await self.verifier.verify(resp.email)
            if verification != VerificationStatus.VALID:
                trace.append(
                    WaterfallTrace(
                        provider_name=provider.name,
                        status="verification_failed",
                        unit_cost_usd=resp.unit_cost_usd,
                        latency_ms=resp.latency_ms,
                        confidence=resp.confidence,
                        detail=f"Email verification returned {verification.value}",
                    )
                )
                continue

            # Hit! Short-circuit waterfall and populate cache.
            trace.append(
                WaterfallTrace(
                    provider_name=provider.name,
                    status="hit",
                    unit_cost_usd=resp.unit_cost_usd,
                    latency_ms=resp.latency_ms,
                    confidence=resp.confidence,
                )
            )
            total_latency = round((time.perf_counter() - start) * 1000.0, 3)

            await self.cache.set(
                cache_key,
                {
                    "email": resp.email,
                    "phone": resp.phone,
                    "title": resp.title,
                    "company_size": resp.company_size,
                    "confidence": resp.confidence,
                    "verification_status": verification.value,
                    "winning_provider": provider.name,
                },
                ttl_seconds=self.cache_ttl_seconds,
            )

            return EnrichmentResult(
                lead_id=lead.lead_id,
                canonical_domain=canonical_domain,
                full_name=full_name,
                email=resp.email,
                phone=resp.phone,
                title=resp.title,
                company_size=resp.company_size,
                confidence=resp.confidence,
                verification_status=verification,
                winning_provider=provider.name,
                cache_hit=False,
                total_cost_usd=total_cost,
                total_latency_ms=total_latency,
                trace=trace,
            )

        # Exhausted all providers without a valid hit
        total_latency = round((time.perf_counter() - start) * 1000.0, 3)
        return EnrichmentResult(
            lead_id=lead.lead_id,
            canonical_domain=canonical_domain,
            full_name=full_name,
            email=None,
            verification_status=VerificationStatus.UNVERIFIED,
            winning_provider=None,
            cache_hit=False,
            total_cost_usd=total_cost,
            total_latency_ms=total_latency,
            trace=trace,
        )

    async def enrich_batch(
        self,
        leads: list[LeadInput],
        max_concurrency: int = 10,
        baseline_unit_cost_usd: float | None = None,
    ) -> BatchTelemetry:
        """Enrich a batch of leads concurrently and compute cost savings vs a single-provider baseline."""
        semaphore = asyncio.Semaphore(max(1, max_concurrency))

        async def _worker(lead: LeadInput) -> EnrichmentResult:
            async with semaphore:
                return await self.enrich_lead(lead)

        results = list(await asyncio.gather(*(_worker(lead) for lead in leads)))

        # Default baseline is the most expensive (premium) provider cost per lead
        baseline_unit = (
            baseline_unit_cost_usd
            if baseline_unit_cost_usd is not None
            else max(p.unit_cost_usd for p in self.providers)
        )

        total_cost = round(sum(r.total_cost_usd for r in results), 6)
        baseline_total = round(baseline_unit * len(results), 6)
        savings = round(max(0.0, baseline_total - total_cost), 6)
        savings_pct = round((savings / baseline_total) * 100.0, 2) if baseline_total > 0 else 0.0
        avg_latency = (
            round(sum(r.total_latency_ms for r in results) / len(results), 3) if results else 0.0
        )

        provider_wins: dict[str, int] = {}
        for res in results:
            key = "cache" if res.cache_hit else (res.winning_provider or "unmatched")
            provider_wins[key] = provider_wins.get(key, 0) + 1

        return BatchTelemetry(
            total_leads=len(results),
            enriched_count=sum(1 for r in results if r.email is not None),
            cache_hits=sum(1 for r in results if r.cache_hit),
            total_cost_usd=total_cost,
            baseline_single_provider_cost_usd=baseline_total,
            savings_usd=savings,
            savings_pct=savings_pct,
            avg_latency_ms=avg_latency,
            provider_wins=provider_wins,
            results=results,
        )
