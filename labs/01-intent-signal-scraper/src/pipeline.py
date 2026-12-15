"""Async Intent Signal Pipeline tying Fetcher -> CDC -> Extractor -> Publisher together."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from .cdc import ContentHashStore
from .extractor import IntentExtractor, PageFetcher
from .models import IntentSignalEvent, TargetCompany
from .publisher import EventPublisher


@dataclass
class PipelineRunTelemetry:
    """Structured telemetry summary for a single pipeline execution."""

    total_targets: int = 0
    fetched: int = 0
    unchanged_skipped: int = 0
    below_threshold_skipped: int = 0
    events_emitted: int = 0
    errors: list[str] = field(default_factory=list)
    duration_ms: float = 0.0
    emitted_events: list[IntentSignalEvent] = field(default_factory=list)


class IntentSignalPipeline:
    """Concurrent CDC-aware scraping and intent signal emission pipeline."""

    def __init__(
        self,
        fetcher: PageFetcher,
        hash_store: ContentHashStore,
        extractor: IntentExtractor,
        publisher: EventPublisher,
        max_concurrency: int = 5,
    ) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be >= 1")
        self.fetcher = fetcher
        self.hash_store = hash_store
        self.extractor = extractor
        self.publisher = publisher
        self.max_concurrency = max_concurrency

    async def _process_company(
        self,
        company: TargetCompany,
        semaphore: asyncio.Semaphore,
        telemetry: PipelineRunTelemetry,
    ) -> None:
        resource_key = f"{company.company_id}:{company.careers_url}"
        async with semaphore:
            try:
                html = await self.fetcher.fetch(company.careers_url)
                telemetry.fetched += 1

                changed, content_hash = self.hash_store.has_changed(resource_key, html)
                if not changed:
                    telemetry.unchanged_skipped += 1
                    return

                event = self.extractor.extract_event(
                    company=company,
                    html=html,
                    content_hash=content_hash,
                )

                if event is not None:
                    await self.publisher.publish(event)
                    telemetry.events_emitted += 1
                    telemetry.emitted_events.append(event)
                else:
                    telemetry.below_threshold_skipped += 1

                # Commit hash only after successful extraction & publish
                self.hash_store.commit(resource_key, content_hash)
            except Exception as exc:  # noqa: BLE001
                telemetry.errors.append(f"{company.company_id}: {exc}")

    async def run(self, companies: list[TargetCompany]) -> PipelineRunTelemetry:
        """Process a batch of target companies concurrently with bounded semaphore."""
        start = time.perf_counter()
        telemetry = PipelineRunTelemetry(total_targets=len(companies))
        semaphore = asyncio.Semaphore(self.max_concurrency)

        await asyncio.gather(
            *(self._process_company(company, semaphore, telemetry) for company in companies)
        )

        telemetry.duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return telemetry
