"""HTML career page & tech-stack intent extractor with exponential time decay
and pluggable page fetcher adapters (Playwright + offline static fetcher).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol, runtime_checkable

from bs4 import BeautifulSoup

from .models import (
    IntentSignalEvent,
    JobPosting,
    SignalSeverity,
    TargetCompany,
    TechStackIndicator,
)


@runtime_checkable
class PageFetcher(Protocol):
    """Protocol for fetching raw HTML from a target URL."""

    async def fetch(self, url: str) -> str:
        """Return the HTML content of `url`."""
        ...


class StaticHtmlFetcher:
    """In-memory HTML fetcher for deterministic tests and offline CLI demos."""

    def __init__(self, pages: dict[str, str]) -> None:
        self._pages: dict[str, str] = dict(pages)

    def set_page(self, url: str, html: str) -> None:
        """Update or add an HTML snapshot for a URL (useful for simulating CDC updates)."""
        self._pages[url] = html

    async def fetch(self, url: str) -> str:
        if url not in self._pages:
            raise KeyError(f"No static HTML registered for URL: {url}")
        return self._pages[url]


class PlaywrightPageFetcher:
    """Production headless Chromium fetcher using Playwright.

    Imports `playwright.async_api` lazily so tests and offline environments without
    Playwright browser binaries installed can still import this module cleanly.
    """

    def __init__(self, timeout_ms: int = 15_000, wait_until: str = "networkidle") -> None:
        self.timeout_ms = timeout_ms
        self.wait_until = wait_until

    async def fetch(self, url: str) -> str:
        try:
            from playwright.async_api import async_playwright  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install playwright && playwright install chromium`."
            ) from exc

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.goto(url, timeout=self.timeout_ms, wait_until=self.wait_until)
                return await page.content()
            finally:
                await browser.close()


@dataclass(frozen=True)
class KeywordRule:
    """Weighted intent keyword rule."""

    label: str
    pattern: re.Pattern[str]
    weight: float
    category: str


DEFAULT_KEYWORD_RULES: tuple[KeywordRule, ...] = (
    KeywordRule("SOC2", re.compile(r"\bsoc\s*2\b", re.IGNORECASE), 25.0, "compliance"),
    KeywordRule("ISO27001", re.compile(r"\biso\s*27001\b", re.IGNORECASE), 20.0, "compliance"),
    KeywordRule("Data Engineer", re.compile(r"\bdata\s+engineer(?:ing)?\b", re.IGNORECASE), 22.0, "hiring"),
    KeywordRule("RevOps", re.compile(r"\b(?:revops|revenue\s+operations)\b", re.IGNORECASE), 24.0, "hiring"),
    KeywordRule("GTM Engineer", re.compile(r"\bgtm\s+engineer(?:ing)?\b", re.IGNORECASE), 25.0, "hiring"),
    KeywordRule("Kubernetes", re.compile(r"\b(?:kubernetes|k8s)\b", re.IGNORECASE), 15.0, "infrastructure"),
    KeywordRule("Salesforce", re.compile(r"\bsalesforce\b", re.IGNORECASE), 18.0, "crm"),
    KeywordRule("HubSpot", re.compile(r"\bhubspot\b", re.IGNORECASE), 14.0, "crm"),
    KeywordRule("Snowflake", re.compile(r"\bsnowflake\b", re.IGNORECASE), 16.0, "data_stack"),
    KeywordRule("Migration", re.compile(r"\bmigrat(?:ion|ing|e)\b", re.IGNORECASE), 20.0, "project_trigger"),
    KeywordRule("Enterprise", re.compile(r"\benterprise\s+(?:sales|security|scale)\b", re.IGNORECASE), 12.0, "growth"),
)

TECH_SCRIPT_SIGNATURES: dict[str, tuple[str, str, float]] = {
    "segment.com": ("Segment", "cdp", 12.0),
    "hs-scripts.com": ("HubSpot Tracking", "marketing_automation", 10.0),
    "clearbit.com": ("Clearbit", "enrichment", 14.0),
    "marketo": ("Marketo", "marketing_automation", 12.0),
    "intercom": ("Intercom", "support_chat", 8.0),
    "datadog": ("Datadog", "observability", 10.0),
}


def apply_exponential_decay(
    raw_score: float,
    age_days: float,
    half_life_days: float = 14.0,
) -> float:
    """Apply exponential time decay: score * 0.5 ** (age_days / half_life_days).

    Signals lose half their intensity every `half_life_days` days so stale hiring
    posts do not trigger noisy outreach.
    """
    if raw_score <= 0.0:
        return 0.0
    if age_days <= 0.0:
        return round(raw_score, 4)
    if half_life_days <= 0.0:
        raise ValueError("half_life_days must be positive")
    decay_factor = math.pow(0.5, age_days / half_life_days)
    return round(raw_score * decay_factor, 4)


def classify_severity(score: float) -> SignalSeverity:
    """Map a numeric intent score to a discrete `SignalSeverity` tier."""
    if score >= 75.0:
        return SignalSeverity.CRITICAL
    if score >= 45.0:
        return SignalSeverity.HIGH
    if score >= 20.0:
        return SignalSeverity.MEDIUM
    return SignalSeverity.LOW


class IntentExtractor:
    """Extracts structured job postings, tech stack indicators, and weighted intent scores from HTML."""

    def __init__(
        self,
        rules: tuple[KeywordRule, ...] = DEFAULT_KEYWORD_RULES,
        half_life_days: float = 14.0,
        min_score_threshold: float = 15.0,
    ) -> None:
        self.rules = rules
        self.half_life_days = half_life_days
        self.min_score_threshold = min_score_threshold

    def extract_job_postings(self, soup: BeautifulSoup) -> list[JobPosting]:
        """Parse job cards from common career page HTML structures."""
        postings: list[JobPosting] = []
        candidates = soup.select(
            "[data-job], .job-posting, .job-card, .opening, li.position, article.role"
        )
        for node in candidates:
            title_el = node.select_one("h1, h2, h3, h4, .job-title, .title, a")
            title = title_el.get_text(" ", strip=True) if title_el else node.get_text(" ", strip=True)
            if not title:
                continue

            dept_el = node.select_one(".department, [data-department]")
            loc_el = node.select_one(".location, [data-location]")
            link_el = node.select_one("a[href]")
            full_text = node.get_text(" ", strip=True)
            matched = [rule.label for rule in self.rules if rule.pattern.search(full_text)]

            postings.append(
                JobPosting(
                    title=title,
                    department=dept_el.get_text(" ", strip=True) if dept_el else None,
                    location=loc_el.get_text(" ", strip=True) if loc_el else None,
                    url=str(link_el["href"]) if link_el and link_el.has_attr("href") else None,
                    snippet=full_text[:240],
                    matched_keywords=matched,
                )
            )
        return postings

    def extract_tech_indicators(self, soup: BeautifulSoup, full_text: str) -> list[TechStackIndicator]:
        """Detect tech stack indicators from script tags and page copy."""
        indicators: list[TechStackIndicator] = []
        seen: set[str] = set()

        # 1. Inspect <script src=...> signatures
        for script in soup.find_all("script", src=True):
            src = str(script["src"]).lower()
            for needle, (tech_name, category, weight) in TECH_SCRIPT_SIGNATURES.items():
                if needle in src and tech_name not in seen:
                    seen.add(tech_name)
                    indicators.append(
                        TechStackIndicator(
                            technology=tech_name,
                            category=category,
                            evidence=f"script:{script['src']}",
                            weight=weight,
                        )
                    )

        # 2. Inspect text for tech/compliance keyword rules
        for rule in self.rules:
            if rule.category in {"infrastructure", "crm", "data_stack", "compliance"}:
                if rule.pattern.search(full_text) and rule.label not in seen:
                    seen.add(rule.label)
                    indicators.append(
                        TechStackIndicator(
                            technology=rule.label,
                            category=rule.category,
                            evidence="page_copy",
                            weight=rule.weight,
                        )
                    )

        return indicators

    def extract_event(
        self,
        company: TargetCompany,
        html: str,
        content_hash: str,
        detected_at: datetime | None = None,
        signal_age_days: float = 0.0,
    ) -> IntentSignalEvent | None:
        """Analyze HTML and produce an `IntentSignalEvent` if score >= `min_score_threshold`."""
        soup = BeautifulSoup(html, "html.parser")
        job_postings = self.extract_job_postings(soup)

        # Visible text for keyword matching
        text_soup = BeautifulSoup(html, "html.parser")
        for tag in text_soup(["script", "style", "noscript"]):
            tag.decompose()
        visible_text = text_soup.get_text(" ", strip=True)

        tech_indicators = self.extract_tech_indicators(soup, visible_text)

        matched_keywords: list[str] = []
        raw_score = 0.0

        for rule in self.rules:
            if rule.pattern.search(visible_text):
                matched_keywords.append(rule.label)
                raw_score += rule.weight

        # Add script-only tech indicators not already counted in keyword rules
        keyword_set = set(matched_keywords)
        for ind in tech_indicators:
            if ind.technology not in keyword_set:
                raw_score += ind.weight

        # Bonus for multiple high-intent job postings
        high_intent_jobs = [job for job in job_postings if job.matched_keywords]
        if len(high_intent_jobs) >= 2:
            raw_score += 5.0 * (len(high_intent_jobs) - 1)

        raw_score = round(min(raw_score, 100.0), 4)
        decayed_score = apply_exponential_decay(
            raw_score=raw_score,
            age_days=signal_age_days,
            half_life_days=self.half_life_days,
        )

        if decayed_score < self.min_score_threshold:
            return None

        return IntentSignalEvent(
            company_id=company.company_id,
            company_name=company.name,
            domain=company.domain,
            source_url=company.careers_url,
            content_hash=content_hash,
            detected_at=detected_at or datetime.now(timezone.utc),
            raw_score=raw_score,
            decayed_score=decayed_score,
            severity=classify_severity(decayed_score),
            matched_keywords=sorted(set(matched_keywords)),
            job_postings=job_postings,
            tech_indicators=tech_indicators,
        )
