"""Lab 1: Intent Signal Scraper & CDC Pipeline."""

from .models import (
    IntentSignalEvent,
    JobPosting,
    SignalSeverity,
    TargetCompany,
    TechStackIndicator,
)
from .cdc import ContentHashStore, normalize_dom_text, compute_content_hash
from .extractor import (
    IntentExtractor,
    PageFetcher,
    PlaywrightPageFetcher,
    StaticHtmlFetcher,
    apply_exponential_decay,
)
from .publisher import EventPublisher, InMemoryStreamPublisher, RedisStreamPublisher
from .pipeline import IntentSignalPipeline, PipelineRunTelemetry

__all__ = [
    "TargetCompany",
    "JobPosting",
    "TechStackIndicator",
    "IntentSignalEvent",
    "SignalSeverity",
    "ContentHashStore",
    "normalize_dom_text",
    "compute_content_hash",
    "IntentExtractor",
    "PageFetcher",
    "PlaywrightPageFetcher",
    "StaticHtmlFetcher",
    "apply_exponential_decay",
    "EventPublisher",
    "InMemoryStreamPublisher",
    "RedisStreamPublisher",
    "IntentSignalPipeline",
    "PipelineRunTelemetry",
]
