"""Comprehensive offline pytest suite for Lab 2: Waterfall Enrichment Engine."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.cache import TTLCache
from src.engine import WaterfallEnrichmentEngine
from src.entity_resolution import (
    GoldenCompanyRecord,
    canonicalize_domain,
    jaro_winkler_similarity,
    resolve_company_identity,
)
from src.models import LeadInput, ProviderResponse, VerificationStatus
from src.providers import (
    EnrichmentProvider,
    HttpJsonProvider,
    Tier1DirectoryProvider,
    Tier2PatternProvider,
    Tier3DataBrokerProvider,
    Tier4PremiumProvider,
)
from src.rate_limiter import CircuitBreaker, CircuitState, TokenBucketRateLimiter
from src.verifier import HygieneEmailVerifier


class FakeClock:
    """Deterministic monotonic clock for TTL cache and circuit breaker tests."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FailingProvider(EnrichmentProvider):
    """Test helper provider that always raises a runtime error."""

    def __init__(self, name: str = "failing_tier", unit_cost_usd: float = 0.002) -> None:
        self.name = name
        self.unit_cost_usd = unit_cost_usd
        self.calls = 0

    async def enrich(self, lead: LeadInput, canonical_domain: str) -> ProviderResponse:
        self.calls += 1
        raise RuntimeError("Upstream 503 Service Unavailable")


def test_domain_canonicalization() -> None:
    assert canonicalize_domain("https://www.Acme.io/about?ref=nav") == "acme.io"
    assert canonicalize_domain("HTTP://WWW.Sub.Example.COM:443/team") == "sub.example.com"
    assert canonicalize_domain("  acme.io/  ") == "acme.io"
    assert canonicalize_domain("") == ""


def test_jaro_winkler_and_golden_record_resolution() -> None:
    assert jaro_winkler_similarity("acme", "acme") == 1.0
    assert jaro_winkler_similarity("martha", "marhta") > 0.94
    assert jaro_winkler_similarity("acme", "zzzz") == 0.0

    golden_records = [
        GoldenCompanyRecord(
            golden_id="GR-1",
            canonical_name="Acme Cloud Inc.",
            canonical_domain="acme.io",
            aliases=["AcmeCloud"],
        ),
        GoldenCompanyRecord(
            golden_id="GR-2",
            canonical_name="NovaFin Technologies LLC",
            canonical_domain="novafin.com",
        ),
    ]

    # Exact domain match
    rec, reason, score = resolve_company_identity(
        "Completely Different Label", "https://www.Acme.io/contact", golden_records
    )
    assert rec is not None and rec.golden_id == "GR-1"
    assert reason == "exact_domain"
    assert score == 1.0

    # Fuzzy name match when domain differs
    rec2, reason2, score2 = resolve_company_identity(
        "NovaFin Technologes Corp.", "novafin-eu.co", golden_records
    )
    assert rec2 is not None and rec2.golden_id == "GR-2"
    assert reason2 == "fuzzy_name"
    assert score2 >= 0.88


def test_email_hygiene_verifier() -> None:
    async def _run() -> None:
        verifier = HygieneEmailVerifier()
        assert await verifier.verify("ada.lovelace@acme.io") == VerificationStatus.VALID
        assert await verifier.verify("not-an-email") == VerificationStatus.INVALID_SYNTAX
        assert await verifier.verify("temp@mailinator.com") == VerificationStatus.DISPOSABLE
        assert await verifier.verify("info@acme.io") == VerificationStatus.ROLE_BASED

        # Pluggable MX/SMTP hook
        async def fake_smtp_reject(_email: str) -> bool:
            return False

        strict_verifier = HygieneEmailVerifier(mx_smtp_probe=fake_smtp_reject)
        assert await strict_verifier.verify("ada.lovelace@acme.io") == VerificationStatus.RISKY

    asyncio.run(_run())


def test_ttl_cache_expiry() -> None:
    async def _run() -> None:
        clock = FakeClock()
        cache = TTLCache(default_ttl_seconds=60.0, clock=clock)
        await cache.set("k1", {"email": "ada@acme.io"})
        assert await cache.get("k1") == {"email": "ada@acme.io"}

        clock.advance(61.0)
        assert await cache.get("k1") is None

    asyncio.run(_run())


def test_circuit_breaker_transitions() -> None:
    clock = FakeClock()
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout_seconds=15.0, clock=clock)

    assert cb.state == CircuitState.CLOSED
    assert cb.allow_request() is True

    cb.record_failure()
    assert cb.state == CircuitState.CLOSED
    cb.record_failure()
    assert cb.state == CircuitState.OPEN
    assert cb.allow_request() is False

    clock.advance(16.0)
    assert cb.state == CircuitState.HALF_OPEN
    assert cb.allow_request() is True

    cb.record_success()
    assert cb.state == CircuitState.CLOSED


def test_waterfall_short_circuits_on_tier1_hit_and_uses_cache() -> None:
    async def _run() -> None:
        engine = WaterfallEnrichmentEngine(
            providers=[
                Tier4PremiumProvider(),
                Tier3DataBrokerProvider(),
                Tier2PatternProvider(),
                Tier1DirectoryProvider(),
            ]
        )
        lead = LeadInput(
            lead_id="L1",
            first_name="Ada",
            last_name="Lovelace",
            company_name="Acme",
            company_domain="https://www.Acme.io/about",
        )

        res1 = await engine.enrich_lead(lead)
        assert res1.winning_provider == "tier1_directory"
        assert res1.email == "ada.lovelace@acme.io"
        assert res1.verification_status == VerificationStatus.VALID
        assert res1.total_cost_usd == 0.001
        assert len(res1.trace) == 1  # Short-circuited immediately

        # Second call hits TTL cache at $0.00
        res2 = await engine.enrich_lead(lead)
        assert res2.cache_hit is True
        assert res2.total_cost_usd == 0.0
        assert res2.email == "ada.lovelace@acme.io"

    asyncio.run(_run())


def test_waterfall_fallbacks_to_tier3_and_tier4_and_trips_circuit_breaker() -> None:
    async def _run() -> None:
        failing = FailingProvider(name="flaky_tier", unit_cost_usd=0.002)
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout_seconds=60.0)
        engine = WaterfallEnrichmentEngine(
            providers=[
                Tier1DirectoryProvider(),
                failing,
                Tier3DataBrokerProvider(),
                Tier4PremiumProvider(),
            ],
            circuit_breakers={"flaky_tier": cb},
        )

        lead_t3 = LeadInput(
            lead_id="L3",
            first_name="Linus",
            last_name="Torvalds",
            company_name="KernelCorp",
            company_domain="kernelcorp.io",
        )
        res_t3 = await engine.enrich_lead(lead_t3)
        assert res_t3.winning_provider == "tier3_data_broker"
        assert res_t3.email == "linus.torvalds@kernelcorp.io"
        assert failing.calls == 1

        lead_t4 = LeadInput(
            lead_id="L4",
            first_name="Satoshi",
            last_name="Nakamoto",
            company_name="StealthLabs",
            company_domain="stealthlabs.xyz",
        )
        res_t4 = await engine.enrich_lead(lead_t4)
        assert res_t4.winning_provider == "tier4_premium"
        assert res_t4.email == "satoshi@stealthlabs.xyz"
        assert failing.calls == 2
        assert cb.state == CircuitState.OPEN

        # Third lead should skip flaky_tier because circuit breaker is OPEN
        lead_miss = LeadInput(
            lead_id="L5",
            first_name="Unknown",
            last_name="Person",
            company_name="NoWhere",
            company_domain="nowhere.example",
        )
        res_miss = await engine.enrich_lead(lead_miss)
        assert failing.calls == 2  # Not called again!
        assert any(t.provider_name == "flaky_tier" and t.status == "circuit_open" for t in res_miss.trace)

    asyncio.run(_run())


def test_batch_cost_telemetry_and_http_json_provider_with_mock_transport() -> None:
    async def _run() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "found": True,
                    "email": "custom.user@partner.io",
                    "title": "Head of Growth",
                    "confidence": 0.93,
                },
            )

        http_provider = HttpJsonProvider(
            name="partner_rest_api",
            endpoint_url="https://api.partner.invalid/v1/enrich",
            unit_cost_usd=0.010,
            api_key="test-key",
            transport=httpx.MockTransport(handler),
        )
        limiter = TokenBucketRateLimiter(rate_per_second=100.0, capacity=10.0)
        engine = WaterfallEnrichmentEngine(
            providers=[Tier1DirectoryProvider(), http_provider, Tier4PremiumProvider()],
            rate_limiters={"partner_rest_api": limiter},
        )

        leads = [
            LeadInput(
                lead_id="B1",
                first_name="Ada",
                last_name="Lovelace",
                company_name="Acme",
                company_domain="acme.io",
            ),
            LeadInput(
                lead_id="B2",
                first_name="Custom",
                last_name="User",
                company_name="Partner",
                company_domain="partner.io",
            ),
        ]
        telemetry = await engine.enrich_batch(leads, max_concurrency=2)
        assert telemetry.total_leads == 2
        assert telemetry.enriched_count == 2
        assert telemetry.total_cost_usd < telemetry.baseline_single_provider_cost_usd
        assert telemetry.savings_pct > 75.0
        assert telemetry.provider_wins["tier1_directory"] == 1
        assert telemetry.provider_wins["partner_rest_api"] == 1

    asyncio.run(_run())
