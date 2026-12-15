"""Tiered enrichment providers ordered by unit cost plus an httpx-based REST provider."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any

import httpx

from .models import LeadInput, ProviderResponse


class EnrichmentProvider(ABC):
    """Abstract base class for waterfall enrichment providers."""

    name: str
    unit_cost_usd: float

    @abstractmethod
    async def enrich(self, lead: LeadInput, canonical_domain: str) -> ProviderResponse:
        """Attempt to enrich `lead` using `canonical_domain`."""


class Tier1DirectoryProvider(EnrichmentProvider):
    """Tier 1 ($0.001/call): Low-cost open directory / cached firmographic lookup."""

    name = "tier1_directory"
    unit_cost_usd = 0.001

    def __init__(self, directory: dict[str, dict[str, Any]] | None = None) -> None:
        self._directory = directory or {
            "ada.lovelace@acme.io": {
                "email": "ada.lovelace@acme.io",
                "title": "VP of Engineering",
                "company_size": 450,
                "confidence": 0.94,
            },
            "grace.hopper@novafin.com": {
                "email": "grace.hopper@novafin.com",
                "title": "Chief Technology Officer",
                "company_size": 1200,
                "confidence": 0.92,
            },
        }

    async def enrich(self, lead: LeadInput, canonical_domain: str) -> ProviderResponse:
        start = time.perf_counter()
        key = f"{lead.first_name.strip().lower()}.{lead.last_name.strip().lower()}@{canonical_domain}"
        record = self._directory.get(key)
        latency = round((time.perf_counter() - start) * 1000.0, 3)

        if record is None:
            return ProviderResponse(
                provider_name=self.name,
                found=False,
                unit_cost_usd=self.unit_cost_usd,
                latency_ms=latency,
            )

        return ProviderResponse(
            provider_name=self.name,
            found=True,
            email=record.get("email"),
            phone=record.get("phone"),
            title=record.get("title") or lead.title,
            company_size=record.get("company_size"),
            confidence=float(record.get("confidence", 0.9)),
            unit_cost_usd=self.unit_cost_usd,
            latency_ms=latency,
        )


class Tier2PatternProvider(EnrichmentProvider):
    """Tier 2 ($0.005/call): Domain email-pattern inference for known corporate domains."""

    name = "tier2_pattern"
    unit_cost_usd = 0.005

    def __init__(self, domain_patterns: dict[str, str] | None = None) -> None:
        self._patterns = domain_patterns or {
            "cloudscale.dev": "{first}.{last}@{domain}",
            "datapulse.ai": "{f}{last}@{domain}",
        }

    async def enrich(self, lead: LeadInput, canonical_domain: str) -> ProviderResponse:
        start = time.perf_counter()
        pattern = self._patterns.get(canonical_domain)
        latency = round((time.perf_counter() - start) * 1000.0, 3)

        if pattern is None:
            return ProviderResponse(
                provider_name=self.name,
                found=False,
                unit_cost_usd=self.unit_cost_usd,
                latency_ms=latency,
            )

        first = lead.first_name.strip().lower()
        last = lead.last_name.strip().lower()
        email = pattern.format(first=first, last=last, f=first[0], domain=canonical_domain)

        return ProviderResponse(
            provider_name=self.name,
            found=True,
            email=email,
            title=lead.title or "Revenue Operations Manager",
            confidence=0.86,
            unit_cost_usd=self.unit_cost_usd,
            latency_ms=latency,
        )


class Tier3DataBrokerProvider(EnrichmentProvider):
    """Tier 3 ($0.015/call): Mid-tier commercial B2B contact broker."""

    name = "tier3_data_broker"
    unit_cost_usd = 0.015

    def __init__(self, records: dict[str, dict[str, Any]] | None = None) -> None:
        self._records = records or {
            "linus.torvalds@kernelcorp.io": {
                "email": "linus.torvalds@kernelcorp.io",
                "phone": "+1-415-555-0142",
                "title": "Principal Systems Architect",
                "company_size": 850,
                "confidence": 0.91,
            },
            "margaret.hamilton@apollo-sys.com": {
                "email": "margaret.hamilton@apollo-sys.com",
                "phone": "+1-617-555-0199",
                "title": "Director of Software Engineering",
                "company_size": 620,
                "confidence": 0.89,
            },
        }

    async def enrich(self, lead: LeadInput, canonical_domain: str) -> ProviderResponse:
        start = time.perf_counter()
        key = f"{lead.first_name.strip().lower()}.{lead.last_name.strip().lower()}@{canonical_domain}"
        record = self._records.get(key)
        latency = round((time.perf_counter() - start) * 1000.0, 3)

        if record is None:
            return ProviderResponse(
                provider_name=self.name,
                found=False,
                unit_cost_usd=self.unit_cost_usd,
                latency_ms=latency,
            )

        return ProviderResponse(
            provider_name=self.name,
            found=True,
            email=record.get("email"),
            phone=record.get("phone"),
            title=record.get("title") or lead.title,
            company_size=record.get("company_size"),
            confidence=float(record.get("confidence", 0.88)),
            unit_cost_usd=self.unit_cost_usd,
            latency_ms=latency,
        )


class Tier4PremiumProvider(EnrichmentProvider):
    """Tier 4 ($0.050/call): Premium human-verified / direct-dial enrichment API."""

    name = "tier4_premium"
    unit_cost_usd = 0.050

    def __init__(self, records: dict[str, dict[str, Any]] | None = None) -> None:
        self._records = records or {
            "satoshi.nakamoto@stealthlabs.xyz": {
                "email": "satoshi@stealthlabs.xyz",
                "phone": "+1-212-555-0100",
                "title": "Founder & Chief Architect",
                "company_size": 45,
                "confidence": 0.97,
            },
        }

    async def enrich(self, lead: LeadInput, canonical_domain: str) -> ProviderResponse:
        start = time.perf_counter()
        key = f"{lead.first_name.strip().lower()}.{lead.last_name.strip().lower()}@{canonical_domain}"
        record = self._records.get(key)
        latency = round((time.perf_counter() - start) * 1000.0, 3)

        if record is None:
            return ProviderResponse(
                provider_name=self.name,
                found=False,
                unit_cost_usd=self.unit_cost_usd,
                latency_ms=latency,
            )

        return ProviderResponse(
            provider_name=self.name,
            found=True,
            email=record.get("email"),
            phone=record.get("phone"),
            title=record.get("title") or lead.title,
            company_size=record.get("company_size"),
            confidence=float(record.get("confidence", 0.96)),
            unit_cost_usd=self.unit_cost_usd,
            latency_ms=latency,
        )


class HttpJsonProvider(EnrichmentProvider):
    """Production REST API enrichment provider powered by `httpx.AsyncClient`."""

    def __init__(
        self,
        name: str,
        endpoint_url: str,
        unit_cost_usd: float,
        api_key: str | None = None,
        timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name
        self.endpoint_url = endpoint_url
        self.unit_cost_usd = unit_cost_usd
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    async def enrich(self, lead: LeadInput, canonical_domain: str) -> ProviderResponse:
        start = time.perf_counter()
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "first_name": lead.first_name,
            "last_name": lead.last_name,
            "domain": canonical_domain,
            "company_name": lead.company_name,
        }

        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self._transport,
        ) as client:
            response = await client.post(self.endpoint_url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        latency = round((time.perf_counter() - start) * 1000.0, 3)
        found = bool(data.get("found", data.get("email") is not None))
        return ProviderResponse(
            provider_name=self.name,
            found=found,
            email=data.get("email"),
            phone=data.get("phone"),
            title=data.get("title") or lead.title,
            company_size=data.get("company_size"),
            confidence=float(data.get("confidence", 0.9 if found else 0.0)),
            unit_cost_usd=self.unit_cost_usd,
            latency_ms=latency,
            raw_metadata=data,
        )
