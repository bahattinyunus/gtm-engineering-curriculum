"""Lab 2: Waterfall Enrichment Engine & Entity Resolution."""

from .models import (
    EnrichmentResult,
    LeadInput,
    ProviderResponse,
    VerificationStatus,
    WaterfallTrace,
)
from .entity_resolution import (
    GoldenCompanyRecord,
    canonicalize_domain,
    jaro_winkler_similarity,
    resolve_company_identity,
)
from .rate_limiter import CircuitBreaker, CircuitState, TokenBucketRateLimiter
from .cache import CacheBackend, RedisCacheAdapter, TTLCache
from .verifier import EmailVerifier, HygieneEmailVerifier
from .providers import (
    EnrichmentProvider,
    HttpJsonProvider,
    Tier1DirectoryProvider,
    Tier2PatternProvider,
    Tier3DataBrokerProvider,
    Tier4PremiumProvider,
)
from .engine import BatchTelemetry, WaterfallEnrichmentEngine

__all__ = [
    "LeadInput",
    "EnrichmentResult",
    "ProviderResponse",
    "WaterfallTrace",
    "VerificationStatus",
    "GoldenCompanyRecord",
    "canonicalize_domain",
    "jaro_winkler_similarity",
    "resolve_company_identity",
    "CircuitBreaker",
    "CircuitState",
    "TokenBucketRateLimiter",
    "CacheBackend",
    "RedisCacheAdapter",
    "TTLCache",
    "EmailVerifier",
    "HygieneEmailVerifier",
    "EnrichmentProvider",
    "HttpJsonProvider",
    "Tier1DirectoryProvider",
    "Tier2PatternProvider",
    "Tier3DataBrokerProvider",
    "Tier4PremiumProvider",
    "BatchTelemetry",
    "WaterfallEnrichmentEngine",
]
