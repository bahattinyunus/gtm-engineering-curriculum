"""Comprehensive offline pytest suite for Lab 1: Intent Signal Scraper."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.cdc import ContentHashStore, compute_content_hash, normalize_dom_text
from src.extractor import (
    IntentExtractor,
    StaticHtmlFetcher,
    apply_exponential_decay,
    classify_severity,
)
from src.models import IntentSignalEvent, SignalSeverity, TargetCompany
from src.pipeline import IntentSignalPipeline
from src.publisher import InMemoryStreamPublisher, RedisStreamPublisher


HIGH_INTENT_HTML = """
<html>
  <head>
    <script src="https://cdn.segment.com/analytics.js/v1/abc/analytics.min.js"></script>
    <style>.hidden { display: none; }</style>
  </head>
  <body>
    <h1>Careers at HyperScale</h1>
    <div class="job-posting">
      <h2 class="job-title">Senior Data Engineer</h2>
      <span class="department">Data</span>
      <span class="location">Remote</span>
      <p>Lead Snowflake migration and SOC2 compliance automation.</p>
      <a href="/jobs/data-eng">Apply</a>
    </div>
    <div class="job-posting">
      <h2 class="job-title">RevOps Lead</h2>
      <span class="department">GTM</span>
      <p>Manage Salesforce and Kubernetes billing integration.</p>
      <a href="/jobs/revops">Apply</a>
    </div>
  </body>
</html>
"""

LOW_INTENT_HTML = """
<html>
  <body>
    <h1>Careers at Cafe</h1>
    <div class="job-card">
      <h3>Pastry Chef</h3>
      <p>Bake croissants every morning.</p>
    </div>
  </body>
</html>
"""


def _make_company(company_id: str = "c1", url: str = "https://careers.hyperscale.io") -> TargetCompany:
    return TargetCompany(
        company_id=company_id,
        name="HyperScale",
        domain="hyperscale.io",
        careers_url=url,
    )


def test_dom_normalization_ignores_scripts_and_whitespace() -> None:
    html_a = "<html><head><script>var ts=123;</script></head><body><h1>  Hello   World </h1></body></html>"
    html_b = "<html><head><script>var ts=999;</script><style>h1{color:red}</style></head><body><h1>Hello World</h1></body></html>"
    assert normalize_dom_text(html_a) == "hello world"
    assert compute_content_hash(html_a) == compute_content_hash(html_b)


def test_content_hash_store_json_persistence(tmp_path: Path) -> None:
    store_file = tmp_path / "cdc_hashes.json"
    store = ContentHashStore(storage_path=store_file)
    changed, digest = store.has_changed("c1:url", HIGH_INTENT_HTML)
    assert changed is True
    store.commit("c1:url", digest)

    # Reload from disk and verify unchanged
    reloaded = ContentHashStore(storage_path=store_file)
    changed_again, digest_again = reloaded.has_changed("c1:url", HIGH_INTENT_HTML)
    assert changed_again is False
    assert digest_again == digest


def test_extractor_detects_jobs_tech_and_high_intent_score() -> None:
    extractor = IntentExtractor(min_score_threshold=15.0)
    company = _make_company()
    digest = compute_content_hash(HIGH_INTENT_HTML)

    event = extractor.extract_event(company=company, html=HIGH_INTENT_HTML, content_hash=digest)
    assert event is not None
    assert len(event.job_postings) == 2
    assert "SOC2" in event.matched_keywords
    assert "Data Engineer" in event.matched_keywords
    assert "RevOps" in event.matched_keywords
    assert "Salesforce" in event.matched_keywords
    assert "Migration" in event.matched_keywords
    assert any(t.technology == "Segment" for t in event.tech_indicators)
    assert event.raw_score >= 75.0
    assert event.severity == SignalSeverity.CRITICAL


def test_extractor_filters_below_threshold() -> None:
    extractor = IntentExtractor(min_score_threshold=15.0)
    company = _make_company("c_low", "https://careers.cafe.example")
    digest = compute_content_hash(LOW_INTENT_HTML)

    event = extractor.extract_event(company=company, html=LOW_INTENT_HTML, content_hash=digest)
    assert event is None


def test_exponential_time_decay_and_severity() -> None:
    assert apply_exponential_decay(100.0, age_days=0.0, half_life_days=14.0) == 100.0
    assert apply_exponential_decay(100.0, age_days=14.0, half_life_days=14.0) == 50.0
    assert apply_exponential_decay(100.0, age_days=28.0, half_life_days=14.0) == 25.0
    assert classify_severity(80.0) == SignalSeverity.CRITICAL
    assert classify_severity(50.0) == SignalSeverity.HIGH
    assert classify_severity(25.0) == SignalSeverity.MEDIUM
    assert classify_severity(10.0) == SignalSeverity.LOW


def test_idempotency_key_is_deterministic_across_timestamps() -> None:
    digest = compute_content_hash(HIGH_INTENT_HTML)
    ev1 = IntentSignalEvent(
        company_id="c1",
        company_name="HyperScale",
        domain="hyperscale.io",
        source_url="https://careers.hyperscale.io",
        content_hash=digest,
        detected_at=datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
        raw_score=80.0,
        decayed_score=80.0,
        severity=SignalSeverity.CRITICAL,
    )
    ev2 = IntentSignalEvent(
        company_id="C1",
        company_name="HyperScale",
        domain="HYPERSCALE.IO",
        source_url="https://careers.hyperscale.io",
        content_hash=digest,
        detected_at=datetime(2026, 1, 2, 15, 30, tzinfo=timezone.utc),
        raw_score=80.0,
        decayed_score=75.0,
        severity=SignalSeverity.CRITICAL,
    )
    assert ev1.idempotency_key == ev2.idempotency_key
    assert len(ev1.idempotency_key) == 64


def test_async_pipeline_cdc_deduplication_and_delta_emission() -> None:
    async def _run() -> None:
        company_high = _make_company("c_high", "https://careers.hyperscale.io")
        company_low = _make_company("c_low", "https://careers.cafe.example")

        fetcher = StaticHtmlFetcher(
            {
                company_high.careers_url: HIGH_INTENT_HTML,
                company_low.careers_url: LOW_INTENT_HTML,
            }
        )
        hash_store = ContentHashStore()
        extractor = IntentExtractor(min_score_threshold=15.0)
        publisher = InMemoryStreamPublisher()
        pipeline = IntentSignalPipeline(
            fetcher=fetcher,
            hash_store=hash_store,
            extractor=extractor,
            publisher=publisher,
            max_concurrency=2,
        )

        # First run: 1 high-intent emitted, 1 low-intent skipped
        t1 = await pipeline.run([company_high, company_low])
        assert t1.events_emitted == 1
        assert t1.below_threshold_skipped == 1
        assert t1.unchanged_skipped == 0
        assert len(publisher.events) == 1

        # Second run with identical HTML: 0 events emitted (both unchanged)
        t2 = await pipeline.run([company_high, company_low])
        assert t2.events_emitted == 0
        assert t2.unchanged_skipped == 2
        assert len(publisher.events) == 1

        # Third run after page changes: 1 new delta event emitted
        updated_html = HIGH_INTENT_HTML.replace("RevOps Lead", "VP of RevOps & GTM Engineering")
        fetcher.set_page(company_high.careers_url, updated_html)
        t3 = await pipeline.run([company_high, company_low])
        assert t3.events_emitted == 1
        assert t3.unchanged_skipped == 1
        assert len(publisher.events) == 2

    asyncio.run(_run())


def test_redis_stream_publisher_with_fake_client() -> None:
    class FakeRedisClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, str], int, bool]] = []

        async def xadd(
            self,
            name: str,
            fields: dict[str, str],
            maxlen: int = 10000,
            approximate: bool = True,
        ) -> str:
            self.calls.append((name, fields, maxlen, approximate))
            return "1700000000000-0"

    async def _run() -> None:
        fake = FakeRedisClient()
        pub = RedisStreamPublisher(stream_name="gtm:test", client=fake)
        ev = IntentSignalEvent(
            company_id="c1",
            company_name="HyperScale",
            domain="hyperscale.io",
            source_url="https://careers.hyperscale.io",
            content_hash=compute_content_hash(HIGH_INTENT_HTML),
            raw_score=85.0,
            decayed_score=85.0,
            severity=SignalSeverity.CRITICAL,
        )
        msg_id = await pub.publish(ev)
        assert msg_id == "1700000000000-0"
        assert len(fake.calls) == 1
        stream_name, payload, _, _ = fake.calls[0]
        assert stream_name == "gtm:test"
        assert payload["idempotency_key"] == ev.idempotency_key

    asyncio.run(_run())
